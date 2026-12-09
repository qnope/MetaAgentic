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


def state(id, kind="agent", transitions=()):
    return {"id": id, "name": id.title(), "kind": kind, "position": {"x": 0, "y": 0},
            "transitions": [{"event": event, "target": target, "cond": ""} for event, target in transitions],
            "children": []}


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

    def test_no_tools_file_lists_only_the_progress_tools(self):
        self.assertEqual(sorted(self.tool_names()), ["run_event", "run_start", "run_status"])

    def test_tools_file_adds_one_tool_per_public_function(self):
        (self.workspace / "flow.py").write_text(textwrap.dedent('''
            def add(a: int, b: int = 1):
                """Adds."""
                return a + b
        '''), encoding="utf-8")
        self.assertEqual(sorted(self.tool_names()), ["add", "run_event", "run_start", "run_status"])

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


if __name__ == "__main__":
    unittest.main()
