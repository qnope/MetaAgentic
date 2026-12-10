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


def state(id, kind="agent", transitions=(), children=(), foreach=None):
    """A state of the workflow file; each transition is `(event, target)` or `(event, target, condition)`."""
    return {
        "id": id, "name": id.title(), "kind": kind, "position": {"x": 0, "y": 0},
        "model": None, "temperature": None, "tools": [], "max_turns": None, "prompt": "",
        "subworkflow": None, "collapsed": False,
        "transitions": [{"event": t[0], "target": t[1], "cond": t[2] if len(t) > 2 else ""} for t in transitions],
        "children": list(children),
        "foreach": foreach,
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


def counter_workflow():
    """Initial -> Work; Work goes to Done when count() == 0 and to Again when count() > 0; Box holds Inside, whose
    condition and the condition of the box both hold when count() > 0; Dev is a "for each" state on tasks("ready")."""
    return {
        "id": "counter", "name": "Counter", "updated": 0,
        "settings": {"default_model": "m", "max_iterations": 10, "mode": "parallel"},
        "messages": [],
        "states": [
            state("init", "initial", [("", "work")]),
            state("work", transitions=[
                ("", "done", "count() == 0"), ("", "again", "count() > 0"),
                ("finish", "done", "count() == 0"), ("go", "again", ""), ("enter_box", "box"), ("develop", "dev"),
            ]),
            state("again"),
            state("box", transitions=[("", "done", "count() > 0")], children=[
                state("box_init", "initial", [("", "inside")]),
                state("inside", transitions=[("", "inside_next", "count() > 0")]),
                state("inside_next"),
            ]),
            state("dev", foreach='tasks("ready")', transitions=[("finished", "done"), ("", "done", "count() == 0")]),
            state("done", "final"),
        ],
    }


class ToolRunsTest(unittest.TestCase):
    """Runs whose conditions and "for each" calls go to fake Python tools `count()` and `tasks("ready")`."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.home = base / "home"
        project_root = base / "my-project"
        project_root.mkdir()
        workflow_file = base / "counter.json"
        workflow_file.write_text(json.dumps(counter_workflow()))
        self.count = 3
        self.tasks = []
        self.calls = []
        self.runs = Runs(workflow_file, project_root=project_root, home=self.home, call=self.call)
        self.run_file = self.home / "workflow-runs" / "my-project" / "counter" / "first.json"

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, name, args):
        self.calls.append((name, args))
        if name == "count":
            return self.count
        if name == "tasks":
            return list(self.tasks)
        raise AssertionError(f"unexpected tool {name}")

    def assert_unchanged(self, before):
        self.assertEqual(self.run_file.read_text(), before)

    # B14, A1
    def test_next_follows_the_first_transition_whose_condition_holds_and_records_each_condition(self):
        self.runs.start("first")
        status = self.runs.next("first")
        self.assertEqual(status["current"], "again")
        expected = [
            {"condition": "count() == 0", "value": 3, "holds": False},
            {"condition": "count() > 0", "value": 3, "holds": True},
        ]
        self.assertEqual(status["conditions"], expected)
        last = json.loads(self.run_file.read_text())["history"][-1]
        self.assertEqual(last["state"], "again")
        self.assertEqual(last["conditions"], expected)
        self.assertEqual(self.runs.status("first")["current"], "again")

    def test_next_follows_the_first_condition_when_it_holds(self):
        self.count = 0
        self.runs.start("first")
        status = self.runs.next("first")
        self.assertEqual(status["current"], "done")
        self.assertTrue(status["finished"])
        self.assertEqual(status["conditions"], [{"condition": "count() == 0", "value": 0, "holds": True}])

    def test_next_from_a_state_inside_a_box_follows_the_state_before_the_box(self):
        self.runs.start("first")
        self.runs.event("first", "enter_box")
        status = self.runs.next("first")
        self.assertEqual(status["current"], "inside_next")
        self.assertEqual(status["boxes"], ["box"])

    def test_next_from_a_state_inside_a_box_follows_the_box_when_the_state_has_no_condition(self):
        self.runs.start("first")
        self.runs.event("first", "enter_box")
        self.runs.next("first")
        status = self.runs.next("first")
        self.assertEqual(status["current"], "done")
        self.assertEqual(status["conditions"], [{"condition": "count() > 0", "value": 3, "holds": True}])

    # B15, A1
    def test_next_with_no_condition_true_is_an_error_listing_each_condition_and_value_and_the_run_is_unchanged(self):
        self.count = -1
        self.runs.start("first")
        before = self.run_file.read_text()
        with self.assertRaises(RunError) as error:
            self.runs.next("first")
        message = str(error.exception)
        self.assertIn("count() == 0", message)
        self.assertIn("count() > 0", message)
        self.assertIn("-1", message)
        self.assert_unchanged(before)

    def test_next_from_a_state_with_no_condition_is_an_error(self):
        self.runs.start("first")
        self.runs.event("first", "go")
        before = self.run_file.read_text()
        with self.assertRaises(RunError):
            self.runs.next("first")
        self.assert_unchanged(before)

    # B16
    def test_event_on_a_transition_whose_condition_is_false_is_an_error_and_the_run_is_unchanged(self):
        self.runs.start("first")
        before = self.run_file.read_text()
        with self.assertRaises(RunError) as error:
            self.runs.event("first", "finish")
        message = str(error.exception)
        self.assertIn("count() == 0", message)
        self.assertIn("3", message)
        self.assert_unchanged(before)

    def test_event_on_a_transition_whose_condition_holds_moves_the_run(self):
        self.count = 0
        self.runs.start("first")
        status = self.runs.event("first", "finish")
        self.assertEqual(status["current"], "done")
        self.assertEqual(status["conditions"], [{"condition": "count() == 0", "value": 0, "holds": True}])

    # B17, B18, A2
    def test_entering_a_for_each_state_opens_one_branch_per_item_with_its_id(self):
        self.tasks = [{"id": "T1"}, {"id": "T2"}]
        self.runs.start("first")
        status = self.runs.event("first", "develop")
        self.assertIn(("tasks", ["ready"]), self.calls)
        self.assertEqual(status["branches"], {
            "open": [{"id": "T1", "item": {"id": "T1"}}, {"id": "T2", "item": {"id": "T2"}}], "done": []})
        self.assertEqual(self.runs.status("first")["branches"], status["branches"])

    def test_a_text_item_is_its_own_branch_id(self):
        self.tasks = ["a"]
        self.runs.start("first")
        status = self.runs.event("first", "develop")
        self.assertEqual(status["branches"], {"open": [{"id": "a", "item": "a"}], "done": []})

    def test_a_state_that_is_not_for_each_has_no_branches(self):
        self.assertIsNone(self.runs.start("first")["branches"])

    # B19, A2
    def test_branch_done_marks_it_done_calls_the_tool_again_and_opens_only_new_ids(self):
        self.tasks = [{"id": "T1"}, {"id": "T2"}]
        self.runs.start("first")
        self.runs.event("first", "develop")
        self.tasks = [{"id": "T2"}, {"id": "T3", "title": "Third"}]
        self.calls.clear()
        status = self.runs.branch_done("first", "T1")
        self.assertEqual(self.calls, [("tasks", ["ready"])])
        self.assertEqual(status["branches"], {
            "open": [{"id": "T2", "item": {"id": "T2"}}, {"id": "T3", "item": {"id": "T3", "title": "Third"}}],
            "done": [{"id": "T1", "item": {"id": "T1"}}]})
        self.assertEqual(self.runs.status("first")["branches"], status["branches"])

    def test_a_done_id_returned_again_is_not_opened_again(self):
        self.tasks = [{"id": "T1"}]
        self.runs.start("first")
        self.runs.event("first", "develop")
        status = self.runs.branch_done("first", "T1")
        self.assertEqual(status["branches"], {"open": [], "done": [{"id": "T1", "item": {"id": "T1"}}]})

    def test_branch_done_on_an_unknown_or_done_branch_is_an_error_and_the_run_is_unchanged(self):
        self.tasks = [{"id": "T1"}, {"id": "T2"}]
        self.runs.start("first")
        self.runs.event("first", "develop")
        self.runs.branch_done("first", "T1")
        before = self.run_file.read_text()
        for branch in ("T9", "T1"):
            with self.subTest(branch=branch):
                with self.assertRaises(RunError) as error:
                    self.runs.branch_done("first", branch)
                self.assertIn(branch, str(error.exception))
                self.assert_unchanged(before)

    def test_branch_done_outside_a_for_each_state_is_an_error(self):
        self.runs.start("first")
        with self.assertRaises(RunError):
            self.runs.branch_done("first", "T1")

    # B20, A2
    def test_event_and_next_with_an_open_branch_are_errors_naming_the_open_branches(self):
        self.count = 0
        self.tasks = [{"id": "T1"}, {"id": "T2"}]
        self.runs.start("first")
        self.runs.event("first", "develop")
        before = self.run_file.read_text()
        for move in (lambda: self.runs.event("first", "finished"), lambda: self.runs.next("first")):
            with self.assertRaises(RunError) as error:
                move()
            self.assertIn("T1", str(error.exception))
            self.assertIn("T2", str(error.exception))
            self.assert_unchanged(before)

    def test_after_every_branch_is_done_event_and_next_follow_the_transitions(self):
        self.count = 0
        self.tasks = [{"id": "T1"}, {"id": "T2"}]
        self.runs.start("first")
        self.runs.event("first", "develop")
        self.runs.branch_done("first", "T1")
        self.tasks = [{"id": "T3"}]
        status = self.runs.branch_done("first", "T2")
        self.assertEqual([branch["id"] for branch in status["branches"]["open"]], ["T3"])
        with self.assertRaises(RunError):
            self.runs.next("first")
        self.tasks = []
        self.runs.branch_done("first", "T3")
        status = self.runs.next("first")
        self.assertEqual(status["current"], "done")
        self.assertIsNone(status["branches"])

    # B21
    def test_a_for_each_call_with_no_item_opens_no_branch_and_event_works_at_once(self):
        self.runs.start("first")
        status = self.runs.event("first", "develop")
        self.assertEqual(status["branches"], {"open": [], "done": []})
        status = self.runs.event("first", "finished")
        self.assertEqual(status["current"], "done")



def loop_workflow(settings):
    """Initial -> Develop <-> Review, by the events `review` and `redo` or by `next` when count() > 0; Develop goes to
    Dev, a "for each" state on tasks("ready"), by `develop`; Dev goes to Done by `finished`."""
    return {
        "id": "loop", "name": "Loop", "updated": 0, "settings": settings, "messages": [],
        "states": [
            state("init", "initial", [("", "develop")]),
            state("develop", transitions=[("review", "review"), ("", "review", "count() > 0"), ("each", "dev")]),
            state("review", transitions=[("redo", "develop"), ("", "develop", "count() > 0")]),
            state("dev", foreach='tasks("ready")', transitions=[("finished", "done")]),
            state("done", "final"),
        ],
    }


class SettingsRunsTest(unittest.TestCase):
    """Runs that apply `max_iterations` and `mode` of the workflow settings, and the cancel of a run."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.home = base / "home"
        self.project_root = base / "my-project"
        self.project_root.mkdir()
        self.workflow_file = base / "loop.json"
        self.tasks = [{"id": "T1"}, {"id": "T2"}, {"id": "T3"}]
        self.run_file = self.home / "workflow-runs" / "my-project" / "loop" / "first.json"

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, name, args):
        if name == "count":
            return 1
        if name == "tasks":
            return list(self.tasks)
        raise AssertionError(f"unexpected tool {name}")

    def runs_with(self, settings):
        self.workflow_file.write_text(json.dumps(loop_workflow(settings)))
        return Runs(self.workflow_file, project_root=self.project_root, home=self.home, call=self.call)

    def open_ids(self, status):
        return [branch["id"] for branch in status["branches"]["open"]]

    def assert_refused_unchanged(self, request, *expected):
        """`request()` is an error whose message holds each of `expected`; the run file is unchanged."""
        before = self.run_file.read_text()
        with self.assertRaises(RunError) as error:
            request()
        for text in expected:
            self.assertIn(text, str(error.exception))
        self.assertEqual(self.run_file.read_text(), before)

    # B12, A1
    def test_the_third_event_into_a_state_with_max_iterations_2_is_an_error_and_the_run_is_unchanged(self):
        runs = self.runs_with({"default_model": "m", "max_iterations": 2, "mode": "parallel"})
        runs.start("first")
        runs.event("first", "review")
        self.assertEqual(runs.event("first", "redo")["current"], "develop")
        runs.event("first", "review")
        before = runs.status("first")
        self.assert_refused_unchanged(lambda: runs.event("first", "redo"), '"develop"', "2")
        self.assertEqual(runs.status("first"), before)

    def test_the_third_next_into_a_state_with_max_iterations_2_is_an_error_and_the_run_is_unchanged(self):
        runs = self.runs_with({"default_model": "m", "max_iterations": 2, "mode": "parallel"})
        runs.start("first")
        runs.next("first")
        self.assertEqual(runs.next("first")["current"], "develop")
        runs.next("first")
        before = runs.status("first")
        self.assert_refused_unchanged(lambda: runs.next("first"), '"develop"', "2")
        self.assertEqual(runs.status("first"), before)

    # B13, A2
    def test_sequential_mode_opens_one_branch_then_the_next_after_branch_done(self):
        runs = self.runs_with({"default_model": "m", "max_iterations": 10, "mode": "sequential"})
        runs.start("first")
        status = runs.event("first", "each")
        self.assertEqual(status["branches"], {"open": [{"id": "T1", "item": {"id": "T1"}}], "done": []})
        status = runs.branch_done("first", "T1")
        self.assertEqual(status["branches"], {
            "open": [{"id": "T2", "item": {"id": "T2"}}], "done": [{"id": "T1", "item": {"id": "T1"}}]})
        self.assertEqual(runs.status("first")["branches"], status["branches"])

    def test_sequential_mode_after_the_last_branch_is_done_the_state_can_be_left(self):
        runs = self.runs_with({"default_model": "m", "max_iterations": 10, "mode": "sequential"})
        runs.start("first")
        self.assertEqual(self.open_ids(runs.event("first", "each")), ["T1"])
        self.assertEqual(self.open_ids(runs.branch_done("first", "T1")), ["T2"])
        self.assertEqual(self.open_ids(runs.branch_done("first", "T2")), ["T3"])
        status = runs.branch_done("first", "T3")
        self.assertEqual(status["branches"]["open"], [])
        self.assertEqual([branch["id"] for branch in status["branches"]["done"]], ["T1", "T2", "T3"])
        self.assertEqual(runs.event("first", "finished")["current"], "done")

    # B14, A2
    def test_parallel_mode_opens_one_branch_per_item(self):
        runs = self.runs_with({"default_model": "m", "max_iterations": 10, "mode": "parallel"})
        runs.start("first")
        self.assertEqual(self.open_ids(runs.event("first", "each")), ["T1", "T2", "T3"])

    def test_a_workflow_with_no_settings_has_no_limit_and_opens_every_branch(self):
        runs = self.runs_with({})
        runs.start("first")
        for _ in range(5):
            runs.event("first", "review")
            runs.event("first", "redo")
        self.assertEqual(self.open_ids(runs.event("first", "each")), ["T1", "T2", "T3"])

    # B15, A3
    def test_cancel_finishes_the_run_as_cancelled_and_a_later_move_is_an_error(self):
        runs = self.runs_with({"default_model": "m", "max_iterations": 10, "mode": "parallel"})
        runs.start("first")
        status = runs.cancel("first")
        self.assertTrue(status["finished"])
        self.assertTrue(status["cancelled"])
        self.assertEqual(status["history"][-1]["event"], "cancelled")
        self.assertEqual(runs.status("first"), status)
        saved = json.loads(self.run_file.read_text())
        self.assertTrue(saved["finished"])
        self.assertTrue(saved["cancelled"])
        self.assert_refused_unchanged(lambda: runs.event("first", "review"), "first", "finished")
        self.assert_refused_unchanged(lambda: runs.next("first"), "first", "finished")

    def test_cancel_of_an_unknown_run_is_an_error_that_names_it(self):
        runs = self.runs_with({})
        with self.assertRaises(RunError) as error:
            runs.cancel("ghost")
        self.assertIn("ghost", str(error.exception))



def unknown_function_workflow():
    """Initial -> Work; Work goes to Done by `next` or by `go` when nosuch() == 0, and to Dev, a "for each" state on
    nosuch(), by `develop`; `nosuch` is not a tool of the workflow."""
    return {
        "id": "counter", "name": "Counter", "updated": 0, "settings": {}, "messages": [],
        "states": [
            state("init", "initial", [("", "work")]),
            state("work", transitions=[("", "done", "nosuch() == 0"), ("go", "done", "nosuch() == 0"),
                                       ("develop", "dev")]),
            state("dev", foreach="nosuch()", transitions=[("finished", "done")]),
            state("done", "final"),
        ],
    }


class UnknownFunctionRunsTest(unittest.TestCase):
    """Runs that know the names of the Python tools of the workflow, `count` and `tasks`, and whose conditions and
    "for each" call use the unknown function `nosuch`."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        home = base / "home"
        project_root = base / "my-project"
        project_root.mkdir()
        workflow_file = base / "counter.json"
        workflow_file.write_text(json.dumps(unknown_function_workflow()))
        self.calls = []
        self.runs = Runs(workflow_file, project_root=project_root, home=home, call=self.call,
                         functions=["count", "tasks"])
        self.run_file = home / "workflow-runs" / "my-project" / "counter" / "first.json"
        self.runs.start("first")
        self.before = self.run_file.read_text()

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, name, args):
        self.calls.append((name, args))
        return 0

    def assert_refused_unchanged(self, request, form):
        """`request()` is an error that shows `form` and names `nosuch`; no tool is called, the run is unchanged."""
        with self.assertRaises(RunError) as error:
            request()
        self.assertIn(form, str(error.exception))
        self.assertIn('"nosuch"', str(error.exception))
        self.assertEqual(self.calls, [])
        self.assertEqual(self.run_file.read_text(), self.before)

    # B13
    def test_next_with_an_unknown_function_is_an_error_showing_the_form_and_the_run_is_unchanged(self):
        self.assert_refused_unchanged(lambda: self.runs.next("first"), "function(arguments) op value")

    def test_event_with_an_unknown_function_is_an_error_showing_the_form_and_the_run_is_unchanged(self):
        self.assert_refused_unchanged(lambda: self.runs.event("first", "go"), "function(arguments) op value")

    def test_entering_a_for_each_state_on_an_unknown_function_is_an_error_and_the_run_is_unchanged(self):
        self.assert_refused_unchanged(lambda: self.runs.event("first", "develop"), "function(arguments)")


def subworkflow_state(id, ref, foreach, transitions=()):
    """A sub-workflow state that runs the workflow `ref` (`{workspace, workflow}`) once per item of `foreach`."""
    result = state(id, "subworkflow", transitions, foreach=foreach)
    result["subworkflow"] = ref
    return result


def parent_workflow(mode="parallel", ref=None):
    """Initial -> Plan -> Each, a "for each" sub-workflow state on tasks("ready") running `child` -> Final; Each goes
    to Final by `all_done` or by `next` when count() == 0."""
    return {
        "id": "parent", "name": "Parent", "updated": 0,
        "settings": {"default_model": "m", "max_iterations": 10, "mode": mode},
        "messages": [],
        "states": [
            state("init", "initial", [("", "plan")]),
            state("plan", transitions=[("planned", "each")]),
            subworkflow_state("each", ref or {"workspace": "ws", "workflow": "child"}, 'tasks("ready")',
                              [("all_done", "final"), ("", "final", "count() == 0")]),
            state("final", "final"),
        ],
    }


def child_workflow(id="child"):
    """Initial -> Dev -> Review -> Final; Dev goes to Review by `developed` or by `next`, Review back to Dev by
    `rejected`."""
    return {
        "id": id, "name": id.title(), "updated": 0,
        "settings": {"default_model": "m", "max_iterations": 10, "mode": "parallel"},
        "messages": [],
        "states": [
            state("child_init", "initial", [("", "dev")]),
            state("dev", transitions=[("developed", "review"), ("", "review", "count() >= 0")]),
            state("review", transitions=[("approved", "child_final"), ("rejected", "dev")]),
            state("child_final", "final"),
        ],
    }


class ChildRunsCase(unittest.TestCase):
    """The tool `tasks` gives the ready tasks of T1, T2 and T3 (T3 depends on T1), `count` the tasks not done; the
    callbacks record the child runs opened and ended."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.home = self.base / "home"
        self.project_root = self.base / "my-project"
        self.project_root.mkdir()
        self.tasks = {"T1": [], "T2": [], "T3": ["T1"]}
        self.done = set()
        self.opened = []
        self.ended = []

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, name, args):
        if name == "tasks":
            return [{"id": task} for task, needs in self.tasks.items()
                    if task not in self.done and all(need in self.done for need in needs)]
        if name == "count":
            return len(set(self.tasks) - self.done)
        raise AssertionError(f"unexpected tool {name}")

    def on_child_open(self, child):
        self.opened.append(child["run"])
        return f"/worktrees/{child['run'].replace('/', '-')}"

    def on_child_end(self, child):
        self.ended.append(child["run"])

    def runs_on(self, workflow_file, callbacks):
        extra = {"on_child_open": self.on_child_open, "on_child_end": self.on_child_end} if callbacks else {}
        return Runs(workflow_file, project_root=self.project_root, home=self.home, call=self.call, **extra)

    def finish_child(self, runs, task):
        self.done.add(task)
        runs.event(f"feat/{task}", "developed")
        return runs.event(f"feat/{task}", "approved")


class ChildRunsTest(ChildRunsCase):
    """Runs of `parent` whose "for each" sub-workflow state opens one child run of `child` per ready task."""

    def setUp(self):
        super().setUp()
        self.workspace = self.base / "ws"
        self.workspace.mkdir()
        self.workflow_file = self.workspace / "parent.json"
        (self.workspace / "child.json").write_text(json.dumps(child_workflow()))
        self.folder = self.home / "workflow-runs" / "my-project" / "parent"

    def runs_of(self, mode="parallel", ref=None, callbacks=False):
        self.workflow_file.write_text(json.dumps(parent_workflow(mode, ref)))
        return self.runs_on(self.workflow_file, callbacks)

    def planned(self, mode="parallel", callbacks=False):
        runs = self.runs_of(mode, callbacks=callbacks)
        runs.start("feat")
        runs.event("feat", "planned")
        return runs

    def child_runs(self, status):
        return [child["run"] for child in status["children"]]

    def assert_refused_unchanged(self, request, *expected):
        before = (self.folder / "feat.json").read_text()
        with self.assertRaises(RunError) as error:
            request()
        for text in expected:
            self.assertIn(text, str(error.exception))
        self.assertEqual((self.folder / "feat.json").read_text(), before)

    def message_of(self, request):
        with self.assertRaises(RunError) as error:
            request()
        return str(error.exception)

    # B4
    def test_entering_a_for_each_sub_workflow_state_opens_one_child_run_per_item_at_its_first_step(self):
        runs = self.planned()
        parent = runs.status("feat")
        self.assertEqual(parent["current"], "each")
        self.assertEqual(self.child_runs(parent), ["feat/T1", "feat/T2"])
        for task in ("T1", "T2"):
            child = runs.status(f"feat/{task}")
            self.assertEqual(child["current"], "dev")
            self.assertEqual(child["workflow"], "child")
            self.assertEqual(child["item"], {"id": task})
            self.assertFalse(child["finished"])

    # B5
    def test_sequential_mode_opens_one_child_run_then_the_next_when_it_ends(self):
        runs = self.planned("sequential")
        self.assertEqual(self.child_runs(runs.status("feat")), ["feat/T1"])
        with self.assertRaises(RunError):
            runs.status("feat/T2")
        self.finish_child(runs, "T1")
        parent = runs.status("feat")
        self.assertEqual([child["run"] for child in parent["children"] if not child["finished"]], ["feat/T2"])
        self.assertEqual(runs.status("feat/T2")["current"], "dev")

    # B6
    def test_event_next_status_and_cancel_on_a_child_run_follow_the_sub_workflow(self):
        runs = self.planned()
        self.assertEqual(runs.event("feat/T1", "developed")["current"], "review")
        self.assertEqual(runs.event("feat/T1", "rejected")["current"], "dev")
        self.assertEqual(runs.next("feat/T1")["current"], "review")
        status = runs.status("feat/T1")
        self.assertEqual(status["run"], "feat/T1")
        self.assertEqual(status["events"], ["approved", "rejected"])
        self.assertEqual([move["state"] for move in status["history"]], ["dev", "review", "dev", "review"])
        with self.assertRaises(RunError) as error:
            runs.event("feat/T1", "planned")
        self.assertIn("approved", str(error.exception))
        cancelled = runs.cancel("feat/T2")
        self.assertTrue(cancelled["finished"])
        self.assertTrue(cancelled["cancelled"])
        self.assertEqual(runs.status("feat")["current"], "each")

    # B8
    def test_a_child_reaching_final_is_finished_and_the_for_each_call_opens_only_new_items(self):
        runs = self.planned()
        status = self.finish_child(runs, "T1")
        self.assertTrue(status["finished"])
        self.assertFalse(status["cancelled"])
        parent = runs.status("feat")
        self.assertEqual(self.child_runs(parent), ["feat/T2", "feat/T3", "feat/T1"])
        self.assertEqual(runs.status("feat/T3")["current"], "dev")
        self.finish_child(runs, "T2")
        parent = runs.status("feat")
        self.assertEqual(sorted(self.child_runs(parent)), ["feat/T1", "feat/T2", "feat/T3"])

    # B9
    def test_event_and_next_on_the_parent_with_an_unfinished_child_are_errors_naming_it(self):
        runs = self.planned()
        self.finish_child(runs, "T1")
        self.assert_refused_unchanged(lambda: runs.event("feat", "all_done"), "feat/T2", "feat/T3")
        self.assert_refused_unchanged(lambda: runs.next("feat"), "feat/T2", "feat/T3")
        self.assertNotIn("feat/T1", self.message_of(lambda: runs.next("feat")))

    # B9, A1
    def test_next_on_the_parent_once_every_child_is_finished_follows_the_transitions(self):
        runs = self.planned()
        self.finish_child(runs, "T1")
        self.finish_child(runs, "T2")
        self.finish_child(runs, "T3")
        status = runs.next("feat")
        self.assertEqual(status["current"], "final")
        self.assertTrue(status["finished"])

    # B10, A2
    def test_status_of_the_parent_lists_its_children_open_ones_first_and_parallel(self):
        runs = self.planned()
        self.finish_child(runs, "T1")
        runs.event("feat/T2", "developed")
        parent = runs.status("feat")
        self.assertTrue(parent["parallel"])
        self.assertEqual(parent["children"], [
            {"run": "feat/T2", "item": {"id": "T2"}, "current": "review", "finished": False, "cancelled": False,
             "worktree": None},
            {"run": "feat/T3", "item": {"id": "T3"}, "current": "dev", "finished": False, "cancelled": False,
             "worktree": None},
            {"run": "feat/T1", "item": {"id": "T1"}, "current": "child_final", "finished": True, "cancelled": False,
             "worktree": None},
        ])

    def test_status_of_the_parent_in_sequential_mode_is_not_parallel(self):
        self.assertFalse(self.planned("sequential").status("feat")["parallel"])

    # B11, A2
    def test_cancel_of_the_parent_cancels_it_and_every_unfinished_child(self):
        runs = self.planned()
        self.finish_child(runs, "T1")
        status = runs.cancel("feat")
        self.assertTrue(status["cancelled"])
        for task, cancelled in (("T1", False), ("T2", True), ("T3", True)):
            child = runs.status(f"feat/{task}")
            self.assertTrue(child["finished"])
            self.assertEqual(child["cancelled"], cancelled)
        self.assertEqual({child["run"]: child["cancelled"] for child in status["children"]},
                         {"feat/T1": False, "feat/T2": True, "feat/T3": True})

    # B14
    def test_the_sub_workflow_is_found_next_to_the_parent_file(self):
        (self.workspace / "beside.json").write_text(json.dumps(child_workflow("beside")))
        runs = self.runs_of(ref={"workspace": "no-such-folder", "workflow": "beside"})
        runs.start("feat")
        runs.event("feat", "planned")
        self.assertEqual(runs.status("feat/T1")["workflow"], "beside")
        self.assertEqual(runs.event("feat/T1", "developed")["current"], "review")

    def test_the_sub_workflow_is_found_in_the_folder_of_its_workspace(self):
        other = self.base / "other"
        other.mkdir()
        (other / "elsewhere.json").write_text(json.dumps(child_workflow("elsewhere")))
        runs = self.runs_of(ref={"workspace": "other", "workflow": "elsewhere"})
        runs.start("feat")
        runs.event("feat", "planned")
        self.assertEqual(runs.status("feat/T1")["workflow"], "elsewhere")
        self.assertEqual(runs.event("feat/T1", "developed")["current"], "review")

    def test_a_missing_sub_workflow_is_an_error_at_start_naming_it(self):
        runs = self.runs_of(ref={"workspace": "other", "workflow": "ghost"})
        with self.assertRaises(RunError) as error:
            runs.start("feat")
        self.assertIn("ghost", str(error.exception))
        self.assertFalse((self.folder / "feat.json").exists())

    # T5 hooks
    def test_on_child_open_gives_the_worktree_and_on_child_end_is_called_at_the_final_step(self):
        runs = self.planned(callbacks=True)
        self.assertEqual(self.opened, ["feat/T1", "feat/T2"])
        self.assertEqual(self.ended, [])
        self.assertEqual(runs.status("feat/T1")["worktree"], "/worktrees/feat-T1")
        self.finish_child(runs, "T1")
        self.assertEqual(self.ended, ["feat/T1"])
        self.assertEqual(self.opened, ["feat/T1", "feat/T2", "feat/T3"])
        worktrees = {child["run"]: child["worktree"] for child in runs.status("feat")["children"]}
        self.assertEqual(worktrees["feat/T3"], "/worktrees/feat-T3")


def box_workflow(foreach='tasks("ready")'):
    """Initial -> Plan -> tasks_box, a box with Initial -> Dev -> Review -> Final that runs once per item of
    `foreach` -> Final; the box goes to Final by `all_done` or by `next` when count() == 0."""
    box = state("tasks_box", transitions=[("all_done", "final"), ("", "final", "count() == 0")], children=[
        state("box_init", "initial", [("", "dev")]),
        state("dev", transitions=[("developed", "review"), ("", "review", "count() >= 0")]),
        state("review", transitions=[("approved", "box_final"), ("rejected", "dev")]),
        state("box_final", "final"),
    ], foreach=foreach)
    return {
        "id": "boxed", "name": "Boxed", "updated": 0,
        "settings": {"default_model": "m", "max_iterations": 10, "mode": "parallel"},
        "messages": [],
        "states": [
            state("init", "initial", [("", "plan")]),
            state("plan", transitions=[("planned", "tasks_box")]),
            box,
            state("final", "final"),
        ],
    }


class BoxChildRunsTest(ChildRunsCase):
    """Runs of `boxed` whose box `tasks_box` opens one child run of the level inside it per ready task."""

    def setUp(self):
        super().setUp()
        self.workflow_file = self.base / "boxed.json"
        self.folder = self.home / "workflow-runs" / "my-project" / "boxed"

    def planned(self, foreach='tasks("ready")', callbacks=False):
        self.workflow_file.write_text(json.dumps(box_workflow(foreach)))
        runs = self.runs_on(self.workflow_file, callbacks)
        runs.start("feat")
        runs.event("feat", "planned")
        return runs

    # B24, A1
    def test_entering_a_box_with_foreach_opens_one_child_run_per_item_at_the_first_step_inside_it(self):
        runs = self.planned()
        parent = runs.status("feat")
        self.assertEqual(parent["current"], "tasks_box")
        self.assertEqual([child["run"] for child in parent["children"]], ["feat/T1", "feat/T2"])
        for task in ("T1", "T2"):
            child = runs.status(f"feat/{task}")
            self.assertEqual(child["current"], "dev")
            self.assertEqual(child["parent"], "feat")
            self.assertEqual(child["item"], {"id": task})
            self.assertFalse(child["finished"])

    # B24 (B6, B8)
    def test_event_on_a_box_child_follows_the_level_inside_and_its_final_ends_it_and_calls_the_foreach_again(self):
        runs = self.planned()
        self.assertEqual(runs.event("feat/T1", "developed")["current"], "review")
        self.assertEqual(runs.event("feat/T1", "rejected")["current"], "dev")
        self.assertEqual(runs.next("feat/T1")["current"], "review")
        self.assertEqual(runs.status("feat/T1")["events"], ["approved", "rejected"])
        self.done.add("T1")
        status = runs.event("feat/T1", "approved")
        self.assertEqual(status["current"], "box_final")
        self.assertTrue(status["finished"])
        self.assertFalse(status["cancelled"])
        parent = runs.status("feat")
        self.assertEqual(parent["current"], "tasks_box")
        self.assertEqual([child["run"] for child in parent["children"]], ["feat/T2", "feat/T3", "feat/T1"])
        self.assertEqual(runs.status("feat/T3")["current"], "dev")

    # B24
    def test_an_event_of_the_box_itself_sent_to_a_child_run_is_an_error_and_the_child_is_unchanged(self):
        runs = self.planned()
        before = (self.folder / "feat" / "T1.json").read_text()
        with self.assertRaises(RunError) as error:
            runs.event("feat/T1", "all_done")
        self.assertIn("developed", str(error.exception))
        self.assertEqual((self.folder / "feat" / "T1.json").read_text(), before)
        self.assertNotIn("all_done", runs.status("feat/T1")["events"])

    # B24 (B9), A1
    def test_the_parent_leaves_the_box_only_once_every_child_is_finished(self):
        runs = self.planned()
        self.finish_child(runs, "T1")
        with self.assertRaises(RunError) as error:
            runs.next("feat")
        self.assertIn("feat/T2", str(error.exception))
        self.finish_child(runs, "T2")
        self.finish_child(runs, "T3")
        status = runs.next("feat")
        self.assertEqual(status["current"], "final")
        self.assertTrue(status["finished"])

    # B24 (B10)
    def test_status_of_the_parent_on_the_box_lists_its_children_open_ones_first_and_parallel(self):
        runs = self.planned()
        self.finish_child(runs, "T1")
        runs.event("feat/T2", "developed")
        parent = runs.status("feat")
        self.assertTrue(parent["parallel"])
        self.assertEqual(parent["children"], [
            {"run": "feat/T2", "item": {"id": "T2"}, "current": "review", "finished": False, "cancelled": False,
             "worktree": None},
            {"run": "feat/T3", "item": {"id": "T3"}, "current": "dev", "finished": False, "cancelled": False,
             "worktree": None},
            {"run": "feat/T1", "item": {"id": "T1"}, "current": "box_final", "finished": True, "cancelled": False,
             "worktree": None},
        ])

    # B24 (B11)
    def test_cancel_of_the_parent_on_the_box_cancels_every_unfinished_child(self):
        runs = self.planned()
        self.finish_child(runs, "T1")
        status = runs.cancel("feat")
        self.assertTrue(status["cancelled"])
        self.assertEqual({child["run"]: child["cancelled"] for child in status["children"]},
                         {"feat/T1": False, "feat/T2": True, "feat/T3": True})

    # B24 (B12, B13)
    def test_on_child_open_gives_the_worktree_of_a_box_child_and_on_child_end_is_called_at_the_box_final(self):
        runs = self.planned(callbacks=True)
        self.assertEqual(self.opened, ["feat/T1", "feat/T2"])
        self.assertEqual(runs.status("feat/T1")["worktree"], "/worktrees/feat-T1")
        self.finish_child(runs, "T1")
        self.assertEqual(self.ended, ["feat/T1"])
        self.assertEqual(self.opened, ["feat/T1", "feat/T2", "feat/T3"])

    def test_a_box_with_no_foreach_is_entered_as_before(self):
        runs = self.planned(foreach=None)
        status = runs.status("feat")
        self.assertEqual(status["current"], "dev")
        self.assertEqual(status["boxes"], ["tasks_box"])
        self.assertIsNone(status["children"])
        self.assertEqual(runs.event("feat", "all_done")["current"], "final")



if __name__ == "__main__":
    unittest.main()
