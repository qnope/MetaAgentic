"""Tests of server.py: the MCP server of a workflow, over stdio."""
import asyncio
import json
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

SERVER = Path(__file__).resolve().parent / "server.py"
PROGRESS_TOOLS = ["run_start", "run_event", "run_status", "run_next", "run_branch_done", "run_cancel", "run_output",
                  "run_input"]


def state(id, kind="agent", transitions=(), foreach=None, tools=()):
    """A state of the workflow file; each transition is `(event, target)` or `(event, target, condition)`."""
    return {"id": id, "name": id.title(), "kind": kind, "position": {"x": 0, "y": 0},
            "transitions": [{"event": t[0], "target": t[1], "cond": t[2] if len(t) > 2 else ""} for t in transitions],
            "children": [], "foreach": foreach, "tools": list(tools)}


WORKFLOW = {
    "id": "flow", "name": "Flow", "updated": 0, "settings": {}, "messages": [],
    "states": [
        state("init", "initial", [("", "plan")]),
        state("plan", transitions=[("done", "review")]),
        state("review", transitions=[("ok", "final")]),
        state("final", "final"),
    ],
}


DEV_STATES = [
    state("init", "initial", [("", "dev")]),
    state("dev", transitions=[("done", "final")]),
    state("final", "final"),
]
sys.dont_write_bytecode = True
sys.path.insert(0, str(SERVER.parent))
BOX_CHILD_RUNS = hasattr(__import__("runs"), "_box_workflow")  # The child runs of a box come with T4.


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.workspace = base / "workspace"
        self.workspace.mkdir()
        self.workflow_file = self.workspace / "flow.json"
        self.workflow_file.write_text(json.dumps(WORKFLOW), encoding="utf-8")
        self.home = base / "home"
        self.home.mkdir()
        self.project = base / "project"
        self.project.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def session(self, body):
        """Runs `body(session)` against the server started on the workflow file; returns its result."""
        params = StdioServerParameters(
            command=sys.executable, args=[str(SERVER), str(self.workflow_file)], cwd=str(self.project),
            env={"HOME": str(self.home), "PYTHONDONTWRITEBYTECODE": "1"},
        )

        async def main():
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    return await body(session)

        return asyncio.run(asyncio.wait_for(main(), 60))

    def tool_names(self):
        async def body(session):
            return [tool.name for tool in (await session.list_tools()).tools]
        return self.session(body)

    def write_tools(self, source):
        (self.workspace / "flow.py").write_text(textwrap.dedent(source), encoding="utf-8")

    def write_workflow(self, states, settings=None):
        self.workflow_file.write_text(json.dumps({**WORKFLOW, "states": states, "settings": settings or {}}),
                                      encoding="utf-8")

    def test_no_tools_file_lists_only_the_progress_tools(self):
        self.assertEqual(self.tool_names(), PROGRESS_TOOLS)

    def test_list_tools_gives_the_progress_tools_then_the_python_tools_in_order(self):
        self.write_tools('''
            def zeta():
                return 1

            def alpha():
                return 2
        ''')
        self.assertEqual(self.tool_names(), PROGRESS_TOOLS + ["zeta", "alpha"])

    def test_run_next_evaluates_conditions_with_the_python_tools_and_moves_the_run(self):
        self.write_tools('''
            def count(status: str):
                return {"todo": 2}.get(status, 0)
        ''')
        self.write_workflow([
            state("init", "initial", [("", "plan")]),
            state("plan", transitions=[("", "final", 'count("todo") == 0'), ("", "review", 'count("todo") == 2')]),
            state("review", transitions=[("ok", "final")]),
            state("final", "final"),
        ])

        async def body(session):
            await session.call_tool("run_start", {"run": "r1"})
            return await session.call_tool("run_next", {"run": "r1"})
        result = self.session(body)
        self.assertFalse(result.is_error, result.content[0].text)
        status = json.loads(result.content[0].text)
        self.assertEqual(status["current"], "review")
        self.assertEqual(status["conditions"], [
            {"condition": 'count("todo") == 0', "value": 2, "holds": False},
            {"condition": 'count("todo") == 2', "value": 2, "holds": True},
        ])

    def foreach_workflow(self):
        self.write_tools('''
            def tasks():
                return [{"id": "T1", "title": "Parse"}, "T2"]
        ''')
        self.write_workflow([
            state("init", "initial", [("", "dev")]),
            state("dev", foreach="tasks()", transitions=[("done", "final")]),
            state("final", "final"),
        ])

    def test_run_branch_done_closes_the_branch_of_a_for_each_state(self):
        self.foreach_workflow()

        async def body(session):
            started = await session.call_tool("run_start", {"run": "r1"})
            done = await session.call_tool("run_branch_done", {"run": "r1", "branch": "T1"})
            return started, done
        started, done = self.session(body)
        self.assertEqual(json.loads(started.content[0].text)["branches"]["open"],
                         [{"id": "T1", "item": {"id": "T1", "title": "Parse"}}, {"id": "T2", "item": "T2"}])
        self.assertFalse(done.is_error, done.content[0].text)
        branches = json.loads(done.content[0].text)["branches"]
        self.assertEqual(branches["open"], [{"id": "T2", "item": "T2"}])
        self.assertEqual(branches["done"], [{"id": "T1", "item": {"id": "T1", "title": "Parse"}}])

    def test_run_branch_done_on_an_unknown_branch_is_a_tool_error(self):
        self.foreach_workflow()

        async def body(session):
            await session.call_tool("run_start", {"run": "r1"})
            return await session.call_tool("run_branch_done", {"run": "r1", "branch": "T9"})
        result = self.session(body)
        self.assertTrue(result.is_error)
        self.assertIn("T9", result.content[0].text)

    def test_tools_file_adds_one_tool_per_public_function(self):
        (self.workspace / "flow.py").write_text(textwrap.dedent('''
            def add(a: int, b: int = 1):
                """Adds."""
                return a + b
        '''), encoding="utf-8")
        self.assertEqual(self.tool_names(), PROGRESS_TOOLS + ["add"])

        async def body(session):
            return await session.call_tool("add", {"a": 2})
        result = self.session(body)
        self.assertFalse(result.is_error)
        self.assertEqual(result.content[0].text, "3")

    def test_run_start_then_status_gives_the_first_step(self):
        async def body(session):
            await session.call_tool("run_start", {"run": "r1"})
            return await session.call_tool("run_status", {"run": "r1"})
        result = self.session(body)
        self.assertFalse(result.is_error)
        self.assertEqual(json.loads(result.content[0].text)["current"], "plan")
        self.assertTrue((self.home / "workflow-runs" / "project" / "flow" / "r1.json").is_file())

    def test_run_event_moves_the_run(self):
        async def body(session):
            await session.call_tool("run_start", {"run": "r1"})
            return await session.call_tool("run_event", {"run": "r1", "event": "done"})
        result = self.session(body)
        self.assertEqual(json.loads(result.content[0].text)["current"], "review")

    def test_the_tools_run_output_and_run_input_are_listed_with_their_schemas(self):
        async def body(session):
            return {tool.name: tool.input_schema for tool in (await session.list_tools()).tools}
        schemas = self.session(body)
        self.assertEqual(schemas["run_output"]["required"], ["run", "name", "value"])
        self.assertEqual(set(schemas["run_output"]["properties"]), {"run", "name", "value"})
        self.assertEqual(schemas["run_input"]["required"], ["run", "name"])
        self.assertEqual(set(schemas["run_input"]["properties"]), {"run", "name"})

    def test_run_output_then_run_status_and_run_input_through_the_server(self):
        self.write_workflow([
            state("init", "initial", [("", "plan")]),
            {**state("plan", transitions=[("done", "review")]),
             "outputs": [{"name": "tasks", "kind": "value", "type": "list"}]},
            {**state("review", transitions=[("ok", "final")]),
             "inputs": [{"name": "tasks", "from": "plan.tasks", "cond": ""}]},
            state("final", "final"),
        ])
        tasks = [{"id": "T1"}, {"id": "T2", "depends": ["T1"]}]

        async def body(session):
            await session.call_tool("run_start", {"run": "r1"})
            refused = await session.call_tool("run_event", {"run": "r1", "event": "done"})
            await session.call_tool("run_output", {"run": "r1", "name": "tasks", "value": tasks})
            status = await session.call_tool("run_status", {"run": "r1"})
            await session.call_tool("run_event", {"run": "r1", "event": "done"})
            read = await session.call_tool("run_input", {"run": "r1", "name": "tasks"})
            return refused, status, read
        refused, status, read = self.session(body)
        self.assertTrue(refused.is_error)
        self.assertIn("tasks", refused.content[0].text)
        self.assertEqual(json.loads(status.content[0].text)["outputs"], {"plan.tasks": tasks})
        self.assertFalse(read.is_error, read.content[0].text)
        self.assertEqual(json.loads(read.content[0].text), tasks)

    def test_wrong_request_is_a_tool_error_with_the_reason(self):
        async def body(session):
            return await session.call_tool("run_status", {"run": "nope"})
        result = self.session(body)
        self.assertTrue(result.is_error)
        self.assertIn("nope", result.content[0].text)


    # B13
    def test_run_next_and_run_event_with_an_unknown_function_are_errors_showing_the_form_and_the_run_is_unchanged(self):
        self.write_tools('''
            def count():
                return 0
        ''')
        self.write_workflow([
            state("init", "initial", [("", "plan")]),
            state("plan", transitions=[("", "final", "nosuch() == 0"), ("go", "final", "nosuch() == 0")]),
            state("final", "final"),
        ])

        async def body(session):
            await session.call_tool("run_start", {"run": "r1"})
            by_next = await session.call_tool("run_next", {"run": "r1"})
            by_event = await session.call_tool("run_event", {"run": "r1", "event": "go"})
            status = await session.call_tool("run_status", {"run": "r1"})
            return by_next, by_event, status
        by_next, by_event, status = self.session(body)
        for result in (by_next, by_event):
            self.assertTrue(result.is_error)
            self.assertIn("function(arguments) op value", result.content[0].text)
            self.assertIn('"nosuch"', result.content[0].text)
        status = json.loads(status.content[0].text)
        self.assertEqual(status["current"], "plan")
        self.assertEqual(len(status["history"]), 1)

    # Per-run state of the Python tools

    def tools_file_of(self, run):
        return str(self.home / "workflow-runs" / "project" / "flow" / f"{run}.tools.json")

    def call_after_start(self, tool, arguments, run="r1"):
        async def body(session):
            await session.call_tool("run_start", {"run": run})
            return await session.call_tool(tool, arguments)
        return self.session(body)

    # B16
    def test_tool_with_state_file_is_listed_with_run_and_without_state_file(self):
        self.write_tools('''
            def note(text: str, state_file):
                return text
        ''')

        async def body(session):
            return {tool.name: tool for tool in (await session.list_tools()).tools}
        schema = self.session(body)["note"].input_schema
        self.assertEqual(set(schema["properties"]), {"text", "run"})
        self.assertIn("run", schema["required"])

    # B17
    def test_call_with_run_passes_the_state_file_of_this_run(self):
        self.write_tools('''
            from pathlib import Path

            def note(text: str, state_file):
                with open(state_file, "a", encoding="utf-8") as file:
                    file.write(text)
                return state_file
        ''')
        result = self.call_after_start("note", {"text": "hello", "run": "a"}, run="a")
        self.assertFalse(result.is_error, result.content[0].text)
        self.assertEqual(json.loads(result.content[0].text), self.tools_file_of("a"))
        self.assertEqual(Path(self.tools_file_of("a")).read_text(encoding="utf-8"), "hello")

    def test_call_with_an_unknown_run_is_an_error_naming_the_run(self):
        self.write_tools('''
            def note(state_file):
                return state_file
        ''')
        result = self.call_after_start("note", {"run": "ghost"})
        self.assertTrue(result.is_error)
        self.assertIn("ghost", result.content[0].text)

    # B18
    def test_condition_calls_the_tool_with_the_state_file_of_the_run(self):
        self.write_tools('''
            def seen(state_file):
                return state_file
        ''')
        self.write_workflow([
            state("init", "initial", [("", "plan")]),
            state("plan", transitions=[("", "final", f"seen() == {self.tools_file_of('r1')!r}")]),
            state("final", "final"),
        ])
        result = self.call_after_start("run_next", {"run": "r1"})
        self.assertFalse(result.is_error, result.content[0].text)
        self.assertEqual(json.loads(result.content[0].text)["current"], "final")

    def test_for_each_calls_the_tool_with_the_state_file_of_the_run(self):
        self.write_tools('''
            def items(state_file):
                return [state_file]
        ''')
        self.write_workflow([
            state("init", "initial", [("", "dev")]),
            state("dev", foreach="items()", transitions=[("done", "final")]),
            state("final", "final"),
        ])
        result = self.call_after_start("run_status", {"run": "r1"})
        self.assertFalse(result.is_error, result.content[0].text)
        self.assertEqual([branch["id"] for branch in json.loads(result.content[0].text)["branches"]["open"]],
                         [self.tools_file_of("r1")])

    # B20
    def test_call_from_a_state_that_does_not_declare_the_tool_is_refused(self):
        self.write_tools('''
            def note(state_file):
                return "ok"
        ''')
        self.write_workflow([
            state("init", "initial", [("", "plan")]),
            state("plan", transitions=[("done", "review")]),
            state("review", transitions=[("ok", "final")], tools=["Read", "note"]),
            state("final", "final"),
        ])
        result = self.call_after_start("note", {"run": "r1"})
        self.assertTrue(result.is_error)
        for name in ("note", "plan", "review"):
            self.assertIn(f'"{name}"', result.content[0].text)

    def test_call_from_a_state_that_declares_the_tool_is_allowed(self):
        self.write_tools('''
            def note(state_file):
                return "ok"
        ''')
        self.write_workflow([
            state("init", "initial", [("", "plan")]),
            state("plan", transitions=[("done", "final")], tools=["note"]),
            state("final", "final"),
        ])
        result = self.call_after_start("note", {"run": "r1"})
        self.assertFalse(result.is_error, result.content[0].text)
        self.assertEqual(result.content[0].text, '"ok"')

    def test_tool_that_no_state_declares_is_always_allowed(self):
        self.write_tools('''
            def note(state_file):
                return "ok"
        ''')
        result = self.call_after_start("note", {"run": "r1"})
        self.assertFalse(result.is_error, result.content[0].text)
        self.assertEqual(result.content[0].text, '"ok"')

    # B15 through the server
    def test_run_cancel_finishes_the_run(self):
        result = self.call_after_start("run_cancel", {"run": "r1"})
        self.assertFalse(result.is_error, result.content[0].text)
        status = json.loads(result.content[0].text)
        self.assertTrue(status["finished"])
        self.assertTrue(status["cancelled"])


    # Child runs of a "for each" sub-workflow state

    def child_workflows(self, child_states, worktree=False, tools=None, items=("T1",), settings=None):
        """The workflow flow: init -> each (for each `items()`, sub-workflow `task`) -> final; `task` has
        `child_states`."""
        self.write_tools(tools or f'''
            def items():
                return {list(items)!r}
        ''')
        each = state("each", "subworkflow", [("", "final")], foreach="items()")
        each["subworkflow"] = {"workspace": "workspace", "workflow": "task"}
        each["worktree"] = worktree
        self.write_workflow([state("init", "initial", [("", "each")]), each, state("final", "final")],
                            settings=settings)
        self.write_task(child_states)

    def write_task(self, child_states):
        (self.workspace / "task.json").write_text(json.dumps({**WORKFLOW, "id": "task", "states": child_states}),
                                                  encoding="utf-8")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.project), *args], check=True, capture_output=True,
                              text=True).stdout

    def branches(self):
        return self.git("branch", "--format=%(refname:short)").split()

    def git_project(self):
        self.git("init", "-q")
        self.git("-c", "user.name=test", "-c", "user.email=test@example.com", "commit", "-q", "--allow-empty",
                 "-m", "a")
        return self.branches

    def worktree_folder(self, child):
        return self.project.resolve() / ".worktrees" / child.replace("/", "-")

    # B7
    def test_condition_of_a_child_run_calls_the_tool_with_the_state_file_of_the_root_run(self):
        self.child_workflows([
            state("init", "initial", [("", "dev")]),
            state("dev", transitions=[("", "final", f"seen() == {self.tools_file_of('feat')!r}")]),
            state("final", "final"),
        ], tools='''
            def items():
                return ["T1"]

            def seen(state_file):
                return state_file
        ''')
        result = self.call_after_start("run_next", {"run": "feat/T1"}, run="feat")
        self.assertFalse(result.is_error, result.content[0].text)
        self.assertTrue(json.loads(result.content[0].text)["finished"])

    def test_status_set_in_a_child_run_is_seen_by_the_root_run(self):
        self.child_workflows([
            state("init", "initial", [("", "dev")]),
            state("dev", transitions=[("done", "final")], tools=["tasks"]),
            state("final", "final"),
        ], tools='''
            import json
            from pathlib import Path

            def items():
                return ["T1"]

            def tasks(command: str, state_file):
                path = Path(state_file)
                statuses = json.loads(path.read_text()) if path.is_file() else {}
                if command.startswith("status "):
                    _, task, status = command.split()
                    statuses[task] = status
                    path.write_text(json.dumps(statuses))
                return statuses
        ''')

        async def body(session):
            await session.call_tool("run_start", {"run": "feat"})
            set_in_child = await session.call_tool("tasks", {"command": "status T1 done", "run": "feat/T1"})
            seen_by_root = await session.call_tool("tasks", {"command": "ready", "run": "feat"})
            return set_in_child, seen_by_root
        set_in_child, seen_by_root = self.session(body)
        self.assertFalse(set_in_child.is_error, set_in_child.content[0].text)
        self.assertEqual(json.loads(seen_by_root.content[0].text), {"T1": "done"})

    def test_tools_file_of_the_sub_workflow_adds_its_tools(self):
        self.child_workflows([
            state("init", "initial", [("", "dev")]),
            state("dev", transitions=[("", "final", "checked() == 1")]),
            state("final", "final"),
        ])
        (self.workspace / "task.py").write_text("def checked():\n    return 1\n", encoding="utf-8")
        self.assertIn("checked", self.tool_names())
        result = self.call_after_start("run_next", {"run": "feat/T1"}, run="feat")
        self.assertFalse(result.is_error, result.content[0].text)
        self.assertTrue(json.loads(result.content[0].text)["finished"])

    # B12, B13
    def test_worktree_of_a_child_run_is_opened_shown_and_removed_at_its_final_step(self):
        branches = self.git_project()
        self.child_workflows(DEV_STATES, worktree=True)
        folder = self.project.resolve() / ".worktrees" / "feat-T1"

        async def body(session):
            await session.call_tool("run_start", {"run": "feat"})
            opened = await session.call_tool("run_status", {"run": "feat"})
            exists = folder.is_dir()
            ended = await session.call_tool("run_event", {"run": "feat/T1", "event": "done"})
            return opened, exists, ended
        opened, exists, ended = self.session(body)
        self.assertFalse(opened.is_error, opened.content[0].text)
        self.assertEqual(json.loads(opened.content[0].text)["children"][0]["worktree"], str(folder))
        self.assertTrue(exists)
        self.assertFalse(ended.is_error, ended.content[0].text)
        self.assertFalse(folder.exists())
        self.assertIn("feat/T1", branches())

    def test_worktree_in_a_project_that_is_not_a_git_repository_is_an_error_and_no_run_is_saved(self):
        self.child_workflows(DEV_STATES, worktree=True)
        result = self.call_after_start("run_status", {"run": "feat"}, run="feat")
        self.assertTrue(result.is_error)
        runs = self.home / "workflow-runs" / "project" / "flow"
        self.assertFalse((runs / "feat.json").exists())
        self.assertFalse((runs / "feat").exists())

    def test_worktree_false_opens_the_child_run_without_git(self):
        self.child_workflows(DEV_STATES, worktree=False)
        result = self.call_after_start("run_status", {"run": "feat"}, run="feat")
        self.assertFalse(result.is_error, result.content[0].text)
        self.assertEqual(json.loads(result.content[0].text)["children"][0]["worktree"], None)
        self.assertFalse((self.project / ".worktrees").exists())
    def test_worktree_that_cannot_be_removed_is_kept_with_a_warning_and_the_next_child_run_opens(self):
        self.git_project()
        self.child_workflows(DEV_STATES, worktree=True, items=("T1", "T2"), settings={"mode": "sequential"})
        folder = self.worktree_folder("feat/T1")

        async def body(session):
            await session.call_tool("run_start", {"run": "feat"})
            (folder / "untracked.txt").write_text("work", encoding="utf-8")
            ended = await session.call_tool("run_event", {"run": "feat/T1", "event": "done"})
            child = await session.call_tool("run_status", {"run": "feat/T1"})
            parent = await session.call_tool("run_status", {"run": "feat"})
            return ended, child, parent
        ended, child, parent = self.session(body)
        self.assertFalse(ended.is_error, ended.content[0].text)
        self.assertTrue(json.loads(ended.content[0].text)["finished"])
        self.assertIn(str(folder), json.loads(ended.content[0].text)["warning"])
        self.assertIn(str(folder), json.loads(child.content[0].text)["warning"])
        self.assertTrue((folder / "untracked.txt").is_file())
        children = {each["run"]: each for each in json.loads(parent.content[0].text)["children"]}
        self.assertEqual(children["feat/T2"]["worktree"], str(self.worktree_folder("feat/T2")))

    def test_failed_worktree_of_a_later_item_removes_the_child_runs_and_worktrees_opened_before_it(self):
        self.git_project()
        self.git("branch", "feat/T2")
        self.child_workflows(DEV_STATES, worktree=True, items=("T1", "T2"))

        async def body(session):
            failed = await session.call_tool("run_start", {"run": "feat"})
            left = {"worktree": self.worktree_folder("feat/T1").exists(), "branches": self.branches()}
            self.git("branch", "-D", "feat/T2")
            retried = await session.call_tool("run_start", {"run": "feat"})
            return failed, left, retried
        failed, left, retried = self.session(body)
        self.assertTrue(failed.is_error)
        self.assertFalse(left["worktree"])
        self.assertNotIn("feat/T1", left["branches"])
        self.assertFalse(retried.is_error, retried.content[0].text)
        worktrees = [each["worktree"] for each in json.loads(retried.content[0].text)["children"]]
        self.assertEqual(worktrees, [str(self.worktree_folder("feat/T1")), str(self.worktree_folder("feat/T2"))])

    def test_failed_worktree_leaves_no_run_file(self):
        self.git_project()
        self.git("branch", "feat/T2")
        self.child_workflows(DEV_STATES, worktree=True, items=("T1", "T2"))
        result = self.call_after_start("run_status", {"run": "feat"}, run="feat")
        self.assertTrue(result.is_error)
        runs = self.home / "workflow-runs" / "project" / "flow"
        self.assertFalse((runs / "feat.json").exists())
        self.assertFalse((runs / "feat").exists())

    def two_foreach_states(self, first, second):
        """The workflow flow: init -> first (for each `first_items()` = A) -> next -> second (for each
        `second_items()` = B) -> final."""
        self.write_tools('''
            def first_items():
                return ["A"]

            def second_items():
                return ["B"]
        ''')
        first.update(id="first", foreach="first_items()",
                     transitions=[{"event": "next", "target": "second", "cond": ""}])
        second.update(id="second", foreach="second_items()",
                      transitions=[{"event": "next", "target": "final", "cond": ""}])
        self.write_workflow([state("init", "initial", [("", "first")]), first, second, state("final", "final")])

    def worktrees_of_the_two_foreach_states(self):
        """The worktrees of the child run feat/A of the first state and feat/B of the second one."""
        async def body(session):
            await session.call_tool("run_start", {"run": "feat"})
            first = await session.call_tool("run_status", {"run": "feat/A"})
            await session.call_tool("run_event", {"run": "feat/A", "event": "done"})
            await session.call_tool("run_event", {"run": "feat", "event": "next"})
            second = await session.call_tool("run_status", {"run": "feat/B"})
            return first, second
        first, second = self.session(body)
        self.assertFalse(first.is_error, first.content[0].text)
        self.assertFalse(second.is_error, second.content[0].text)
        return json.loads(first.content[0].text)["worktree"], json.loads(second.content[0].text)["worktree"]

    def test_two_foreach_states_of_one_sub_workflow_follow_each_their_own_worktree_flag(self):
        self.git_project()
        self.write_task(DEV_STATES)

        def each(worktree):
            sub = state("each", "subworkflow")
            sub.update(subworkflow={"workspace": "workspace", "workflow": "task"}, worktree=worktree)
            return sub
        self.two_foreach_states(each(False), each(True))
        self.assertEqual(self.worktrees_of_the_two_foreach_states(), (None, str(self.worktree_folder("feat/B"))))

    @unittest.skipUnless(BOX_CHILD_RUNS, "runs.py of this branch opens no child run of a box (T4)")
    def test_two_foreach_boxes_follow_each_their_own_worktree_flag(self):
        self.git_project()

        def box(worktree, prefix):
            each = state("box")
            each.update(worktree=worktree, children=[
                state(f"{prefix}_init", "initial", [("", f"{prefix}_dev")]),
                state(f"{prefix}_dev", transitions=[("done", f"{prefix}_final")]),
                state(f"{prefix}_final", "final"),
            ])
            return each
        self.two_foreach_states(box(False, "a"), box(True, "b"))
        self.assertEqual(self.worktrees_of_the_two_foreach_states(), (None, str(self.worktree_folder("feat/B"))))

    # B25
    def single_child_workflows(self, worktree):
        """init -> plan (outputs tasks) -> tasks (a sub-workflow state with no "for each" running `task`, whose
        workflow output `report` comes from `dev.report`) -> final."""
        tasks = state("tasks", "subworkflow", [("finished", "final")])
        tasks.update(subworkflow={"workspace": "workspace", "workflow": "task"}, worktree=worktree)
        plan = state("plan", transitions=[("planned", "tasks")])
        plan["outputs"] = [{"name": "tasks", "kind": "value", "type": "list"}]
        self.write_workflow([state("init", "initial", [("", "plan")]), plan, tasks, state("final", "final")])
        dev = state("dev", transitions=[("done", "final")])
        dev["outputs"] = [{"name": "report", "kind": "value", "type": "text"}]
        (self.workspace / "task.json").write_text(json.dumps({
            **WORKFLOW, "id": "task", "states": [state("init", "initial", [("", "dev")]), dev, state("final", "final")],
            "outputs": [{"name": "report", "from": "dev.report"}]}), encoding="utf-8")

    def run_single_child(self):
        async def body(session):
            async def call(tool, **arguments):
                result = await session.call_tool(tool, arguments)
                self.assertFalse(result.is_error, f"{tool}: {result.content[0].text}")
                return json.loads(result.content[0].text)
            await call("run_start", run="feat")
            await call("run_output", run="feat", name="tasks", value=[{"id": "T1"}])
            entered = await call("run_event", run="feat", event="planned")
            await call("run_output", run="feat/tasks", name="report", value="the report")
            await call("run_event", run="feat/tasks", event="done")
            return entered, await call("run_status", run="feat")
        return self.session(body)

    def test_without_for_each_the_single_child_opens_and_its_report_is_the_output_of_the_state(self):
        self.single_child_workflows(worktree=False)
        entered, ended = self.run_single_child()
        self.assertEqual([child["run"] for child in entered["children"]], ["feat/tasks"])
        self.assertEqual(ended["outputs"]["tasks.report"], "the report")

    def test_without_for_each_the_single_child_gets_a_worktree_when_its_state_asks_for_one(self):
        self.git_project()
        self.single_child_workflows(worktree=True)
        entered, ended = self.run_single_child()
        self.assertEqual(entered["children"][0]["worktree"], str(self.worktree_folder("feat/tasks")))
        self.assertEqual(ended["outputs"]["tasks.report"], "the report")


if __name__ == "__main__":
    unittest.main()
