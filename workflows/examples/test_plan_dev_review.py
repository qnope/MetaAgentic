"""Tests of the example workflow `plan-dev-review.json`, of its sub-workflow `dev-review-task.json` and of its tools
file `plan-dev-review.py`.

The tools file is loaded as the workflow server loads it, and `tasks` gets a state file in a temporary folder. The
simulated run drives the runs of the workflow server, with the git worktrees of the child runs stubbed.
"""
import functools
import json
import shutil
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
TOOLS_FILE = FOLDER / "plan-dev-review.py"
SUBWORKFLOW_FILE = FOLDER / "dev-review-task.json"
COMMANDS = ("create", "list", "ready", "status", "remark", "count")
STATUSES = ("todo", "in_progress", "review", "approved", "done", "blocked")


def load_tasks(folder, state_file):
    """The `tasks` function of the tools file in `folder`, loaded as the workflow server loads it, with its state kept
    in `state_file`."""
    tools = {tool.name: tool.fn for tool in load_tools(Path(folder) / "plan-dev-review.py")}
    return functools.partial(tools["tasks"], state_file=str(state_file))


def ids(tasks):
    return [task["id"] for task in tasks]


def read(file):
    return json.loads(file.read_text(encoding="utf-8"))


class TasksToolTest(unittest.TestCase):
    """B23 and A2: the commands of the tool `tasks` on a state file."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        shutil.copy(TOOLS_FILE, self.folder / "plan-dev-review.py")
        self.state_file = self.folder / "runs" / "feat.tools.json"
        self.tasks = load_tasks(self.folder, self.state_file)

    def tearDown(self):
        self.tmp.cleanup()

    def test_create_gives_a_todo_task_saved_in_the_state_file(self):
        task = self.tasks("create T1 --title Parse --description 'Parse the file' "
                          "--criterion 'Empty file gives []' --criterion 'Bad line is an error'")
        expected = {"id": "T1", "title": "Parse", "description": "Parse the file",
                    "criteria": ["Empty file gives []", "Bad line is an error"],
                    "depends": [], "status": "todo", "remarks": []}
        self.assertEqual(task, expected)
        self.assertEqual(read(self.state_file)["tasks"], [expected])

    def test_create_with_an_unknown_dependency_or_an_existing_id_is_an_error_and_saves_nothing(self):
        self.tasks("create T1 --title Parse")
        before = self.state_file.read_text(encoding="utf-8")
        for command, named in (("create T2 --title Save --depends T9", "T9"), ("create T1 --title Again", "T1")):
            with self.assertRaises(Exception) as error:
                self.tasks(command)
            self.assertIn(named, str(error.exception))
        self.assertEqual(self.state_file.read_text(encoding="utf-8"), before)

    def test_list_gives_every_task_in_creation_order_and_filters_on_a_status(self):
        self.tasks("create T1 --title Parse")
        self.tasks("create T2 --title Save --depends T1")
        self.tasks("create T3 --title Report")
        self.tasks("status T1 approved")
        self.tasks("status T3 approved")
        self.assertEqual(ids(self.tasks("list")), ["T1", "T2", "T3"])
        self.assertEqual(ids(self.tasks("list --status approved")), ["T1", "T3"])
        self.assertEqual(ids(self.tasks("list --status todo")), ["T2"])

    def test_status_takes_each_of_the_six_statuses_approved_included(self):
        self.tasks("create T1 --title Parse")
        for status in STATUSES:
            self.assertEqual(self.tasks(f"status T1 {status}")["status"], status)
            self.assertEqual(self.tasks("list")[0]["status"], status)

    def test_a_wrong_status_is_an_error_that_lists_the_six_statuses(self):
        self.tasks("create T1 --title Parse")
        with self.assertRaises(Exception) as error:
            self.tasks("status T1 merged")
        for status in STATUSES:
            self.assertIn(status, str(error.exception))
        self.assertEqual(self.tasks("list")[0]["status"], "todo")

    def test_ready_gives_the_todo_tasks_whose_dependencies_are_done(self):
        self.tasks("create T1 --title A")
        self.tasks("create T2 --title B")
        self.tasks("create T3 --title C --depends T1")
        self.tasks("create T4 --title D --depends T2")
        self.tasks("create T5 --title E")
        self.tasks("status T1 done")
        self.tasks("status T5 in_progress")
        self.assertEqual(ids(self.tasks("ready")), ["T2", "T3"])

    def test_ready_ignores_a_task_whose_dependency_is_only_approved(self):
        self.tasks("create T1 --title Parse")
        self.tasks("create T2 --title Save --depends T1")
        self.tasks("status T1 approved")
        self.assertEqual(ids(self.tasks("ready")), [])
        self.tasks("status T1 done")
        self.assertEqual(ids(self.tasks("ready")), ["T2"])

    def test_remark_adds_after_the_earlier_remarks(self):
        self.tasks("create T1 --title Parse")
        self.tasks("remark T1 'Name the file'")
        task = self.tasks("remark T1 'Test the empty file'")
        self.assertEqual(task["remarks"], ["Name the file", "Test the empty file"])
        self.assertEqual(self.tasks("list")[0]["remarks"], ["Name the file", "Test the empty file"])

    def test_status_or_remark_of_an_unknown_task_is_an_error_that_names_it(self):
        for command in ("status T7 done", "remark T7 'Nothing'"):
            with self.assertRaises(Exception) as error:
                self.tasks(command)
            self.assertIn("T7", str(error.exception))

    def test_count_not_done_counts_the_approved_tasks_as_not_done(self):
        self.assertEqual(self.tasks("count --not-done"), 0)
        for task in ("T1", "T2", "T3"):
            self.tasks(f"create {task} --title {task}")
        self.tasks("status T1 done")
        self.tasks("status T2 approved")
        count = self.tasks("count --not-done")
        self.assertIs(type(count), int)
        self.assertEqual(count, 2)

    def test_a_wrong_command_is_an_error_with_the_usage_of_every_command(self):
        for command in ("launch T1", "create T1", "status T1", ""):
            with self.assertRaises(Exception) as error:
                self.tasks(command)
            for name in COMMANDS:
                self.assertIn(name, str(error.exception))

    def test_the_state_file_is_read_again_at_each_call(self):
        self.tasks("create T1 --title Parse")
        load_tasks(self.folder, self.state_file)("status T1 done")
        self.assertEqual(self.tasks("list")[0]["status"], "done")


class ExampleFilesTest(unittest.TestCase):
    """The example and its sub-workflow load, with the states and transitions of the spec."""

    def setUp(self):
        self.workflow = read(WORKFLOW_FILE)
        self.subworkflow = read(SUBWORKFLOW_FILE)
        self.tmp = tempfile.TemporaryDirectory()
        self.runs = server.WorktreeRuns(WORKFLOW_FILE, self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def state(self, workflow, kind):
        states = [state for state in workflow["states"] if state["kind"] == kind]
        self.assertEqual(len(states), 1, f"one {kind} state in {workflow['id']}")
        return states[0]

    def targets(self, state):
        return {(transition["event"], transition["target"]) for transition in state["transitions"]}

    def test_the_sub_workflow_state_is_found_and_runs_one_child_per_ready_task_in_a_worktree(self):
        tasks = self.state(self.workflow, "subworkflow")
        self.assertEqual(tasks["subworkflow"], {"workspace": "examples", "workflow": "dev-review-task"})
        self.assertEqual(tasks["foreach"], 'tasks("ready")')
        self.assertIs(tasks["worktree"], True)
        file, subworkflow = self.runs._subworkflow(tasks)
        self.assertEqual(file.resolve(), SUBWORKFLOW_FILE)
        self.assertEqual(subworkflow["id"], "dev-review-task")
        self.assertEqual(server.subworkflow_files(self.runs, self.workflow["states"]), [SUBWORKFLOW_FILE])

    def test_the_top_level_goes_initial_planify_tasks_final(self):
        initial = self.state(self.workflow, "initial")
        plan = self.state(self.workflow, "agent")
        tasks = self.state(self.workflow, "subworkflow")
        final = self.state(self.workflow, "final")
        self.assertEqual(plan["id"], "planify")
        self.assertEqual(self.targets(initial), {("", plan["id"])})
        self.assertEqual(set(plan["tools"]), {"Read", "Bash", "tasks"})
        self.assertEqual(self.targets(plan), {("planned", tasks["id"])})
        done = [transition for transition in tasks["transitions"] if transition["target"] == final["id"]]
        self.assertIn('tasks("count --not-done") == 0', [transition["cond"] for transition in done])
        for transition in tasks["transitions"]:
            self.assertTrue(transition["cond"], "the client leaves the Tasks state with run_next")

    def test_the_sub_workflow_goes_dev_review_and_back_to_dev_which_merges_then_ends(self):
        initial = self.state(self.subworkflow, "initial")
        final = self.state(self.subworkflow, "final")
        agents = {state["id"]: state for state in self.subworkflow["states"] if state["kind"] == "agent"}
        self.assertEqual(set(agents), {"dev", "review"})
        self.assertEqual(self.targets(initial), {("", "dev")})
        self.assertEqual(self.targets(agents["dev"]), {("developed", "review"), ("merged", final["id"])})
        self.assertEqual(self.targets(agents["review"]), {("approved", "dev"), ("rejected", "dev")})


class SimulatedRunTest(unittest.TestCase):
    """B22 and A1: a run of `plan-dev-review.json` with the runs of the workflow server, worktrees stubbed."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        state_file = base / "home" / "feat.tools.json"
        self.tasks = load_tasks(FOLDER, state_file)
        tools = {tool.name: tool.fn for tool in load_tools(TOOLS_FILE)}
        self.runs = server.WorktreeRuns(WORKFLOW_FILE, str(base / "project"))
        self.runs.home = base / "home"
        self.runs.call = lambda function, args: tools[function](*args, state_file=str(state_file))
        self.runs.functions = list(tools)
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

    @staticmethod
    def open_children(status):
        return [child["run"] for child in status["children"] if not child["finished"]]

    def develop(self, task):
        self.tasks(f"status {task} in_progress")
        self.tasks(f"status {task} review")
        return self.runs.event(f"feat/{task}", "developed")

    def approve_and_merge(self, task):
        self.tasks(f"status {task} approved")
        status = self.runs.event(f"feat/{task}", "approved")
        self.assertEqual(status["current"], "dev")
        self.tasks(f"status {task} done")
        return self.runs.event(f"feat/{task}", "merged")

    def test_t1_merged_opens_t3_t2_rejected_goes_back_to_dev_and_the_run_reaches_final(self):
        status = self.runs.start("feat")
        self.assertEqual(status["current"], "planify")
        self.tasks("create T1 --title Parse")
        self.tasks("create T2 --title Save")
        self.tasks("create T3 --title Report --depends T1")
        status = self.runs.event("feat", "planned")
        tasks_state = status["current"]
        self.assertEqual(self.open_children(status), ["feat/T1", "feat/T2"])
        self.assertTrue(status["parallel"])
        for child in status["children"]:
            self.assertEqual(child["current"], "dev")
            self.assertTrue(child["worktree"].endswith(f'.worktrees/{child["run"]}'))

        self.assertEqual(self.develop("T1")["current"], "review")
        self.assertEqual(self.develop("T2")["current"], "review")

        status = self.approve_and_merge("T1")
        self.assertTrue(status["finished"])
        self.assertEqual(self.removed, [str(Path(self.tmp.name) / "project" / ".worktrees" / "feat/T1")])
        parent = self.runs.status("feat")
        self.assertEqual(parent["current"], tasks_state)
        self.assertEqual(self.open_children(parent), ["feat/T2", "feat/T3"])

        self.tasks("remark T2 'Test the empty file'")
        self.tasks("status T2 todo")
        status = self.runs.event("feat/T2", "rejected")
        self.assertEqual(status["current"], "dev")
        self.assertFalse(status["finished"])
        self.assertEqual(self.tasks("list")[1]["remarks"], ["Test the empty file"])
        with self.assertRaises(server.RunError):
            self.runs.next("feat")

        self.develop("T2")
        self.develop("T3")
        self.approve_and_merge("T2")
        self.approve_and_merge("T3")
        parent = self.runs.status("feat")
        self.assertEqual(self.open_children(parent), [])
        self.assertEqual(len(parent["children"]), 3)

        status = self.runs.next("feat")
        self.assertTrue(status["finished"])
        self.assertEqual(status["current"], next(state["id"] for state in read(WORKFLOW_FILE)["states"]
                                                 if state["kind"] == "final"))
        self.assertEqual(self.tasks("count --not-done"), 0)


if __name__ == "__main__":
    unittest.main()
