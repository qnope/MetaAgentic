import json
import subprocess
import unittest
from pathlib import Path

from metaagentic.clients import ClaudeClient, ClientError, CursorClient, GrokClient, ToolCall
from metaagentic.clients.tool_calls import (parse_cursor_stream, parse_messages_stream,
                                            split_mcp_name)


def lines(*events):
    return "\n".join(json.dumps(e) for e in events)


CLAUDE = lines(
    {"type": "system", "subtype": "init", "mcp_servers": [{"name": "metaagentic", "status": "connected"}]},
    {"type": "assistant", "message": {"content": [
        {"type": "text", "text": "Je regarde."},
        {"type": "tool_use", "id": "a", "name": "mcp__metaagentic__add_step",
         "input": {"workflow": "w", "step": {"id": "ask"}}},
        {"type": "tool_use", "id": "b", "name": "Read", "input": {"file_path": "w.json"}}]}},
    {"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "a", "content": [{"type": "text", "text": "ok"}]},
        {"type": "tool_result", "tool_use_id": "b", "is_error": True, "content": "denied"}]}},
    {"type": "result", "subtype": "success", "is_error": False, "result": "J'ai ajouté ask."})

CURSOR = lines(
    {"type": "system", "subtype": "init"},
    {"type": "tool_call", "subtype": "started", "call_id": "c1", "tool_call": {"mcpToolCall": {
        "args": {"name": "metaagentic-add_step", "args": {"workflow": "w"}, "toolName": "add_step",
                 "providerIdentifier": "metaagentic"}}}},
    {"type": "tool_call", "subtype": "completed", "call_id": "c1", "tool_call": {"mcpToolCall": {
        "args": {}, "result": {"success": {"content": []}}}}},
    {"type": "tool_call", "subtype": "started", "call_id": "c2", "tool_call": {"readToolCall": {
        "args": {"path": "w.json"}}}},
    {"type": "tool_call", "subtype": "completed", "call_id": "c2", "tool_call": {"readToolCall": {
        "result": {"error": {"errorMessage": "not found"}}}}},
    {"type": "assistant", "message": {"role": "assistant", "content": [{"type": "text", "text": "Fait."}]}},
    {"type": "result", "subtype": "success", "is_error": False, "result": "Fait."})


class ParseTest(unittest.TestCase):
    def test_split_mcp_name(self):
        self.assertEqual(split_mcp_name("mcp__metaagentic__add_step"), ("metaagentic", "add_step"))
        self.assertEqual(split_mcp_name("metaagentic__add_step", ["metaagentic"]),
                         ("metaagentic", "add_step"))
        self.assertEqual(split_mcp_name("my__srv__tool", ["my__srv"]), ("my__srv", "tool"))
        self.assertEqual(split_mcp_name("Read", ["metaagentic"]), (None, "Read"))

    def test_messages_stream(self):
        answer, calls = parse_messages_stream(CLAUDE)
        self.assertEqual(answer, "J'ai ajouté ask.")
        self.assertEqual(calls, [
            ToolCall("add_step", "metaagentic", {"workflow": "w", "step": {"id": "ask"}}),
            ToolCall("Read", None, {"file_path": "w.json"}, error="denied")])

    def test_structured_output(self):
        answer, _ = parse_messages_stream(lines({"type": "result", "result": "",
                                                 "structured_output": {"a": 1}}))
        self.assertEqual(json.loads(answer), {"a": 1})

    def test_event_with_a_text_message(self):
        # A retry or an error reported by the harness: its `message` is a text.
        retry_event = {"type": "system", "subtype": "api_retry", "message": "Overloaded"}
        result_event = {"type": "result", "result": "ok"}
        answer, calls = parse_messages_stream(lines(retry_event, result_event))
        self.assertEqual((answer, calls), ("ok", []))
        answer, calls = parse_cursor_stream(lines(
            {"type": "assistant", "message": "Overloaded"}, result_event))
        self.assertEqual((answer, calls), ("ok", []))

    def test_not_a_stream(self):
        self.assertIsNone(parse_messages_stream("plain answer"))
        self.assertIsNone(parse_cursor_stream("plain answer"))

    def test_cursor_stream(self):
        answer, calls = parse_cursor_stream(CURSOR)
        self.assertEqual(answer, "Fait.")
        self.assertEqual(calls, [ToolCall("add_step", "metaagentic", {"workflow": "w"}),
                                 ToolCall("read", None, {"path": "w.json"}, error="not found")])

    def test_str(self):
        self.assertEqual(str(ToolCall("add_step", "metaagentic")), "add_step (MCP metaagentic)")
        self.assertEqual(str(ToolCall("Read", error="x")), "Read (built-in) failed: x")


class Runner:
    def __init__(self, stdout):
        self.stdout, self.argv = stdout, None

    def __call__(self, argv, input=None, timeout=None):
        self.argv = list(argv)
        return subprocess.CompletedProcess(argv, 0, self.stdout, "")


class TracingClientTest(unittest.TestCase):
    def test_plain_answer_without_callback(self):
        """A harness printing plain text (not JSON events) still gives its answer."""
        r = Runner("answer")
        self.assertEqual(ClaudeClient(runner=r).run("hi"), "answer")

    def test_claude(self):
        r, seen = Runner(CLAUDE), []
        client = ClaudeClient(runner=r, mcp_servers={"metaagentic": {"type": "http", "url": "u"}},
                              on_tool_call=seen.append)
        self.assertEqual(client.run("hi"), "J'ai ajouté ask.")
        self.assertEqual(r.argv[-3:], ["--output-format", "stream-json", "--verbose"])
        self.assertEqual([str(c) for c in seen],
                         ["add_step (MCP metaagentic)", "Read (built-in) failed: denied"])

    def test_plain_output_still_works(self):
        seen = []
        client = ClaudeClient(runner=Runner("plain"), on_tool_call=seen.append)
        self.assertEqual(client.run("hi"), "plain")
        self.assertEqual(seen, [])

    def test_error_reported_on_stdout(self):
        out = lines({"type": "result", "is_error": True, "result": "Not signed in"})
        client = ClaudeClient(runner=lambda argv, input=None, timeout=None:
                              subprocess.CompletedProcess(argv, 1, out, ""),
                              on_tool_call=lambda c: None)
        with self.assertRaisesRegex(ClientError, "exit code 1: Not signed in"):
            client.complete("hi")

    def test_cursor(self):
        r, seen = Runner(CURSOR), []
        out = CursorClient(runner=r, on_tool_call=seen.append).run("hi")
        self.assertEqual(out, "Fait.")
        self.assertEqual(r.argv[r.argv.index("--output-format") + 1], "stream-json")
        self.assertEqual([c.server for c in seen], ["metaagentic", None])

    def test_grok(self):
        seen, argvs = [], []

        def run(argv, input=None, timeout=None):
            argvs.append(list(argv))
            return subprocess.CompletedProcess(argv, 0, CLAUDE, "")
        out = GrokClient(runner=run, on_tool_call=seen.append).run("hi")
        self.assertEqual(out, "J'ai ajouté ask.")
        argv = argvs[0]
        self.assertEqual(argv.count("--output-format"), 1)
        self.assertEqual(argv[argv.index("--output-format") + 1], "streaming-messages-json")
        self.assertEqual(len(seen), 2)


if __name__ == "__main__":
    unittest.main()
