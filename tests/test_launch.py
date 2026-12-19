"""Running a workflow from the designer: the launcher, the API, and the questions of scripts
answered in the run window (`ask_designer.py`)."""

import base64
import json
import os
import signal
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from execute_workflow import INTERRUPTED_TEXT, main
from metaagentic import ask_designer, runs
from metaagentic.ask_user import DESIGNER_MODE, Asker
from metaagentic.ui.app import FileContent
from metaagentic.ui.launcher import RunLauncher
from metaagentic.ui.server import App, Store

SECONDS_TO_WAIT = 20


def script_workflow(script):
    return {
        "name": "demo",
        "steps": [
            {"id": "start", "kind": "initial", "transitions": ["next"]},
            {"id": "ask", "kind": "script", "script": script, "transitions": ["done"]},
            {"id": "end", "kind": "final"},
        ],
        "transitions": {"start": {"next": "ask"}, "ask": {"done": "end"}},
    }


ASKING_SCRIPT = (
    "answer = ask_user_terminal('Which color?')\n"
    "print(json.dumps({'color': answer.text, 'files': [str(f) for f in answer.files]}))")


def wait_for(condition, what):
    deadline = time.monotonic() + SECONDS_TO_WAIT
    while time.monotonic() < deadline:
        value = condition()
        if value:
            return value
        time.sleep(0.05)
    raise AssertionError(f"timed out waiting for {what}")


class AskDesignerTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.run_folder = temporary.name

    def ask_in_thread(self, files=()):
        answers = []

        def ask():
            answers.append(ask_designer.ask_in_designer("Name?", list(files), self.run_folder))

        thread = threading.Thread(target=ask)
        with redirect_stderr(StringIO()):
            thread.start()
            questions = wait_for(lambda: ask_designer.pending_questions(self.run_folder),
                                 "the question")
        return thread, answers, questions

    def test_question_is_answered_with_text_and_files(self):
        thread, answers, (question,) = self.ask_in_thread(files=["/tmp/shown.png"])
        self.assertEqual(question["question"], "Name?")
        self.assertEqual(question["files"], ["/tmp/shown.png"])
        uploaded = {"name": "shot.png", "data": base64.b64encode(b"PNG").decode()}
        ask_designer.answer_question(self.run_folder, question["id"], "Ada", [uploaded])
        thread.join(SECONDS_TO_WAIT)
        ((text, paths),) = answers
        self.assertEqual(text, "Ada")
        self.assertEqual(Path(paths[0]).name, "shot.png")
        self.assertEqual(Path(paths[0]).read_bytes(), b"PNG")
        self.assertEqual(ask_designer.pending_questions(self.run_folder), [])

    def test_a_question_is_answered_once(self):
        thread, answers, (question,) = self.ask_in_thread()
        ask_designer.answer_question(self.run_folder, question["id"], "one", [])
        thread.join(SECONDS_TO_WAIT)
        with self.assertRaises(ValueError):
            ask_designer.answer_question(self.run_folder, question["id"], "two", [])

    def test_unknown_or_invalid_question_ids_are_refused(self):
        with self.assertRaises(ValueError):
            ask_designer.answer_question(self.run_folder, "123-abc", "x", [])
        self.assertIsNone(ask_designer.load_question(self.run_folder, "../run"))

    def test_form_is_answered_in_the_designer(self):
        questions = [{"question": "Which database?", "choices": ["SQLite", "PostgreSQL"]},
                     {"question": "Who uses it?", "choices": []}]
        answers = []

        def ask():
            asker = Asker(input, mode=DESIGNER_MODE)
            with mock.patch.dict(os.environ, {ask_designer.QUESTIONS_ENV: self.run_folder}):
                answers.append(asker.ask_questions(questions, allow_stop=True))

        thread = threading.Thread(target=ask)
        with redirect_stderr(StringIO()):
            thread.start()
            (question,) = wait_for(lambda: ask_designer.pending_questions(self.run_folder),
                                   "the form")
        self.assertEqual(question["form"], {"questions": questions, "allow_stop": True})
        self.assertEqual(question["question"], "1. Which database?\n2. Who uses it?")
        ask_designer.answer_question(
            self.run_folder, question["id"], "", [],
            [{"choices": ["SQLite"], "text": ""}, {"choices": [], "text": "Only me"}], True)
        thread.join(SECONDS_TO_WAIT)
        (form_answers,) = answers
        self.assertEqual(form_answers.answers, [
            {"question": "Which database?", "answer": "SQLite"},
            {"question": "Who uses it?", "answer": "Only me"}])
        self.assertTrue(form_answers.stopped)

    def test_designer_mode_also_takes_terminal_questions(self):
        asked = []

        def designer(question, files):
            asked.append(question)
            return "blue", []

        asker = Asker(input, mode=DESIGNER_MODE, designer=designer)
        self.assertEqual(asker.ask("Color?", mode="terminal").text, "blue")
        self.assertEqual(asked, ["Color?"])


class ExecuteWorkflowAskDesignerTest(unittest.TestCase):
    def setUp(self):
        # `main` sets the ask mode and the questions folder in the environment: other tests
        # must not inherit them.
        environment_patch = mock.patch.dict(os.environ)
        environment_patch.start()
        self.addCleanup(environment_patch.stop)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = temporary.name
        self.workflow_file = os.path.join(self.folder, "demo.json")
        with open(self.workflow_file, "w", encoding="utf-8") as workflow_file:
            json.dump(script_workflow(ASKING_SCRIPT), workflow_file)

    def run_main(self, *arguments):
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            return main([self.workflow_file, "--log-dir", os.path.join(self.folder, "logs"),
                         *arguments])

    def test_questions_go_to_the_run_folder_with_the_chosen_run_id(self):
        exit_codes = []
        thread = threading.Thread(target=lambda: exit_codes.append(
            self.run_main("--ask", "designer", "--run-id", "chosen-id")))
        thread.start()
        info = wait_for(lambda: runs.load("chosen-id"), "the run")
        (question,) = wait_for(lambda: ask_designer.pending_questions(info["log"]),
                               "the question")
        self.assertEqual(question["question"], "Which color?")
        ask_designer.answer_question(info["log"], question["id"], "green", [])
        thread.join(SECONDS_TO_WAIT)
        self.assertEqual(exit_codes, [0])
        self.assertEqual(runs.load("chosen-id")["result"], {"color": "green", "files": []})

    def test_designer_mode_needs_the_log_files(self):
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            exit_code = main([self.workflow_file, "--ask", "designer", "--no-log"])
        self.assertEqual(exit_code, 1)

    def test_invalid_run_id_is_refused(self):
        self.assertEqual(self.run_main("--run-id", "../elsewhere"), 1)


class FakeLauncher:
    def __init__(self):
        self.started = []

    def start(self, workflow_file, input_text, client, directory, worktree=None):
        self.started.append((workflow_file, input_text, client, directory))
        self.worktree = worktree
        return "run-1"

    def can_stop(self, run_id):
        return False


class LaunchApiTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.launcher = FakeLauncher()
        self.app = App(Store(self.root / "workflows"), launcher=self.launcher)
        self.app.handle("POST", "/api/workflows", {"name": "demo"})

    def test_start_run_passes_the_settings_to_the_launcher(self):
        status, answer = self.app.handle("POST", "/api/runs", {
            "workflow": "demo", "input": "hello", "client": "cursor", "directory": "/work"})
        self.assertEqual((status, answer), (200, {"id": "run-1"}))
        ((workflow_file, input_text, client, directory),) = self.launcher.started
        self.assertEqual(Path(workflow_file).name, "demo.json")
        self.assertEqual((input_text, client, directory), ("hello", "cursor", "/work"))
        self.assertIsNone(self.launcher.worktree)

    def test_start_run_passes_the_worktree(self):
        self.app.handle("POST", "/api/runs", {"workflow": "demo", "worktree": "feature"})
        self.assertEqual(self.launcher.worktree, "feature")

    def test_start_run_of_an_unknown_workflow_fails(self):
        status, _ = self.app.handle("POST", "/api/runs", {"workflow": "missing"})
        self.assertEqual(status, 404)
        self.assertEqual(self.launcher.started, [])

    def test_meta_gives_the_default_directory(self):
        self.assertEqual(self.app.handle("GET", "/api/meta", {})[1]["directory"], os.getcwd())

    def test_directories_lists_visible_folders(self):
        (self.root / "b").mkdir()
        (self.root / "A").mkdir()
        (self.root / ".hidden").mkdir()
        (self.root / "file.txt").write_text("x")
        status, listing = self.app.handle("GET", f"/api/directories?path={self.root}", {})
        self.assertEqual(status, 200)
        self.assertEqual([folder["name"] for folder in listing["directories"]],
                         ["A", "b", "workflows"])
        self.assertEqual(listing["directories"][0]["path"], str(self.root / "A"))
        self.assertEqual(listing["parent"], str(self.root.parent))
        status, _ = self.app.handle("GET", f"/api/directories?path={self.root / 'none'}", {})
        self.assertEqual(status, 400)


class LaunchedRunTest(unittest.TestCase):
    """Real runs: `execute_workflow.py` in its own process, as the designer starts it."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.launcher = RunLauncher(log_directory=str(self.root / "logs"))
        self.app = App(Store(self.root / "workflows"), launcher=self.launcher)
        (self.root / "workflows").mkdir(exist_ok=True)
        self.work = self.root / "work"
        self.work.mkdir()

    def save(self, script):
        with open(self.root / "workflows" / "demo.json", "w", encoding="utf-8") as file:
            json.dump(script_workflow(script), file)

    def start(self, **settings):
        status, answer = self.app.handle("POST", "/api/runs", {"workflow": "demo", **settings})
        self.assertEqual(status, 200, answer)
        return answer["id"]

    def state(self, run_id):
        status, state = self.app.handle("GET", f"/api/runs/{run_id}", {})
        self.assertEqual(status, 200, state)
        return state

    def wait_until_ended(self, run_id):
        def state_once_ended():
            state = self.state(run_id)
            return state if state["run"]["status"] != runs.RUNNING else None

        return wait_for(state_once_ended, "the end of the run")

    def test_question_is_answered_through_the_api_and_the_run_works_in_the_directory(self):
        self.save("import pathlib\n"
                  "shown = pathlib.Path('shown.txt'); shown.write_text('hi')\n"
                  "answer = ask_user('Which color?', [shown])\n"
                  "print(json.dumps({'color': answer.text, 'cwd': os.getcwd(), "
                  "'input': json.load(sys.stdin)}))")
        run_id = self.start(input='{"n": 1}', directory=str(self.work))
        (question,) = wait_for(lambda: self.state(run_id)["questions"], "the question")
        self.assertTrue(self.state(run_id)["can_stop"])
        file_answer = self.app.handle(
            "GET", f"/api/runs/{run_id}/questions/{question['id']}/files/0", {})[1]
        self.assertEqual(file_answer, FileContent(b"hi", "text/plain"))
        status, _ = self.app.handle("POST", f"/api/runs/{run_id}/answer",
                                    {"question": question["id"], "text": "red"})
        self.assertEqual(status, 200)
        state = self.wait_until_ended(run_id)
        self.assertEqual(state["run"]["status"], runs.DONE, state["run"].get("error"))
        result = state["run"]["result"]
        self.assertEqual(result["color"], "red")
        self.assertEqual(os.path.realpath(result["cwd"]), os.path.realpath(self.work))
        self.assertEqual(result["input"], {"n": 1})
        self.assertFalse(state["can_stop"])

    def test_form_is_answered_through_the_api(self):
        self.save("answers = ask_questions([{'question': 'Which color?', "
                  "'choices': ['red', 'green']}, 'Why?'])\n"
                  "print(json.dumps(answers.to_dict()))")
        run_id = self.start()
        (question,) = wait_for(lambda: self.state(run_id)["questions"], "the form")
        self.assertEqual(question["form"]["questions"][0]["choices"], ["red", "green"])
        status, _ = self.app.handle("POST", f"/api/runs/{run_id}/answer", {
            "question": question["id"],
            "answers": [{"choices": ["green"], "text": ""}, {"choices": [], "text": "calm"}]})
        self.assertEqual(status, 200)
        state = self.wait_until_ended(run_id)
        self.assertEqual(state["run"]["status"], runs.DONE, state["run"].get("error"))
        self.assertEqual(state["run"]["result"]["output"], "Which color?\ngreen\n\nWhy?\ncalm")
        self.assertFalse(state["run"]["result"]["stopped"])

    def test_stop_interrupts_the_run(self):
        self.save("import time\ntime.sleep(60)")
        run_id = self.start()
        status, _ = self.app.handle("POST", f"/api/runs/{run_id}/stop", {})
        self.assertEqual(status, 200)
        state = self.wait_until_ended(run_id)
        self.assertIn(state["run"]["status"], (runs.INTERRUPTED, runs.FAILED))

    @unittest.skipIf(sys.platform == "win32", "Windows stops a run with taskkill")
    def test_stop_interrupts_the_run_of_a_designer_ignoring_interrupts(self):
        # A designer started in the background of a shell script ignores interrupts, and
        # the processes it starts inherit that.
        handler_before = signal.signal(signal.SIGINT, signal.SIG_IGN)
        self.addCleanup(signal.signal, signal.SIGINT, handler_before)
        self.save("import time\ntime.sleep(60)")
        run_id = self.start()
        self.app.handle("POST", f"/api/runs/{run_id}/stop", {})
        run = self.wait_until_ended(run_id)["run"]
        # The run wrote how it ended itself: it was not killed after the delay.
        self.assertEqual(run["status"], runs.INTERRUPTED)
        self.assertEqual(run.get("error"), INTERRUPTED_TEXT)
        self.assertTrue(run.get("ended"))

    def test_resume_runs_again_with_the_same_settings(self):
        self.save("if not os.path.exists('fixed'): sys.exit('not fixed')\n"
                  "print(json.dumps({'input': json.load(sys.stdin)}))")
        failed_run_id = self.start(input='{"n": 2}', directory=str(self.work))
        self.assertEqual(self.wait_until_ended(failed_run_id)["run"]["status"], runs.FAILED)
        (self.work / "fixed").write_text("")
        status, answer = self.app.handle("POST", f"/api/runs/{failed_run_id}/resume", {})
        self.assertEqual(status, 200, answer)
        state = self.wait_until_ended(answer["id"])
        self.assertEqual(state["run"]["status"], runs.DONE, state["run"].get("error"))
        self.assertEqual(state["run"]["resumed_from"], failed_run_id)
        self.assertEqual(state["run"]["result"], {"input": {"n": 2}})
        self.assertIn("reused", [event["event"] for event in state["events"]])

    def test_a_run_that_cannot_start_reports_why(self):
        self.save("print('never')")
        status, answer = self.app.handle("POST", "/api/runs", {
            "workflow": "demo", "client": "no-such-client"})
        self.assertEqual(status, 400)
        self.assertIn("no-such-client", answer["error"])

    def test_missing_directory_is_refused(self):
        self.save("print('never')")
        status, answer = self.app.handle("POST", "/api/runs", {
            "workflow": "demo", "directory": str(self.root / "none")})
        self.assertEqual(status, 400)
        self.assertIn("does not exist", answer["error"])


if __name__ == "__main__":
    unittest.main()
