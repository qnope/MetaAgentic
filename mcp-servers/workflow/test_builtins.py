"""Tests of builtins.py: the built-in condition functions ready(item), output("state.name") and items(input, status)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from conditions import ITEM, BuiltinError, RunData  # noqa: E402

T1 = {"id": "T1"}
T3 = {"id": "T3", "depends": ["T1"]}


def tasks_with_t1(status):
    return RunData(statuses={"tasks": {"T1": status, "T3": "todo"}}, item=T3)


class ReadyTest(unittest.TestCase):
    # B8
    def test_an_item_with_no_depends_is_ready(self):
        run = RunData(statuses={"tasks": {"T1": "todo"}}, item=T1)
        self.assertIs(run.call("ready", [ITEM]), True)

    def test_an_item_with_empty_depends_is_ready(self):
        run = RunData(statuses={"tasks": {"T1": "todo"}}, item={"id": "T1", "depends": []})
        self.assertIs(run.call("ready", [ITEM]), True)

    def test_an_item_is_ready_when_its_dependency_is_done(self):
        self.assertIs(tasks_with_t1("done").call("ready", [ITEM]), True)

    def test_an_item_is_not_ready_while_its_dependency_is_not_done(self):
        for status in ("todo", "running", "failed"):
            with self.subTest(status=status):
                self.assertIs(tasks_with_t1(status).call("ready", [ITEM]), False)

    def test_an_item_needs_every_dependency_done(self):
        item = {"id": "T3", "depends": ["T1", "T2"]}
        run = RunData(statuses={"tasks": {"T1": "done", "T2": "running", "T3": "todo"}}, item=item)
        self.assertIs(run.call("ready", [ITEM]), False)
        run = RunData(statuses={"tasks": {"T1": "done", "T2": "done", "T3": "todo"}}, item=item)
        self.assertIs(run.call("ready", [ITEM]), True)

    def test_ready_with_no_current_item_is_an_error(self):
        with self.assertRaises(BuiltinError) as error:
            RunData().call("ready", [ITEM])
        self.assertIn("item", str(error.exception))


class OutputTest(unittest.TestCase):
    # B9
    def test_output_gives_the_last_written_value(self):
        run = RunData(outputs={"review.verdict": "ok", "review.remarks": "none"})
        self.assertEqual(run.call("output", ["review.verdict"]), "ok")

    def test_an_output_never_written_gives_none(self):
        self.assertIsNone(RunData(outputs={"review.verdict": "ok"}).call("output", ["dev.report"]))
        self.assertIsNone(RunData().call("output", ["review.verdict"]))


class ItemsTest(unittest.TestCase):
    # B10
    STATUSES = {"tasks": {"T1": "done", "T2": "done", "T3": "failed", "T4": "running", "T5": "todo"}}

    def test_items_gives_the_number_of_items_with_the_status(self):
        run = RunData(statuses=self.STATUSES)
        self.assertEqual(run.call("items", ["tasks", "done"]), 2)
        self.assertEqual(run.call("items", ["tasks", "failed"]), 1)
        self.assertEqual(run.call("items", ["tasks", "running"]), 1)
        self.assertEqual(run.call("items", ["tasks", "todo"]), 1)

    def test_no_item_with_the_status_gives_zero(self):
        self.assertEqual(RunData(statuses={"tasks": {"T1": "done"}}).call("items", ["tasks", "failed"]), 0)

    def test_an_unknown_status_is_an_error_that_names_it(self):
        with self.assertRaises(BuiltinError) as error:
            RunData(statuses=self.STATUSES).call("items", ["tasks", "finished"])
        self.assertIn("finished", str(error.exception))

    def test_an_input_that_is_not_of_the_current_for_each_is_an_error_that_names_it(self):
        with self.assertRaises(BuiltinError) as error:
            RunData(statuses=self.STATUSES).call("items", ["bugs", "done"])
        self.assertIn("bugs", str(error.exception))


class CallTest(unittest.TestCase):
    def test_wrong_arguments_are_an_error(self):
        for function, args in [("output", []), ("output", [1]), ("items", ["tasks"]), ("ready", ["T1"])]:
            with self.subTest(function=function, args=args):
                with self.assertRaises(BuiltinError):
                    RunData(statuses={"tasks": {}}, item=T1).call(function, args)


if __name__ == "__main__":
    unittest.main()
