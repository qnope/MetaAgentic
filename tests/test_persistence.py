import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

from execute_workflow import main
from metaagentic.steps import NaturalStep, StepError
from metaagentic.workflow import Workflow, WorkflowError

DOC = {
    "name": "demo", "max_steps": 10,
    "steps": [
        {"kind": "initial", "id": "i", "transitions": ["go"]},
        {"kind": "script", "id": "s", "transitions": ["next"], "script": "print(1)",
         "language": "python"},
        {"kind": "agentic", "id": "a", "transitions": ["next"], "client": "claude",
         "system_prompt": "sys", "prompt": "hi",
         "client_options": {"max_attempts": 2}, "model": "m", "json_schema": {"type": "object"}},
        {"kind": "human", "id": "h", "transitions": ["next"], "prompt": "ok?"},
        {"kind": "natural", "id": "n", "transitions": ["next"], "function": "json:loads"},
        {"kind": "final", "id": "f"},
    ],
    "transitions": {"i": {"go": "s"}, "s": {"next": "a"}, "a": {"next": "h"},
                    "h": {"next": "n"}, "n": {"next": "f"}},
}


class PersistenceTest(unittest.TestCase):
    def test_roundtrip(self):
        wf = Workflow.from_dict(DOC)
        self.assertEqual(wf.to_dict(), DOC)
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "w.json")
            wf.save(path)
            self.assertEqual(Workflow.load(path).to_dict(), DOC)

    def test_unsavable_natural_callable(self):
        with self.assertRaises(StepError):
            NaturalStep("n", lambda d: d).to_dict()

    def test_load_errors(self):
        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(WorkflowError):
                Workflow.load(os.path.join(d, "missing.json"))
            bad = os.path.join(d, "bad.json")
            open(bad, "w").write("{nope")
            with self.assertRaises(WorkflowError):
                Workflow.load(bad)

    def test_execute_workflow_cli(self):
        doc = {"steps": [{"kind": "initial", "id": "i", "transitions": ["go"]},
                         {"kind": "final", "id": "f"}], "transitions": {"i": {"go": "f"}}}
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "w.json")
            open(path, "w").write(json.dumps(doc))
            out = StringIO()
            with redirect_stdout(out):
                self.assertEqual(main([path, "--input", '{"a": 1}']), 0)
            self.assertEqual(json.loads(out.getvalue()), {"a": 1})
            for text in ("write a haiku", '"write a haiku"'):
                out = StringIO()
                with redirect_stdout(out):
                    self.assertEqual(main([path, "--input", text]), 0)
                self.assertEqual(json.loads(out.getvalue()), {"output": "write a haiku"})
            self.assertEqual(main([os.path.join(d, "nope.json")]), 1)

    def test_execute_workflow_directory(self):
        doc = {"steps": [{"kind": "initial", "id": "i", "transitions": ["go"]},
                         {"kind": "script", "id": "s", "language": "python",
                          "script": "import json, os; print(json.dumps({'cwd': os.getcwd()}))",
                          "transitions": ["go"]},
                         {"kind": "final", "id": "f"}],
               "transitions": {"i": {"go": "s"}, "s": {"go": "f"}}}
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as target:
            path = os.path.join(d, "w.json")
            open(path, "w").write(json.dumps(doc))
            cwd = os.getcwd()
            out = StringIO()
            with redirect_stdout(out):
                self.assertEqual(main([path, "--directory", target]), 0)
            self.assertEqual(os.path.realpath(json.loads(out.getvalue())["cwd"]),
                             os.path.realpath(target))
            self.assertEqual(os.getcwd(), cwd)
            with redirect_stderr(StringIO()):
                self.assertEqual(main([path, "--directory", os.path.join(d, "nope")]), 1)
