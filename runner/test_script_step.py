import json
import os
import shutil
import tempfile
import unittest

from script_step import ScriptError, run_script

HAS_PWSH = shutil.which("pwsh") is not None


class ScriptStepTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name
        self.shown = []

    def step(self, script, language="bash", events=("0", "1", "2"), inputs=(), outputs=()):
        return {
            "id": "build",
            "name": "Build",
            "language": language,
            "script": script,
            "inputs": [{"name": name} for name in inputs],
            "outputs": list(outputs),
            "transitions": [{"event": event} for event in events],
        }

    def run_step(self, step, inputs=None, item=None, run="run-1"):
        return run_script(step, inputs or {}, run, self.folder, item=item, output_fn=self.shown.append)

    def text(self, outputs=()):
        return [{"name": name, "kind": "value", "type": "text"} for name in outputs]

    def test_exit_code_is_event(self):
        for code in (0, 1, 2):
            with self.subTest(code=code):
                self.assertEqual(self.run_step(self.step(f"exit {code}")).event, str(code))

    def test_unknown_exit_code_fails_naming_step_and_code(self):
        with self.assertRaises(ScriptError) as error:
            self.run_step(self.step("exit 7"))
        self.assertIn("build", str(error.exception))
        self.assertIn("7", str(error.exception))

    def test_markers_are_quoted_values(self):
        step = self.step(
            'printf "%s|%s|%s|%s|%s|%s" {{text}} {{data}} {{items}} {{file}} {{run}} {{item}} > out.txt',
            inputs=("text", "data", "items", "file"),
        )
        inputs = {"text": "hello world; echo x", "data": {"a": [1, 2]}, "items": [{"id": "1"}], "file": "/tmp/a b.md"}
        self.run_step(step, inputs, item={"id": "it-3", "x": 1})
        with open(os.path.join(self.folder, "out.txt")) as file:
            parts = file.read().split("|")
        self.assertEqual(parts[0], "hello world; echo x")
        self.assertEqual(json.loads(parts[1]), {"a": [1, 2]})
        self.assertEqual(json.loads(parts[2]), [{"id": "1"}])
        self.assertEqual(parts[3:], ["/tmp/a b.md", "run-1", "it-3"])

    def test_item_text(self):
        self.run_step(self.step("printf %s {{item}} > out.txt"), item="apple")
        with open(os.path.join(self.folder, "out.txt")) as file:
            self.assertEqual(file.read(), "apple")

    def test_unknown_marker_fails_before_script_runs(self):
        with self.assertRaises(ScriptError) as error:
            self.run_step(self.step("touch ran.txt; echo {{nope}}"))
        self.assertIn("nope", str(error.exception))
        self.assertIn("build", str(error.exception))
        self.assertFalse(os.path.exists(os.path.join(self.folder, "ran.txt")))

    @unittest.skipUnless(HAS_PWSH, "pwsh is missing")
    def test_powershell_markers(self):
        step = self.step("Write-Output {{text}}", language="powershell", inputs=("text",))
        self.run_step(step, {"text": "it's here"})
        self.assertIn("[build] it's here", self.shown)

    def test_python_inputs_and_outputs(self):
        script = (
            "assert outputs == {}\n"
            "outputs['seen'] = inputs['name'] + '|' + inputs['run'] + '|' + str(inputs['item'])\n"
            "import agentic_project\n"
        )
        step = self.step(script, language="python", events=("0",), inputs=("name",), outputs=self.text(["seen"]))
        result = self.run_step(step, {"name": "n"}, item="i")
        self.assertEqual(result.outputs, {"seen": "n|run-1|i"})
        self.assertEqual(result.event, "0")

    def test_python_error_exit_code(self):
        result = self.run_step(self.step("raise SystemExit(2)", language="python"))
        self.assertEqual(result.event, "2")

    def test_bash_ma_outputs(self):
        script = 'echo \'{"answer": "yes", "n": [1]}\' > "$MA_OUTPUTS"'
        outputs = self.text(["answer"]) + [{"name": "n", "kind": "value", "type": "json"}]
        result = self.run_step(self.step(script, outputs=outputs))
        self.assertEqual(result.outputs, {"answer": "yes", "n": [1]})

    def test_missing_value_output_fails(self):
        with self.assertRaises(ScriptError) as error:
            self.run_step(self.step("true", outputs=self.text(["answer"])))
        self.assertIn("answer", str(error.exception))

    def test_missing_file_output_fails(self):
        outputs = [{"name": "report", "kind": "file", "path": "report.md"}]
        with self.assertRaises(ScriptError) as error:
            self.run_step(self.step("true", outputs=outputs))
        self.assertIn("report", str(error.exception))
        self.run_step(self.step("echo hi > report.md", outputs=outputs))

    def test_runs_in_working_folder_and_shows_prefixed_output(self):
        self.run_step(self.step("pwd; echo oops >&2"))
        self.assertIn(f"[build] {os.path.realpath(self.folder)}", self.shown)
        self.assertIn("[build] oops", self.shown)


if __name__ == "__main__":
    unittest.main()
