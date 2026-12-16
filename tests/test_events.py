"""Events (logs) of sub-workflows: boxes, workflow steps and parallel_for_each runs."""
import json
import os
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

from execute_workflow import main
from metaagentic.workflow import Workflow

INNER = {"steps": [{"kind": "initial", "id": "a", "transitions": ["go"]},
                   {"kind": "final", "id": "z"}],
         "transitions": {"a": {"go": "z"}}}


def wrap(step: dict) -> dict:
    return {"steps": [{"kind": "initial", "id": "i", "transitions": ["go"]},
                      {**step, "transitions": ["done"]},
                      {"kind": "final", "id": "f"}],
            "transitions": {"i": {"go": step["id"]}, step["id"]: {"done": "f"}}}


def record(workflow: Workflow, input=None) -> list:
    seen, lock = [], threading.Lock()

    def on_event(event, step_id, label, target):
        with lock:
            seen.append((event, step_id, label, target))
    workflow.run(input, on_event=on_event)
    return seen


class SubWorkflowEventsTest(unittest.TestCase):
    def test_box_events_are_prefixed(self):
        seen = record(Workflow.from_dict(wrap({"kind": "box", "id": "b", "workflow": INNER})))
        self.assertEqual(seen, [
            ("enter", "i", None, None), ("transition", "i", "go", "b"),
            ("enter", "b", None, None),
            ("enter", "b/a", None, None), ("transition", "b/a", "go", "b/z"),
            ("enter", "b/z", None, None),
            ("transition", "b", "done", "f"), ("enter", "f", None, None)])

    def test_nested_boxes(self):
        middle = wrap({"kind": "box", "id": "inner", "workflow": INNER})
        seen = record(Workflow.from_dict(wrap({"kind": "box", "id": "outer",
                                               "workflow": middle})))
        self.assertIn(("transition", "outer/inner/a", "go", "outer/inner/z"), seen)
        self.assertIn(("enter", "outer/f", None, None), seen)

    def test_workflow_step_events_are_prefixed(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "inner.json")
            with open(path, "w") as f:
                json.dump(INNER, f)
            seen = record(Workflow.from_dict(wrap({"kind": "workflow", "id": "w",
                                                   "path": path})))
        self.assertIn(("transition", "w/a", "go", "w/z"), seen)

    def test_for_each_runs_are_prefixed_with_their_index(self):
        seen = record(Workflow.from_dict(wrap({
            "kind": "parallel_for_each", "id": "each", "items": "input.list",
            "workflow": INNER})), {"list": [1, 2, 3]})
        for i in range(3):
            run = [e for e in seen if e[1].startswith(f"each[{i}]/")]
            self.assertEqual(run, [
                ("enter", f"each[{i}]/a", None, None),
                ("transition", f"each[{i}]/a", "go", f"each[{i}]/z"),
                ("enter", f"each[{i}]/z", None, None)])

    def test_debug_of_a_sub_workflow_step(self):
        inner = {"steps": [{"kind": "initial", "id": "a", "transitions": ["go"]},
                           {"kind": "script", "id": "s", "transitions": ["go"],
                            "script": "print(json.dumps({'debug': 'hi'}))"},
                           {"kind": "final", "id": "z"}],
                 "transitions": {"a": {"go": "s"}, "s": {"go": "z"}}}
        seen = record(Workflow.from_dict(wrap({"kind": "box", "id": "b", "workflow": inner})))
        self.assertIn(("debug", "b/s", None, "hi"), seen)

    def test_no_listener_no_events(self):
        workflow = Workflow.from_dict(wrap({"kind": "box", "id": "b", "workflow": INNER}))
        self.assertEqual(workflow.run({"x": 1}), {"x": 1})
        # A run started after a listened run does not inherit its listener.
        record(workflow)
        box = workflow.steps["b"]
        seen = []
        box.workflow.run({}, on_event=lambda *e: seen.append(e))
        self.assertEqual(seen[0], ("enter", "a", None, None))

    def test_execute_workflow_logs_sub_workflows(self):
        doc = wrap({"kind": "parallel_for_each", "id": "each", "items": "input.list",
                    "workflow": INNER})
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "w.json")
            with open(path, "w") as f:
                json.dump(doc, f)
            err = StringIO()
            with redirect_stdout(StringIO()), redirect_stderr(err):
                self.assertEqual(main([path, "--input", '{"list": ["x", "y"]}']), 0)
        lines = err.getvalue().splitlines()
        for i in range(2):
            self.assertIn(f"[step] each[{i}]/a", lines)
            self.assertIn(f"[transition] each[{i}]/a --go--> each[{i}]/z", lines)
        self.assertIn("[transition] each --done--> f", lines)


if __name__ == "__main__":
    unittest.main()
