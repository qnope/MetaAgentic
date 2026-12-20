"""The AgenticProject example (examples/build_project.json), with fake agents and a fake user."""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import agentic_project as ap

from metaagentic.ask_user import Asker
from metaagentic.workflow import Workflow
import tests.fakes  # noqa: F401  (registers the test_function kind)

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "build_project.json"
IMPLEMENTED: list[str] = []


def fake_spec(data):
    return {"output": "# Todo app\n\nA small todo app."}


def fake_plan(data):
    return {"tasks": [{"name": "model", "content": "# Model", "depends_on": []},
                      {"name": "ui", "content": "# UI", "depends_on": [0]},
                      {"name": "storage", "content": "# Storage", "depends_on": [0]}]}


def fake_implement(data):
    IMPLEMENTED.append(data["name"])
    return {"output": f"implemented {data['name']}"}


class BuildProjectTest(unittest.TestCase):
    def test_example(self):
        data = json.loads(EXAMPLE.read_text("utf-8"))
        Workflow.from_dict(data)  # valid as is
        fakes = {"write_spec": fake_spec, "plan": fake_plan,
                 "implement": fake_implement}
        for i, s in enumerate(data["steps"]):
            if s["id"] in fakes:
                data["steps"][i] = {"kind": "test_function", "id": s["id"],
                                    "transitions": s["transitions"],
                                    "conditions": s.get("conditions", {}),
                                    "function": f"{__name__}:{fakes[s['id']].__name__}"}
        wf = Workflow.from_dict(data)
        asked = []
        wf.steps["project"].asker = Asker(lambda prompt: "todo")
        wf.steps["request"].asker = Asker(lambda prompt: "a todo app")
        wf.steps["review"].asker = Asker(lambda prompt: asked.append(prompt) or "ok")
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        IMPLEMENTED.clear()
        with mock.patch.dict(os.environ, {"AGENTIC_PROJECTS_PATH": tmp}):
            wf.run()
            self.assertEqual(IMPLEMENTED, ["model", "ui", "storage"])
            self.assertTrue(asked[0].startswith("# Todo app\n\nA small todo app.\n\nApprove"))
            project = ap.create_or_get_project("todo")
            self.assertEqual(project.spec_state, "Approved")
            self.assertEqual(project.specification, "# Todo app\n\nA small todo app.")
            self.assertTrue(all(t.is_done for t in project.tasks))
            # A second run resumes the project: nothing left to do.
            self.assertEqual(wf.run(),
                             {"output": "all tasks are done"})
        self.assertEqual(IMPLEMENTED, ["model", "ui", "storage"])
