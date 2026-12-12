import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import agent_step  # noqa: E402
from clients import AgentClient  # noqa: E402

FAKE_AGENT = """
import json, os, sys
open(os.environ["FAKE_STDIN"], "w").write(sys.stdin.read())
print(os.environ["FAKE_STDOUT"])
sys.exit(int(os.environ.get("FAKE_EXIT", "0")))
"""


class FakeClient(AgentClient):
    """Runs a small Python script in place of the CLI: it records its stdin and prints a canned answer."""

    def __init__(self, stdout, exit_code=0):
        super().__init__("", "")
        self.stdout, self.exit_code = stdout, exit_code
        self.calls = []

    def build_command(self, tools, max_turns, json_schema=None):
        self.calls.append({"tools": tools, "max_turns": max_turns, "json_schema": json_schema})
        return [sys.executable, "-c", FAKE_AGENT]


def structured(event, outputs):
    return json.dumps({"type": "result", "is_error": False, "result": "done",
                       "structured_output": {"event": event, "outputs": outputs}})


def make_step(**changes):
    step = {"id": "plan", "prompt": "Plan the work.", "tools": ["Read"], "max_turns": 5,
            "transitions": [{"event": "approved", "target": "a"}, {"event": "rejected", "target": "b"}],
            "outputs": [{"name": "tasks", "kind": "value", "type": "list"}]}
    step.update(changes)
    return step


class AgentStepTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.stdin_file = os.path.join(self.folder.name, "stdin.txt")
        os.environ["FAKE_STDIN"] = self.stdin_file
        os.environ.pop("FAKE_EXIT", None)

    def run_step(self, client, step=None, inputs=None, item=None):
        os.environ["FAKE_STDOUT"] = client.stdout
        os.environ["FAKE_EXIT"] = str(client.exit_code)
        return agent_step.run_agent_step(step or make_step(), client, inputs or {}, item, self.folder.name, "run1")

    def sent_prompt(self):
        with open(self.stdin_file) as handle:
            return handle.read()

    def test_prompt_then_inputs_and_item(self):
        client = FakeClient(structured("approved", {"tasks": []}))
        self.run_step(client, inputs={"spec": "/tmp/spec.md", "notes": "hello", "data": {"a": 1}}, item={"id": "t1"})
        prompt = self.sent_prompt()
        self.assertTrue(prompt.startswith("Plan the work."))
        after = prompt[len("Plan the work."):]
        self.assertIn("spec: /tmp/spec.md", after)
        self.assertIn("notes: hello", after)
        self.assertIn('data: {"a": 1}', after)
        self.assertIn('item: {"id": "t1"}', after)

    def test_schema_asks_event_and_outputs(self):
        client = FakeClient(structured("approved", {"tasks": []}))
        self.run_step(client)
        schema = json.loads(client.calls[0]["json_schema"])
        self.assertEqual(schema["properties"]["event"]["enum"], ["approved", "rejected"])
        outputs = schema["properties"]["outputs"]
        self.assertEqual(outputs["properties"]["tasks"]["type"], "array")
        self.assertEqual(outputs["required"], ["tasks"])
        self.assertEqual(set(schema["required"]), {"event", "outputs"})
        self.assertEqual(client.calls[0]["tools"], ["Read"])
        self.assertEqual(client.calls[0]["max_turns"], 5)

    def test_result_gives_event_and_outputs(self):
        tasks = [{"id": "t1", "depends": []}]
        event, outputs = self.run_step(FakeClient(structured("approved", {"tasks": tasks})))
        self.assertEqual(event, "approved")
        self.assertEqual(outputs, {"tasks": tasks})

    def test_error_exit_names_step_and_text(self):
        with self.assertRaises(agent_step.AgentStepError) as caught:
            self.run_step(FakeClient("boom text", exit_code=1))
        self.assertIn("plan", str(caught.exception))
        self.assertIn("boom text", str(caught.exception))

    def test_error_result_names_step_and_text(self):
        answer = json.dumps({"type": "result", "is_error": True, "result": "max turns reached"})
        with self.assertRaises(agent_step.AgentStepError) as caught:
            self.run_step(FakeClient(answer))
        self.assertIn("plan", str(caught.exception))
        self.assertIn("max turns reached", str(caught.exception))

    def test_unknown_event_fails(self):
        with self.assertRaises(agent_step.AgentStepError) as caught:
            self.run_step(FakeClient(structured("maybe", {"tasks": []})))
        self.assertIn("plan", str(caught.exception))
        self.assertIn("maybe", str(caught.exception))

    def test_missing_file_output_fails(self):
        step = make_step(outputs=[{"name": "report", "kind": "file", "path": "report.md"}])
        with self.assertRaises(agent_step.AgentStepError) as caught:
            self.run_step(FakeClient(structured("approved", {})), step=step)
        self.assertIn("report", str(caught.exception))

    def test_existing_file_output_passes(self):
        open(os.path.join(self.folder.name, "report.md"), "w").close()
        step = make_step(outputs=[{"name": "report", "kind": "file", "path": "report.md"}])
        event, outputs = self.run_step(FakeClient(structured("approved", {})), step=step)
        self.assertEqual((event, outputs), ("approved", {}))

    def test_cursor_style_last_line_json(self):
        last = json.dumps({"event": "rejected", "outputs": {"tasks": []}})
        answer = json.dumps({"type": "result", "is_error": False, "result": "thinking...\n" + last})
        event, outputs = self.run_step(FakeClient(answer))
        self.assertEqual((event, outputs), ("rejected", {"tasks": []}))


if __name__ == "__main__":
    unittest.main()
