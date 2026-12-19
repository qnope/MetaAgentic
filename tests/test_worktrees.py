"""Git worktrees: listing, finding, creating them; runs and for-each runs working in them."""
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

import execute_workflow
from metaagentic import worktrees
from metaagentic.steps import StepError, create_step
from metaagentic.ui.app import list_worktrees_of
from metaagentic.ui.launcher import RunLauncher
from metaagentic.working_directory import working_directory_path
from metaagentic.workflow import Workflow

from tests import fakes  # noqa: F401  (registers the test_function step kind)

GIT_IDENTITY = {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
                "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com"}


def git(directory, *arguments):
    subprocess.run(["git", "-C", str(directory), *arguments], check=True,
                   capture_output=True, env={**os.environ, **GIT_IDENTITY})


def same_path(first, second) -> bool:
    return os.path.realpath(first) == os.path.realpath(second)


class GitRepositoryTest(unittest.TestCase):
    """Each test gets a repository `<tmp>/repo` with one commit and a `backend` folder."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(os.path.realpath(temporary.name))
        self.repository = self.root / "repo"
        (self.repository / "backend").mkdir(parents=True)
        (self.repository / "backend" / "app.py").write_text("print('hi')\n")
        git(self.repository, "init", "-q", "-b", "main")
        git(self.repository, "add", ".")
        git(self.repository, "commit", "-q", "-m", "first")

    def add_worktree(self, folder_name, branch):
        path = self.root / folder_name
        git(self.repository, "worktree", "add", "-q", "-b", branch, str(path))
        return path


class WorktreesTest(GitRepositoryTest):
    def test_lists_the_main_checkout_first(self):
        self.add_worktree("other", "feature")
        listed = worktrees.list_worktrees(str(self.repository))
        self.assertEqual([worktree.branch for worktree in listed], ["main", "feature"])
        self.assertTrue(listed[0].is_main)
        self.assertFalse(listed[1].is_main)
        self.assertTrue(same_path(listed[1].path, self.root / "other"))

    def test_finds_a_worktree_by_path_folder_name_or_branch(self):
        path = self.add_worktree("built", "feature")
        directory = str(self.repository)
        for name in (str(path), "../built", "built", "feature"):
            found = worktrees.find_worktree(directory, name)
            self.assertIsNotNone(found, name)
            self.assertTrue(same_path(found.path, path), name)
        self.assertIsNone(worktrees.find_worktree(directory, "nothing"))

    def test_use_worktree_keeps_an_existing_one(self):
        path = self.add_worktree("built", "feature")
        (path / "build").mkdir()
        worktree, created = worktrees.use_worktree(str(self.repository), "feature")
        self.assertFalse(created)
        self.assertTrue((Path(worktree.path) / "build").is_dir())

    def test_use_worktree_creates_a_missing_one_next_to_the_repository(self):
        worktree, created = worktrees.use_worktree(str(self.repository / "backend"), "fix/bug")
        self.assertTrue(created)
        self.assertEqual(worktree.branch, "fix/bug")
        self.assertTrue(same_path(worktree.path, self.root / "repo.worktrees" / "fix-bug"))
        self.assertTrue((Path(worktree.path) / "backend" / "app.py").is_file())
        again, created_again = worktrees.use_worktree(str(self.repository), "fix/bug")
        self.assertFalse(created_again)
        self.assertTrue(same_path(again.path, worktree.path))

    def test_an_existing_branch_without_worktree_is_checked_out(self):
        git(self.repository, "branch", "old")
        worktree, created = worktrees.use_worktree(str(self.repository), "old")
        self.assertTrue(created)
        self.assertEqual(worktree.branch, "old")

    def test_invalid_branch_name_is_refused(self):
        with self.assertRaisesRegex(worktrees.WorktreeError, "not a valid branch"):
            worktrees.use_worktree(str(self.repository), "bad..name")

    def test_outside_a_repository_is_an_error(self):
        outside = self.root / "outside"
        outside.mkdir()
        with self.assertRaisesRegex(worktrees.WorktreeError, "not in a git repository"):
            worktrees.list_worktrees(str(outside))

    def test_same_place_in_keeps_the_subfolder(self):
        worktree, _ = worktrees.use_worktree(str(self.repository), "x")
        place = worktrees.same_place_in(worktree, str(self.repository / "backend"))
        self.assertTrue(same_path(place, Path(worktree.path) / "backend"))

    def test_designer_lists_worktrees_or_says_why_not(self):
        self.add_worktree("other", "feature")
        listing = list_worktrees_of(str(self.repository))
        self.assertEqual(listing["error"], "")
        self.assertEqual([worktree["branch"] for worktree in listing["worktrees"]],
                         ["main", "feature"])
        outside = self.root / "outside"
        outside.mkdir()
        self.assertEqual(list_worktrees_of(str(outside))["worktrees"], [])
        self.assertIn("git", list_worktrees_of(str(outside))["error"])


# Runs of a for-each in progress per working directory, and the most seen in one at once.
_lock = threading.Lock()
_running_by_directory: dict = {}
_peak = {"per_directory": 0, "all": 0}


def record_directory(data):
    """Returns the directory the run works in; tracks how many runs share it."""
    directory = os.path.realpath(working_directory_path())
    with _lock:
        _running_by_directory[directory] = _running_by_directory.get(directory, 0) + 1
        _peak["per_directory"] = max(_peak["per_directory"], _running_by_directory[directory])
        _peak["all"] = max(_peak["all"], sum(_running_by_directory.values()))
    try:
        time.sleep(0.05)
        return {"directory": directory}
    finally:
        with _lock:
            _running_by_directory[directory] -= 1


RECORDING_INNER = {
    "steps": [{"kind": "initial", "id": "i", "transitions": ["go"]},
              {"kind": "test_function", "id": "w", "transitions": ["n"],
               "function": "tests.test_worktrees:record_directory"},
              {"kind": "final", "id": "f"}],
    "transitions": {"i": {"go": "w"}, "w": {"n": "f"}}}

SCRIPT_INNER = {
    "steps": [{"kind": "initial", "id": "i", "transitions": ["go"]},
              {"kind": "script", "id": "w", "transitions": ["n"],
               "script": "print(json.dumps({'directory': os.getcwd()}))"},
              {"kind": "final", "id": "f"}],
    "transitions": {"i": {"go": "w"}, "w": {"n": "f"}}}


def for_each(inner, **fields):
    return Workflow.from_dict({"steps": [
        {"kind": "initial", "id": "i", "transitions": ["go"]},
        {"kind": "parallel_for_each", "id": "each", "items": "input.list",
         "workflow": inner, **fields, "transitions": ["done"]},
        {"kind": "final", "id": "f"}],
        "transitions": {"i": {"go": "each"}, "each": {"done": "f"}}})


class ForEachWorktreeTest(GitRepositoryTest):
    def setUp(self):
        super().setUp()
        _running_by_directory.clear()
        _peak.update(per_directory=0, all=0)
        directory_of_the_test = os.getcwd()
        os.chdir(self.repository / "backend")
        self.addCleanup(os.chdir, directory_of_the_test)

    def test_new_gives_each_run_its_own_worktree(self):
        output = for_each(SCRIPT_INNER, worktree="new").run({"list": [1, 2, 3]})
        directories = [result["directory"] for result in output["results"]]
        self.assertEqual(len({os.path.realpath(path) for path in directories}), 3)
        for directory, worktree in zip(directories, output["worktrees"]):
            self.assertTrue(same_path(directory, Path(worktree["path"]) / "backend"))
            self.assertTrue(worktree["branch"].startswith("metaagentic/each-"))
            self.assertTrue((Path(directory) / "app.py").is_file())

    def test_a_pool_is_shared_one_run_at_a_time(self):
        first = self.add_worktree("built-a", "a")
        second = self.add_worktree("built-b", "b")
        output = for_each(RECORDING_INNER, worktree=["a", "../../built-b"],
                          max_parallel=4).run({"list": list(range(6))})
        used = {result["directory"] for result in output["results"]}
        self.assertEqual(used, {os.path.realpath(first / "backend"),
                                os.path.realpath(second / "backend")})
        self.assertEqual(_peak["per_directory"], 1)
        self.assertEqual(_peak["all"], 2)
        self.assertEqual(len(output["worktrees"]), 6)

    def test_a_missing_pool_worktree_is_created(self):
        output = for_each(RECORDING_INNER, worktree=["fresh"]).run({"list": [1]})
        self.assertTrue(same_path(output["worktrees"][0]["path"],
                                  self.root / "repo.worktrees" / "fresh"))

    def test_without_worktree_runs_share_the_directory(self):
        output = for_each(RECORDING_INNER).run({"list": [1, 2]})
        self.assertNotIn("worktrees", output)
        self.assertEqual({result["directory"] for result in output["results"]},
                         {os.path.realpath(self.repository / "backend")})

    def test_outside_a_repository_the_step_fails(self):
        outside = self.root / "outside"
        outside.mkdir()
        os.chdir(outside)
        with self.assertRaisesRegex(StepError, "not in a git repository"):
            for_each(RECORDING_INNER, worktree="new").run({"list": [1]})

    def test_worktree_setting_is_checked_and_saved(self):
        for bad in ("old", [], [""], ["a", "a"], 3):
            with self.assertRaisesRegex(StepError, "worktree", msg=repr(bad)):
                create_step({"kind": "parallel_for_each", "id": "e", "items": "input.l",
                             "workflow": RECORDING_INNER, "worktree": bad})
        saved = for_each(RECORDING_INNER, worktree=["a", "b"]).to_dict()["steps"][1]
        self.assertEqual(saved["worktree"], ["a", "b"])
        self.assertNotIn("worktree", for_each(RECORDING_INNER).to_dict()["steps"][1])


PRINT_DIRECTORY = {"name": "where", "steps": [
    {"kind": "initial", "id": "start", "transitions": ["go"]},
    {"kind": "script", "id": "s", "transitions": ["done"],
     "script": "print(json.dumps({'directory': os.getcwd()}))"},
    {"kind": "final", "id": "end"}],
    "transitions": {"start": {"go": "s"}, "s": {"done": "end"}}}


class ExecuteWorkflowWorktreeTest(GitRepositoryTest):
    def run_main(self, *arguments):
        workflow_file = self.root / "where.json"
        workflow_file.write_text(json.dumps(PRINT_DIRECTORY))
        output, errors = StringIO(), StringIO()
        directory_of_the_test = os.getcwd()
        try:
            with redirect_stdout(output), redirect_stderr(errors):
                code = execute_workflow.main([str(workflow_file), "--no-log", *arguments])
        finally:
            os.chdir(directory_of_the_test)
        result = json.loads(output.getvalue()) if code == 0 else None
        return code, result, errors.getvalue()

    def test_runs_in_an_existing_worktree(self):
        path = self.add_worktree("built", "feature")
        code, result, errors = self.run_main(
            "--directory", str(self.repository / "backend"), "--worktree", "feature")
        self.assertEqual(code, 0, errors)
        self.assertTrue(same_path(result["directory"], path / "backend"))
        self.assertIn("existing", errors)

    def test_creates_a_worktree(self):
        code, result, errors = self.run_main(
            "--directory", str(self.repository), "--worktree", "try-it")
        self.assertEqual(code, 0, errors)
        self.assertTrue(same_path(result["directory"], self.root / "repo.worktrees" / "try-it"))
        self.assertIn("created", errors)

    def test_outside_a_repository_is_an_error(self):
        outside = self.root / "outside"
        outside.mkdir()
        code, _, errors = self.run_main("--directory", str(outside), "--worktree", "x")
        self.assertEqual(code, 1)
        self.assertIn("not in a git repository", errors)


class LauncherWorktreeTest(unittest.TestCase):
    def test_start_passes_the_worktree(self):
        commands = []

        class FakeProcess:
            pid = 0

            def poll(self):
                return 1

            def wait(self, timeout=None):
                return 1

        def popen(command, **options):
            commands.append(command)
            return FakeProcess()

        launcher = RunLauncher(popen=popen, seconds_to_start=0)
        launcher.start("w.json", "", worktree=" feature ")
        self.assertIn(["--worktree", "feature"],
                      [commands[0][index:index + 2] for index in range(len(commands[0]))])


if __name__ == "__main__":
    unittest.main()
