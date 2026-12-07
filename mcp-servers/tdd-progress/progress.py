#!/usr/bin/env python3
"""Deterministic progress tracking for the tdd-loop workflow. Standard library only.

One feature = one folder `~/specs/<project>/<feature>/` holding `spec.md`, `tasks/` and `progress.json`.
`<project>` is the name of the folder of the project root: `~/specs` holds the features of every project, and no file
of a feature is in the project.
A task goes new -> dev -> review -> done. A review can send it back to dev, with no limit.
The real test is an option of the feature: with `real_test` true, the real tester tests the whole feature once, when
every task is done. `real_test_result` keeps its output in the list `real_tests`. PASSED finishes the feature.
FAILED adds a task that fixes its remarks: the real test is done again when this task is done.
`close_task` moves a task to done directly, whatever its status, with a note that says why.
`close_feature` closes a finished feature, with no pull request.
Each move keeps its time. Why the reviewer rejected a task is kept in the list `review_comments`.
`summary` gives the attempts, the time and the comments of each task, and the real tests of the feature.
In a git repository, a feature gets its own branch, each done task is one commit, and `pr` opens the pull request:
its text shows the spec and the summary.
Tasks that can run at the same time each get a git worktree `.worktrees/<feature>/<task>`, merged at done.
No commit takes a build folder: git ignores them in this clone.
"""
import argparse
import fnmatch
import functools
import json
import os
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

try:
    import fcntl
except ImportError:  # Windows: updates made at the same time are not protected.
    fcntl = None

NEXT = {"new": ("dev",), "dev": ("review",), "review": ("done", "dev"), "done": ()}
# The statuses that an agent holds, in the order of the work, with the name of the agent in the summary.
AGENT_STATUSES = {"dev": "Developer", "review": "Reviewer"}
# What the real test of a feature covers: file of the feature -> the lines that name a behavior or a criterion.
BEHAVIOR, CRITERION = re.compile(r"^- (B\d+):", re.MULTILINE), re.compile(r"^- (A\d+):", re.MULTILINE)
FIX_TASK = """# {id}: {title}

## Goal
The real tester used the whole feature like a real user. Its remarks are below: what it did, what it saw and what the spec expects. Fix each remark: the result becomes what the spec expects. The fix can change the code and the tests of any task of the feature.

## Remarks of the real tester
{remarks}

## Tests to write
- For each remark that names a wrong result: one test that gives the input of the remark and checks the result that the spec expects.
"""
WORKTREES = ".worktrees"
# What a build or an install makes is never committed: a folder with one of these names, at any depth,
# and a folder that holds the marker file, whatever its name.
BUILD_FOLDERS = ("build", "cmake-build-*", "out", "dist", "target", "node_modules", "__pycache__", ".venv", "venv")
BUILD_MARKER = "CMakeCache.txt"
NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


class ProgressError(Exception):
    """A refused operation. The message says why."""


def _now():
    """The time of a move or of a comment: UTC, to the second (example: 2026-12-01T10:00:00Z)."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _seconds(start, end):
    """The seconds between two times written by `_now`."""
    start, end = (datetime.strptime(time, "%Y-%m-%dT%H:%M:%SZ") for time in (start, end))
    return int((end - start).total_seconds())


def run_tests(command, cwd):
    """Run the test command once. Return (exit code, output)."""
    done = subprocess.run(command, shell=True, cwd=cwd, capture_output=True, text=True)
    return done.returncode, (done.stdout + done.stderr).strip()


def _project(root):
    """The folder of the features of a project: `~/specs/<name of the folder of the project root>`."""
    return Path.home() / "specs" / Path(root).resolve().name


def _file(root, feature):
    if WORKTREES in Path(root).resolve().parts:
        raise ProgressError("this folder is the worktree of a task: run the tool from the project root")
    if not isinstance(feature, str) or not NAME.fullmatch(feature):
        raise ProgressError(f"feature name {feature!r} is not kebab-case (example: user-login)")
    return _project(root) / feature / "progress.json"


def _owner(root, data):
    """The root of the other project that owns a progress file, or "" when this project owns it.

    Two project roots with the same folder name share one folder of `~/specs`: the root that a progress file
    keeps says whose feature it is. A root that no longer exists is a project that moved: the feature is its own.
    """
    owner = data.get("root") or ""
    return owner if owner and Path(owner) != Path(root).resolve() and Path(owner).is_dir() else ""


def _stored(root, feature):
    """Read the progress file of a feature. None when there is none. Refuse the feature of another project."""
    path = _file(root, feature)
    if not path.exists():
        return None
    data = _read(path)
    if _owner(root, data):
        raise ProgressError(f"'{feature}' is a feature of the project {_owner(root, data)}, which has the same folder "
                            f"name as this project: both keep their features in {path.parent.parent}. "
                            "Use another feature name")
    return data


def _read(path):
    """Read a progress file. A file written before left a task in `real-testing`: this task is reviewed again."""
    data = json.loads(path.read_text())
    for task in data["tasks"]:
        if task["status"] == "real-testing":
            task["status"] = "review"
    return data


def _load(root, feature):
    data = _stored(root, feature)
    if data is None:
        raise ProgressError(f"no progress file for feature '{feature}': create it first")
    return data


def _save(root, data):
    path = _file(root, data["feature"])
    data["root"] = str(Path(root).resolve())  # The page of every project finds the project of the feature with it.
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, indent=2) + "\n")
    os.replace(temporary, path)


def _task(data, task_id):
    for task in data["tasks"]:
        if task["id"] == task_id:
            return task
    raise ProgressError(f"unknown task '{task_id}' in feature '{data['feature']}'")


def _real_test(data):
    """True when the feature gets a real test. A file written before this option has one."""
    return data.get("real_test") is not False


def _real_tests(data):
    """The real tests of the feature, oldest first: each has its verdict, PASSED or FAILED."""
    return data.get("real_tests") or []


def _real_test_now(data):
    """True when the real tester must test the whole feature now: every task is done, and no real test passed."""
    passed = any(test["verdict"] == "PASSED" for test in _real_tests(data)[-1:])
    return (data["status"] == "open" and _real_test(data) and not passed
            and all(task["status"] == "done" for task in data["tasks"]))


def _finished(data):
    """True when nothing is left to do: every task is done, and the feature does not wait for its real test."""
    return all(task["status"] == "done" for task in data["tasks"]) and not _real_test_now(data)


def _unfinished_dependencies(data, task):
    return [d for d in task["depends_on"] if _task(data, d)["status"] != "done"]


def _move(task, status):
    """Give the task its new status, and keep the time of the move in its history."""
    task["status"] = status
    task.setdefault("history", []).append({"status": status, "time": _now()})


def _check_no_cycle(tasks):
    """Remove the tasks whose dependencies are all removed, until none can be removed."""
    left = {t["id"]: set(t["depends_on"]) for t in tasks}
    while True:
        free = [i for i, needs in left.items() if not needs & left.keys()]
        if not free:
            break
        for task_id in free:
            del left[task_id]
    if left:
        raise ProgressError(f"dependency cycle between tasks: {', '.join(sorted(left))}")


def _run(command, cwd):
    """Run one command with no shell and no input. Return (exit code, output)."""
    try:
        done = subprocess.run(command, cwd=cwd, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                              env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
    except OSError as error:
        return 1, str(error)
    return done.returncode, (done.stdout if done.returncode == 0 else done.stdout + done.stderr).strip()


def _git(root, *arguments):
    return _run(["git", *arguments], root)


def _must(folder, *arguments):
    """Run one git command that has to work. Return its output."""
    code, output = _git(folder, *arguments)
    if code != 0:
        raise ProgressError(f"`git {' '.join(arguments)}` failed in {folder}: {output}")
    return output


def _branch(root):
    """Return the current branch, or "" when the project root is not the top folder of a git repository."""
    if _git(root, "rev-parse", "--is-inside-work-tree", "--show-cdup") != (0, "true"):
        return ""
    code, branch = _git(root, "symbolic-ref", "--short", "HEAD")
    return branch if code == 0 else ""


def _start_branch(root, feature):
    """On the default branch, create the branch `feature/<feature>` and switch to it."""
    code, default = _git(root, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if _branch(root) in ([default.removeprefix("origin/")] if code == 0 else ["main", "master"]):
        code, output = _git(root, "checkout", "--quiet", "-b", f"feature/{feature}")
        if code != 0:
            raise ProgressError(f"cannot create the branch 'feature/{feature}': {output}")


def _ignore(folder, lines):
    """Add the lines that are missing to `.git/info/exclude`: git ignores what they name, in this clone only."""
    exclude = Path(folder) / _must(folder, "rev-parse", "--git-path", "info/exclude")
    text = exclude.read_text() if exclude.exists() else ""
    missing = [line for line in lines if line not in text.splitlines()]
    if missing:
        exclude.parent.mkdir(parents=True, exist_ok=True)
        end = "\n" * (text != "" and not text.endswith("\n"))
        exclude.write_text(text + end + "".join(f"{line}\n" for line in missing))


def _ignore_build_folders(folder):
    """Make git ignore the build folders under `folder`, so that no commit takes them. No project file changes.

    A build folder has a name of BUILD_FOLDERS, or holds the file BUILD_MARKER. A folder that holds a tracked
    file is not one: git keeps taking its new files.
    """
    if not _branch(folder):
        return
    literal = functools.partial(re.sub, r"([\\*?\[])", r"\\\1")  # A path as a line of the exclude file.
    tracked = _must(folder, "ls-files", "-z").split("\0")
    folders = {path[:end] for path in tracked for end, letter in enumerate(path) if letter == "/"}
    named = sorted(f for f in folders if any(fnmatch.fnmatchcase(f.rpartition("/")[2], name) for name in BUILD_FOLDERS))
    _ignore(folder, [f"{name}/" for name in BUILD_FOLDERS] + [f"!/{literal(f)}/" for f in named])
    markers = _must(folder, "ls-files", "-z", "--others", "--exclude-standard", "--", f":(glob)**/{BUILD_MARKER}")
    found = {marker.rpartition("/")[0] for marker in markers.split("\0")} - folders - {""}
    _ignore(folder, [f"/{literal(f)}/" for f in sorted(found)])


def _commit(root, message, amend=False):
    """Commit the changes of the project, except the build folders.

    Return the short hash, or "" with no git repository or no change.
    `amend` puts the changes in the last commit, and returns its hash even with no change.
    """
    if not _branch(root):
        return ""
    _ignore_build_folders(root)
    if _git(root, "status", "--porcelain")[1]:
        _git(root, "add", "--all")
        code, output = _git(root, "commit", "--quiet", *["--amend"] * amend, "--message", message)
        if code != 0:
            raise ProgressError(f"the commit failed: {output}")
    elif not amend:
        return ""
    return _git(root, "rev-parse", "--short", "HEAD")[1]


def _record(root, data, message, amend=False):
    """Save the progress file, then commit the changes of the project. A failed commit restores the file."""
    file = _file(root, data["feature"])
    before = file.read_text()
    _save(root, data)
    try:
        return _commit(root, message, amend)
    except ProgressError:
        file.write_text(before)
        raise


def _exclusive(operation):
    """Callers that change one feature at the same time go one after the other: its folder is the lock."""
    @functools.wraps(operation)
    def locked(root, feature, *arguments, **options):
        folder = _file(root, feature).parent
        if not fcntl or not folder.is_dir():
            return operation(root, feature, *arguments, **options)
        handle = os.open(folder, os.O_RDONLY)
        try:
            fcntl.flock(handle, fcntl.LOCK_EX)
            return operation(root, feature, *arguments, **options)
        finally:
            os.close(handle)
    return locked


def _has_company(data, task):
    """True when another task is in progress or can start: the task can run at the same time as it."""
    return any(other is not task and (other["status"] in ("dev", "review")
                                      or other["status"] == "new" and not _unfinished_dependencies(data, other))
               for other in data["tasks"])


def _subject(feature, task):
    """The message of the one commit of a task."""
    return f"{feature} {task['id']}: {task['title']}"


def _task_branch(feature, task):
    return f"tdd/{feature}/{task['id']}"


def _task_commit(root, message):
    """The short hash of the commit of a task: the last commit of the project root with this message, or ""."""
    found = _git(root, "log", "--format=%h %s", "--fixed-strings", f"--grep={message}")[1].splitlines()
    return next((line.partition(" ")[0] for line in found if line.partition(" ")[2] == message), "")


def _add_worktree(root, feature, task):
    """Give the task its own checkout of the last commit, on its own branch. Return '' or why it has none."""
    if not _branch(root):
        return "the project root is not the top folder of a git repository, on a branch"
    if _git(root, "rev-parse", "--verify", "--quiet", "HEAD")[0] != 0:
        return "the git repository has no commit"
    changes = _must(root, "status", "--porcelain").splitlines()
    if changes:
        names = ", ".join(line.split(maxsplit=1)[-1] for line in changes[:5]) + ", ..." * (len(changes) > 5)
        return f"uncommitted changes: {names} (a worktree starts from the last commit)"
    _ignore(root, [f"/{WORKTREES}/"])
    path = f"{WORKTREES}/{feature}/{task['id']}"
    code, output = _git(root, "worktree", "add", "--quiet", "-b", _task_branch(feature, task), path, "HEAD")
    if code != 0:
        return f"git worktree add failed: {output}"
    task["worktree"] = path
    return ""


def _merge_worktree(root, data, task, empty=False):
    """Bring the work of the task from its worktree to the root, as one commit. The root changes only at the end.

    Return '' when the root holds the work, or the merge conflict that the developer has to resolve.
    `empty` accepts a worktree that holds no change: the root then gets no commit.
    An earlier call can have merged the work before the tests failed in the root: the commit of the task is then in
    the history of the root, last or under the commits of other tasks, and the root gets no other commit.
    """
    tree, stays = Path(root) / task["worktree"], f"task '{task['id']}' stays in {task['status']}: "
    message = _subject(data["feature"], task)
    _ignore_build_folders(tree)
    _must(tree, "add", "--all")
    merging = _git(tree, "rev-parse", "--verify", "--quiet", "MERGE_HEAD")[0] == 0
    if merging or _git(tree, "diff", "--cached", "--quiet")[0] != 0:
        _must(tree, "commit", "--quiet", "--no-verify", "-m", message)
    merged = _task_commit(root, message)
    if merged and _must(tree, "rev-parse", "HEAD^{tree}") == _must(root, "rev-parse", merged + "^{tree}"):
        return ""  # The worktree did not change since its merge: it has nothing to bring, and nothing to merge.
    head = _must(root, "rev-parse", "HEAD")
    code, output = _git(tree, "merge", "--quiet", "--no-edit", "--no-verify", head)
    if code != 0:
        files = ", ".join(_git(tree, "diff", "--name-only", "--diff-filter=U")[1].splitlines())
        _git(tree, "merge", "--abort")
        if not files:
            raise ProgressError(f"{stays}in the worktree {task['worktree']}, `git merge {head}` failed: {output}")
        return (f"{files}: merge conflict with the last commit of the project root -> in the worktree "
                f"{task['worktree']}, run `git merge {head}`, keep the work of both sides and make the tests pass")
    content = _must(tree, "rev-parse", "HEAD^{tree}")
    if content == _must(root, "rev-parse", "HEAD^{tree}"):
        if empty or merged:
            return ""  # The root already holds all the work of the worktree.
        raise ProgressError(f"{stays}its worktree {task['worktree']} holds no change: develop the task in it")
    code, output = run_tests(data["test_command"], tree)
    if code != 0:
        raise ProgressError(f"{stays}the test command failed in the worktree {task['worktree']} "
                            f"(exit {code}): {data['test_command']}\n{output[-2000:]}")
    _must(root, "merge", "--quiet", "--ff-only", _must(root, "commit-tree", "-p", head, "-m", message, content))
    return ""


def _remove_worktree(root, feature, task, path):
    """Drop the worktree and the branch of a merged task, and the folders they leave empty."""
    _git(root, "worktree", "remove", "--force", path)
    _git(root, "branch", "-D", _task_branch(feature, task))
    for folder in (Path(root) / path).parents[:2]:
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()


def create(root, feature, test_command, tasks, real_test=True):
    """Write `~/specs/<project>/<feature>/progress.json` with every task in status new.

    `real_test` false makes a feature with no real test: it is finished when every task is done."""
    old = _stored(root, feature)
    if not isinstance(test_command, str) or not test_command.strip():
        raise ProgressError("the test command is empty")
    if not isinstance(real_test, bool):
        raise ProgressError("real_test is true or false")
    if not tasks:
        raise ProgressError("a feature needs at least one task")
    if old:
        if old["status"] == "closed":
            raise ProgressError(f"feature '{feature}' is closed: use another feature name")
        if any(t["status"] != "new" for t in old["tasks"]):
            raise ProgressError(f"feature '{feature}' has already started: it cannot be planned again")
    entries = []
    for task in tasks:
        task_id, title = str(task.get("id", "")).strip(), str(task.get("title", "")).strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]+", task_id):
            raise ProgressError(f"task id {task_id!r} must use only letters, digits, '-' and '_'")
        if not title:
            raise ProgressError(f"task '{task_id}' has no title")
        if any(e["id"] == task_id for e in entries):
            raise ProgressError(f"duplicate task id '{task_id}'")
        entries.append({
            "id": task_id, "title": title, "file": f"tasks/{task_id}.md",
            "depends_on": list(task.get("depends_on") or []), "status": "new", "rejections": 0, "note": "",
        })
    data = {"feature": feature, "root": "", "status": "open", "created": _now(), "test_command": test_command.strip(),
            "real_test": real_test, "tasks": entries, "review_comments": [], "real_tests": []}
    for entry in entries:
        for dependency in entry["depends_on"]:
            if dependency != entry["id"]:
                _task(data, dependency)
    _check_no_cycle(entries)
    _save(root, data)
    return data


def _view(root, feature, task):
    """A task with the full path of its task file: the file is not in the project."""
    return {**task, "path": str(_file(root, feature).parent / task["file"])}


def next_tasks(root, feature):
    """Say what to work on: `ready` lists the new tasks whose dependencies are all done.

    `real_test_now` is true when every task is done and the real tester must test the whole feature: `task_files`
    then gives the full path of every task file."""
    data = _load(root, feature)
    result = {"feature": feature, "folder": str(_file(root, feature).parent), "test_command": data["test_command"],
              "real_test": _real_test(data), "ready": [], "dev": [], "review": [], "waiting": []}
    for task in data["tasks"]:
        if task["status"] == "new":
            if _unfinished_dependencies(data, task):
                result["waiting"].append(task["id"])
            else:
                result["ready"].append(_view(root, feature, task))
        elif task["status"] != "done":
            result[task["status"]].append(_view(root, feature, task))
    result["real_test_now"] = _real_test_now(data)
    if result["real_test_now"]:
        result["task_files"] = [_view(root, feature, task)["path"] for task in data["tasks"]]
    result["finished"] = _finished(data)
    return result


def _start(root, data, task):
    """Refuse to start a task while a dependency is not done, then put the project on the branch of the feature."""
    blockers = _unfinished_dependencies(data, task)
    if blockers:
        raise ProgressError(f"task '{task['id']}' depends on tasks that are not done: {', '.join(blockers)}")
    _start_branch(root, data["feature"])


def _finish(root, data, task, field, note, direct=False):
    """Make a task done: merge its worktree, run the tests, keep the note in `field`, commit. Return the task.

    On a merge conflict the task is not done: it goes back to dev. `direct` is the direct close of a task: a
    worktree that holds no change is accepted.
    """
    feature = data["feature"]
    conflict = _merge_worktree(root, data, task, empty=direct) if "worktree" in task else ""
    if conflict:  # The merge rejects the task, as a review does: what the developer changes is checked again.
        task["note"], task["rejections"] = conflict, task["rejections"] + 1
        _move(task, "dev")
        _save(root, data)
        return _view(root, feature, task)
    code, output = run_tests(data["test_command"], Path(root))
    if code != 0:
        raise ProgressError(f"task '{task['id']}' stays in {task['status']}: the test command failed "
                            f"(exit {code}): {data['test_command']}\n{output[-2000:]}")
    task[field] = note.strip()
    _move(task, "done")
    merged, subject = task.pop("worktree", None), _subject(feature, task)
    # The merge of a worktree made the commit of the task: the rest goes in it while it is the last commit.
    amend = bool(merged) and _must(root, "log", "-1", "--format=%s") == subject
    commit = _record(root, data, subject, amend) or (_task_commit(root, subject) if merged else "")
    result = {**_view(root, feature, task), "commit": commit}
    if merged:
        _remove_worktree(root, feature, task, merged)
    return result


@_exclusive
def update(root, feature, task_id, status, note=""):
    """Move one task to its next status. Refuse any move the rules do not allow."""
    data = _load(root, feature)
    task, no_worktree = _task(data, task_id), ""
    if status == "real-testing":
        raise ProgressError("a task has no real test of its own: an approved task goes from review to done, and "
                            "the real tester tests the whole feature when every task is done")
    if status not in NEXT:
        raise ProgressError(f"unknown status '{status}': use one of {', '.join(NEXT)}")
    if data["status"] == "closed":
        raise ProgressError(f"feature '{feature}' is closed")
    allowed = NEXT[task["status"]]
    if status not in allowed:
        raise ProgressError(f"task '{task_id}' is '{task['status']}', it cannot become '{status}' "
                            f"(allowed: {', '.join(allowed) or 'none'})")
    if task["status"] == "new":
        _start(root, data, task)
        _ignore_build_folders(root)
        no_worktree = _add_worktree(root, feature, task) if _has_company(data, task) else ""
        if no_worktree and any("worktree" in other for other in data["tasks"]):
            raise ProgressError(f"task '{task_id}' stays new: it gets no worktree ({no_worktree}), and it cannot "
                                "share the project root with the tasks that run in their worktree")
    elif status == "dev":
        if not note.strip():
            raise ProgressError("a task sent back to dev needs a note with the remarks")
        task["rejections"] += 1
        task["note"] = note.strip()
    elif status == "done":
        if not note.strip().startswith("APPROVED"):
            raise ProgressError(f"task '{task_id}' stays in review: 'done' needs the output of the reviewer as "
                                "note, and its first line is APPROVED")
        return _finish(root, data, task, "review", note)
    _move(task, status)
    _save(root, data)
    result = _view(root, feature, task)
    return {**result, "no_worktree": no_worktree} if no_worktree else result


@_exclusive
def close_task(root, feature, task_id, note):
    """Move one task to done directly, whatever its status: it needs no output of the reviewer.

    The note says why. The rest is the move to done: the tests run, and the work of the task is one commit.
    """
    data = _load(root, feature)
    task = _task(data, task_id)
    if data["status"] == "closed":
        raise ProgressError(f"feature '{feature}' is closed")
    if task["status"] == "done":
        raise ProgressError(f"task '{task_id}' is already done")
    if not isinstance(note, str) or not note.strip():
        raise ProgressError("a task closed directly needs a note: why it is done with no review")
    if task["status"] == "new":
        _start(root, data, task)
    return _finish(root, data, task, "closed", note, direct=True)


@_exclusive
def set_real_test(root, feature, real_test):
    """Turn the real test of an open feature on or off. It decides if the feature is tested when every task is done.

    A real test that passed stays passed, and a task that fixes the remarks of a real test stays to do.
    """
    data = _load(root, feature)
    if not isinstance(real_test, bool):
        raise ProgressError("real_test is true or false")
    if data["status"] == "closed":
        raise ProgressError(f"feature '{feature}' is closed")
    data["real_test"] = real_test
    _save(root, data)
    return {"feature": feature, "real_test": real_test}


def _cases(root, data):
    """What the real test of a feature covers: each behavior of the spec (`B1`), and each acceptance criterion of
    each task file, with the id of its task (`T1 A1`). A file that is missing names no case."""
    folder = _file(root, data["feature"]).parent

    def ids(name, pattern):
        try:
            return list(dict.fromkeys(pattern.findall((folder / name).read_text(encoding="utf-8", errors="replace"))))
        except OSError:
            return []

    return ids("spec.md", BEHAVIOR) + [f"{task['id']} {criterion}" for task in data["tasks"]
                                       for criterion in ids(task["file"], CRITERION)]


def _fix_task(root, data, remarks):
    """Add the task that fixes the remarks of a failed real test, and write its task file. Return the task."""
    number = sum(test["verdict"] == "FAILED" for test in _real_tests(data)) + 1
    title = f"Fix the remarks of the real test {number}"
    while any(task["id"] == f"FIX{number}" for task in data["tasks"]):
        number += 1
    task = {"id": f"FIX{number}", "title": title, "file": f"tasks/FIX{number}.md", "depends_on": [], "status": "new",
            "rejections": 0, "note": ""}
    path = _file(root, data["feature"]).parent / task["file"]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(FIX_TASK.format(id=task["id"], title=title, remarks=remarks), encoding="utf-8")
    data["tasks"].append(task)
    return task


@_exclusive
def real_test_result(root, feature, output):
    """Keep the result of the real test of the whole feature: `output` is the whole output of the real tester.

    PASSED finishes the feature: it needs one line for each behavior of the spec and each acceptance criterion of
    each task. FAILED adds a task that fixes the remarks: the real test is done again when this task is done.
    """
    data = _load(root, feature)
    text = output.strip() if isinstance(output, str) else ""
    verdict, _, remarks = text.partition("\n")
    if data["status"] == "closed":
        raise ProgressError(f"feature '{feature}' is closed")
    if not _real_test(data):
        raise ProgressError(f"feature '{feature}' has no real test")
    left = [task["id"] for task in data["tasks"] if task["status"] != "done"]
    if left:
        raise ProgressError(f"the real test of feature '{feature}' comes when every task is done: "
                            f"{', '.join(left)} {'is' if len(left) == 1 else 'are'} not done")
    if not _real_test_now(data):
        raise ProgressError(f"the real test of feature '{feature}' has already passed")
    if verdict.strip() not in ("PASSED", "FAILED"):
        raise ProgressError("give the whole output of the real tester: its first line is PASSED or FAILED")
    verdict, lines = verdict.strip(), re.sub(r"[*`]", "", remarks)
    times = [entry["time"] for task in data["tasks"] for entry in task.get("history", [])]
    entry = {"started": max(times, default=None), "time": _now(), "verdict": verdict, "output": text}
    result = {"feature": feature, "verdict": verdict, "finished": verdict == "PASSED"}
    if verdict == "PASSED":
        missing = [case for case in _cases(root, data)
                   if not re.search(rf"^-\s*{re.escape(case)}\s*:", lines, re.MULTILINE)]
        if missing:
            raise ProgressError(
                f"the real test of feature '{feature}' has not passed: the output of the real tester has no line for "
                f"{', '.join(missing)}. A PASSED output has one line for each behavior of the spec and each "
                "acceptance criterion of each task, `- <id>: <what was done> -> <what was seen>`, and the id of a "
                "criterion has its task (`T1 A1`): start the real tester again on the whole feature")
    elif not re.search(r"^-\s*\S", lines, re.MULTILINE):
        raise ProgressError("a FAILED output has one line per remark, `- <id>: <what was done> -> <what was seen> -> "
                            "<what the spec expects>`: give the whole output of the real tester")
    else:
        entry["fix_task"] = _fix_task(root, data, remarks.strip())["id"]
        result["fix_task"] = _view(root, feature, _task(data, entry["fix_task"]))
    data["real_tests"] = [*_real_tests(data), entry]
    _save(root, data)
    return result


@_exclusive
def comment(root, feature, task_id, text):
    """Keep why the reviewer rejected a task: `text` is the whole output of the reviewer."""
    data = _load(root, feature)
    _task(data, task_id)
    if not isinstance(text, str) or not text.strip():
        raise ProgressError("a comment cannot be empty")
    if not text.strip().startswith("REJECTED"):
        raise ProgressError("the review comment is kept only for a rejection: give the whole output of the "
                            "reviewer, whose first line is REJECTED")
    if data["status"] == "closed":
        raise ProgressError(f"feature '{feature}' is closed")
    entry = {"task": task_id, "time": _now(), "comment": text.strip()}
    data.setdefault("review_comments", []).append(entry)
    _save(root, data)
    return {"feature": feature, **entry}


def _duration(seconds):
    if seconds is None:
        return "unknown"
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60:02d}s"
    return f"{seconds // 3600}h {seconds % 3600 // 60:02d}m"


def _times(task):
    """The time of a done task, in total and in each status held by an agent. None when its history is not whole.

    The history is whole when it holds every move to dev: one for the start, one for each rejection.
    """
    history = task.get("history", [])
    whole = sum(entry["status"] == "dev" for entry in history) == task["rejections"] + 1
    if task["status"] != "done" or not whole or history[0]["status"] != "dev":
        return None, None
    by_status = dict.fromkeys(AGENT_STATUSES, 0)
    for entry, after in zip(history, history[1:]):
        if entry["status"] in by_status:  # Not `real-testing`: the status of a task in a file written before.
            by_status[entry["status"]] += _seconds(entry["time"], after["time"])
    return _seconds(history[0]["time"], history[-1]["time"]), by_status


def summary(root, feature):
    """Give, for each task, its attempts, its time and why the reviewer rejected it, and the real tests of the feature."""
    data = _load(root, feature)
    tasks, rows = [], []
    for task in data["tasks"]:
        seconds, by_status = _times(task)
        closed_new = [entry["status"] for entry in task.get("history", [])] == ["done"]  # Closed before it started.
        attempts = 0 if task["status"] == "new" or closed_new else task["rejections"] + 1
        tasks.append({"id": task["id"], "title": task["title"], "status": task["status"], "attempts": attempts,
                      "rejections": task["rejections"], "seconds": seconds, "seconds_by_status": by_status,
                      "closed": task.get("closed", ""),
                      "review_comments": [{"time": c["time"], "comment": c["comment"]}
                                          for c in data.get("review_comments", []) if c["task"] == task["id"]]})
        cells = [task["id"], task["title"], str(attempts), _duration(seconds),
                 *(_duration(by_status and by_status[name]) for name in AGENT_STATUSES)]
        rows.append("| " + " | ".join(cells) + " |")
    real_tests = [{"verdict": test["verdict"], "time": test["time"],
                   "seconds": test["started"] and _seconds(test["started"], test["time"]),
                   "output": test["output"], "fix_task": test.get("fix_task", "")} for test in _real_tests(data)]
    times = [entry["time"] for task in data["tasks"] for entry in task.get("history", [])]
    times += [test["time"] for test in real_tests]
    total = _seconds(min(times), max(times)) if all(task["seconds"] is not None for task in tasks) else None
    lines = [f"Total time: {_duration(total)}, from the first start to the last {'real test' if real_tests else 'done'}."]
    if real_tests:
        failed = sum(test["verdict"] == "FAILED" for test in real_tests)
        spent = None if None in [test["seconds"] for test in real_tests] else sum(t["seconds"] for t in real_tests)
        lines[:0] = [f"Real test of the whole feature: {len(real_tests)} run{'s' * (len(real_tests) != 1)}, "
                     f"{_duration(spent)} ({failed} failed, {len(real_tests) - failed} passed).", ""]
    head = ["| Task | Title | Attempts | Time | " + " | ".join(AGENT_STATUSES.values()) + " |",
            "|---" * (4 + len(AGENT_STATUSES)) + "|"]
    return {"feature": feature, "folder": str(_file(root, feature).parent), "status": data["status"],
            "real_test": _real_test(data), "finished": _finished(data), "seconds": total,
            "tasks": tasks, "real_tests": real_tests, "table": "\n".join(head + rows + [""] + lines)}


def status(root, feature=None):
    """Summarize one feature, or every feature when no name is given."""
    if feature is None:
        files = sorted(_project(root).glob("*/progress.json"))
        return [status(root, file.parent.name) for file in files if not _owner(root, json.loads(file.read_text()))]
    data = _load(root, feature)
    counts = {name: sum(t["status"] == name for t in data["tasks"]) for name in NEXT}
    remaining = [t["id"] for t in data["tasks"] if t["status"] != "done"]
    return {"feature": feature, "status": data["status"], "real_test": _real_test(data), "counts": counts,
            "tasks": {t["id"]: t["status"] for t in data["tasks"]},
            "rejections": {t["id"]: t["rejections"] for t in data["tasks"]},
            "remaining": remaining, "real_test_now": _real_test_now(data),
            "real_tests": [test["verdict"] for test in _real_tests(data)], "finished": _finished(data)}


def dashboard(root, feature=None):
    """Give the text to show to a human: one block per feature, one line per task."""
    blocks = []
    for name in [feature] if feature else [summary["feature"] for summary in status(root)]:
        data = _load(root, name)
        rows = [("TASK", "STATUS", "REJECTIONS", "TITLE")] + [
            (t["id"], t["status"], str(t["rejections"]), t["title"])
            for t in data["tasks"]]
        widths = [max(len(row[column]) for row in rows) for column in range(3)] + [0]
        done = sum(t["status"] == "done" for t in data["tasks"])
        option = "" if _real_test(data) else ", no real test"
        verdicts = [test["verdict"] for test in _real_tests(data)]
        real_test = (", real test to do" if _real_test_now(data) else ", real test passed" if "PASSED" in verdicts[-1:]
                     else f", real test failed {len(verdicts)} time{'s' * (len(verdicts) != 1)}" if verdicts else "")
        lines = [f"{name} ({data['status']}{option}): {done} of {len(data['tasks'])} tasks done{real_test}"]
        lines += ["  " + "  ".join(cell.ljust(width) for cell, width in zip(row, widths)) for row in rows]
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) or f"No feature: {_project(root)} holds no progress.json."


def _close(root, data):
    """Close an open feature when every task is done, its real test has passed and the test command passes.

    Return the problems."""
    feature = data["feature"]
    if data["status"] != "open":
        return []
    problems = [f"{feature}: task {t['id']} is '{t['status']}', not 'done'"
                for t in data["tasks"] if t["status"] != "done"]
    if _real_test_now(data):
        problems = [f"{feature}: every task is done, but the real test of the whole feature has not passed"]
    if problems:
        return problems
    code, output = run_tests(data["test_command"], Path(root))
    if code != 0:
        return [f"{feature}: test command failed: {data['test_command']}",
                *(f"  {line}" for line in output.splitlines()[-10:])]
    data["status"] = "closed"
    _save(root, data)
    return []


def verify(root):
    """Check every open, started feature. Return the problems, or [] when there is none.

    A feature with all tasks done, a real test that passed if it has one, and a passing test command becomes closed.
    """
    problems = []
    for summary in status(root):
        data = _load(root, summary["feature"])
        if any(t["status"] != "new" for t in data["tasks"]):
            problems += [f"FAIL: {line}" for line in _close(root, data)]
    return problems


@_exclusive
def close_feature(root, feature):
    """Close one feature: every task is done, its real test has passed and the test command passes.

    No push and no pull request."""
    problems = _close(root, _load(root, feature))
    if problems:
        raise ProgressError("\n".join(problems))
    return status(root, feature)


def open_pull_request(root, branch, title, body):
    """Open the pull request of a pushed branch with the GitHub command line. Return (exit code, output)."""
    return _run(["gh", "pr", "create", "--head", branch, "--title", title, "--body", body], root)


def pull_request(root, feature):
    """Close a finished feature, push its branch and open its pull request."""
    data = _load(root, feature)
    problems = _close(root, data)
    if problems:
        raise ProgressError("\n".join(problems))
    branch = _branch(root)
    if not branch:
        raise ProgressError("no pull request: the project is not on a branch of a git repository")
    code, output = _git(root, "ls-remote", "--symref", "origin", "HEAD")
    if code != 0:
        raise ProgressError(f"no pull request: the remote 'origin' does not answer: {output}")
    if output.startswith(f"ref: refs/heads/{branch}\t"):
        raise ProgressError(f"no pull request: the feature is on the default branch '{branch}'")
    code, output = _git(root, "push", "--set-upstream", "origin", branch)
    if code != 0:
        raise ProgressError(f"no pull request: the push of the branch '{branch}' failed: {output}")
    tasks = "\n".join(f"- {t['id']}: {t['title']}" for t in data["tasks"])
    body = (f"Feature `{feature}`, developed with the tdd-loop workflow.\n\n"
            f"{tasks}\n\nTest command: `{data['test_command']}`")
    for name in ("spec.md", "summary.md"):  # They are not in the branch: the pull request shows them.
        file = _file(root, feature).with_name(name)
        if file.is_file():
            body += "\n\n" + file.read_text(encoding="utf-8", errors="replace").strip()
    code, output = open_pull_request(root, branch, feature, body)
    if code != 0:
        raise ProgressError(f"the branch '{branch}' is pushed, but the pull request is not open: {output}")
    return {"feature": feature, "branch": branch, "url": (output.splitlines() or [""])[-1]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=".", help="project root (default: current folder)")
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("create", help="create progress.json from a JSON task list")
    add.add_argument("feature")
    add.add_argument("--test-command", required=True)
    add.add_argument("--tasks", default="-", help="JSON file with the task list (default: standard input)")
    add.add_argument("--no-real-test", action="store_true", help="no real test of the feature when its tasks are done")
    move = commands.add_parser("update", help="move one task to its next status")
    move.add_argument("feature")
    move.add_argument("task")
    move.add_argument("status", choices=list(NEXT))
    move.add_argument("--note", default="")
    close = commands.add_parser("close-task", help="move one task to done directly, whatever its status")
    close.add_argument("feature")
    close.add_argument("task")
    close.add_argument("note", help="why the task is done with no review")
    commands.add_parser("close-feature", help="close a finished feature, with no pull request").add_argument("feature")
    option = commands.add_parser("real-test", help="turn the real test of a feature on or off")
    option.add_argument("feature")
    option.add_argument("real_test", choices=["on", "off"])
    tested = commands.add_parser("real-test-result", help="keep the output of the real tester for the whole feature")
    tested.add_argument("feature")
    tested.add_argument("output", help="the whole output of the real tester: its first line is PASSED or FAILED")
    commands.add_parser("next", help="list the tasks to work on").add_argument("feature")
    note = commands.add_parser("review-comment", help="keep why the reviewer rejected a task")
    note.add_argument("feature")
    note.add_argument("task")
    note.add_argument("comment")
    commands.add_parser("summary", help="give the attempts, the time and the comments of each task, and the real tests"
                        ).add_argument("feature")
    show = commands.add_parser("status", help="show the dashboard of one or every feature: its tasks and their status")
    show.add_argument("feature", nargs="?")
    show.add_argument("--json", action="store_true", help="print the summary as JSON instead of the dashboard")
    commands.add_parser("verify", help="exit 1 while a started feature has unfinished tasks or failing tests")
    commands.add_parser("pr", help="close a finished feature, push its branch and open its pull request"
                        ).add_argument("feature")
    args = parser.parse_args(argv)
    try:
        if args.command == "verify":
            problems = verify(args.root)
            print("\n".join(problems) if problems else "{}")
            return 1 if problems else 0
        if args.command == "create":
            text = sys.stdin.read() if args.tasks == "-" else Path(args.tasks).read_text()
            result = create(args.root, args.feature, args.test_command, json.loads(text), not args.no_real_test)
        elif args.command == "update":
            result = update(args.root, args.feature, args.task, args.status, args.note)
        elif args.command == "close-task":
            result = close_task(args.root, args.feature, args.task, args.note)
        elif args.command == "close-feature":
            result = close_feature(args.root, args.feature)
        elif args.command == "real-test":
            result = set_real_test(args.root, args.feature, args.real_test == "on")
        elif args.command == "real-test-result":
            result = real_test_result(args.root, args.feature, args.output)
        elif args.command == "next":
            result = next_tasks(args.root, args.feature)
        elif args.command == "pr":
            result = pull_request(args.root, args.feature)
        elif args.command == "review-comment":
            result = comment(args.root, args.feature, args.task, args.comment)
        elif args.command == "summary":
            result = summary(args.root, args.feature)
        elif args.json:
            result = status(args.root, args.feature)
        else:
            print(dashboard(args.root, args.feature))
            return 0
    except (ProgressError, ValueError, OSError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
