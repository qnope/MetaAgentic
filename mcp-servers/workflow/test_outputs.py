"""Tests of outputs.py: the outputs written in a run, their types, task lists and file paths."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from outputs import OutputError, expand_path, missing, record  # noqa: E402

SUMMARY = {"name": "summary", "kind": "value", "type": "text"}
DATA = {"name": "data", "kind": "value", "type": "json"}
TASKS = {"name": "tasks", "kind": "value", "type": "list"}
SPEC = {"name": "spec", "kind": "file", "path": "spec.md"}
SERIES = {"name": "tasks_files", "kind": "files", "path": "tasks_{N}.md"}
DECLARED = [SUMMARY, DATA, TASKS, SPEC]


class RecordTest(unittest.TestCase):
    # B12
    def test_a_declared_text_output_is_kept(self):
        values = {}
        self.assertEqual(record(values, DECLARED, "summary", "all good"), {"summary": "all good"})
        self.assertEqual(values, {})

    def test_a_new_value_replaces_the_last_one(self):
        self.assertEqual(record({"summary": "old"}, DECLARED, "summary", "new"), {"summary": "new"})

    def test_an_undeclared_output_is_an_error_and_nothing_is_kept(self):
        values = {"summary": "kept"}
        with self.assertRaisesRegex(OutputError, "verdict"):
            record(values, DECLARED, "verdict", "ok")
        self.assertEqual(values, {"summary": "kept"})

    def test_a_file_output_is_not_written_as_a_value(self):
        with self.assertRaisesRegex(OutputError, "spec"):
            record({}, DECLARED, "spec", "text")

    def test_a_number_for_a_text_output_is_an_error(self):
        values = {}
        with self.assertRaisesRegex(OutputError, "summary.*text"):
            record(values, DECLARED, "summary", 3)
        self.assertEqual(values, {})

    def test_a_dict_for_a_list_output_is_an_error(self):
        with self.assertRaisesRegex(OutputError, "tasks.*list"):
            record({}, DECLARED, "tasks", {"id": "T1"})

    def test_a_json_output_keeps_any_json_value(self):
        for value in [{"a": [1, 2.5, None, True]}, [1, "x"], "text", 4, None, False]:
            with self.subTest(value=value):
                self.assertEqual(record({}, DECLARED, "data", value), {"data": value})

    def test_a_json_output_that_is_not_json_is_an_error(self):
        with self.assertRaisesRegex(OutputError, "data.*json"):
            record({}, DECLARED, "data", {1, 2})


class TaskListTest(unittest.TestCase):
    # B13, A1
    def test_a_list_of_tasks_with_dependencies_is_kept(self):
        tasks = [{"id": "T1"}, {"id": "T2", "depends": []}, {"id": "T3", "depends": ["T1"]}]
        self.assertEqual(record({}, DECLARED, "tasks", tasks), {"tasks": tasks})

    def assert_error_naming(self, tasks, *names):
        values = {"tasks": [{"id": "T0"}]}
        with self.assertRaises(OutputError) as error:
            record(values, DECLARED, "tasks", tasks)
        for name in names:
            self.assertIn(name, str(error.exception))
        self.assertEqual(values, {"tasks": [{"id": "T0"}]})

    def test_an_item_lacking_an_id_is_an_error_naming_it(self):
        self.assert_error_naming([{"id": "T1"}, {"title": "Write the doc"}], "id", "Write the doc")

    def test_an_item_that_is_not_an_object_is_an_error(self):
        self.assert_error_naming([{"id": "T1"}, "T2"], "id", "T2")

    def test_a_repeated_id_is_an_error_naming_it(self):
        self.assert_error_naming([{"id": "T1"}, {"id": "T2"}, {"id": "T1"}], "T1")

    def test_a_depends_on_an_unknown_id_is_an_error_naming_both(self):
        self.assert_error_naming([{"id": "T1"}, {"id": "T2", "depends": ["T9"]}], "T2", "T9")

    def test_a_cycle_is_an_error_naming_its_items(self):
        tasks = [{"id": "T1", "depends": ["T2"]}, {"id": "T2", "depends": ["T1"]}, {"id": "T3"}]
        with self.assertRaises(OutputError) as error:
            record({}, DECLARED, "tasks", tasks)
        message = str(error.exception)
        self.assertIn("cycle", message)
        self.assertIn("T1", message)
        self.assertIn("T2", message)
        self.assertNotIn("T3", message)

    def test_an_item_depending_on_itself_is_a_cycle(self):
        self.assert_error_naming([{"id": "T1", "depends": ["T1"]}], "cycle", "T1")


class MissingTest(unittest.TestCase):
    # B15 (support): the missing outputs of a state
    def test_a_value_never_written_and_a_file_that_does_not_exist_are_listed(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(missing(DECLARED, {"summary": "x", "data": None}, "feat", folder),
                             ["tasks", "spec"])

    def test_a_file_that_exists_is_not_listed(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "spec.md").write_text("spec")
            values = {"summary": "x", "data": 1, "tasks": []}
            self.assertEqual(missing(DECLARED, values, "feat", folder), [])

    def test_a_file_path_is_expanded_with_the_run_and_the_item(self):
        with tempfile.TemporaryDirectory() as folder:
            report = {"name": "report", "kind": "file", "path": "{run}/{item}.md"}
            (Path(folder) / "feat").mkdir()
            (Path(folder) / "feat" / "T1.md").write_text("report")
            self.assertEqual(missing([report], {}, "feat", folder, item="T1"), [])
            self.assertEqual(missing([report], {}, "feat", folder, item="T2"), ["report"])


class ExpandPathTest(unittest.TestCase):
    # B14, A2
    def test_tilde_run_and_item_are_expanded(self):
        path = expand_path("~/work/{run}/tasks/{item}.md", "feat", "/project", item="T1", home="/home/me")
        self.assertEqual(path, str(Path("/home/me/work/feat/tasks/T1.md")))

    def test_run_in_a_child_run_is_the_name_of_the_root_run(self):
        path = expand_path("~/work/{run}/tasks/{item}.md", "feat/T1", "/project", item="T1", home="/home/me")
        self.assertEqual(path, str(Path("/home/me/work/feat/tasks/T1.md")))

    def test_dollar_home_is_the_home_folder(self):
        path = expand_path("$HOME/work/{run}.md", "feat", "/project", home="/home/me")
        self.assertEqual(path, str(Path("/home/me/work/feat.md")))

    def test_the_home_folder_defaults_to_the_user_home(self):
        self.assertEqual(expand_path("~/x.md", "feat", "/project"), str(Path.home() / "x.md"))

    def test_a_relative_path_is_under_the_working_folder(self):
        path = expand_path("tasks/{item}.md", "feat/T1", "/project/.worktrees/T1", item="T1")
        self.assertEqual(path, str(Path("/project/.worktrees/T1/tasks/T1.md")))

    def test_an_absolute_path_is_kept(self):
        self.assertEqual(expand_path("/tmp/{run}.md", "feat", "/project"), str(Path("/tmp/feat.md")))


class MissingSeriesTest(unittest.TestCase):
    # B11
    def test_a_files_output_is_missing_until_one_file_matches(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(missing([SERIES], {}, "feat", folder), ["tasks_files"])
            (Path(folder) / "tasks_a.md").write_text("x")
            self.assertEqual(missing([SERIES], {}, "feat", folder), ["tasks_files"])
            (Path(folder) / "tasks_4.md").write_text("x")
            self.assertEqual(missing([SERIES], {}, "feat", folder), [])

    def test_file_and_value_outputs_are_unchanged(self):
        with tempfile.TemporaryDirectory() as folder:
            self.assertEqual(missing([SPEC, SUMMARY, SERIES], {}, "feat", folder), ["spec", "summary", "tasks_files"])
            (Path(folder) / "spec.md").write_text("x")
            self.assertEqual(missing([SPEC, SUMMARY], {"summary": "s"}, "feat", folder), [])


if __name__ == "__main__":
    unittest.main()
