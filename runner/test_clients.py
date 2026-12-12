import contextlib
import io
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import clients  # noqa: E402


def value_after(command, flag):
    return command[command.index(flag) + 1]


class ClaudeClientTest(unittest.TestCase):
    def test_model_and_effort(self):
        command = clients.ClaudeClient("claude-sonnet-5-5", "high").build_command([], None)
        self.assertEqual(command[:2], ["claude", "-p"])
        self.assertEqual(value_after(command, "--model"), "claude-sonnet-5-5")
        self.assertEqual(value_after(command, "--effort"), "high")

    def test_effort_falls_back_to_workflow_effort(self):
        command = clients.ClaudeClient("m", "", default_effort="medium").build_command([], None)
        self.assertEqual(value_after(command, "--effort"), "medium")

    def test_no_effort_anywhere(self):
        command = clients.ClaudeClient("m", "").build_command([], None)
        self.assertNotIn("--effort", command)

    def test_minimal_effort_is_low(self):
        command = clients.ClaudeClient("m", "minimal").build_command([], None)
        self.assertEqual(value_after(command, "--effort"), "low")
        command = clients.ClaudeClient("m", "", default_effort="minimal").build_command([], None)
        self.assertEqual(value_after(command, "--effort"), "low")

    def test_inherit_or_empty_model_uses_default(self):
        for model in ("inherit", ""):
            command = clients.ClaudeClient(model, "", default_model="claude-opus-4").build_command([], None)
            self.assertEqual(value_after(command, "--model"), "claude-opus-4")

    def test_no_model_when_default_inherit(self):
        for default in ("inherit", ""):
            command = clients.ClaudeClient("inherit", "", default_model=default).build_command([], None)
            self.assertNotIn("--model", command)

    def test_tools_and_turns(self):
        command = clients.ClaudeClient("m", "").build_command(["Read", "Bash", "run_build", "run_x"], 10)
        self.assertEqual(value_after(command, "--tools"), "Read,Bash")
        self.assertEqual(value_after(command, "--max-turns"), "10")
        self.assertEqual(value_after(command, "--permission-mode"), "bypassPermissions")

    def test_json_schema(self):
        command = clients.ClaudeClient("m", "").build_command([], None, json_schema='{"type":"object"}')
        self.assertEqual(value_after(command, "--output-format"), "json")
        self.assertEqual(value_after(command, "--json-schema"), '{"type":"object"}')


class CursorClientTest(unittest.TestCase):
    def setUp(self):
        clients.CursorClient.warned = False

    def build(self, *args, **kwargs):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            client = clients.CursorClient(*args, **kwargs)
            command = client.build_command(["Read"], 5)
        return command, err.getvalue()

    def test_command_without_effort(self):
        command, _ = self.build("gpt-5", "high")
        self.assertEqual(command, ["cursor-agent", "-p", "--model", "gpt-5", "--output-format", "json"])

    def test_default_model_and_inherit(self):
        command, _ = self.build("inherit", "", default_model="auto")
        self.assertEqual(value_after(command, "--model"), "auto")
        command, _ = self.build("inherit", "")
        self.assertNotIn("--model", command)

    def test_warning_once(self):
        _, first = self.build("m", "high")
        _, second = self.build("m", "high")
        self.assertIn("Cursor does not take an effort", first)
        self.assertEqual(second, "")

    def test_prompt_asks_json_last_line(self):
        client = clients.CursorClient("m", "")
        prompt = client.prepare_prompt("Do it", '{"type":"object"}')
        self.assertTrue(prompt.startswith("Do it"))
        self.assertIn("last line", prompt)
        self.assertIn('{"type":"object"}', prompt)


class ClientFactoryTest(unittest.TestCase):
    def test_names(self):
        self.assertIsInstance(clients.create_client("claude", "m", "high"), clients.ClaudeClient)
        self.assertIsInstance(clients.create_client("cursor", "m", ""), clients.CursorClient)

    def test_unknown_name(self):
        with self.assertRaises(ValueError):
            clients.create_client("other", "m", "")


if __name__ == "__main__":
    unittest.main()
