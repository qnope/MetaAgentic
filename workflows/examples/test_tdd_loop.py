"""Tests of the reference TDD workflow `tdd-loop.json` and of its tools file `tdd-loop.py`.

Each test copies the tools file (and the workflow) into a temporary folder and loads it as the workflow server
does, and gives `tdd_progress` a state file in this temporary folder.
"""
import asyncio
import functools
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

FOLDER = Path(__file__).resolve().parent
SERVER_FOLDER = FOLDER.parent.parent / "mcp-servers" / "workflow"
SERVER = SERVER_FOLDER / "server.py"
sys.path.insert(0, str(SERVER_FOLDER))
sys.dont_write_bytecode = True

from pytools import load_tools  # noqa: E402
from runs import Runs  # noqa: E402

WORKFLOW_FILE = FOLDER / "tdd-loop.json"
TOOLS_FILE = FOLDER / "tdd-loop.py"
BUILT_IN_TOOLS = {"Read", "Write", "Edit", "Bash", "WebSearch", "Git"}
PROGRESS_TOOLS = {"run_start", "run_event", "run_status", "run_next", "run_branch_done"}
COMMANDS = ("create", "list", "ready", "status", "remark", "real-test", "count")
ALLOWED_STATUSES = ("todo", "in_progress", "review", "done", "blocked")


def load_tdd_progress(folder, state_file):
    """The `tdd_progress` function of the tools file in `folder`, loaded as the workflow server loads it, with its
    state kept in `state_file`."""
    tools = {tool.name: tool.fn for tool in load_tools(Path(folder) / "tdd-loop.py")}
    return functools.partial(tools["tdd_progress"], state_file=str(state_file))


def ids(tasks):
    return [task["id"] for task in tasks]


class TddProgressTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        shutil.copy(TOOLS_FILE, self.folder / "tdd-loop.py")
        self.state_file = self.folder / "runs" / "a.tools.json"
        self.tdd = load_tdd_progress(self.folder, self.state_file)

    def tearDown(self):
        self.tmp.cleanup()

    def progress_of_another_run(self):
        return load_tdd_progress(self.folder, self.folder / "runs" / "b.tools.json")

    def assert_usage_of_every_command(self, error):
        for command in COMMANDS:
            self.assertIn(command, str(error.exception))

    # B1, B21
    def test_create_gives_a_todo_task_saved_in_the_state_file(self):
        task = self.tdd("create T1 --title 'Parse' --description 'Parse the file' "
                        "--criterion 'Empty file gives []' --criterion 'Bad line is an error'")
        expected = {"id": "T1", "title": "Parse", "description": "Parse the file",
                    "criteria": ["Empty file gives []", "Bad line is an error"],
                    "depends": [], "status": "todo", "remarks": []}
        self.assertEqual(task, expected)
        saved = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertEqual(saved["tasks"], [expected])

    # B2
    def test_create_with_a_dependency(self):
        self.tdd("create T1 --title Parse")
        task = self.tdd("create T2 --title Save --depends T1")
        self.assertEqual(task["depends"], ["T1"])
        self.assertEqual(task["status"], "todo")

    def test_create_with_an_unknown_dependency_is_an_error_and_saves_nothing(self):
        self.tdd("create T1 --title Parse")
        before = self.state_file.read_text(encoding="utf-8")
        with self.assertRaises(Exception) as error:
            self.tdd("create T2 --title Save --depends T9")
        self.assertIn("T9", str(error.exception))
        self.assertEqual(self.state_file.read_text(encoding="utf-8"), before)

    def test_create_with_an_existing_id_is_an_error_and_saves_nothing(self):
        self.tdd("create T1 --title Parse")
        before = self.state_file.read_text(encoding="utf-8")
        with self.assertRaises(Exception) as error:
            self.tdd("create T1 --title Again")
        self.assertIn("T1", str(error.exception))
        self.assertEqual(self.state_file.read_text(encoding="utf-8"), before)

    # B3
    def test_list_gives_every_task_in_creation_order_with_every_field(self):
        self.tdd("create T2 --title Save --description 'Save it' --criterion 'Writes a file'")
        self.tdd("create T1 --title Parse --depends T2")
        self.tdd("remark T1 'Name the file'")
        self.assertEqual(self.tdd("list"), [
            {"id": "T2", "title": "Save", "description": "Save it", "criteria": ["Writes a file"],
             "depends": [], "status": "todo", "remarks": []},
            {"id": "T1", "title": "Parse", "description": "", "criteria": [],
             "depends": ["T2"], "status": "todo", "remarks": ["Name the file"]},
        ])

    def test_list_reads_the_state_file_again_at_each_call(self):
        self.tdd("create T1 --title Parse")
        other = load_tdd_progress(self.folder, self.state_file)
        other("create T2 --title Save")
        self.assertEqual(ids(self.tdd("list")), ["T1", "T2"])
        self.assertEqual(ids(load_tdd_progress(self.folder, self.state_file)("list")), ["T1", "T2"])

    # B4
    def test_list_with_a_status_gives_only_the_tasks_with_this_status(self):
        for task in ("T1", "T2", "T3"):
            self.tdd(f"create {task} --title {task}")
        self.tdd("status T1 review")
        self.tdd("status T3 review")
        self.assertEqual(ids(self.tdd("list --status review")), ["T1", "T3"])
        self.assertEqual(ids(self.tdd("list --status todo")), ["T2"])

    # B5
    def test_ready_gives_the_todo_tasks_whose_dependencies_are_done(self):
        self.tdd("create T1 --title A")
        self.tdd("create T2 --title B")
        self.tdd("create T3 --title C --depends T1 --depends T2")
        self.tdd("create T4 --title D --depends T1")
        self.tdd("create T5 --title E")
        self.tdd("status T1 done")
        self.tdd("status T5 in_progress")
        self.assertEqual(ids(self.tdd("ready")), ["T2", "T4"])

    # B6
    def test_status_takes_each_allowed_value(self):
        self.tdd("create T1 --title Parse")
        for status in ALLOWED_STATUSES:
            self.assertEqual(self.tdd(f"status T1 {status}")["status"], status)
            self.assertEqual(self.tdd("list")[0]["status"], status)

    def test_a_wrong_status_is_an_error_that_lists_the_allowed_values(self):
        self.tdd("create T1 --title Parse")
        with self.assertRaises(Exception) as error:
            self.tdd("status T1 finished")
        for status in ALLOWED_STATUSES:
            self.assertIn(status, str(error.exception))
        self.assertEqual(self.tdd("list")[0]["status"], "todo")

    def test_the_status_of_an_unknown_task_is_an_error_that_names_it(self):
        with self.assertRaises(Exception) as error:
            self.tdd("status T7 done")
        self.assertIn("T7", str(error.exception))

    # B7
    def test_remark_adds_after_the_earlier_remarks(self):
        self.tdd("create T1 --title Parse")
        self.tdd("remark T1 'Name the file'")
        task = self.tdd("remark T1 'Test the empty file'")
        self.assertEqual(task["remarks"], ["Name the file", "Test the empty file"])
        self.assertEqual(self.tdd("list")[0]["remarks"], ["Name the file", "Test the empty file"])

    def test_a_remark_on_an_unknown_task_is_an_error_that_names_it(self):
        with self.assertRaises(Exception) as error:
            self.tdd("remark T7 'Nothing'")
        self.assertIn("T7", str(error.exception))

    # B8
    def test_real_test_is_false_at_first_then_follows_yes_and_no(self):
        self.assertIs(self.tdd("real-test"), False)
        self.tdd("real-test yes")
        self.assertIs(self.tdd("real-test"), True)
        self.assertIs(load_tdd_progress(self.folder, self.state_file)("real-test"), True)
        self.tdd("real-test no")
        self.assertIs(self.tdd("real-test"), False)

    # B9
    def test_count_not_done_is_the_integer_number_of_tasks_not_done(self):
        self.assertEqual(self.tdd("count --not-done"), 0)
        for task in ("T1", "T2", "T3"):
            self.tdd(f"create {task} --title {task}")
        self.tdd("status T2 done")
        count = self.tdd("count --not-done")
        self.assertIs(type(count), int)
        self.assertEqual(count, 2)

    # B10
    def test_an_unknown_command_is_an_error_with_the_usage_of_every_command(self):
        with self.assertRaises(Exception) as error:
            self.tdd("launch T1")
        self.assert_usage_of_every_command(error)

    def test_a_missing_argument_is_an_error_with_the_usage_of_every_command(self):
        with self.assertRaises(Exception) as error:
            self.tdd("create T1")
        self.assert_usage_of_every_command(error)
        with self.assertRaises(Exception) as error:
            self.tdd("status T1")
        self.assert_usage_of_every_command(error)
        with self.assertRaises(Exception) as error:
            self.tdd("")
        self.assert_usage_of_every_command(error)

    # B11
    def test_scenario_ready_gives_t1_then_t2(self):
        self.tdd("create T1 --title Parse")
        self.tdd("create T2 --title Save --depends T1")
        self.assertEqual(ids(self.tdd("ready")), ["T1"])
        self.tdd("status T1 done")
        self.assertEqual(ids(self.tdd("ready")), ["T2"])

    # B19, B21
    def test_a_task_created_in_one_state_file_is_absent_from_another(self):
        other = self.progress_of_another_run()
        self.tdd("create T1 --title X")
        self.assertEqual(other("list"), [])
        self.assertEqual(ids(self.tdd("list")), ["T1"])

    # B21
    def test_real_test_yes_in_one_state_file_leaves_another_false(self):
        other = self.progress_of_another_run()
        self.tdd("real-test yes")
        self.assertIs(other("real-test"), False)
        self.assertIs(self.tdd("real-test"), True)

    # B21
    def test_no_state_file_is_written_next_to_the_tools_file(self):
        self.tdd("create T1 --title X")
        self.tdd("status T1 done")
        self.tdd("remark T1 'Fine'")
        self.tdd("real-test yes")
        self.assertTrue(self.state_file.is_file())
        self.assertEqual(sorted(path.name for path in self.folder.iterdir()), ["runs", "tdd-loop.py"])


def all_states(states):
    for state in states:
        yield state
        yield from all_states(state.get("children", []))


class ReferenceWorkflowTest(unittest.TestCase):
    """B35: the declared tools, the "for each" states and the conditions of `tdd-loop.json`."""

    def setUp(self):
        self.workflow = json.loads(WORKFLOW_FILE.read_text(encoding="utf-8"))
        self.states = list(all_states(self.workflow["states"]))

    def test_every_declared_tool_is_a_tool_of_the_file_a_built_in_or_a_progress_tool(self):
        python_tools = {tool.name for tool in load_tools(TOOLS_FILE)}
        self.assertEqual(python_tools, {"tdd_progress"})
        allowed = python_tools | BUILT_IN_TOOLS | PROGRESS_TOOLS
        for state in self.states:
            for tool in state["tools"]:
                self.assertIn(tool, allowed, f'tool "{tool}" of the state "{state["id"]}"')

    def test_no_subagent_is_given_a_run_tool(self):
        """The client calls the run tools itself: a subagent has no run id, and its call would make the client's fail."""
        for state in self.states:
            if state["kind"] == "agent":
                self.assertFalse(PROGRESS_TOOLS & set(state["tools"]), f'state "{state["id"]}"')

    def test_the_development_and_review_states_are_for_each_states(self):
        foreach = {state["foreach"] for state in self.states if state.get("foreach")}
        self.assertEqual(foreach, {'tdd_progress("ready")', 'tdd_progress("list --status review")'})
        for state in self.states:
            if state.get("foreach"):
                self.assertEqual(state["kind"], "agent")

    def test_every_transition_with_a_choice_has_a_condition_on_count_or_real_test(self):
        allowed = re.compile(r'^tdd_progress\("(count --not-done|real-test)"\) (==|!=|<|<=|>|>=) \S+$')
        conditional = 0
        for state in self.states:
            if len(state["transitions"]) > 1:
                for transition in state["transitions"]:
                    self.assertTrue(transition["cond"], f'state "{state["id"]}" to "{transition["target"]}"')
            for transition in state["transitions"]:
                if transition["cond"]:
                    conditional += 1
                    self.assertRegex(transition["cond"], allowed)
        self.assertGreaterEqual(conditional, 4)


class ReferenceWorkflowRunTest(unittest.TestCase):
    """B22 and A2: a run of `tdd-loop.json` with the engine of the workflow server."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        folder = base / "workflows"
        folder.mkdir()
        shutil.copy(WORKFLOW_FILE, folder / "tdd-loop.json")
        shutil.copy(TOOLS_FILE, folder / "tdd-loop.py")
        state_file = str(base / "home" / "r.tools.json")
        tools = {tool.name: tool.fn for tool in load_tools(folder / "tdd-loop.py")}
        self.tdd = functools.partial(tools["tdd_progress"], state_file=state_file)
        self.runs = Runs(folder / "tdd-loop.json", project_root=base, home=base / "home",
                         call=lambda function, args: tools[function](*args, state_file=state_file))
        self.workflow = json.loads(WORKFLOW_FILE.read_text(encoding="utf-8"))

    def tearDown(self):
        self.tmp.cleanup()

    def foreach_state(self, call):
        return next(state["id"] for state in all_states(self.workflow["states"]) if state.get("foreach") == call)

    def plan_three_tasks(self):
        status = self.runs.start("r")
        self.tdd("create T1 --title Parse")
        self.tdd("create T2 --title Save")
        self.tdd("create T3 --title Report --depends T1 --depends T2")
        self.assertEqual(len(status["events"]), 1)
        return self.runs.event("r", status["events"][0])

    @staticmethod
    def open_ids(status):
        return [branch["id"] for branch in status["branches"]["open"]]

    def test_t1_and_t2_open_together_and_t3_only_after_both_are_done(self):
        status = self.plan_three_tasks()
        self.assertEqual(status["current"], self.foreach_state('tdd_progress("ready")'))
        self.assertEqual(self.open_ids(status), ["T1", "T2"])

        self.tdd("status T1 done")
        status = self.runs.branch_done("r", "T1")
        self.assertEqual(self.open_ids(status), ["T2"])

        self.tdd("status T2 done")
        status = self.runs.branch_done("r", "T2")
        self.assertEqual(self.open_ids(status), ["T3"])

    def develop_and_review_every_task(self, status):
        """Develops each open task to `review`, then leaves to the review state and approves each task."""
        while status["branches"]["open"]:
            task = status["branches"]["open"][0]["id"]
            self.tdd(f"status {task} review")
            status = self.runs.branch_done("r", task)
        status = self.runs.event("r", status["events"][0])
        self.assertEqual(status["current"], self.foreach_state('tdd_progress("list --status review")'))
        while status["branches"]["open"]:
            task = status["branches"]["open"][0]["id"]
            self.tdd(f"status {task} done")
            status = self.runs.branch_done("r", task)
        return self.runs.next("r")

    def test_run_next_leaves_through_the_condition_whose_tool_value_holds(self):
        develop = self.foreach_state('tdd_progress("ready")')
        status = self.develop_and_review_every_task(self.plan_three_tasks())
        self.assertEqual(status["current"], develop)
        self.assertEqual(self.open_ids(status), ["T3"])
        self.assertTrue(any(condition["holds"] and condition["value"] == 1 for condition in status["conditions"]))

        self.tdd("real-test yes")
        status = self.develop_and_review_every_task(status)
        self.assertNotIn(status["current"], (develop, self.foreach_state('tdd_progress("list --status review")')))
        self.assertTrue(any(condition["holds"] and condition["value"] == 0 for condition in status["conditions"]))
        if not status["conditions"][-1]["condition"].startswith('tdd_progress("real-test")'):
            status = self.runs.next("r")
        self.assertTrue(status["conditions"][-1]["holds"])
        self.assertIs(status["conditions"][-1]["value"], True)
        self.assertFalse(status["finished"])

    def test_when_review_rejects_every_task_the_run_goes_back_to_develop_them_again(self):
        develop = self.foreach_state('tdd_progress("ready")')
        status = self.plan_three_tasks()
        while status["branches"]["open"]:
            task = status["branches"]["open"][0]["id"]
            self.tdd(f"status {task} review")
            status = self.runs.branch_done("r", task)
        status = self.runs.event("r", status["events"][0])
        while status["branches"]["open"]:
            task = status["branches"]["open"][0]["id"]
            self.tdd(f"remark {task} 'Test the empty file'")
            self.tdd(f"status {task} todo")
            status = self.runs.branch_done("r", task)
        status = self.runs.next("r")
        self.assertEqual(status["current"], develop)
        self.assertEqual(self.open_ids(status), ["T1", "T2"])
        self.assertEqual(ids(self.tdd("ready")), ["T1", "T2"])

    def reach_real_test(self):
        self.tdd("real-test yes")
        status = self.develop_and_review_every_task(self.plan_three_tasks())
        status = self.develop_and_review_every_task(status)
        while status["current"] != "real_test":
            self.assertFalse(status["finished"])
            status = self.runs.next("r")
        return status

    def test_when_the_real_test_records_fix_tasks_run_next_goes_back_to_develop_them(self):
        self.reach_real_test()
        self.tdd("create T4 --title 'Fix the empty file'")
        status = self.runs.next("r")
        self.assertEqual(status["current"], self.foreach_state('tdd_progress("ready")'))
        self.assertEqual(self.open_ids(status), ["T4"])
        self.assertFalse(status["finished"])

    def test_when_the_real_test_passes_run_next_finishes_the_run(self):
        self.reach_real_test()
        status = self.runs.next("r")
        self.assertTrue(status["finished"])
        self.assertIs(status["conditions"][-1]["value"], 0)

    def test_without_a_real_test_the_run_finishes_after_the_last_review(self):
        status = self.develop_and_review_every_task(self.plan_three_tasks())
        status = self.develop_and_review_every_task(status)
        while not status["finished"]:
            status = self.runs.next("r")
        self.assertIs(status["conditions"][-1]["value"], False)


class ReferenceWorkflowServerTest(unittest.TestCase):
    """B19 and A1: two runs of `tdd-loop` through the workflow server keep their tasks apart."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.workflows = base / "workflows"
        self.workflows.mkdir()
        shutil.copy(WORKFLOW_FILE, self.workflows / "tdd-loop.json")
        shutil.copy(TOOLS_FILE, self.workflows / "tdd-loop.py")
        self.home = base / "home"
        self.home.mkdir()
        self.project = base / "project"
        self.project.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def session(self, body):
        """Runs `body(session)` against the server started on the copy of `tdd-loop.json`; returns its result."""
        params = StdioServerParameters(
            command=sys.executable, args=[str(SERVER), str(self.workflows / "tdd-loop.json")], cwd=str(self.project),
            env={**os.environ, "HOME": str(self.home), "PYTHONDONTWRITEBYTECODE": "1"},
        )

        async def main():
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return await body(session)

        return asyncio.run(asyncio.wait_for(main(), 60))

    def test_t1_created_in_run_a_is_absent_from_run_b(self):
        async def body(session):
            async def tdd(command, run):
                result = await session.call_tool("tdd_progress", {"command": command, "run": run})
                self.assertFalse(result.is_error, result.content[0].text)
                return json.loads(result.content[0].text)

            await session.call_tool("run_start", {"run": "a"})
            await session.call_tool("run_start", {"run": "b"})
            await tdd("create T1 --title X", "a")
            return await tdd("list", "b"), await tdd("list", "a")

        in_b, in_a = self.session(body)
        self.assertEqual(in_b, [])
        self.assertEqual(ids(in_a), ["T1"])
        self.assertEqual(sorted(path.name for path in self.workflows.iterdir()), ["tdd-loop.json", "tdd-loop.py"])


if __name__ == "__main__":
    unittest.main()
