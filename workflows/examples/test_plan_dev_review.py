"""Tests of the example workflow `plan-dev-review.json` and of its sub-workflow `dev-review-task.json`.

The simulated run drives the runs of the workflow server, as the agents do with `run_output`, `run_input`,
`run_event` and `run_next`, with the git worktrees of the child runs stubbed.
"""
import json
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

FOLDER = Path(__file__).resolve().parent
SERVER_FOLDER = FOLDER.parent.parent / "mcp-servers" / "workflow"
sys.path.insert(0, str(SERVER_FOLDER))
sys.dont_write_bytecode = True

import server  # noqa: E402
from pytools import load_tools  # noqa: E402

WORKFLOW_FILE = FOLDER / "plan-dev-review.json"
SUBWORKFLOW_FILE = FOLDER / "dev-review-task.json"
TASK_FIELDS = ("id", "title", "description", "criteria", "depends")


def read(file):
    return json.loads(file.read_text(encoding="utf-8"))


def state_of(workflow, state_id):
    return next(state for state in workflow["states"] if state["id"] == state_id)


def finals(workflow):
    return {state["id"]: state.get("result", "done") for state in workflow["states"] if state["kind"] == "final"}


def targets(state):
    return {(transition["event"], transition["target"]) for transition in state["transitions"]}


def task(task_id, depends=()):
    return {"id": task_id, "title": f"Title of {task_id}", "description": f"What {task_id} changes",
            "criteria": [f"{task_id} works"], "depends": list(depends)}


class ExampleFilesTest(unittest.TestCase):
    """B30: the example and its sub-workflow, with their inputs and outputs."""

    def setUp(self):
        self.workflow = read(WORKFLOW_FILE)
        self.subworkflow = read(SUBWORKFLOW_FILE)
        self.tmp = tempfile.TemporaryDirectory()
        self.runs = server.WorktreeRuns(WORKFLOW_FILE, self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_planify_outputs_the_list_of_tasks_and_the_python_tool_tasks_is_gone(self):
        planify = state_of(self.workflow, "planify")
        self.assertEqual(planify["outputs"], [{"name": "tasks", "kind": "value", "type": "list"}])
        self.assertEqual(targets(state_of(self.workflow, "start")), {("", "planify")})
        self.assertEqual(targets(planify), {("planned", "tasks")})
        self.assertEqual(load_tools(WORKFLOW_FILE.with_suffix(".py")), [])
        for workflow in (self.workflow, self.subworkflow):
            for state in workflow["states"]:
                self.assertNotIn("tasks", state["tools"], state["id"])

    def test_tasks_loops_on_the_ready_tasks_of_planify_four_at_a_time_each_in_a_worktree(self):
        tasks = state_of(self.workflow, "tasks")
        self.assertEqual(tasks["kind"], "subworkflow")
        self.assertEqual(tasks["inputs"], [{"name": "tasks", "from": "planify.tasks", "cond": "ready(item)"}])
        self.assertEqual(tasks["foreach"], 'input("tasks")')
        self.assertEqual(tasks["max_parallel"], 4)
        self.assertIs(tasks["worktree"], True)
        file, subworkflow = self.runs._subworkflow(tasks)
        self.assertEqual(file.resolve(), SUBWORKFLOW_FILE)
        self.assertEqual(subworkflow["id"], "dev-review-task")

    def test_tasks_ends_done_when_no_task_failed_and_failed_otherwise(self):
        tasks = state_of(self.workflow, "tasks")
        ends = {transition["cond"]: finals(self.workflow).get(transition["target"])
                for transition in tasks["transitions"]}
        self.assertEqual(ends, {'items("tasks", "failed") == 0': "done", 'items("tasks", "failed") > 0': "failed"})

    def test_review_writes_verdict_and_remarks_that_dev_reads_and_dev_writes_the_report(self):
        dev = state_of(self.subworkflow, "dev")
        review = state_of(self.subworkflow, "review")
        self.assertEqual(review["outputs"], [{"name": "verdict", "kind": "value", "type": "text"},
                                             {"name": "remarks", "kind": "value", "type": "json"}])
        self.assertEqual(dev["inputs"], [{"name": "verdict", "from": "review.verdict", "cond": ""},
                                         {"name": "remarks", "from": "review.remarks", "cond": ""}])
        self.assertEqual(dev["outputs"], [{"name": "report", "kind": "value", "type": "text"}])
        self.assertEqual(self.subworkflow["outputs"], [{"name": "report", "from": "dev.report"}])

    def test_review_reads_the_report_of_dev_as_its_input_report(self):
        review = state_of(self.subworkflow, "review")
        self.assertEqual(review["inputs"], [{"name": "report", "from": "dev.report", "cond": ""}])

    def test_each_run_tool_that_a_prompt_calls_on_the_run_is_a_tool_of_its_state(self):
        for workflow in (self.workflow, self.subworkflow):
            for state in workflow["states"]:
                called = set(re.findall(r"`(run_\w+)(?:`|\(run\b)", state.get("prompt") or ""))
                self.assertLessEqual(called, set(state.get("tools") or []), state["id"])

    def test_the_sub_workflow_goes_dev_review_and_back_to_dev_which_merges_then_ends(self):
        dev = state_of(self.subworkflow, "dev")
        review = state_of(self.subworkflow, "review")
        self.assertEqual(finals(self.subworkflow), {"done": "done"})
        self.assertEqual(targets(state_of(self.subworkflow, "start")), {("", "dev")})
        self.assertEqual(targets(dev), {("developed", "review"), ("merged", "done")})
        self.assertEqual(targets(review), {("approved", "dev"), ("rejected", "dev")})


class SimulatedRunTest(unittest.TestCase):
    """B31 and A1: a run of `plan-dev-review.json` with the runs of the workflow server, worktrees stubbed."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.runs = server.WorktreeRuns(WORKFLOW_FILE, str(base / "project"))
        self.runs.home = base / "home"
        self.removed = []
        patches = [
            mock.patch.object(server.worktrees, "add", lambda project, run: f"{project}/.worktrees/{run}"),
            mock.patch.object(server.worktrees, "remove", lambda project, path: self.removed.append(path)),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def running(self):
        return [item["id"] for item in self.runs.status("feat")["items"] if item["status"] == "running"]

    def develop(self, task_id):
        run = f"feat/{task_id}"
        self.assertEqual(self.runs.run_input(run, "item")["id"], task_id)
        self.runs.run_output(run, "report", f"{task_id} developed")
        return self.runs.event(run, "developed")

    def review(self, task_id, verdict, remarks=()):
        run = f"feat/{task_id}"
        self.assertEqual(self.runs.run_input(run, "report"), f"{task_id} developed")
        self.runs.run_output(run, "verdict", verdict)
        self.runs.run_output(run, "remarks", list(remarks))
        return self.runs.event(run, verdict)

    def finish(self, task_id):
        run = f"feat/{task_id}"
        self.develop(task_id)
        self.assertEqual(self.review(task_id, "approved")["current"], "dev")
        self.assertEqual(self.runs.run_input(run, "verdict"), "approved")
        self.runs.run_output(run, "report", f"{task_id} merged")
        status = self.runs.event(run, "merged")
        self.assertTrue(status["finished"])
        return status

    def leave_as_installed(self, run, event):
        """Leaves the current state of `run` the way the installed SKILL.md says: `run_next` when one of the
        transitions of the state has a condition, `run_event` otherwise."""
        state = state_of(read(SUBWORKFLOW_FILE), self.runs.status(run)["current"])
        if any(transition["cond"] for transition in state["transitions"]):
            return self.runs.next(run)
        return self.runs.event(run, event)

    def test_following_the_installed_skill_dev_goes_to_review_then_back_after_a_rejection_then_merges(self):
        self.runs.start("feat")
        self.runs.run_output("feat", "tasks", [task("T1")])
        self.runs.event("feat", "planned")
        run = "feat/T1"
        self.runs.run_output(run, "report", "T1 developed")
        self.assertEqual(self.leave_as_installed(run, "developed")["current"], "review")
        self.runs.run_output(run, "verdict", "rejected")
        self.runs.run_output(run, "remarks", ["Test the empty file"])
        self.assertEqual(self.leave_as_installed(run, "rejected")["current"], "dev")
        self.assertEqual(self.leave_as_installed(run, "developed")["current"], "review")
        self.runs.run_output(run, "verdict", "approved")
        self.runs.run_output(run, "remarks", [])
        self.assertEqual(self.leave_as_installed(run, "approved")["current"], "dev")
        self.runs.run_output(run, "report", "T1 merged")
        self.assertTrue(self.leave_as_installed(run, "merged")["finished"])

    def test_four_open_first_then_t6_and_t3_open_t2_goes_back_to_dev_and_the_run_ends_with_six_reports(self):
        self.assertEqual(self.runs.start("feat")["current"], "planify")
        plan = [task("T1"), task("T2"), task("T3", ["T1"]), task("T4"), task("T5"), task("T6")]
        self.runs.run_output("feat", "tasks", plan)
        status = self.runs.event("feat", "planned")
        self.assertEqual(status["current"], "tasks")
        self.assertEqual(status["max_parallel"], 4)
        self.assertEqual([child["run"] for child in status["children"]],
                         ["feat/T1", "feat/T2", "feat/T4", "feat/T5"])
        for child in status["children"]:
            self.assertEqual(child["current"], "dev")
            self.assertTrue(child["worktree"].endswith(f'.worktrees/{child["run"]}'))
        self.assertEqual({field: self.runs.run_input("feat/T1", "item")[field] for field in TASK_FIELDS}, plan[0])
        self.assertIsNone(self.runs.run_input("feat/T1", "verdict"))
        self.assertIsNone(self.runs.run_input("feat/T1", "remarks"))

        self.finish("T4")
        self.assertEqual(self.running(), ["T1", "T2", "T5", "T6"])

        self.finish("T1")
        self.assertEqual(self.running(), ["T2", "T3", "T5", "T6"])

        self.develop("T2")
        status = self.review("T2", "rejected", ["Test the empty file"])
        self.assertEqual(status["current"], "dev")
        self.assertFalse(status["finished"])
        self.assertEqual(self.runs.run_input("feat/T2", "verdict"), "rejected")
        self.assertEqual(self.runs.run_input("feat/T2", "remarks"), ["Test the empty file"])
        with self.assertRaises(server.RunError):
            self.runs.next("feat")

        for task_id in ("T2", "T3", "T5", "T6"):
            self.finish(task_id)
        parent = self.runs.status("feat")
        self.assertEqual([item["status"] for item in parent["items"]], ["done"] * 6)
        self.assertEqual(len(self.removed), 6)

        status = self.runs.next("feat")
        self.assertTrue(status["finished"])
        self.assertEqual(finals(read(WORKFLOW_FILE)).get(status["current"]), "done")
        self.assertEqual(status["outputs"]["tasks.report"],
                         {task_id: f"{task_id} merged" for task_id in ("T1", "T2", "T3", "T4", "T5", "T6")})


if __name__ == "__main__":
    unittest.main()
