import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from metaagentic.clients.cli import run_command, resolve_command
from metaagentic.clients import (ClaudeClient, Client, ClientError, CursorClient, GrokClient,
                                 available_clients, create_client, register_client)


# Arguments asking each harness for its JSON events (answer, tool calls, usage).
CLAUDE_JSON = ClaudeClient.trace_args
CURSOR_JSON = CursorClient.trace_args


class FakeRunner:
    def __init__(self, stdout="  answer\n", returncode=0, stderr="", exc=None):
        self.result = subprocess.CompletedProcess([], returncode, stdout, stderr)
        self.exc = exc
        self.calls = []

    def __call__(self, argv, input=None, timeout=None):
        self.calls.append((argv, input, timeout))
        if self.exc:
            raise self.exc
        return self.result


class ClaudeClientTest(unittest.TestCase):
    def test_run(self):
        r = FakeRunner()
        out = ClaudeClient(model="opus", runner=r).run("hi", "be brief")
        self.assertEqual(out, "answer")
        argv, stdin, _ = r.calls[0]
        self.assertEqual(argv, ["claude", "-p", "--model", "opus",
                                "--append-system-prompt", "be brief", *CLAUDE_JSON])
        self.assertEqual(stdin, "hi")

    def test_effort(self):
        r = FakeRunner()
        ClaudeClient(model="opus", effort="high", runner=r).run("hi", "sys")
        self.assertEqual(r.calls[0][0], ["claude", "-p", "--model", "opus",
                                         "--effort", "high",
                                         "--append-system-prompt", "sys", *CLAUDE_JSON])

    def test_per_call_overrides_defaults(self):
        r = FakeRunner()
        ClaudeClient(model="opus", effort="low", runner=r).run(
            "hi", model="sonnet", effort="max")
        self.assertEqual(r.calls[0][0],
                         ["claude", "-p", "--model", "sonnet", "--effort", "max", *CLAUDE_JSON])

    def test_invalid_per_call_effort(self):
        with self.assertRaisesRegex(ValueError, "invalid effort"):
            ClaudeClient(runner=FakeRunner()).run("hi", effort="turbo")

    def test_invalid_effort(self):
        with self.assertRaisesRegex(ValueError, "invalid effort"):
            ClaudeClient(effort="turbo")

    def test_no_system_prompt(self):
        r = FakeRunner()
        ClaudeClient(runner=r).run("hi")
        self.assertEqual(r.calls[0][0], ["claude", "-p", *CLAUDE_JSON])

    def test_failure(self):
        with self.assertRaisesRegex(ClientError, "exit code 2: boom"):
            ClaudeClient(runner=FakeRunner(returncode=2, stderr="boom")).run("x")

    def test_missing_executable(self):
        with self.assertRaisesRegex(ClientError, "not found"):
            ClaudeClient(runner=FakeRunner(exc=FileNotFoundError())).run("x")

    def test_timeout(self):
        exc = subprocess.TimeoutExpired("claude", 1)
        with self.assertRaisesRegex(ClientError, "timed out"):
            ClaudeClient(timeout=1, runner=FakeRunner(exc=exc)).run("x")


class CursorClientTest(unittest.TestCase):
    def test_system_prompt_prepended(self):
        r = FakeRunner()
        CursorClient(runner=r).run("hi", "sys")
        self.assertEqual(r.calls[0][0], ["cursor-agent", "-p", "--trust", *CURSOR_JSON])
        self.assertEqual(r.calls[0][1], "sys\n\nhi")


LISTING = ("Available models\n\nauto - Auto\nclaude-opus-5-5-low\nclaude-opus-5-5-high\n"
           "claude-opus-5-5-max\ngpt-5.5-none\ngpt-5.5-high\ngpt-5.5-high-fast\n"
           "gpt-5.5-extra-high\nclaude-sonnet-5-thinking-high\ngemini-3.1-pro\n")


class ListingRunner(FakeRunner):
    """`--list-models` prints LISTING (`listing` None: the CLI fails), other calls answer."""
    def __init__(self, listing=LISTING):
        super().__init__()
        self.listing = listing

    def __call__(self, argv, input=None, timeout=None):
        if "--list-models" in argv:
            self.calls.append((argv, input, timeout))
            ok = self.listing is not None
            return subprocess.CompletedProcess(argv, 0 if ok else 1, self.listing or "", "")
        return super().__call__(argv, input, timeout)


class CursorEffortTest(unittest.TestCase):
    def run_argv(self, runner=None, **kw):
        r = runner or ListingRunner()
        effort = kw.pop("call_effort", None)
        CursorClient(runner=r, **kw).run("hi", effort=effort)
        argv = [argv for argv, *_ in r.calls if "--list-models" not in argv][0]
        # The JSON output arguments come last: what is checked is the model before them.
        self.assertEqual(argv[-len(CURSOR_JSON):], CURSOR_JSON)
        return argv[:-len(CURSOR_JSON)]

    def test_effort_selects_the_listed_variant(self):
        # Cursor lists one model per effort: `<model>-<effort>`, not `model[effort]`.
        self.assertEqual(self.run_argv(model="claude-opus-5-5", effort="high"),
                         ["cursor-agent", "-p", "--trust", "--model", "claude-opus-5-5-high"])
        self.assertEqual(self.run_argv(model="claude-sonnet-5-thinking", effort="high")[-1],
                         "claude-sonnet-5-thinking-high")

    def test_xhigh_found_as_extra_high(self):
        self.assertEqual(self.run_argv(model="gpt-5.5", effort="xhigh")[-1], "gpt-5.5-extra-high")

    def test_per_call_override(self):
        self.assertEqual(self.run_argv(model="gpt-5.5", call_effort="none")[-1], "gpt-5.5-none")

    def test_unavailable_effort_is_refused_with_the_available_ones(self):
        with self.assertRaisesRegex(ValueError, r"no 'medium' effort \(available: low, high, max\)"):
            self.run_argv(model="claude-opus-5-5", effort="medium")
        with self.assertRaisesRegex(ValueError, "no effort variants"):
            self.run_argv(model="gemini-3.1-pro", effort="high")

    def test_listing_unavailable_falls_back_to_the_usual_naming(self):
        self.assertEqual(self.run_argv(ListingRunner(None), model="gpt-6", effort="low")[-1],
                         "gpt-6-low")

    def test_listing_read_once_per_client(self):
        r = ListingRunner()
        client = CursorClient(model="claude-opus-5-5", effort="low", runner=r)
        client.run("a")
        client.run("b")
        self.assertEqual(sum("--list-models" in argv for argv, *_ in r.calls), 1)

    def test_model_efforts(self):
        from metaagentic.clients.cli import parse_model_list
        self.assertEqual(CursorClient.model_efforts(parse_model_list(LISTING)), {
            "claude-opus-5-5": ["low", "high", "max"], "gpt-5.5": ["none", "high", "xhigh"],
            "claude-sonnet-5-thinking": ["high"]})

    def test_effort_requires_model(self):
        with self.assertRaisesRegex(ValueError, "requires a `model`"):
            CursorClient(effort="high", runner=FakeRunner()).run("hi")


class GrokClientTest(unittest.TestCase):
    def runner(self, seen, stdout="ok"):
        def run(argv, input=None, timeout=None):
            argv = list(argv)
            seen["argv"], seen["input"] = argv, input
            seen["prompt"] = Path(argv[argv.index("--prompt-file") + 1]).read_text(encoding="utf-8")
            if "--cwd" in argv:
                ws = Path(argv[argv.index("--cwd") + 1])
                seen["config"] = (ws / ".grok" / "config.toml").read_text(encoding="utf-8")
            seen["tmp"] = Path(argv[argv.index("--prompt-file") + 1]).parent
            return subprocess.CompletedProcess(argv, 0, stdout, "")
        return run

    def test_command(self):
        seen = {}
        out = GrokClient(model="grok-build", effort="high", runner=self.runner(seen)).run("hi", "sys")
        self.assertEqual(out, "ok")
        argv = seen["argv"]
        self.assertEqual(argv[0], "grok")
        self.assertEqual(argv[argv.index("--model") + 1], "grok-build")
        self.assertEqual(argv[argv.index("--effort") + 1], "high")
        self.assertEqual(argv[argv.index("--rules") + 1], "sys")
        self.assertEqual(argv[-2:], ["--output-format", "streaming-messages-json"])
        self.assertEqual(seen["prompt"], "hi")
        self.assertIsNone(seen["input"])
        self.assertNotIn("--cwd", argv)
        self.assertFalse(seen["tmp"].exists())  # removed after the call

    def test_schema_appended_to_prompt(self):
        seen = {}
        GrokClient(runner=self.runner(seen, '{"a": 1}')).run(
            "hi", json_schema={"type": "object"})
        self.assertIn('"type": "object"', seen["prompt"])

    def test_invalid_effort(self):
        with self.assertRaisesRegex(ValueError, "invalid effort"):
            GrokClient(effort="huge")

    def test_auto_edit(self):
        seen = {}
        GrokClient(flags=["auto-edit"], runner=self.runner(seen)).run("hi")
        self.assertEqual(seen["argv"][-6:-2], ["--allow", "Edit", "--allow", "Write"])

    def test_mcp_servers_through_a_temporary_workspace(self):
        seen = {}
        servers = {"tools": {"command": "py", "args": ["-m", "srv"], "env": {"K": "v\"q"}},
                   "web": {"type": "http", "url": "http://127.0.0.1:9/mcp"}}
        GrokClient(mcp_servers=servers, runner=self.runner(seen)).run("hi")
        self.assertIn("MCPTool", seen["argv"])
        try:
            import tomllib
        except ImportError:  # Python 3.10
            return
        self.assertEqual(tomllib.loads(seen["config"]), {"mcp_servers": {
            "tools": {"command": "py", "args": ["-m", "srv"], "env": {"K": 'v"q'}},
            "web": {"url": "http://127.0.0.1:9/mcp"}}})

    def test_list_models(self):
        out = "grok-build - Grok Build (default)\ngrok-4\n"
        r = lambda argv, input=None, timeout=None: subprocess.CompletedProcess(argv, 0, out, "")
        self.assertEqual(GrokClient(runner=r).list_models(), ["grok-build", "grok-4"])
        self.assertEqual(GrokClient(executable="/nonexistent/grok").list_models(), [])


class DefaultRunnerEncodingTest(unittest.TestCase):
    """Harnesses speak UTF-8 whatever the OS locale (cp1252 on Windows garbled accents)."""

    def test_utf8_both_ways(self):
        # The child echoes stdin's raw bytes, then writes UTF-8 bytes itself.
        code = ("import sys; data = sys.stdin.buffer.read(); "
                "sys.stdout.buffer.write(data + ' t\\u2019aider \\xe0 r\\xe9pondre'.encode('utf-8'))")
        proc = run_command([sys.executable, "-c", code], input="Café — é", timeout=30)
        self.assertEqual(proc.stdout, "Café — é t’aider à répondre")

    def test_explicit_encoding(self):
        with mock.patch("metaagentic.clients.cli.subprocess.run") as run:
            run_command(["claude", "-p"], input="é")
        kwargs = run.call_args.kwargs
        self.assertEqual(kwargs["encoding"], "utf-8")
        self.assertEqual(kwargs["errors"], "replace")

    def test_invalid_bytes_do_not_crash(self):
        code = "import sys; sys.stdout.buffer.write(b'ok \\xff')"
        proc = run_command([sys.executable, "-c", code], timeout=30)
        self.assertEqual(proc.stdout, "ok \ufffd")


class ResolveCommandTest(unittest.TestCase):
    def test_cmd_wrapper_found_on_path(self):
        which = {"cursor-agent": r"C:\Users\a\AppData\cursor-agent.CMD"}.get
        self.assertEqual(resolve_command(["cursor-agent", "-p", "--model", "gpt-5[high]"], which),
                         [r"C:\Users\a\AppData\cursor-agent.CMD", "-p", "--model", "gpt-5[high]"])

    def test_exe_found_on_path(self):
        which = {"claude": "/usr/bin/claude"}.get
        self.assertEqual(resolve_command(["claude", "-p", "a\nb"], which),
                         ["/usr/bin/claude", "-p", "a\nb"])

    def test_missing_left_to_subprocess(self):
        self.assertEqual(resolve_command(["nope", "-p"], lambda name: None), ["nope", "-p"])

    def test_batch_file_refuses_unsafe_arguments(self):
        which = {"claude": r"C:\npm\claude.cmd"}.get
        for arg in ("line 1\nline 2", 'say "hi"', "100%", "a&b"):
            with self.assertRaisesRegex(ClientError, "batch file"):
                resolve_command(["claude", "--append-system-prompt", arg], which)


    @unittest.skipUnless(sys.platform == "win32", "Windows batch wrappers")
    def test_runs_a_cmd_wrapper_on_windows(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "fake-agent.cmd").write_text("@echo off\r\necho ran %*\r\n")
            path = tmp + os.pathsep + os.environ.get("PATH", "")
            with mock.patch.dict(os.environ, {"PATH": path}):
                out = CursorClient(executable="fake-agent", model="gpt-5").run("hi")
        # The wrapper prints plain text, not JSON events: its output is the answer as is.
        self.assertEqual(out, "ran -p --trust --model gpt-5 " + " ".join(CURSOR_JSON))


class RegistryTest(unittest.TestCase):
    def test_builtins(self):
        self.assertIn("claude", available_clients())
        self.assertIsInstance(create_client("cursor"), CursorClient)
        self.assertIsInstance(create_client("grok"), GrokClient)

    def test_unknown(self):
        with self.assertRaisesRegex(ValueError, "unknown client"):
            create_client("nope")

    def test_plugin_registration(self):
        @register_client
        class Echo(Client):
            name = "echo-test"
            def complete(self, prompt, system_prompt=None, model=None, effort=None, json_schema=None):
                return prompt
        self.assertEqual(create_client("echo-test").run("a"), "a")

    def test_nameless_rejected(self):
        class Bad(Client):
            def complete(self, prompt, system_prompt=None, model=None, effort=None, json_schema=None):
                return ""
        with self.assertRaises(ValueError):
            register_client(Bad)


if __name__ == "__main__":
    unittest.main()


class FlagsTest(unittest.TestCase):
    def test_claude_auto_edit(self):
        r = FakeRunner()
        ClaudeClient(flags=["auto-edit"], runner=r).run("hi")
        self.assertEqual(r.calls[0][0], ["claude", "-p", "--permission-mode", "acceptEdits",
                                         *CLAUDE_JSON])

    def test_cursor_auto_edit(self):
        r = FakeRunner()
        CursorClient(flags=["auto-edit"], runner=r).run("hi")
        self.assertEqual(r.calls[0][0], ["cursor-agent", "-p", "--trust", "--force",
                                         *CURSOR_JSON])

    def test_unknown_flag(self):
        for cls in (ClaudeClient, CursorClient):
            with self.assertRaisesRegex(ValueError, "unknown flags"):
                cls(flags=["nope"])


class McpServersTest(unittest.TestCase):
    def test_claude_mcp_config_and_allowed_tools(self):
        r = FakeRunner()
        servers = {"tools": {"command": "python", "args": ["-m", "srv"]}}
        ClaudeClient(mcp_servers=servers, runner=r).run("hi")
        argv = r.calls[0][0]
        i = argv.index("--mcp-config")
        self.assertEqual(json.loads(argv[i + 1]), {"mcpServers": servers})
        self.assertEqual(argv[argv.index("--allowedTools") + 1], "mcp__tools")

    def test_cursor_mcp_servers_through_a_temporary_workspace(self):
        seen = {}

        def runner(argv, input=None, timeout=None):
            ws = argv[argv.index("--workspace") + 1]
            seen["config"] = json.loads((Path(ws) / ".cursor" / "mcp.json").read_text())
            seen["cli"] = json.loads((Path(ws) / ".cursor" / "cli.json").read_text())
            seen["argv"], seen["ws"] = argv, ws
            return subprocess.CompletedProcess(argv, 0, "ok", "")
        servers = {"tools": {"command": "x", "args": ["y"]},
                   "web": {"type": "http", "url": "http://127.0.0.1:9/mcp"}}
        self.assertEqual(CursorClient(mcp_servers=servers, runner=runner).run("hi"), "ok")
        self.assertEqual(seen["config"], {"mcpServers": {
            "tools": {"command": "x", "args": ["y"]}, "web": {"url": "http://127.0.0.1:9/mcp"}}})
        self.assertIn("--approve-mcps", seen["argv"])
        self.assertIn("--trust", seen["argv"])
        # Print mode rejects tool calls needing approval and Enterprise accounts ignore the
        # local allowlist: --force, with the shell and writes denied.
        self.assertEqual(seen["cli"]["permissions"], {
            "allow": ["Mcp(tools:*)", "Mcp(web:*)"], "deny": ["Shell(*)", "Write(**)"]})
        self.assertEqual(seen["argv"].count("--force"), 1)
        self.assertFalse(Path(seen["ws"]).exists())  # removed after the call

    def test_cursor_mcp_with_auto_edit_denies_nothing(self):
        seen = {}

        def runner(argv, input=None, timeout=None):
            ws = argv[argv.index("--workspace") + 1]
            seen["cli"] = json.loads((Path(ws) / ".cursor" / "cli.json").read_text())
            seen["argv"] = argv
            return subprocess.CompletedProcess(argv, 0, "ok", "")
        CursorClient(mcp_servers={"t": {"command": "x"}}, flags=["auto-edit"], runner=runner).run("hi")
        self.assertEqual(seen["cli"]["permissions"]["deny"], [])
        self.assertEqual(seen["argv"].count("--force"), 1)

    def test_cursor_list_models(self):
        out = "\x1b[1mAvailable models\x1b[0m\n\nauto - Auto\ngpt-5 - GPT-5 (default)\nsonnet-4.5\n"
        r = lambda argv, input=None, timeout=None: subprocess.CompletedProcess(argv, 0, out, "")
        self.assertEqual(CursorClient(runner=r).list_models(), ["auto", "gpt-5", "sonnet-4.5"])
        missing = CursorClient(executable="/nonexistent/cursor-agent")
        self.assertEqual(missing.list_models(), [])
