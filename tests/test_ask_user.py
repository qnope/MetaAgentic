"""`ask_user`: scripts asking the user questions while they run (metaagentic/ask_user.py)."""
import json
import os
import base64
import socket
import threading
import urllib.error
import urllib.request
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from metaagentic import ask_user as au
from metaagentic.agent import Agent
from metaagentic.clients import Client
from metaagentic.clients.claude import ClaudeClient
from metaagentic.ask_browser import ask_in_browser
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

    def test_files_dragged_and_dropped(self):
        spaced = self.tmp / "ma maquette.png"
        spaced.write_bytes(b"x")
        escaped = str(spaced).replace(" ", "\\ ")
        cases = {
            f"{escaped} ": [str(spaced)],                        # macOS Terminal, iTerm
            f"'{spaced}' '{self.notes}' ": [str(spaced), str(self.notes)],  # GNOME
            self.image.as_uri(): [str(self.image)],             # file:// URI
            f"@'{spaced}'": [str(spaced)],                      # @ then dropped
        }
        if sys.platform == "win32":
            cases = {f'"{spaced}" {self.image}': [str(spaced), str(self.image)]}
        for line, files in cases.items():
            with self.subTest(line=line):
                ask, _ = replies('"""', "Regarde :", line, '"""')
                self.assertEqual(au.read_answer(ask, "?"), ("Regarde :", files))
        # Plain text is never taken for a file: relative paths, missing files.
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.tmp)
        for line in ("notes.md", f"{self.image} et la suite", str(self.tmp / "nope.png")):
            with self.subTest(line=line):
                self.assertEqual(au.read_answer(replies(line)[0], "?"), (line, []))

    def test_pasted_image(self):
        ask, asked = replies('"""', "Le bug :", "@clipboard", '"""', "@clipboard")
        pasted = iter([None, str(self.image)])
        step = ScriptStep("s", "print(json.dumps(ask_user('Capture ?').to_dict()))", ask=ask)
        step.asker = Asker(ask, paste=lambda: next(pasted))
        self.assertEqual(step.run({}), {"output": "", "files": [str(self.image)]})
        self.assertTrue(asked[4].startswith("no image in the clipboard"))  # asked again

    def test_clipboard_image_per_platform(self):
        def fake_run(command, env, **kw):
            calls.append(command[0])
            if command[0] in ("osascript", "powershell"):  # they write the file themselves
                Path(env["METAAGENTIC_CLIPBOARD_FILE"]).write_bytes(b"\x89PNG")
                return subprocess.CompletedProcess(command, 0, b"", b"")
            if command[0] == "xclip":
                raise FileNotFoundError(command[0])
            return subprocess.CompletedProcess(command, 0, b"\x89PNG-wl", b"")
        for platform, tool, data in (("darwin", "osascript", b"\x89PNG"),
                                     ("win32", "powershell", b"\x89PNG"),
                                     ("linux", "wl-paste", b"\x89PNG-wl")):
            calls = []
            with self.subTest(platform=platform), \
                    mock.patch.object(au.sys, "platform", platform), \
                    mock.patch.dict(os.environ, {"WAYLAND_DISPLAY": ""}):
                path = au.clipboard_image(fake_run)
                self.addCleanup(os.unlink, path)
                self.assertTrue(path.endswith(".png"))
                self.assertEqual(Path(path).read_bytes(), data)
                self.assertEqual(calls[-1], tool)
        empty = lambda command, **kw: subprocess.CompletedProcess(command, 1, b"", b"")
        folder = Path(tempfile.gettempdir()) / "metaagentic-clipboard"
        before = set(folder.iterdir())
        with mock.patch.object(au.sys, "platform", "darwin"):
            self.assertIsNone(au.clipboard_image(empty))
        self.assertEqual(set(folder.iterdir()), before)  # no file left behind

    def test_windows_dropped_paths(self):
        with mock.patch.object(au.sys, "platform", "win32"), \
                mock.patch.object(au.os.path, "isfile", return_value=True), \
                mock.patch.object(au.os.path, "isabs", return_value=True), \
                mock.patch.object(au.os.path, "abspath", side_effect=lambda p: p):
            self.assertEqual(au.dropped_paths('"C:\\Mes images\\a.png" C:\\b.png'),
                             ["C:\\Mes images\\a.png", "C:\\b.png"])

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


    def test_ask_user_terminal_ignores_the_browser_mode(self):
        ask, asked = replies('"""', "deux", "lignes", f"@{self.image}", "@clipboard", '"""')
        step = ScriptStep("s", "a = ask_user_terminal('Bug?')\n"
                               "print(json.dumps(a.to_dict()))", ask=ask)
        step.asker.mode = "browser"
        step.asker._ask_in_browser = self.fail  # the page must not be used
        step.asker._paste_clipboard_image = lambda: str(self.notes)
        self.assertEqual(step.run({}), {"output": "deux\nlignes",
                                        "files": [str(self.image), str(self.notes)]})
        self.assertTrue(asked[0].startswith("Bug?\n" + ASK_HELP))

    def test_ask_user_terminal_from_the_command_line(self):
        ask, asked = replies("dans le terminal")
        step = ScriptStep("s", "import subprocess\n"
                               "r = subprocess.run([os.environ['METAAGENTIC_PYTHON'], '-m',"
                               " 'metaagentic.ask_user', 'Name?', '--terminal'],"
                               " capture_output=True, text=True, encoding='utf-8')\n"
                               "print(r.stdout)", ask=ask)
        step.asker.mode = "browser"
        step.asker._ask_in_browser = self.fail
        self.assertEqual(step.run({}), {"output": "dans le terminal", "files": []})

class FilesGoToTheNextPromptTest(unittest.TestCase):
    """The files of an answer are listed where it is referenced and given to the harness."""
    ANSWER = {"output": "Voici", "files": ["/maquettes/a.png", "/notes/b.md"]}

    def test_rendered_with_its_files(self):
        self.assertEqual(template.render("{{review}}", {"review": self.ANSWER})[0],
                         "Voici\n\nAttached files (open and look at each one before answering):\n- /maquettes/a.png\n- /notes/b.md")
        self.assertEqual(template.to_text({"output": "", "files": ["/a.png"]}),
                         "Attached files (open and look at each one before answering):\n- /a.png")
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
        self.assertEqual(calls, [("Review: Voici\n\nAttached files (open and look at each one before answering):\n- /maquettes/a.png\n"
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


#: Talks to the local page directly, whatever proxy the environment configures.
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class BrowserTest(unittest.TestCase):
    """`ask_browser.py`: the question in a browser page (driven here by urllib)."""

    def answer_with(self, payload, shown=(), checks=None):
        def opener(url):
            def run():
                try:  # a failed check must not leave the question waiting
                    page = LOCAL.open(url).read().decode("utf-8")
                    if checks:
                        checks(url, page)
                except Exception as e:
                    errors.append(e)
                req = urllib.request.Request(url + "answer", json.dumps(payload).encode(),
                                             {"Content-Type": "application/json"})
                LOCAL.open(req).read()
            threading.Thread(target=run, daemon=True).start()
        errors = []
        out = ask_in_browser("Une capture <b>?</b>", list(shown), opener=opener,
                             announce=lambda line: None)
        if errors:
            raise errors[0]
        return out

    def test_text_and_uploaded_files(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        shown = Path(tmp.name) / "avant.png"
        shown.write_bytes(b"PNG-avant")
        seen = {}

        def checks(url, page):
            seen["page"] = page
            seen["file"] = LOCAL.open(url + "file/0").read()
            with self.assertRaises(urllib.error.HTTPError):
                LOCAL.open(url.rsplit("/", 2)[0] + "/wrong-token/")
        files = [{"name": "capture.png", "data": base64.b64encode(b"PNG1").decode()},
                 {"name": "capture.png", "data": base64.b64encode(b"PNG2").decode()},
                 {"name": "../../etc/x:y.txt", "data": base64.b64encode(b"t").decode()}]
        text, paths = self.answer_with({"text": "Voilà\nle bug", "files": files}, [shown], checks)
        self.assertEqual(text, "Voilà\nle bug")
        self.assertEqual([os.path.basename(p) for p in paths],
                         ["capture.png", "capture-2.png", "x_y.txt"])
        self.assertEqual([Path(p).read_bytes() for p in paths], [b"PNG1", b"PNG2", b"t"])
        self.assertEqual(len({os.path.dirname(p) for p in paths}), 1)
        self.assertIn("Une capture &lt;b&gt;?&lt;/b&gt;", seen["page"])  # escaped
        self.assertIn('"image": true', seen["page"])
        self.assertEqual(seen["file"], b"PNG-avant")

    def test_mode_and_terminal_switch(self):
        calls = []

        def browser(question, files):
            calls.append((question, files))
            return "depuis la page", ["/tmp/a.png"]
        ask, asked = replies("@browser")
        asker = Asker(ask, browser=browser)
        self.assertEqual(asker.ask("Q?", ["/x.png"]), Answer("depuis la page", [Path("/tmp/a.png")]))
        self.assertEqual(calls, [("Q?", ["/x.png"])])
        ask, asked = replies()
        with mock.patch.dict(os.environ, {au.ASK_MODE_ENV: "browser"}):
            self.assertEqual(Asker(ask, browser=browser).ask("R?").text, "depuis la page")
        self.assertEqual(asked, [])  # nothing asked in the terminal
        with self.assertRaisesRegex(ValueError, "unknown ask mode"):
            Asker(ask, mode="window").ask("?")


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
                    mock.patch("subprocess.Popen") as popen:
                au.open_file("/x.png")
                self.assertEqual(popen.call_args.args[0], [command, "/x.png"])
        with mock.patch.object(au.sys, "platform", "win32"), \
                mock.patch.object(au.os, "startfile", create=True) as startfile:
            au.open_file("C:\\x.png")
        startfile.assert_called_once_with("C:\\x.png")


if __name__ == "__main__":
    unittest.main()
