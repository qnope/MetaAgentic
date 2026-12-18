import asyncio
import json
import socket
import tempfile
import unittest
from pathlib import Path

from metaagentic.ai_tools.mcp_server import command, start_http
from metaagentic.ai_tools.tools import WorkflowTools
from metaagentic.workflow import Workflow, WorkflowError

BASE = {"name": "w", "steps": [{"kind": "initial", "id": "start", "transitions": ["next"]},
                               {"kind": "final", "id": "end"}],
        "transitions": {"start": {"next": "end"}}}
BOX = {"steps": [{"kind": "initial", "id": "bs", "transitions": ["next"]},
                 {"kind": "final", "id": "be"}], "transitions": {"bs": {"next": "be"}}}


class WorkflowToolsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "w.json"
        self.file.write_text(json.dumps(BASE), encoding="utf-8")
        self.tools = WorkflowTools(self.file)

    def ids(self, data=None):
        data = data or json.loads(self.file.read_text(encoding="utf-8"))
        return [s["id"] for s in data["steps"]]

    def test_every_tool_exists(self):
        for name in WorkflowTools.TOOLS:
            self.assertTrue(callable(getattr(self.tools, name)), name)

    def test_edit_steps_and_transitions(self):
        t = self.tools
        t.add_step({"kind": "script", "id": "ask", "script": "print('?')"}, {"next": "end"})
        t.update_transition("start", "next", "ask")
        t.update_step("ask", {"script": "print('What?')"})
        t.add_transition("ask", "again", "ask")
        t.set_condition("ask", "again", "len(history.ask) < 3")
        t.rename_step("ask", "question")
        t.set_properties(max_steps=7)
        wf = Workflow.load(self.file)
        self.assertEqual(wf.max_steps, 7)
        self.assertEqual(wf.wiring["start"], {"next": "question"})
        data = json.loads(t.get_workflow())
        q = [s for s in data["steps"] if s["id"] == "question"][0]
        self.assertEqual(q["script"], "print('What?')")
        self.assertEqual(q["conditions"], {"again": "len(history.question) < 3"})
        t.remove_transition("question", "again")
        t.change_step_kind("question", "script", {"script": "echo hi"})
        t.update_transition("start", "next", "end")
        t.remove_step("question")
        self.assertEqual(self.ids(), ["start", "end"])

    def test_invalid_edit_leaves_file_untouched(self):
        before = self.file.read_text(encoding="utf-8")
        with self.assertRaises(WorkflowError):
            self.tools.remove_step("end")
        self.assertEqual(self.file.read_text(encoding="utf-8"), before)

    def test_boxes_and_move(self):
        t = self.tools
        t.add_step({"kind": "box", "id": "b", "workflow": BOX}, {"next": "end"})
        t.add_step({"kind": "script", "id": "ask", "script": "print('?')"}, {"next": "be"}, path=["b"])
        self.assertIn("ask", self.ids(json.loads(t.get_workflow(path=["b"]))))
        t.move_step("ask", path=["b"], dest=[])
        self.assertIn("ask", self.ids())

    def test_sub_workflow_file_must_exist(self):
        t, before = self.tools, self.file.read_text(encoding="utf-8")
        (self.file.parent / "sub").mkdir()
        (self.file.parent / "sub" / "real.json").write_text(json.dumps(BASE), encoding="utf-8")
        (self.file.parent / "broken.json").write_text("{", encoding="utf-8")
        with self.assertRaisesRegex(WorkflowError, r"'workflow.json' does not exist.*sub/real.json"):
            t.add_step({"kind": "workflow", "id": "s", "path": "workflow.json"}, {"next": "end"})
        with self.assertRaisesRegex(WorkflowError, "not a valid workflow"):
            t.add_step({"kind": "workflow", "id": "s", "path": "broken.json"}, {"next": "end"})
        with self.assertRaisesRegex(WorkflowError, "reference cycle"):
            t.add_step({"kind": "workflow", "id": "s", "path": "w.json"}, {"next": "end"})
        inline_missing = {"kind": "parallel_for_each", "id": "e", "items": "input.l",
                          "path": "nope.json"}
        with self.assertRaisesRegex(WorkflowError, "does not exist"):
            t.add_step(inline_missing, {"next": "end"})
        t.add_step({"kind": "box", "id": "b", "workflow": BOX}, {"next": "end"})
        with self.assertRaisesRegex(WorkflowError, "does not exist"):  # inside a box too
            t.add_step({"kind": "workflow", "id": "s", "path": "x.json"}, {"next": "be"}, path=["b"])
        self.assertNotIn("s", self.ids(json.loads(t.get_workflow(path=["b"]))))
        # An existing file, relative to the edited workflow's directory, is accepted.
        t.add_step({"kind": "workflow", "id": "s", "path": "sub/real.json"}, {"next": "end"})
        with self.assertRaisesRegex(WorkflowError, "does not exist"):
            t.update_step("s", {"path": "sub/other.json"})
        self.assertEqual(Workflow.load(self.file).steps["s"].path, "sub/real.json")
        self.assertNotEqual(self.file.read_text(encoding="utf-8"), before)

    def test_missing_paths_already_there_are_tolerated(self):
        data = json.loads(self.file.read_text(encoding="utf-8"))
        data["steps"].insert(1, {"kind": "workflow", "id": "s", "path": "sub.json",
                                 "transitions": ["next"]})
        data["transitions"] = {"start": {"next": "s"}, "s": {"next": "end"}}
        self.file.write_text(json.dumps(data), encoding="utf-8")
        self.tools.add_step({"kind": "script", "id": "ask", "script": "print('?')"}, {"next": "end"})
        self.tools.rename_step("s", "sub")
        self.assertIn("ask", self.ids())

    def test_bound_to_its_file(self):
        with self.assertRaisesRegex(ValueError, "only edits"):
            self.tools.get_workflow(workflow=str(self.file.with_name("other.json")))
        free = WorkflowTools()
        self.assertEqual(json.loads(free.get_workflow(workflow=str(self.file)))["name"], "w")
        with self.assertRaises(ValueError):
            free.get_workflow()

    def test_directory_takes_workflow_names(self):
        tools = WorkflowTools(directory=self.file.parent)
        tools.add_step({"kind": "script", "id": "ask", "script": "print('?')"}, {"next": "end"}, workflow="w")
        self.assertIn("ask", self.ids())
        for bad in ("nope", "../w", None):
            with self.assertRaises(ValueError):
                tools.get_workflow(workflow=bad)

    def test_directory_takes_names_of_workflows_of_its_folders(self):
        folder = self.file.parent / "examples"
        folder.mkdir()
        (folder / "sub.json").write_text(self.file.read_text(encoding="utf-8"), encoding="utf-8")
        tools = WorkflowTools(directory=self.file.parent)
        self.assertEqual(json.loads(tools.get_workflow(workflow="examples/sub"))["name"], "w")
        for bad in ("examples/../w", "examples/sub/x", ".examples/sub"):
            with self.assertRaises(ValueError):
                tools.get_workflow(workflow=bad)


class McpServerTest(unittest.TestCase):
    """End to end: launch the server over stdio as a harness would, and call its tools."""

    def test_stdio_server(self):
        try:
            from mcp import Client, StdioServerParameters
        except ImportError:
            self.skipTest("mcp not installed")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        file = Path(tmp.name) / "w.json"
        file.write_text(json.dumps(BASE), encoding="utf-8")

        async def session():
            async with Client(StdioServerParameters(**command(file))) as client:
                names = [t.name for t in (await client.list_tools()).tools]
                added = await client.call_tool("add_step", {
                    "step": {"kind": "script", "id": "ask", "script": "print('?')"},
                    "transitions": {"next": "end"}})
                bad = await client.call_tool("remove_step", {"step_id": "end"})
                return names, added, bad

        names, added, bad = asyncio.run(session())
        self.assertEqual(sorted(names), sorted(WorkflowTools.TOOLS))
        self.assertFalse(added.is_error)
        self.assertIn("added step 'ask'", added.content[0].text)
        self.assertTrue(bad.is_error)
        self.assertIn("error:", bad.content[0].text)
        self.assertIn("ask", [s["id"] for s in json.loads(file.read_text())["steps"]])


    def test_http_server(self):
        """The designer's mode: one HTTP server for a directory, tools take workflow names."""
        try:
            from mcp import Client
        except ImportError:
            self.skipTest("mcp not installed")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        file = Path(tmp.name) / "w.json"
        file.write_text(json.dumps(BASE), encoding="utf-8")
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        lines = []
        url, stop = start_http(tmp.name, port, log=lines.append)
        self.addCleanup(stop)

        async def session():
            async with Client(url) as client:
                ok = await client.call_tool("add_step", {
                    "workflow": "w", "step": {"kind": "script", "id": "ask", "script": "print('?')"},
                    "transitions": {"next": "end"}})
                bad = await client.call_tool("remove_step", {"workflow": "w", "step_id": "end"})
                return ok, bad

        result, bad = asyncio.run(session())
        self.assertFalse(result.is_error, result)
        self.assertTrue(bad.is_error)
        self.assertIn("ask", [s["id"] for s in json.loads(file.read_text())["steps"]])
        # Each tool call is logged (the designer UI prints them in its console).
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(lines[0].startswith('[mcp metaagentic] add_step(step={"kind": "script"'), lines[0])
        self.assertTrue(lines[0].endswith('workflow="w") -> ok'), lines[0])
        self.assertIn("remove_step(", lines[1])
        self.assertIn("-> error:", lines[1])


if __name__ == "__main__":
    unittest.main()
