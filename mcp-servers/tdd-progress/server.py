#!/usr/bin/env python3
"""MCP server `tdd-progress`: gives the tdd-loop workflow the operations of progress.py.

Start it from the project root: `python3 mcp-servers/tdd-progress/server.py` (stdio).
The project root is the current folder, or the `TDD_PROGRESS_ROOT` environment variable.
The features of the project are in `~/specs/<project>/`: `<project>` is the name of the folder of the project root.
Needs the official SDK: `pip install "mcp>=2"`.
"""
import os
import sys
from typing import Literal

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import BaseModel

sys.dont_write_bytecode = True  # No __pycache__ in the project.
import progress  # noqa: E402

server = MCPServer("tdd-progress", log_level="WARNING", instructions=(
    "Tracks the tasks of a feature in ~/specs/<project>/<feature>/progress.json. <project> is the name of the "
    "folder of the project root: the spec, the task files and the progress file are there, not in the project. "
    "A task goes new -> dev -> review -> done; a review can send it back to dev, with no limit. "
    "The real test is an option of the feature. With real_test true, the real tester tests the whole feature "
    "once, when every task is done: progress_next then has real_test_now true, and progress_real_test_result "
    "keeps the output of the real tester. PASSED finishes the feature. FAILED adds a task that fixes the remarks, "
    "and the real test is done again when this task is done. "
    "progress_real_test turns the real test off or on: only when the human partner asks for it. "
    "progress_close_task moves a task to done directly, whatever its status: only when the human partner or a "
    "skill asks for it. progress_close_feature closes a finished feature, with no pull request. "
    "Each rejection of the reviewer is also kept as a comment, with progress_review_comment. "
    "progress_summary gives the attempts, the time, the comments and the real tests. "
    "Never edit progress.json by hand: use these tools. "
    "In a git repository, the tools commit each done task and open the pull request of a finished feature. "
    "Tasks that can run at the same time each get a git worktree, merged at done."
))


class Task(BaseModel):
    id: str
    title: str
    depends_on: list[str] = []


def call(operation, *arguments):
    """Run one progress.py operation. A refusal reaches the caller with its reason."""
    try:
        return operation(os.environ.get("TDD_PROGRESS_ROOT", "."), *arguments)
    except progress.ProgressError as error:
        raise ToolError(str(error)) from error


@server.tool()
def progress_create(feature: str, test_command: str, tasks: list[Task], real_test: bool = True) -> dict:
    """Create ~/specs/<project>/<feature>/progress.json with every task in status new.

    feature: kebab-case name. test_command: one shell command, run from the project
    root, that builds and runs all the tests and exits 0 only when they pass.
    tasks: each has an id (T1, T2, ...), a title and depends_on (ids of the tasks that
    must be done first). real_test: true by default, the real tester tests the whole feature
    once, when every task is done. Give false only when the human partner, the spec or a skill
    asks for no real test: the feature is then finished when every task is done.
    Refused: duplicate id, unknown dependency, dependency cycle,
    a feature that has already started, a feature of another project that has the same
    folder name as this project.
    """
    return call(progress.create, feature, test_command, [task.model_dump() for task in tasks], real_test)


@server.tool()
def progress_next(feature: str) -> dict:
    """List what to work on in a feature.

    ready: new tasks whose dependencies are all done. dev, review: tasks in progress.
    waiting: ids of new tasks with an unfinished dependency.
    real_test: false when the feature has no real test.
    real_test_now: true when every task is done and the real test of the feature has not passed:
    the real tester now tests the whole feature, once, in the project root, and
    progress_real_test_result gets its output. task_files is then the full path of every task file.
    finished: true when every task is done and no real test is left to do.
    test_command: the command that runs all the tests. folder: the full path of the folder of the
    feature, which holds spec.md, the task files, the evidence of the real tests and summary.md.
    Each task has path, the full path of its task file. A task in progress that has
    worktree is developed and reviewed in that folder, not in the project root.
    """
    return call(progress.next_tasks, feature)


@server.tool()
def progress_update(feature: str, task_id: str, status: Literal["dev", "review", "done"], note: str = "") -> dict:
    """Move one task to its next status. Any other move is refused, with the reason.

    new -> dev: needs every dependency done; in a git repository on the default branch,
    the tool first creates the branch feature/<feature>. When another task is ready or in
    progress, the task gets its own git worktree: the result has worktree, the folder where
    the task is developed and reviewed, at the same time as the other tasks.
    If the worktree cannot be created, the result has no_worktree, the reason: the task is
    then worked in the project root, one task at a time, and you give this reason to the
    human partner in your report. dev -> review. review -> done: note is required
    and holds the reviewer output, whose first line is APPROVED. A task has no real test of
    its own: the real tester tests the whole feature when every task is done.
    A move to done runs the test command, refused while it fails; then it
    commits every change of the project with the message "<feature> <task id>: <title>",
    refused while the commit fails. The commit never takes a build folder (build,
    cmake-build-*, out, dist, target, node_modules, __pycache__, .venv, venv, or a folder
    that holds CMakeCache.txt) nor what .gitignore names. The result has commit: its short hash, or "" when the
    project is not in git. For a task with a worktree, the tool first merges the worktree
    in the project root, in that same commit, then removes it: refused while the tests fail
    in the worktree. On a merge conflict the task is not done: the tool sends it back to dev
    itself, the result has the status dev and the conflict as note, for the developer to
    resolve in the worktree. When the tests fail in the project root after the merge, the
    commit of the task stays there: ask the move to done again, even after other tasks were
    merged on top. The tool finds this commit in the history and runs the test command on
    the last commit: the task is done when it passes.
    review -> dev: the task is rejected, note is required and holds the remarks. There is
    no limit on the rejections. Each move keeps its time in the history of the task.
    """
    return call(progress.update, feature, task_id, status, note)


@server.tool()
def progress_close_task(feature: str, task_id: str, note: str) -> dict:
    """Close one task directly: move it to done whatever its status, with no review.

    Call it only when the human partner asks to close this task, or when a skill says to call it.
    Never call it to go faster, nor because a task was rejected many times.
    The task is new, dev or review. note is required: why the task is done with no output of
    the reviewer. It is kept in the field closed of the task. The real test of the feature
    still comes when every task is done, unless the feature has no real test.
    The rest is the move to done of progress_update. For a new task, in a git repository on the
    default branch, the tool first creates the branch feature/<feature>. The tool merges the
    worktree of the task, if it has one, then removes it; a worktree that holds no change is
    accepted. It runs the test command, refused while it fails. It commits every change of the
    project with the message "<feature> <task id>: <title>". The result has commit: its short hash,
    or "" when the project is not in git or nothing changed. On a merge conflict the task is not
    done: the tool sends it back to dev, and the result has the status dev and the conflict as note.
    Refused: an empty note, a task that is already done, a new task with a dependency that is not
    done, an unknown task, a closed feature.
    """
    return call(progress.close_task, feature, task_id, note)


@server.tool()
def progress_close_feature(feature: str) -> dict:
    """Close one finished feature: its status becomes closed. No push and no pull request.

    Call it only when the human partner asks to close this feature, or when a skill says to call it.
    A feature that ends with a pull request is closed by progress_pull_request instead.
    The tool runs the test command, refused while it fails. It makes no commit.
    The result is the summary of the feature, as progress_status gives it: status is closed and
    finished is true. A feature that is already closed stays closed.
    Refused, with the reason, when a task is not done, the real test of the feature has not passed
    (unless the feature has no real test), the test command fails, or the feature is unknown.
    """
    return call(progress.close_feature, feature)


@server.tool()
def progress_real_test(feature: str, real_test: bool) -> dict:
    """Turn the real test of one feature off (real_test false) or on (real_test true).

    Call it only when the human partner asks for it. Never call it to go faster, nor because
    the real test failed. With no real test, the feature is finished when every task is done,
    and no real tester works on it. A real test that passed stays passed, and a task that
    fixes the remarks of a real test stays to do. The result has feature and real_test.
    Refused: an unknown feature, a closed feature.
    """
    return call(progress.set_real_test, feature, real_test)


@server.tool()
def progress_real_test_result(feature: str, output: str) -> dict:
    """Keep the result of the real test of the whole feature: output is the whole output of the real tester.

    Call it once after each run of the real tester, when real_test_now is true in progress_next.
    The first line of output is PASSED or FAILED. The result has verdict and finished.
    PASSED: the feature is finished. It is refused while output has no line for a behavior of
    spec.md (B1, ...) or for an acceptance criterion of a task file, named with its task (T1 A1, ...):
    the refusal lists them, and the real tester then tests the whole feature again.
    FAILED: the tool adds a task FIX<number> that fixes the remarks, and writes its task file with
    them. The result has fix_task: this task, with path, the full path of its file. The task is
    developed and reviewed as any task. When it is done, real_test_now is true again: the real
    tester tests the whole feature again. There is no limit on the failed real tests.
    Every result is kept in the list real_tests of the progress file, with its time.
    Refused: a task that is not done, a feature with no real test, a real test that has already
    passed, an output whose first line is not PASSED or FAILED, a FAILED output with no remark,
    an unknown feature, a closed feature.
    """
    return call(progress.real_test_result, feature, output)


@server.tool()
def progress_review_comment(feature: str, task_id: str, comment: str) -> dict:
    """Keep why the reviewer rejected a task: comment is the reviewer output (REJECTED and its remarks).

    Call it at each rejection by the reviewer, before the move back to dev. The comment goes in the
    list review_comments of the progress file, with the task and the time. Refused: an empty comment,
    a comment whose first line is not REJECTED, an unknown task, a closed feature.
    """
    return call(progress.comment, feature, task_id, comment)


@server.tool()
def progress_summary(feature: str) -> dict:
    """Give, for each task of a feature: attempts, time and why it was rejected, and the real tests of the feature.

    attempts: the runs of the developer (1 + rejections; 0 for a task that the developer never
    got). seconds: from the start of the task to done; seconds_by_status: the time in dev and
    review; both null when the task is not done or its history misses a move.
    review_comments: why the reviewer rejected the task, oldest first.
    closed: the note of the task when progress_close_task closed it directly, else "".
    real_test: false when the feature has no real test. real_tests: each real test of the whole
    feature, oldest first, with verdict (PASSED or FAILED), time, seconds, output (the whole
    output of the real tester) and fix_task (the id of the task that fixes a FAILED one, else "").
    table: the same numbers as a Markdown table, with the real tests and the total time of the
    feature under it. Copy table as it is. folder: the full path of the folder of the feature,
    where summary.md goes.
    """
    return call(progress.summary, feature)


@server.tool()
def progress_pull_request(feature: str) -> dict:
    """Close a finished feature, push its branch and open its pull request.

    The text of the pull request shows spec.md and summary.md of the feature: they are not in
    the branch. The result has branch and url. Refused, with the reason, when: a task is not done,
    the real test of the feature has not passed (unless the feature has no real test),
    the test command fails, the project is not on a branch of a git repository, the
    branch is the default branch of the remote origin, the push fails, or the GitHub
    command line `gh` cannot open the pull request.
    """
    return call(progress.pull_request, feature)


@server.tool()
def progress_status(feature: str = "") -> dict:
    """Show the progress: the tasks of each feature, with their status and their number of rejections.

    With a feature name: that feature. With no name: every feature, under the key features.
    A feature has counts (tasks per status), tasks (status of each task), rejections (times
    each task was sent back to dev), remaining, real_test (false when the feature has no real
    test), real_test_now (true when every task is done and the real test is still to do),
    real_tests (the verdict of each real test, oldest first) and finished. dashboard: the same as text.
    When the human partner asks for the progress, show dashboard as it is.
    """
    summary = call(progress.status, feature) if feature else {"features": call(progress.status)}
    return {**summary, "dashboard": call(progress.dashboard, feature or None)}


if __name__ == "__main__":
    server.run()
