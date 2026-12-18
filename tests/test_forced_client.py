"""Forced client: `execute_workflow.py --client` runs every agentic step with one client."""
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

from execute_workflow import main
from metaagentic.clients import Client, register_client
from metaagentic.steps import create_step
from metaagentic.steps.forced_client import forced_client, with_forced_client
from metaagentic.workflow import Workflow


@register_client
class EchoClient(Client):
    """Answers with its own name and the model and effort it was called with."""
    name = "echo-forced"
    effort_levels = ("low", "high")

    def complete(self, prompt, system_prompt=None, model=None, effort=None,
                 json_schema=None, files=()):
        return f"echo model={model} effort={effort}"


def agentic_step(step_id="ask", **fields):
    return {"kind": "agentic", "id": step_id, "client": "claude", "prompt": "hi", **fields}


def wrap(step: dict) -> dict:
    return {"steps": [{"kind": "initial", "id": "i", "transitions": ["go"]},
                      {**step, "transitions": ["done"]},
                      {"kind": "final", "id": "f"}],
            "transitions": {"i": {"go": step["id"]}, step["id"]: {"done": "f"}}}


class WithForcedClientTest(unittest.TestCase):
    def test_without_forced_client_fields_are_kept(self):
        fields = agentic_step(model="opus", effort="high")
        self.assertEqual(with_forced_client(fields), fields)

    def test_forced_client_drops_the_model_and_keeps_a_known_effort(self):
        with forced_client("echo-forced"):
            changed = with_forced_client(agentic_step(model="opus", effort="high",
                                                      client_options={"flags": ["auto-edit"]}))
        self.assertEqual(changed["client"], "echo-forced")
        self.assertNotIn("model", changed)
        self.assertEqual(changed["effort"], "high")
        self.assertEqual(changed["client_options"], {"flags": ["auto-edit"]})

    def test_effort_unknown_to_the_forced_client_is_dropped(self):
        with forced_client("echo-forced"):
            changed = with_forced_client(agentic_step(effort="max"))
        self.assertNotIn("effort", changed)

    def test_effort_is_dropped_when_the_forced_client_needs_a_model(self):
        with forced_client("cursor"):
            changed = with_forced_client(agentic_step(model="opus", effort="high"))
        self.assertEqual(changed["client"], "cursor")
        self.assertNotIn("effort", changed)

    def test_step_already_on_the_forced_client_is_unchanged(self):
        fields = agentic_step(model="opus", effort="high")
        with forced_client("claude"):
            self.assertEqual(with_forced_client(fields), fields)

    def test_unknown_client_is_refused(self):
        with self.assertRaises(ValueError):
            with forced_client("nope"):
                pass

    def test_the_forced_client_ends_with_the_block(self):
        with forced_client("echo-forced"):
            pass
        self.assertEqual(create_step(agentic_step()).client_name, "claude")


class ForcedClientRunTest(unittest.TestCase):
    def test_agentic_step_runs_with_the_forced_client(self):
        with forced_client("echo-forced"):
            step = create_step(agentic_step(model="opus", effort="low"))
        self.assertEqual(step.client_name, "echo-forced")
        self.assertEqual(step.run({}), {"output": "echo model=None effort=low"})

    def test_sub_workflow_loaded_during_the_run_uses_the_forced_client(self):
        with tempfile.TemporaryDirectory() as directory:
            inner_path = os.path.join(directory, "inner.json")
            with open(inner_path, "w") as inner_file:
                json.dump(wrap(agentic_step(model="opus")), inner_file)
            with forced_client("echo-forced"):
                workflow = Workflow.from_dict(wrap({"kind": "workflow", "id": "w",
                                                    "path": inner_path}))
                result = workflow.run({})
        self.assertEqual(result, {"output": "echo model=None effort=None"})

    def test_execute_workflow_client_option(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "w.json")
            with open(path, "w") as workflow_file:
                json.dump(wrap(agentic_step(model="opus")), workflow_file)
            output = StringIO()
            with redirect_stdout(output), redirect_stderr(StringIO()):
                exit_code = main([path, "--no-log", "--client", "echo-forced"])
        self.assertEqual(exit_code, 0)
        self.assertEqual(json.loads(output.getvalue()),
                         {"output": "echo model=None effort=None"})

    def test_execute_workflow_refuses_an_unknown_client(self):
        with redirect_stderr(StringIO()), self.assertRaises(SystemExit):
            main(["w.json", "--client", "nope"])


if __name__ == "__main__":
    unittest.main()
