import contextlib
import io
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from metaagentic.agent import Agent
from metaagentic.ai_tools.tools import WorkflowTools
from metaagentic.clients import Client, ToolCall, create_client
from metaagentic.ui.chat import chat, chat_agent
from metaagentic.ui.scxml import to_scxml
from metaagentic.ui.server import App, Store
from metaagentic.workflow import Workflow


class FakeClient(Client):
    name = "fake"

    def __init__(self, answers):
        self.answers = list(answers)

    def complete(self, prompt, system_prompt=None, model=None, effort=None, json_schema=None):
        return self.answers.pop(0)


class UiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = App(Store(Path(self.tmp.name)))

    def call(self, method, path, body=None):
        return self.app.handle(method, path, body or {})

    def test_create_list_and_scxml(self):
        status, state = self.call("POST", "/api/workflows", {"name": "demo"})
        self.assertEqual(status, 200)
        self.assertIn('<transition event="next" target="end"', state["scxml"].replace("ns0:", ""))
        self.assertEqual(self.call("GET", "/api/workflows")[1]["workflows"], ["demo"])
        self.assertEqual([e["ref"] for e in state["references"]["end"]["prompt"]], ["previous", "input"])

    def test_workflows_of_folders_are_listed_after_the_directory_ones(self):
        root = Path(self.tmp.name)
        self.call("POST", "/api/workflows", {"name": "top"})
        status, state = self.call("POST", "/api/workflows", {"name": "examples/demo"})
        self.assertEqual(status, 200)
        self.assertEqual(state["workflow"]["name"], "demo")
        self.assertTrue((root / "examples" / "demo.json").is_file())
        # Not workflows: other JSON files, hidden folders, deeper folders.
        (root / "examples" / "settings.json").write_text('{"a": 1}', encoding="utf-8")
        (root / ".hidden").mkdir()
        (root / ".hidden" / "w.json").write_text('{"steps": []}', encoding="utf-8")
        (root / "examples" / "deeper").mkdir()
        (root / "examples" / "deeper" / "w.json").write_text('{"steps": []}', encoding="utf-8")
        self.assertEqual(self.call("GET", "/api/workflows")[1]["workflows"],
                         ["top", "examples/demo"])

    def test_another_folder_of_workflows_is_opened(self):
        root = Path(self.tmp.name)
        self.call("POST", "/api/workflows", {"name": "here"})
        other = root / "other"
        other.mkdir()
        (other / "elsewhere.json").write_text(json.dumps(Workflow.from_dict({
            "name": "elsewhere",
            "steps": [{"kind": "initial", "id": "start", "transitions": ["next"]},
                      {"kind": "final", "id": "end"}],
            "transitions": {"start": {"next": "end"}}}).to_dict()), encoding="utf-8")
        tools = WorkflowTools(directory=root)
        self.app.mcp_tools = tools
        status, answer = self.call("POST", "/api/folder", {"path": str(other)})
        self.assertEqual(status, 200)
        self.assertEqual(answer, {"workflows": ["elsewhere"], "folder": str(other.resolve())})
        self.assertEqual(self.call("GET", "/api/workflows")[1], answer)
        self.assertEqual(self.call("GET", "/api/meta")[1]["workflows_folder"], str(other.resolve()))
        self.assertEqual(self.call("GET", "/api/workflows/elsewhere")[0], 200)
        # The chat's MCP server now edits the workflows of that folder.
        self.assertEqual(tools.directory, other.resolve())
        # Opening a folder writes nothing in it.
        self.assertEqual(sorted(path.name for path in other.iterdir()), ["elsewhere.json"])

    def test_a_missing_folder_is_not_opened(self):
        status, answer = self.call("POST", "/api/folder", {"path": str(Path(self.tmp.name) / "nope")})
        self.assertEqual(status, 404)
        self.assertIn("no folder", answer["error"])
        self.assertEqual(self.call("POST", "/api/folder", {"path": " "})[0], 400)
        self.assertEqual(self.call("GET", "/api/workflows")[1]["folder"],
                         str(Path(self.tmp.name).resolve()))

    def test_workflow_of_a_folder_is_edited_through_its_encoded_name(self):
        root = Path(self.tmp.name)
        self.call("POST", "/api/workflows", {"name": "examples/demo"})
        status, state = self.call("POST", "/api/workflows/examples%2Fdemo/ops",
                                  {"op": "rename_step", "step": "start", "new_id": "begin"})
        self.assertEqual(status, 200)
        self.assertIn("begin", (root / "examples" / "demo.json").read_text(encoding="utf-8"))
        self.call("PUT", "/api/workflows/examples%2Fdemo/positions",
                  {"positions": {"begin": {"x": 1, "y": 2}}})
        # The sidecar sits in the workflow's own folder, as if that folder were opened.
        self.assertTrue((root / "examples" / ".ui" / "demo.json").is_file())
        self.assertEqual(self.call("GET", "/api/workflows/examples%2Fdemo")[1]["positions"],
                         {"begin": {"x": 1, "y": 2}})
        self.assertEqual(self.call("DELETE", "/api/workflows/examples%2Fdemo")[0], 200)
        self.assertFalse((root / "examples" / "demo.json").exists())

    def test_folder_names_cannot_leave_the_directory(self):
        for bad in ("../w", "a/b/c", ".hidden/w", "examples/", "/w"):
            status, _ = self.call("POST", "/api/workflows", {"name": bad})
            self.assertEqual(status, 400, bad)

    def test_invalid_name_and_duplicate(self):
        self.assertEqual(self.call("POST", "/api/workflows", {"name": "../x"})[0], 400)
        self.call("POST", "/api/workflows", {"name": "a"})
        self.assertEqual(self.call("POST", "/api/workflows", {"name": "a"})[0], 409)

    def test_ops_edit_and_reject_invalid(self):
        self.call("POST", "/api/workflows", {"name": "w"})
        status, state = self.call("POST", "/api/workflows/w/ops", {
            "op": "add_step", "step": {"kind": "script", "id": "ask", "script": "print('?')"},
            "wiring": {"next": "end"}})
        self.assertEqual(status, 200)
        self.assertEqual([s["id"] for s in state["workflow"]["steps"]], ["start", "end", "ask"])
        status, error = self.call("POST", "/api/workflows/w/ops", {"op": "remove_step", "step": "end"})
        self.assertEqual(status, 400)
        self.assertEqual(len(Workflow.load(Path(self.tmp.name) / "w.json").steps), 3)

    def test_set_condition_op_and_scxml_cond(self):
        self.call("POST", "/api/workflows", {"name": "w"})
        status, state = self.call("POST", "/api/workflows/w/ops", {
            "op": "set_condition", "step": "start", "label": "next", "condition": "input.n > 1"})
        self.assertEqual(status, 200)
        self.assertEqual(state["workflow"]["steps"][0]["conditions"], {"next": "input.n > 1"})
        self.assertIn('cond="input.n &gt; 1"', state["scxml"])
        status, _ = self.call("POST", "/api/workflows/w/ops", {
            "op": "set_condition", "step": "start", "label": "next", "condition": "nope.x"})
        self.assertEqual(status, 400)
        status, state = self.call("POST", "/api/workflows/w/ops", {
            "op": "set_condition", "step": "start", "label": "next", "condition": ""})
        self.assertNotIn("conditions", state["workflow"]["steps"][0])

    def test_chat_reloads_workflow_edited_by_the_ai(self):
        def fake_chat(path, history, msg, mcp_url=None, **kw):
            # What the AI does through the MCP tools: edit the file in place.
            wf = Workflow.load(path)
            wf.rename_step("start", "s")
            wf.save(path)
            return "done"
        self.app.chat_fn = fake_chat
        self.call("POST", "/api/workflows", {"name": "w"})
        status, state = self.call("POST", "/api/workflows/w/chat", {"message": "hi"})
        self.assertEqual(status, 200)
        self.assertEqual([m["role"] for m in state["chat"]], ["user", "assistant"])
        self.assertEqual(state["workflow"]["steps"][0]["id"], "s")

    def test_chat_records_the_tools_the_agent_used(self):
        def fake_chat(path, history, msg, mcp_url=None, on_tool_call=None, **kw):
            on_tool_call(ToolCall("add_step", "metaagentic", {"workflow": "w"}))
            on_tool_call(ToolCall("Read", None, {"file_path": "x"}, error="denied"))
            return "done"
        self.app.chat_fn = fake_chat
        self.call("POST", "/api/workflows", {"name": "w"})
        with contextlib.redirect_stdout(io.StringIO()) as out:
            status, state = self.call("POST", "/api/workflows/w/chat", {"message": "hi"})
        self.assertEqual(status, 200)
        self.assertEqual(state["chat"][-1]["tools"], [
            {"name": "add_step", "server": "metaagentic", "input": {"workflow": "w"}, "error": None},
            {"name": "Read", "server": None, "input": {"file_path": "x"}, "error": "denied"}])
        self.assertIn("[chat w] tool: add_step (MCP metaagentic)", out.getvalue())
        self.assertIn("Read (built-in) failed: denied", out.getvalue())

    def test_chat_traces_the_tools_of_the_real_client(self):
        self.call("POST", "/api/workflows", {"name": "w"})
        stream = "\n".join(json.dumps(e) for e in [
            {"type": "system", "subtype": "init"},
            {"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": "t1", "name": "mcp__metaagentic__get_workflow",
                 "input": {"workflow": "w"}}]}},
            {"type": "result", "subtype": "success", "result": "Rien à changer."}])
        calls, tools = [], []

        def runner(argv, input=None, timeout=None):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, stream, "")
        reply = chat(Path(self.tmp.name) / "w.json", [], "go", mcp_url="http://127.0.0.1:9/mcp",
                     on_tool_call=tools.append,
                     client_factory=lambda name, **o: create_client(name, runner=runner, **o))
        self.assertEqual(reply, "Rien à changer.")
        self.assertEqual(calls[0][calls[0].index("--output-format") + 1], "stream-json")
        self.assertEqual([(t.server, t.name) for t in tools], [("metaagentic", "get_workflow")])

    def test_clearing_the_chat_starts_a_fresh_conversation(self):
        histories = []

        def fake_chat(path, history, msg, mcp_url=None, **kw):
            histories.append(list(history))
            return "ok"
        self.app.chat_fn = fake_chat
        self.call("POST", "/api/workflows", {"name": "w"})
        self.call("POST", "/api/workflows/w/chat", {"message": "hi"})
        workflow = self.call("GET", "/api/workflows/w")[1]["workflow"]
        status, state = self.call("DELETE", "/api/workflows/w/chat")
        self.assertEqual(status, 200)
        self.assertEqual(state["chat"], [])
        self.assertEqual(state["workflow"], workflow)  # the workflow is untouched
        self.call("POST", "/api/workflows/w/chat", {"message": "again"})
        self.assertEqual(histories[-1], [])  # the agent gets no earlier messages

    def test_chat_gives_the_client_the_mcp_server(self):
        self.call("POST", "/api/workflows", {"name": "w"})
        path = Path(self.tmp.name) / "w.json"
        seen = {}

        def factory(name, mcp_servers):
            seen.update(mcp_servers)
            return FakeClient(["  ok  "])
        reply = chat(path, [], "go", client_factory=factory)
        self.assertEqual(reply, "ok")
        server = seen["metaagentic"]
        self.assertIn("metaagentic.ai_tools.mcp_server", server["args"])
        self.assertEqual(server["args"][-1], str(path.resolve()))

    def test_chat_uses_the_ui_mcp_server(self):
        self.call("POST", "/api/workflows", {"name": "w"})
        seen, prompts = {}, []

        class Recorder(FakeClient):
            def complete(self, prompt, system_prompt=None, *args):
                prompts.append(system_prompt)
                return super().complete(prompt, system_prompt)

        def factory(name, mcp_servers):
            seen.update(mcp_servers)
            return Recorder(["ok"])
        url = "http://127.0.0.1:9/mcp"
        reply = chat(Path(self.tmp.name) / "w.json", [], "go", client_factory=factory, mcp_url=url)
        self.assertEqual(reply, "ok")
        self.assertEqual(seen, {"metaagentic": {"type": "http", "url": url}})
        self.assertIn('named "w"', prompts[0])
        self.assertIn("create_or_get_project", prompts[0])  # scripts can use AgenticProject

    def test_chat_names_a_workflow_of_a_folder_with_its_folder(self):
        self.call("POST", "/api/workflows", {"name": "examples/demo"})
        prompts = []

        class Recorder(FakeClient):
            def complete(self, prompt, system_prompt=None, *args):
                prompts.append(system_prompt)
                return super().complete(prompt, system_prompt)

        def factory(name, mcp_servers):
            return Recorder(["ok"])
        self.app.chat_fn = lambda *a, **kw: chat(*a, client_factory=factory, **kw)
        self.app.mcp_url = "http://127.0.0.1:9/mcp"
        status, _ = self.call("POST", "/api/workflows/examples%2Fdemo/chat", {"message": "hi"})
        self.assertEqual(status, 200)
        self.assertIn('named "examples/demo"', prompts[0])

    def test_chat_passes_client_model_and_effort(self):
        self.call("POST", "/api/workflows", {"name": "w"})
        seen = {}

        class Recorder(FakeClient):
            def complete(self, prompt, system_prompt=None, model=None, effort=None, *args):
                seen.update(model=model, effort=effort)
                return super().complete(prompt, system_prompt)

        def factory(name, mcp_servers):
            seen.update(name=name)
            return Recorder(["ok"])
        self.app.chat_fn = lambda *a, **kw: chat(*a, client_factory=factory, **kw)
        self.app.mcp_url = "http://127.0.0.1:9/mcp"
        status, _ = self.call("POST", "/api/workflows/w/chat", {
            "message": "hi", "client": "cursor", "model": "gpt-5", "effort": "high"})
        self.assertEqual(status, 200)
        self.assertEqual(seen, {"name": "cursor", "model": "gpt-5", "effort": "high"})
        self.call("POST", "/api/workflows/w/chat", {"message": "hi", "model": "", "effort": ""})
        self.assertEqual(seen, {"name": "claude", "model": None, "effort": None})

    def test_chat_runs_an_agent_on_the_real_client(self):
        self.call("POST", "/api/workflows", {"name": "w"})
        calls = []

        def runner(argv, input=None, timeout=None):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 0, "ok", "")
        agent = chat_agent("sys", "claude", "opus", "high",
                           client_options={"runner": runner})
        self.assertIsInstance(agent, Agent)
        url = "http://127.0.0.1:9/mcp"
        reply = chat(Path(self.tmp.name) / "w.json", [], "go", mcp_url=url, model="opus",
                     effort="high",
                     client_factory=lambda name, **o: create_client(name, runner=runner, **o))
        self.assertEqual(reply, "ok")
        argv = calls[0]
        self.assertEqual(argv[argv.index("--model") + 1], "opus")
        self.assertEqual(argv[argv.index("--effort") + 1], "high")
        self.assertEqual(json.loads(argv[argv.index("--mcp-config") + 1]),
                         {"mcpServers": {"metaagentic": {"type": "http", "url": url}}})
        self.assertIn("mcp__metaagentic", argv)

    def test_meta_lists_script_languages(self):
        status, meta = self.call("GET", "/api/meta")
        self.assertIn("python", meta["script_languages"])
        self.assertIn("powershell", meta["script_languages"])

    def test_meta_lists_chat_clients(self):
        status, meta = self.call("GET", "/api/meta")
        clients = {c["name"]: c for c in meta["chat_clients"]}
        self.assertIn("opus", clients["claude"]["models"])
        self.assertIn("max", clients["claude"]["efforts"])
        self.assertTrue(clients["cursor"]["effort_requires_model"])
        self.assertEqual(clients["grok"]["efforts"][-1], "max")
        self.assertTrue(clients["cursor"]["mcp"])
        self.assertEqual(clients["claude"]["flags"],
                         {"auto-edit": ["--permission-mode", "acceptEdits"]})
        self.assertEqual(clients["cursor"]["flags"], {"auto-edit": ["--force"]})
        status, r = self.call("GET", "/api/clients/claude/models")
        self.assertEqual((status, r["models"][:1]), (200, ["fable"]))
        self.assertEqual(r["efforts"], {})

    def test_cursor_models_offered_without_their_effort_variants(self):
        # Cursor lists one model per effort: the picker offers the model and its efforts.
        self.app._listed_models_by_client["cursor"] = ["auto", "claude-opus-5-5-low", "claude-opus-5-5-high",
                                      "gpt-5.5-high", "gpt-5.5-high-fast", "gpt-5.5-extra-high",
                                      "gemini-3.1-pro"]
        status, r = self.call("GET", "/api/clients/cursor/models")
        self.assertEqual(r["models"], ["claude-opus-5-5", "gpt-5.5", "auto", "gpt-5.5-high-fast",
                                       "gemini-3.1-pro"])
        self.assertEqual(r["efforts"], {"claude-opus-5-5": ["low", "high"],
                                        "gpt-5.5": ["high", "xhigh"]})

    def test_ops_inside_box_and_nested_scxml(self):
        self.call("POST", "/api/workflows", {"name": "w"})
        inner = {"steps": [{"kind": "initial", "id": "bs", "transitions": ["n"]},
                           {"kind": "final", "id": "be"}], "transitions": {"bs": {"n": "be"}}}
        status, state = self.call("POST", "/api/workflows/w/ops", {
            "op": "add_step", "step": {"kind": "box", "id": "b", "workflow": inner},
            "wiring": {"next": "end"}})
        self.assertEqual(status, 200)
        status, state = self.call("POST", "/api/workflows/w/ops", {
            "path": ["b"], "op": "add_step",
            "step": {"kind": "script", "id": "ask", "script": "print('?')"}, "wiring": {"next": "be"}})
        self.assertEqual(status, 200)
        box = [s for s in state["workflow"]["steps"] if s["id"] == "b"][0]
        self.assertEqual([s["id"] for s in box["workflow"]["steps"]], ["bs", "be", "ask"])
        self.assertIn('id="ask"', state["scxml"])
        self.assertEqual(self.call("POST", "/api/workflows/w/ops", {
            "path": ["start"], "op": "remove_step", "step": "x"})[0], 400)

    def test_move_step_between_levels(self):
        self.call("POST", "/api/workflows", {"name": "w"})
        self.call("POST", "/api/workflows/w/ops", {"op": "add_step", "step": {"kind": "box", "id": "b",
            "workflow": {"steps": [{"kind": "initial", "id": "bs", "transitions": ["next"]},
                                   {"kind": "final", "id": "be"}], "transitions": {"bs": {"next": "be"}}}},
            "wiring": {"next": "end"}})
        self.call("POST", "/api/workflows/w/ops", {"op": "add_step",
            "step": {"kind": "script", "id": "ask", "script": "print('?')"}, "wiring": {"next": "end"}})
        status, state = self.call("POST", "/api/workflows/w/ops", {"op": "move_step", "step": "ask", "dest": ["b"]})
        self.assertEqual(status, 200, state)
        ids = [s["id"] for s in state["workflow"]["steps"]]
        self.assertNotIn("ask", ids)
        box = [s for s in state["workflow"]["steps"] if s["id"] == "b"][0]
        self.assertIn("ask", [s["id"] for s in box["workflow"]["steps"]])
        status, state = self.call("POST", "/api/workflows/w/ops", {"op": "move_step", "step": "ask", "path": ["b"], "dest": []})
        self.assertEqual(status, 200, state)
        self.assertEqual(self.call("POST", "/api/workflows/w/ops", {"op": "move_step", "step": "b", "dest": ["b"]})[0], 400)

    def test_scxml_final_state(self):
        wf = Workflow.load(Path(__file__).parent.parent / "workflow.json")
        self.assertIn("final", to_scxml(wf))


if __name__ == "__main__":
    unittest.main()
