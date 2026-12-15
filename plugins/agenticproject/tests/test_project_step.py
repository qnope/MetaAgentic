import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import agentic_project as ap

from metaagentic.steps import StepError, available_steps, create_step
from metaagentic.ui.references import fields
from metaagentic.workflow import Workflow, WorkflowError
from metaagentic_agenticproject import ProjectStep

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "build_project.json"

IMPLEMENTED: list[str] = []


def fake_spec(data):
    return {"output": "# Todo app\n\nA small todo app."}


def fake_review(data):
    return {"output": "ok"}


def fake_plan(data):
    return {"tasks": [{"name": "model", "content": "# Model", "depends_on": []},
                      {"name": "ui", "content": "# UI", "depends_on": [0]},
                      {"name": "storage", "content": "# Storage", "depends_on": [0]}]}


def fake_implement(data):
    IMPLEMENTED.append(data["name"])
    return {"output": f"implemented {data['name']}"}


class ProjectStepTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        old = os.environ.get("AGENTIC_PROJECTS_PATH")
        os.environ["AGENTIC_PROJECTS_PATH"] = self.tmp.name
        self.addCleanup(lambda: os.environ.__setitem__("AGENTIC_PROJECTS_PATH", old)
                        if old is not None else os.environ.pop("AGENTIC_PROJECTS_PATH", None))
        IMPLEMENTED.clear()

    def step(self, action, transitions=(), **options):
        return create_step({"kind": "project", "id": "p", "project": "demo", "action": action,
                            "transitions": list(transitions), **options})

    def test_registered(self):
        self.assertIn("project", available_steps())
        self.assertIsInstance(self.step("status"), ProjectStep)

    def test_spec_and_tasks(self):
        out = self.step("create_spec").run({"output": "# Spec"})
        self.assertEqual((out["project"], out["spec_state"], out["output"]),
                         ("demo", "Draft", "# Spec"))
        self.assertEqual(self.step("approve_spec").run({})["spec_state"], "Approved")
        out = self.step("create_tasks").run(
            {"tasks": ["# First", {"content": "do it", "name": "Second", "depends_on": [0]}]})
        self.assertEqual([t["name"] for t in out["tasks"]], ["First", "Second"])
        self.assertEqual(out["tasks"][1]["depends_on"], [0])

        pick = self.step("next_task", ["task", "done"])
        task = pick.run({})
        self.assertEqual((task["transition"], task["index"], task["remaining"]), ("task", 0, 2))
        self.assertEqual(self.step("set_state", state="InProgress").run(task)["state"],
                         "InProgress")
        self.assertEqual(self.step("mark_done").run(task)["state"], "Done")
        self.assertEqual(pick.run({})["index"], 1)
        self.step("mark_done", task="previous.index").run({"index": 1})
        last = pick.run({})
        self.assertEqual((last["transition"], last["available"], last["remaining"]),
                         ("done", False, 0))
        status = self.step("status").run({})
        self.assertTrue(status["done"])
        self.assertIn("1. [Done] Second (after 0)", status["output"])
        project = ap.create_or_get_project("demo")
        self.assertEqual(project.specification, "# Spec")
        self.assertTrue(all(t.is_done for t in project.tasks))

    def test_next_task_without_labels_sets_no_transition(self):
        self.assertNotIn("transition", self.step("next_task", ["next"]).run({}))

    def test_errors(self):
        with self.assertRaisesRegex(StepError, "unknown action"):
            self.step("explode")
        with self.assertRaisesRegex(StepError, "needs a `state`"):
            self.step("set_state")
        with self.assertRaisesRegex(StepError, "No specification"):
            self.step("approve_spec").run({})
        self.step("create_spec").run({"output": "x"})
        with self.assertRaisesRegex(StepError, "already exists"):
            self.step("create_spec").run({"output": "x"})
        with self.assertRaisesRegex(StepError, "no task 3"):
            self.step("mark_done").run({"index": 3})
        with self.assertRaisesRegex(StepError, "Unknown task index"):
            self.step("create_tasks").run({"tasks": [{"content": "a", "depends_on": [5]}]})

    def test_json_round_trip_and_references(self):
        data = {"kind": "project", "id": "p", "project": "{{input.name}}", "action": "mark_done",
                "task": "pick", "transitions": ["next"]}
        step = create_step(data)
        self.assertEqual(step.to_dict(), data)
        self.assertEqual(step.references(), {"input", "pick"})
        step.rename_reference("pick", "choose")
        self.assertEqual(step.task, "choose")
        self.assertIn("remaining", fields({"kind": "project", "action": "next_task"}))
        self.assertIn("tasks", fields({"kind": "project", "action": "status"}))

    def test_example_workflow(self):
        data = json.loads(EXAMPLE.read_text("utf-8"))
        Workflow.from_dict(data)  # valid as is
        fakes = {"write_spec": fake_spec, "review": fake_review, "plan": fake_plan,
                 "implement": fake_implement}
        for i, s in enumerate(data["steps"]):
            if s["id"] in fakes:
                data["steps"][i] = {"kind": "natural", "id": s["id"],
                                    "transitions": s["transitions"],
                                    "conditions": s.get("conditions", {}),
                                    "function": f"{__name__}:{fakes[s['id']].__name__}"}
        wf = Workflow.from_dict(data)
        wf.run({"project": "todo", "request": "a todo app"})
        self.assertEqual(IMPLEMENTED, ["model", "ui", "storage"])
        project = ap.create_or_get_project("todo")
        self.assertEqual(project.spec_state, "Approved")
        self.assertTrue(all(t.is_done for t in project.tasks))
        # A second run resumes the project: nothing left to do.
        wf.run({"project": "todo", "request": "a todo app"})
        self.assertEqual(IMPLEMENTED, ["model", "ui", "storage"])

    def test_unknown_reference_rejected(self):
        with self.assertRaises(WorkflowError):
            Workflow.from_dict({"steps": [
                {"kind": "initial", "id": "i", "transitions": ["next"]},
                {"kind": "project", "id": "p", "project": "x", "action": "mark_done",
                 "task": "nowhere", "transitions": ["next"]},
                {"kind": "final", "id": "f"}],
                "transitions": {"i": {"next": "p"}, "p": {"next": "f"}}})


class EntryPointTest(unittest.TestCase):
    def test_found_without_import(self):
        """Installed, the plugin is found through its entry point: no import needed."""
        code = ("from metaagentic.steps import available_steps; "
                "print('project' in available_steps())")
        env = {k: v for k, v in os.environ.items() if k != "METAAGENTIC_PLUGINS"}
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                             env=env, check=True)
        self.assertEqual(out.stdout.strip(), "True")
