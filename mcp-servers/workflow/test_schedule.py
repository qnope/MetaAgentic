"""Tests of schedule.py: the items of a "for each" open in list order, within max_parallel, after their dependencies."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from schedule import ScheduleError, end_item, is_finished, limit, new_schedule, open_ready  # noqa: E402


def items(*specs):
    """Items `{id, depends}` from `"T1"` or `("T3", ["T1"])`."""
    return [{"id": s, "depends": []} if isinstance(s, str) else {"id": s[0], "depends": s[1]} for s in specs]


def statuses(schedule):
    return {item["id"]: item["status"] for item in schedule["items"]}


SIX = items("T1", "T2", ("T3", ["T1"]), "T4", "T5", "T6")


class OpenReadyTest(unittest.TestCase):
    def test_four_ready_items_and_max_2_open_the_first_two_in_list_order(self):
        schedule, opened = open_ready(new_schedule(items("T1", "T2", "T3", "T4"), 2))
        self.assertEqual(opened, ["T1", "T2"])
        self.assertEqual(statuses(schedule), {"T1": "running", "T2": "running", "T3": "todo", "T4": "todo"})

    def test_max_none_opens_every_ready_item(self):
        _, opened = open_ready(new_schedule(SIX, None))
        self.assertEqual(opened, ["T1", "T2", "T4", "T5", "T6"])

    def test_max_1_opens_one_at_a_time(self):
        schedule, opened = open_ready(new_schedule(items("T1", "T2", "T3"), 1))
        self.assertEqual(opened, ["T1"])
        schedule, opened = end_item(schedule, "T1", "done")
        self.assertEqual(opened, ["T2"])
        _, opened = end_item(schedule, "T2", "done")
        self.assertEqual(opened, ["T3"])

    def test_sequential_mode_is_max_1(self):
        self.assertEqual(limit("sequential", None), 1)
        self.assertEqual(limit("sequential", 4), 1)
        self.assertEqual(limit("parallel", 4), 4)
        self.assertIsNone(limit("parallel", None))

    def test_max_0_is_an_error(self):
        with self.assertRaises(ScheduleError):
            new_schedule(items("T1"), 0)

    def test_the_schedule_is_json_serializable(self):
        schedule, _ = open_ready(new_schedule(SIX, 4))
        self.assertEqual(json.loads(json.dumps(schedule)), schedule)


class EndItemTest(unittest.TestCase):
    def test_an_item_ending_done_frees_a_slot_for_the_next_ready_item_in_list_order(self):
        schedule, _ = open_ready(new_schedule(items("T1", "T2", "T3", "T4"), 2))
        schedule, opened = end_item(schedule, "T2", "done")
        self.assertEqual(opened, ["T3"])
        self.assertEqual(statuses(schedule), {"T1": "running", "T2": "done", "T3": "running", "T4": "todo"})

    def test_a1_dependents_open_when_their_dependency_ends_done(self):
        schedule, opened = open_ready(new_schedule(SIX, 4))
        self.assertEqual(opened, ["T1", "T2", "T4", "T5"])
        schedule, opened = end_item(schedule, "T2", "done")
        self.assertEqual(opened, ["T6"])
        schedule, opened = end_item(schedule, "T1", "done")
        self.assertEqual(opened, ["T3"])
        self.assertEqual(statuses(schedule)["T1"], "done")

    def test_an_item_ending_failed_never_opens_its_dependents(self):
        for result in ("failed", "cancelled"):
            with self.subTest(result=result):
                schedule, _ = open_ready(new_schedule(SIX, 4))
                schedule, opened = end_item(schedule, "T1", result)
                self.assertEqual(opened, ["T6"])
                self.assertEqual(statuses(schedule)["T1"], "failed")
                for done in ("T2", "T4", "T5", "T6"):
                    schedule, opened = end_item(schedule, done, "done")
                    self.assertNotIn("T3", opened)
                self.assertEqual(statuses(schedule)["T3"], "todo")

    def test_a_dependent_opens_in_the_slot_freed_by_its_dependency(self):
        schedule, _ = open_ready(new_schedule(items("T1", ("T2", ["T1"]), "T3"), 1))
        schedule, opened = end_item(schedule, "T1", "done")
        self.assertEqual(opened, ["T2"])

    def test_ending_an_item_that_is_not_running_is_an_error(self):
        schedule, _ = open_ready(new_schedule(items("T1", "T2"), 1))
        for item_id in ("T2", "T9"):
            with self.assertRaises(ScheduleError):
                end_item(schedule, item_id, "done")

    def test_an_unknown_result_is_an_error(self):
        schedule, _ = open_ready(new_schedule(items("T1"), 1))
        with self.assertRaises(ScheduleError):
            end_item(schedule, "T1", "maybe")

    def test_the_given_schedule_is_not_changed(self):
        schedule, _ = open_ready(new_schedule(items("T1", "T2"), 1))
        before = json.dumps(schedule)
        end_item(schedule, "T1", "done")
        self.assertEqual(json.dumps(schedule), before)


class FinishedTest(unittest.TestCase):
    def test_not_finished_while_an_item_runs_or_can_open(self):
        schedule = new_schedule(items("T1", "T2"), 1)
        self.assertFalse(is_finished(schedule))
        schedule, _ = open_ready(schedule)
        self.assertFalse(is_finished(schedule))
        schedule, _ = end_item(schedule, "T1", "done")
        self.assertFalse(is_finished(schedule))
        schedule, _ = end_item(schedule, "T2", "done")
        self.assertTrue(is_finished(schedule))

    def test_a2_finished_when_the_others_end_and_only_items_behind_a_failed_item_remain(self):
        schedule, _ = open_ready(new_schedule(SIX, 4))
        schedule, _ = end_item(schedule, "T1", "failed")
        for item_id in ("T2", "T4", "T5"):
            schedule, _ = end_item(schedule, item_id, "done")
            self.assertFalse(is_finished(schedule))
        schedule, _ = end_item(schedule, "T6", "done")
        self.assertTrue(is_finished(schedule))
        self.assertEqual(statuses(schedule)["T3"], "todo")


class DeterminismTest(unittest.TestCase):
    def test_the_same_items_and_order_of_ends_give_the_same_openings_twice(self):
        def replay():
            schedule, opened = open_ready(new_schedule(SIX, 2))
            openings = [opened]
            for item_id, result in [("T2", "done"), ("T1", "done"), ("T4", "failed"), ("T3", "done"),
                                    ("T5", "done"), ("T6", "done")]:
                schedule, opened = end_item(schedule, item_id, result)
                openings.append(opened)
            return openings, schedule

        first, second = replay(), replay()
        self.assertEqual(first, second)
        self.assertEqual(first[0], [["T1", "T2"], ["T4"], ["T3"], ["T5"], ["T6"], [], []])


if __name__ == "__main__":
    unittest.main()
