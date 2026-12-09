"""Tests of runs.py: the runs of a workflow, kept in `<home>/workflow-runs/<project>/<workflow id>/<run>.json`."""
import json
import re
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from runs import RunError, Runs  # noqa: E402

UTC_SECOND = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def state(id, kind="agent", transitions=(), children=()):
    return {
        "id": id, "name": id.title(), "kind": kind, "position": {"x": 0, "y": 0},
        "model": None, "temperature": None, "tools": [], "max_turns": None, "prompt": "",
        "subworkflow": None, "collapsed": False,
        "transitions": [{"event": event, "target": target, "cond": ""} for event, target in transitions],
        "children": list(children),
    }


def plan_review_workflow():
    """Initial -> Plan (a box with Initial -> Draft (-> Edit inside) -> Done) -> Review -> Final."""
    plan = state("plan", transitions=[("done", "review"), ("restart", "final")], children=[
        state("plan_init", "initial", [("", "draft")]),
        state("draft", transitions=[("restart", "edit")]),
        state("edit"),
        state("plan_end", "final"),
    ])
    return {
        "id": "plan-review", "name": "Plan review", "updated": 0,
        "settings": {"default_model": "m", "max_iterations": 10, "mode": "sequential"},
        "messages": [],
        "states": [
            state("init", "initial", [("", "plan")]),
            plan,
            state("review", transitions=[("ok", "final"), ("redo", "plan"), ("deep", "outer")]),
            state("outer", children=[
                state("outer_init", "initial", [("", "inner")]),
                state("inner", children=[
                    state("inner_init", "initial", [("", "leaf")]),
                    state("leaf"),
                ]),
            ]),
            state("final", "final"),
        ],
    }


class RunsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.project_root = base / "my-project"
        self.project_root.mkdir()
        self.workflow_file = base / "plan-review.json"
        self.workflow_file.write_text(json.dumps(plan_review_workflow()))
        self.runs = Runs(self.workflow_file, project_root=self.project_root, home=self.home)
        self.run_file = self.home / "workflow-runs" / "my-project" / "plan-review" / "first.json"

    def tearDown(self):
        self.tmp.cleanup()

    def assert_recent_utc(self, text):
        self.assertRegex(text, UTC_SECOND)
        moment = datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        self.assertLess(abs(datetime.now(timezone.utc) - moment), timedelta(seconds=5))

    # B20
    def test_start_enters_the_first_step_down_to_the_first_step_of_each_box(self):
        status = self.runs.start("first")
        self.assertEqual(status["current"], "draft")
        self.assertEqual(status["boxes"], ["plan"])
        self.assertTrue(self.run_file.is_file())
        saved = json.loads(self.run_file.read_text())
        self.assertEqual(saved["current"], "draft")
        self.assertFalse(saved["finished"])
        self.assertEqual([move["state"] for move in saved["history"]], ["draft"])
        self.assert_recent_utc(saved["history"][0]["time"])

    # B21
    def test_start_with_an_existing_run_name_is_an_error_and_the_file_does_not_change(self):
        self.runs.start("first")
        self.runs.event("first", "done")
        before = self.run_file.read_text()
        with self.assertRaises(RunError) as error:
            self.runs.start("first")
        self.assertIn("first", str(error.exception))
        self.assertEqual(self.run_file.read_text(), before)

    # B22
    def test_event_of_the_current_state_moves_to_its_target_and_adds_the_move_to_the_history(self):
        self.runs.start("first")
        self.runs.event("first", "done")
        status = self.runs.event("first", "redo")
        self.assertEqual(status["current"], "draft")
        saved = json.loads(self.run_file.read_text())
        self.assertEqual(saved["current"], "draft")
        last = saved["history"][-1]
        self.assertEqual((last["state"], last["event"]), ("draft", "redo"))
        self.assert_recent_utc(last["time"])

    def test_event_that_only_a_box_holding_the_current_state_has_follows_the_box_transition(self):
        self.runs.start("first")
        status = self.runs.event("first", "done")
        self.assertEqual(status["current"], "review")
        self.assertEqual(status["boxes"], [])

    def test_event_of_both_the_current_state_and_its_box_follows_the_transition_of_the_current_state(self):
        self.runs.start("first")
        status = self.runs.event("first", "restart")
        self.assertEqual(status["current"], "edit")
        self.assertFalse(status["finished"])

    def test_event_to_a_box_enters_the_first_step_inside_it_at_every_depth(self):
        self.runs.start("first")
        self.runs.event("first", "done")
        status = self.runs.event("first", "deep")
        self.assertEqual(status["current"], "leaf")
        self.assertEqual(status["boxes"], ["outer", "inner"])

    # B23
    def test_unknown_event_is_an_error_listing_the_possible_events_and_the_file_does_not_change(self):
        self.runs.start("first")
        before = self.run_file.read_text()
        with self.assertRaises(RunError) as error:
            self.runs.event("first", "nope")
        message = str(error.exception)
        for event in ("restart", "done"):
            self.assertIn(event, message)
        self.assertNotIn("ok", message.replace("nope", ""))
        self.assertEqual(self.run_file.read_text(), before)

    # B24, A1
    def test_event_that_reaches_a_top_level_final_step_finishes_the_run(self):
        self.runs.start("first")
        self.runs.event("first", "done")
        status = self.runs.event("first", "ok")
        self.assertEqual(status["current"], "final")
        self.assertTrue(status["finished"])
        saved = json.loads(self.run_file.read_text())
        self.assertTrue(saved["finished"])
        self.assertEqual([move["state"] for move in saved["history"]], ["draft", "review", "final"])
        for move in saved["history"]:
            self.assert_recent_utc(move["time"])
        with self.assertRaises(RunError):
            self.runs.event("first", "ok")
        self.assertEqual(json.loads(self.run_file.read_text()), saved)

    # B25
    def test_status_gives_the_state_the_boxes_the_events_finished_and_the_history_oldest_first(self):
        self.runs.start("first")
        self.runs.event("first", "done")
        self.runs.event("first", "deep")
        status = self.runs.status("first")
        self.assertEqual(status["run"], "first")
        self.assertEqual(status["current"], "leaf")
        self.assertEqual(status["boxes"], ["outer", "inner"])
        self.assertEqual(status["events"], [])
        self.assertFalse(status["finished"])
        self.assertEqual([move["state"] for move in status["history"]], ["draft", "review", "leaf"])
        self.assertEqual([move["event"] for move in status["history"]], [None, "done", "deep"])

    def test_status_lists_the_events_of_the_current_state_then_of_its_boxes_without_duplicates(self):
        self.runs.start("first")
        self.assertEqual(self.runs.status("first")["events"], ["restart", "done"])

    # B26
    def test_event_on_an_unknown_run_is_an_error_that_names_it(self):
        with self.assertRaises(RunError) as error:
            self.runs.event("ghost", "done")
        self.assertIn("ghost", str(error.exception))

    def test_status_of_an_unknown_run_is_an_error_that_names_it(self):
        with self.assertRaises(RunError) as error:
            self.runs.status("ghost")
        self.assertIn("ghost", str(error.exception))


if __name__ == "__main__":
    unittest.main()
