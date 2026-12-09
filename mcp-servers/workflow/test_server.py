"""Tests of server.py: the MCP server of a workflow, over stdio."""
import asyncio
import json
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

from mcp.client.session import ClientSession
from mcp.client.stdio import StdioServerParameters, stdio_client

SERVER = Path(__file__).resolve().parent / "server.py"
PROGRESS_TOOLS = ["run_start", "run_event", "run_status", "run_next", "run_branch_done"]


def state(id, kind="agent", transitions=(), foreach=None):
    """A state of the workflow file; each transition is `(event, target)` or `(event, target, condition)`."""
    return {"id": id, "name": id.title(), "kind": kind, "position": {"x": 0, "y": 0},
            "transitions": [{"event": t[0], "target": t[1], "cond": t[2] if len(t) > 2 else ""} for t in transitions],
            "children": [], "foreach": foreach}


WORKFLOW = {
    "id": "flow", "name": "Flow", "updated": 0, "settings": {}, "messages": [],
    "states": [
        state("init", "initial", [("", "plan")]),
        state("plan", transitions=[("done", "review")]),
        state("review", transitions=[("ok", "final")]),
        state("final", "final"),
    ],
}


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

    def write_workflow(self, states):
        self.workflow_file.write_text(json.dumps({**WORKFLOW, "states": states}), encoding="utf-8")

    def test_no_tools_file_lists_only_the_progress_tools(self):
        self.assertEqual(self.tool_names(), PROGRESS_TOOLS)

    def test_list_tools_gives_the_five_progress_tools_then_the_python_tools_in_order(self):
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


if __name__ == "__main__":
    unittest.main()
