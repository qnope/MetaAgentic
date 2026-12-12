import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
for folder in (HERE, HERE.parent / "mcp-servers" / "workflow"):
    if folder.is_dir() and str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import execute_workflow  # noqa: E402
import project_functions  # noqa: E402


def workflow(result, marker):
    def state(id, kind, transitions=(), **extra):
        return {"id": id, "name": id, "kind": kind, "children": [], "inputs": [], "outputs": [],
                "transitions": [{"event": e, "target": t, "cond": ""} for e, t in transitions], **extra}
    return {"id": "w", "name": "w", "settings": {"default_model": "inherit", "max_iterations": 5, "mode": "parallel"},
            "states": [state("init", "initial", [("", "a")]),
                       state("a", "script", [("0", "box")], language="bash", script=f"touch {marker}"),
                       state("box", "box", [("", "end")], children=[
                           state("binit", "initial", [("", "bfinal")]), state("bfinal", "final")]),
                       state("end", "final", result=result)]}


class ExecuteWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.marker = self.root / "ran"

    def tearDown(self):
        self.tmp.cleanup()

    def execute(self, *args):
        return subprocess.run([sys.executable, str(HERE / "execute_workflow.py"), *args], cwd=self.root,
                              capture_output=True, text=True)

    def write(self, text):
        path = self.root / "w.json"
        path.write_text(text)
        return str(path)

    def test_result_is_printed_and_gives_the_exit_code(self):
        for result, code in (("done", 0), ("failed", 1)):
            with self.subTest(result=result):
                done = self.execute(self.write(json.dumps(workflow(result, self.marker))))
                self.assertEqual(code, done.returncode, done.stderr)
                self.assertIn(result, done.stdout)
                self.assertTrue(self.marker.exists())

    def test_usage_errors_exit_2_and_run_no_step(self):
        good = self.write(json.dumps(workflow("done", self.marker)))
        cases = {
            "no file": [],
            "missing file": [str(self.root / "nope.json")],
            "not json": [self.write("not json")],
            "not a workflow": [self.write('{"hello": 1}')],
            "unknown client": [good, "--client", "foo"],
        }
        for name, args in cases.items():
            with self.subTest(name):
                done = self.execute(*args)
                self.assertEqual(2, done.returncode)
                self.assertIn("usage", done.stderr.lower())
                self.assertFalse(self.marker.exists())

    def test_project_command_calls_project_functions(self):
        with mock.patch.object(project_functions, "main", return_value=7) as main:
            self.assertEqual(7, execute_workflow.main(["project", "tasks", "p"]))
        main.assert_called_once_with(["tasks", "p"])

    def test_failing_run_exits_1_with_the_message(self):
        data = workflow("done", self.marker)
        data["states"][1]["script"] = "exit 5"
        done = self.execute(self.write(json.dumps(data)))
        self.assertEqual(1, done.returncode)
        self.assertIn("exit code 5", done.stderr)


if __name__ == "__main__":
    unittest.main()
