import contextlib
import io
import json
import os
import tempfile
import unittest

import project_functions


class ProjectFunctionsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        previous = os.environ.get("AGENTIC_PROJECTS_PATH")
        os.environ["AGENTIC_PROJECTS_PATH"] = self.tmp.name
        self.addCleanup(self._restore, previous)

    @staticmethod
    def _restore(previous):
        if previous is None:
            os.environ.pop("AGENTIC_PROJECTS_PATH", None)
        else:
            os.environ["AGENTIC_PROJECTS_PATH"] = previous

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = project_functions.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def ok(self, *argv):
        code, out, err = self.run_cli(*argv)
        self.assertEqual((code, err), (0, ""))
        return json.loads(out)

    def test_available_tasks_gives_tasks_with_text_ids(self):
        self.ok("create_or_get_project", "p")
        self.ok("create_task", "p", "first", "--name", "a")
        self.ok("create_task", "p", "second", "--depends", "0", "--name", "b")
        self.assertEqual(
            project_functions.call("available_tasks", ["p"]),
            [{"id": "0", "name": "a", "state": "Todo", "depends_on": []}],
        )
        self.assertEqual(
            project_functions.call("tasks", ["p"]),
            [
                {"id": "0", "name": "a", "state": "Todo", "depends_on": []},
                {"id": "1", "name": "b", "state": "Todo", "depends_on": [0]},
            ],
        )

    def test_spec_state_gives_text(self):
        self.ok("create_or_get_project", "p")
        self.assertEqual(project_functions.call("spec_state", ["p"]), "NotCreated")
        self.ok("create_specification", "p", "text")
        self.assertEqual(project_functions.call("spec_state", ["p"]), "Draft")

    def test_unknown_function_raises(self):
        with self.assertRaises(ValueError):
            project_functions.call("nope", ["p"])

    def test_create_or_get_project_prints_json(self):
        self.assertEqual(
            self.ok("create_or_get_project", "p"),
            {"name": "p", "spec_state": "NotCreated", "tasks": []},
        )

    def test_create_task_prints_task_with_index(self):
        self.ok("create_or_get_project", "p")
        self.ok("create_task", "p", "zero")
        task = self.ok("create_task", "p", "content", "--depends", "0", "--name", "n")
        self.assertEqual(task, {"index": 1, "name": "n", "state": "Todo", "depends_on": [0]})

    def test_available_tasks_and_tasks_print_json(self):
        self.ok("create_or_get_project", "p")
        self.ok("create_task", "p", "zero", "--name", "z")
        expected = [{"index": 0, "name": "z", "state": "Todo", "depends_on": []}]
        self.assertEqual(self.ok("available_tasks", "p"), expected)
        self.assertEqual(self.ok("tasks", "p"), expected)

    def test_specification_commands(self):
        self.ok("create_or_get_project", "p")
        self.assertIsNone(self.ok("specification", "p"))
        self.ok("create_specification", "p", "the spec")
        self.assertEqual(self.ok("specification", "p"), "the spec")
        self.ok("approve_specification", "p")
        self.assertEqual(self.ok("create_or_get_project", "p")["spec_state"], "Approved")

    def test_change_state_and_mark_as_done(self):
        self.ok("create_or_get_project", "p")
        self.ok("create_task", "p", "zero", "--name", "z")
        self.ok("change_state", "p", "0", "Doing")
        self.assertEqual(self.ok("tasks", "p")[0]["state"], "Doing")
        self.ok("mark_as_done", "p", "0")
        self.assertEqual(self.ok("tasks", "p")[0]["state"], "Done")
        self.assertEqual(self.ok("available_tasks", "p"), [])

    def assert_refused(self, *argv):
        code, out, err = self.run_cli(*argv)
        self.assertEqual(code, 1)
        self.assertEqual(out, "")
        self.assertNotEqual(err.strip(), "")
        return err

    def test_cycle_is_refused(self):
        self.ok("create_or_get_project", "p")
        self.assert_refused("create_task", "p", "x", "--depends", "0")

    def test_done_task_is_refused(self):
        self.ok("create_or_get_project", "p")
        self.ok("create_task", "p", "x")
        self.ok("mark_as_done", "p", "0")
        err = self.assert_refused("change_state", "p", "0", "Todo")
        self.assertIn("Done", err)

    def test_existing_spec_is_refused(self):
        self.ok("create_or_get_project", "p")
        self.ok("create_specification", "p", "a")
        self.assert_refused("create_specification", "p", "b")

    def test_unknown_command_is_refused(self):
        err = self.assert_refused("frobnicate", "p")
        self.assertIn("frobnicate", err)

    def test_wrong_arguments_are_refused(self):
        self.assert_refused("create_task")
        self.assert_refused()


if __name__ == "__main__":
    unittest.main()
