"""`ask_user`: scripts asking the user questions while they run (metaagentic/ask_user.py)."""
import json
import os
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from metaagentic import ask_user as au
from metaagentic.agent import Agent
from metaagentic.clients import Client
from metaagentic.clients.claude import ClaudeClient
from metaagentic.ask_user import ASK_HELP, Answer, Asker, AskServer
from metaagentic.steps import AgenticStep, ScriptStep, StepError, template


def replies(*answers):
    """An `ask` function giving `answers` in order (then EOF), recording the prompts."""
    it, asked = iter(answers), []

    def ask(prompt):
        asked.append(prompt)
        try:
            return next(it)
        except StopIteration:
            raise EOFError from None
    return ask, asked


class AskUserScriptTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.image = self.tmp / "maquette.PNG"
        self.image.write_bytes(b"\x89PNG")
        self.notes = self.tmp / "notes.md"
        self.notes.write_text("# Notes é\n", encoding="utf-8")

    def test_text_answer(self):
        ask, asked = replies("yes", "no")
        step = ScriptStep("s", "a = ask_user('Approve?')\nb = ask_user('Sure?')\n"
                               "print(json.dumps({'a': a.to_dict(), 'b': str(b)}))", ask=ask)
        self.assertEqual(step.run({}), {"a": {"output": "yes", "files": []}, "b": "no"})
        self.assertEqual(asked, ["Approve?\n" + ASK_HELP + "\n> ", "Sure?\n> "])

    def test_text_and_files(self):
        ask, asked = replies('"""', "Voici la maquette", f"@{self.image}", "@@alice",
                             f"@ {self.notes}", '"""')
        step = ScriptStep("s", "a = ask_user('Design?')\n"
                               "print(json.dumps({**a.to_dict(),"
                               " 'images': [str(p) for p in a.images],"
                               " 'notes': a.files[1].read_text(encoding='utf-8')}))", ask=ask)
        out = step.run({})
        self.assertEqual(out["output"], "Voici la maquette\n@alice")
        self.assertEqual(out["files"], [str(self.image), str(self.notes)])
        self.assertEqual(out["images"], [str(self.image)])
        self.assertEqual(out["notes"], "# Notes é\n")
        self.assertEqual(asked[1:], ["... "] * 5)

    def test_missing_file_asks_again(self):
        ask, asked = replies("@" + str(self.tmp / "missing.png"), f"@{self.image}")
        step = ScriptStep("s", "print(json.dumps(ask_user('Image?').to_dict()))", ask=ask)
        self.assertEqual(step.run({}), {"output": "", "files": [str(self.image)]})
        self.assertTrue(asked[1].startswith("cannot read"))

    def test_files_shown_and_opened(self):
        opened = []
        ask, asked = replies("ok")
        step = ScriptStep("s", f"ask_user('Like it?', files=[{str(self.image)!r}], "
                               "open_files=True)", ask=ask)
        step.asker = Asker(ask, opener=opened.append)
        step.run({})
        self.assertEqual(opened, [str(self.image)])
        self.assertTrue(asked[0].startswith(f"Like it?\nFiles:\n  {self.image}\n"))

    def test_no_answer_fails_the_script(self):
        ask, _ = replies()
        step = ScriptStep("s", "ask_user('Anyone?')", ask=ask)
        with self.assertRaisesRegex(StepError, "no answer"):
            step.run({})

    def test_command_line_for_other_languages(self):
        # Through Python's subprocess, so that it runs the same on every OS.
        ask, asked = replies("from the CLI")
        step = ScriptStep("s", "import subprocess\n"
                               "r = subprocess.run([os.environ['METAAGENTIC_PYTHON'], '-m',"
                               " 'metaagentic.ask_user', 'Name?', '--file', 'x.txt'],"
                               " capture_output=True, text=True, encoding='utf-8')\n"
                               "print(r.stdout)", ask=ask)
        self.assertEqual(step.run({}), {"output": "from the CLI", "files": []})
        self.assertTrue(asked[0].startswith("Name?\nFiles:\n  "))


class FilesGoToTheNextPromptTest(unittest.TestCase):
    """The files of an answer are listed where it is referenced and given to the harness."""
    ANSWER = {"output": "Voici", "files": ["/maquettes/a.png", "/notes/b.md"]}

    def test_rendered_with_its_files(self):
        self.assertEqual(template.render("{{review}}", {"review": self.ANSWER})[0],
                         "Voici\n\nAttached files:\n- /maquettes/a.png\n- /notes/b.md")
        self.assertEqual(template.to_text({"output": "", "files": ["/a.png"]}),
                         "Attached files:\n- /a.png")
        self.assertEqual(template.to_text({"output": "t", "files": []}), "t")

    def test_referenced_files(self):
        context = {"review": self.ANSWER, "history": {"q": [{"output": "x", "files": ["/c"]},
                                                           self.ANSWER]}}
        self.assertEqual(template.referenced_files("{{review}} {{missing?}}", context),
                         self.ANSWER["files"])
        self.assertEqual(template.referenced_files("{{history.q}}", context),
                         ["/c"] + self.ANSWER["files"])
        self.assertEqual(template.referenced_files("{{review.output}}", context), [])

    def test_agentic_step_gives_them_to_the_client(self):
        calls = []

        class Recorder(Client):
            name = "recorder"

            def complete(self, prompt, system_prompt=None, model=None, effort=None,
                         json_schema=None, files=()):
                calls.append((prompt, list(files)))
                return "done"
        step = AgenticStep("a", Agent("a", "", Recorder()), "Review: {{review}}")
        step.run({}, {"review": self.ANSWER})
        self.assertEqual(calls, [("Review: Voici\n\nAttached files:\n- /maquettes/a.png\n"
                                  "- /notes/b.md", self.ANSWER["files"])])
        AgenticStep("b", Agent("b", "", Recorder()), "Without reference").run(self.ANSWER)
        self.assertEqual(calls[1][1], self.ANSWER["files"])

    def test_claude_may_read_their_folders(self):
        seen = []

        def runner(argv, input, timeout):
            seen.append(argv)
            return subprocess.CompletedProcess(argv, 0, "ok", "")
        files = [os.path.abspath(p) for p in ("m/a.png", "m/b.png", "n/c.md")]
        ClaudeClient(runner=runner).run("hi", files=files)
        argv = seen[0]
        dirs = [argv[i + 1] for i, a in enumerate(argv) if a == "--add-dir"]
        self.assertEqual(dirs, [os.path.abspath("m"), os.path.abspath("n")])
        ClaudeClient(runner=runner).run("hi")
        self.assertNotIn("--add-dir", seen[1])


class AskServerTest(unittest.TestCase):
    def test_rejects_a_wrong_token(self):
        ask, asked = replies("secret")
        with AskServer(Asker(ask)) as server:
            host, port = server.env[au.ASK_ENV].rsplit(":", 1)
            with socket.create_connection((host, int(port))) as conn:
                conn.sendall(json.dumps({"token": "nope", "question": "?"}).encode() + b"\n")
                reply = json.loads(conn.makefile("r").readline())
        self.assertIn("bad token", reply["error"])
        self.assertEqual(asked, [])


class AskUserOutsideAStepTest(unittest.TestCase):
    def test_asks_on_the_terminal(self):
        env = {k: v for k, v in os.environ.items() if k != au.ASK_ENV}
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch("builtins.input", return_value="hi") as fake:
            self.assertEqual(au.ask_user("Hello?"), Answer("hi"))
        fake.assert_called_once_with("Hello?\n" + ASK_HELP + "\n> ")

    def test_answer(self):
        a = Answer.from_dict({"output": "t", "files": ["/a.jpg", "/b.txt"]})
        self.assertEqual(a.images, [Path("/a.jpg")])
        self.assertEqual(str(a), "t")
        self.assertFalse(Answer())
        self.assertEqual(Answer.from_dict(a.to_dict()), a)

    def test_open_file_per_platform(self):
        for platform, command in (("darwin", "open"), ("linux", "xdg-open")):
            with self.subTest(platform=platform), \
                    mock.patch.object(au.sys, "platform", platform), \
                    mock.patch.object(au.subprocess, "Popen") as popen:
                au.open_file("/x.png")
                self.assertEqual(popen.call_args.args[0], [command, "/x.png"])
        with mock.patch.object(au.sys, "platform", "win32"), \
                mock.patch.object(au.os, "startfile", create=True) as startfile:
            au.open_file("C:\\x.png")
        startfile.assert_called_once_with("C:\\x.png")


if __name__ == "__main__":
    unittest.main()
