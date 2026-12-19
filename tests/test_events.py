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
        if event in ("output", "metrics"):  # tested on their own
            return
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
                self.assertEqual(main([path, "--input", '{"list": ["x", "y"]}', "--no-log"]), 0)
        lines = err.getvalue().splitlines()
        for i in range(2):
            self.assertIn(f"[step] each[{i}]/a", lines)
            self.assertIn(f"[transition] each[{i}]/a --go--> each[{i}]/z", lines)
        self.assertIn("[transition] each --done--> f", lines)


class RunLogFilesTest(unittest.TestCase):
    def run_cli(self, doc, *args):
        d = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, d, True)
        path = os.path.join(d, "demo.json")
        with open(path, "w") as f:
            json.dump(doc, f)
        # Launched from `caller`, the workflow runs in `d`: the logs go to the caller's cwd.
        caller = os.path.join(d, "caller")
        os.mkdir(caller)
        cwd = os.getcwd()
        os.chdir(caller)
        self.addCleanup(os.chdir, cwd)
        err = StringIO()
        with redirect_stdout(StringIO()), redirect_stderr(err):
            code = main([path, "--directory", d, *args])
        os.chdir(cwd)
        self.assertFalse(os.path.exists(os.path.join(d, ".metaagentic")))
        return code, caller, err.getvalue()

    @staticmethod
    def read(path):
        with open(path, encoding="utf-8") as f:
            return [line.split(" ", 1)[1] for line in f.read().splitlines()]

    def test_one_folder_per_run_with_a_file_per_element(self):
        middle = wrap({"kind": "parallel_for_each", "id": "inner", "items": "input.sub",
                       "workflow": INNER})
        doc = wrap({"kind": "parallel_for_each", "id": "each", "items": "input.list",
                    "workflow": middle})
        code, d, err = self.run_cli(doc, "--input", '{"list": [{"sub": [1, 2]}, {"sub": [3]}]}')
        self.assertEqual(code, 0)
        root = os.path.join(d, ".metaagentic", "logs")
        (run,) = os.listdir(root)
        self.assertTrue(run.startswith("demo-"))
        run = os.path.join(root, run)
        (shown,) = [l[len("[log] "):] for l in err.splitlines() if l.startswith("[log] ")]
        self.assertEqual(os.path.realpath(shown), os.path.realpath(run))
        lines = self.read(os.path.join(run, "run.log"))
        self.assertTrue(lines[0].startswith("[workflow] "))
        self.assertIn("[step] each[1]/inner[0]/a", lines)
        self.assertIn("[transition] each --done--> f", lines)
        # The result is indented JSON: the following lines of run.log hold the rest of it.
        self.assertTrue(any(line.startswith("[result] {") for line in lines))
        # Each line of the terminal is in run.log.
        terminal = [l for l in err.splitlines() if not l.startswith("[log]")]
        self.assertEqual([l for l in lines if l in terminal], terminal)
        first = self.read(os.path.join(run, "each[0].log"))
        self.assertIn("[step] each[0]/i", first)
        self.assertIn("[step] each[0]/inner[1]/a", first)
        self.assertFalse(any("each[1]" in line for line in first))
        nested = self.read(os.path.join(run, "each[0]", "inner[1].log"))
        self.assertEqual(nested, ["[step] each[0]/inner[1]/a",
                                  "[transition] each[0]/inner[1]/a --go--> each[0]/inner[1]/z",
                                  "[step] each[0]/inner[1]/z"])
        self.assertTrue(os.path.exists(os.path.join(run, "each[1]", "inner[0].log")))
        # A second run gets its own folder.
        self.run_cli(doc, "--log-dir", root, "--input", '{"list": []}')
        self.assertEqual(len(os.listdir(root)), 2)

    def test_error_is_logged(self):
        doc = wrap({"kind": "script", "id": "s", "script": "raise SystemExit(3)"})
        code, d, _ = self.run_cli(doc)
        self.assertEqual(code, 1)
        root = os.path.join(d, ".metaagentic", "logs")
        (run,) = os.listdir(root)
        lines = self.read(os.path.join(root, run, "run.log"))
        self.assertIn("[step] s", lines)
        self.assertTrue(lines[-1].startswith("[error] "))

    def test_log_dir_and_no_log(self):
        with tempfile.TemporaryDirectory() as logs:
            code, d, _ = self.run_cli(INNER, "--log-dir", logs)
            self.assertEqual(code, 0)
            self.assertEqual(len(os.listdir(logs)), 1)
            self.assertFalse(os.path.exists(os.path.join(d, ".metaagentic")))
        code, d, err = self.run_cli(INNER, "--no-log")
        self.assertEqual(code, 0)
        self.assertFalse(os.path.exists(os.path.join(d, ".metaagentic")))
        self.assertNotIn("[log]", err)

    def test_json_is_indented_in_the_logs(self):
        doc = wrap({"kind": "script", "id": "s",
                    "script": "print(json.dumps({'debug': {'score': 7}}))"})
        code, d, err = self.run_cli(doc, "--input", '{"request": "x"}')
        self.assertEqual(code, 0)
        self.assertIn('[debug] s: {\n  "score": 7\n}\n', err)
        root = os.path.join(d, ".metaagentic", "logs")
        (run,) = os.listdir(root)
        with open(os.path.join(root, run, "run.log"), encoding="utf-8") as f:
            text = f.read()
        # The next lines of a JSON value are aligned under the first one, without the time.
        self.assertRegex(text, r'\d\d:\d\d:\d\d \[input\] \{\n {9}  "request": "x"\n {9}\}\n')
        self.assertRegex(text, r'\d\d:\d\d:\d\d \[debug\] s: \{\n {9}  "score": 7\n {9}\}\n')

    def test_with_time(self):
        from metaagentic.run_log import with_time
        self.assertEqual(with_time("[step] a", "12:00:00"), "12:00:00 [step] a\n")
        self.assertEqual(with_time("[result] {\n  \"a\": 1\n}", "12:00:00"),
                         '12:00:00 [result] {\n           "a": 1\n         }\n')

    def test_file_names_are_safe(self):
        from metaagentic.run_log import RunLog, element_scopes
        self.assertEqual(element_scopes("each[1]/inner[2]/a"), ["each[1]", "each[1]/inner[2]"])
        self.assertEqual(element_scopes("box/a"), [])
        with tempfile.TemporaryDirectory() as d:
            log = RunLog(d)
            path = log.file_for("../x:y/..[0]")
            self.assertTrue(os.path.realpath(path).startswith(os.path.realpath(d) + os.sep))


if __name__ == "__main__":
    unittest.main()
