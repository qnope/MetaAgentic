#!/usr/bin/env python3
"""Web view of the progress of the tdd-loop workflow: which agent works on which task now. Standard library only.

The developer and the reviewer work on one task. The real tester works on the whole feature, when every task is done.

One page shows every project: the features of all the projects are in `~/specs/<project>/<feature>/`.
Start it from any folder: `python3 mcp-servers/tdd-progress/web.py`, then open the address it prints.
`--specs <folder>` gives another folder than `~/specs`.
The page `web.html` asks `/api/progress` every second: the answer is read again from each
`<specs>/<project>/<feature>/progress.json`, its `spec.md` and its `summary.md`.
A feature is shown as soon as it has a `spec.md`, with the title and the status of this spec: it needs no task.
`/api/transcript/<agent id>` gives what one agent said, thought and did. Claude Code writes it in its own folder,
`~/.claude/projects/<project>/<session>/subagents/agent-<agent id>.jsonl`, and Cursor in
`~/.cursor/projects/<project>/agent-transcripts/<conversation>/subagents/<agent id>.jsonl`.
Both name `<project>` after the path of the project root: each progress file gives it in its field `root`.
This program changes no file.
"""
import argparse
import functools
import json
import os
import re
import sys
import threading
import time
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

sys.dont_write_bytecode = True  # No __pycache__ in the project.
import progress  # noqa: E402

# The status of a task says which agent holds it. The real tester holds the whole feature, not a task.
AGENTS = {"dev": "tdd-developer", "review": "tdd-reviewer"}
REAL_TESTER = "tdd-real-tester"
# The list of a progress file that keeps why a task was rejected -> the agent that rejected it. `user_comments` is in
# a file written before: the user is the real tester, which then tested each task.
REJECTED_BY = {"review_comments": "tdd-reviewer", "user_comments": REAL_TESTER}
MAX_EVENTS = 100
# The file of the spec of a feature. It is also the key of the status of the spec, next to the ids of the tasks, in
# what the view saw: no task id has a dot. REAL_TEST is the key of the real test of the feature: no task id has a space.
SPEC, REAL_TEST = "spec.md", "real test"
SPEC_TITLE = re.compile(r"^#[ \t]+(\S.*?)[ \t]*$", re.MULTILINE)       # The first heading: `# Spec: login`.
SPEC_STATUS = re.compile(r"^Status:[ \t]*(\S.*?)[ \t]*$", re.MULTILINE)  # `Status: draft`, then `Status: approved`.
PAGE = Path(__file__).with_name("web.html")
AGENT_ID = re.compile(r"[A-Za-z0-9_-]+")
QUERY = re.compile(r"\s*<user_query>\s*(.*?)\s*</user_query>\s*", re.DOTALL)  # How Cursor wraps a prompt.
TURN_END = ("turn_ended", "turn_end")  # The type of the last line of a Cursor transcript whose agent has finished.
MAX_TEXT, MAX_OUTPUT = 20000, 6000  # Characters of one message, and of one tool input or output.
# The input of a tool that says best what the call does.
SUMMARY = ("command", "file_path", "notebook_path", "path", "pattern", "url", "query", "description", "prompt")


@functools.lru_cache(maxsize=None)
def _task_file(project):
    """The pattern of a task file of a project: `<project>/<feature>/tasks/<task>.md`, after any folder of specs.

    The prompt that starts an agent names the file of its task: that names the feature and the task."""
    return re.compile(r"(?:^|[/\\])" + re.escape(project)
                      + r"[/\\]([a-z0-9]+(?:-[a-z0-9]+)*)[/\\]tasks[/\\]([A-Za-z0-9_-]+)\.md")


@functools.lru_cache(maxsize=None)
def _spec_file(project):
    """The pattern of the spec of a feature of a project: `<project>/<feature>/spec.md`.

    The prompt that starts the real tester names the spec of its feature, and can name no task file."""
    return re.compile(r"(?:^|[/\\])" + re.escape(project) + r"[/\\]([a-z0-9]+(?:-[a-z0-9]+)*)[/\\]spec\.md")


def _named(project, prompt):
    """What the prompt of an agent names: (feature, task), (feature, None) with a spec and no task file, or None."""
    task, spec = _task_file(project).search(prompt), _spec_file(project).search(prompt)
    return (task[1], task[2]) if task else (spec[1], None) if spec else None


def _short(path):
    """A path as the page shows it: `~/...` when it is in the home folder."""
    try:
        return (Path("~") / path.relative_to(Path.home().resolve())).as_posix()
    except ValueError:
        return str(path)


def _time(text):
    """Turn the time of a transcript line (ISO 8601, in UTC) into seconds. None when there is none."""
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()
    except (AttributeError, TypeError, ValueError):
        return None


def _cut(text, limit):
    return text if len(text) <= limit else text[:limit] + f"\n... ({len(text) - limit} more characters)"


def _text(content):
    """The text of a message or of a tool output: a string, or a list of blocks."""
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    return "\n".join(block.get("text", "") if block.get("type") == "text" else f"[{block.get('type')}]"
                     for block in content if isinstance(block, dict))


def _prompt(text):
    """The text of a prompt, without the tags that Cursor puts around it."""
    wrapped = QUERY.fullmatch(text)
    return wrapped[1] if wrapped else text


def _summary(tool_input):
    if isinstance(tool_input, dict):
        for key in SUMMARY:
            if isinstance(tool_input.get(key), str) and tool_input[key].strip():
                return _cut(tool_input[key].strip().splitlines()[0], 200)
    return ""


def _steps(path):
    """Read a transcript. Return what the agent was told, said, thought and did, in order.

    A tool call is one step: its output is added to it when it comes. A line of Claude Code has `type` and `timestamp`;
    a line of Cursor has only `role`: no time, and no output of its tool calls.
    """
    steps, calls = [], {}
    with path.open(encoding="utf-8", errors="replace") as lines:
        for text in lines:
            try:
                entry = json.loads(text)
                if not isinstance(entry, dict) or entry.get("isMeta"):
                    continue
                role = entry.get("type") if entry.get("type") in ("user", "assistant") else entry.get("role")
                if role not in ("user", "assistant"):
                    continue
                at, content = _time(entry.get("timestamp")), entry["message"]["content"]
                if isinstance(content, str):
                    content = [{"type": "text", "text": content}]
                for block in content:
                    kind = block.get("type") if isinstance(block, dict) else None
                    if kind == "text":
                        text = block.get("text", "")
                        steps.append({"kind": "text" if role == "assistant" else "prompt", "time": at,
                                      "text": _cut(text if role == "assistant" else _prompt(text), MAX_TEXT)})
                    elif kind == "thinking":
                        duration = entry.get("thinkingDurationMs")
                        steps.append({"kind": "thinking", "time": at, "text": _cut(block.get("thinking") or "", MAX_TEXT),
                                      "seconds": duration / 1000 if isinstance(duration, (int, float)) else None})
                    elif kind == "tool_use":
                        call = {"kind": "tool", "time": at, "name": str(block.get("name", "")),
                                "summary": _summary(block.get("input")),
                                "input": _cut(json.dumps(block.get("input"), indent=2, ensure_ascii=False), MAX_OUTPUT),
                                "result": None, "error": False}
                        calls[block.get("id")] = call
                        steps.append(call)
                    elif kind == "tool_result" and block.get("tool_use_id") in calls:
                        call = calls[block["tool_use_id"]]
                        call["result"] = _cut(_text(block.get("content")), MAX_OUTPUT)
                        call["error"] = block.get("is_error") is True
            except (ValueError, LookupError, TypeError, AttributeError):
                continue
    return steps


def _claude_folders(root):
    """The folders where Claude Code keeps the sessions started in the project root.

    Claude Code names the folder after the path, each character that is not a letter or a digit replaced by `-`.
    A name longer than 200 characters is cut at 200 and ends with a hash.
    """
    projects = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
    name = re.sub(r"[^a-zA-Z0-9]", "-", str(root))
    return [projects / name] if len(name) <= 200 else sorted(projects.glob(name[:200] + "-*"))


def _cursor_folders(root):
    """The folders where Cursor keeps the conversations started in the project root.

    Cursor names the folder after the path: each `/` and `.` becomes `-`, a run of `-` becomes one `-`, and the `-` at
    both ends go. A folder whose file `.workspace-trusted` names the project root is one too.
    """
    projects = Path(os.environ.get("CURSOR_CONFIG_DIR") or Path.home() / ".cursor") / "projects"
    name = re.sub(r"-+", "-", re.sub(r"[/.]", "-", str(root))).strip("-")
    found = [projects / name] if (projects / name).is_dir() else []
    for trusted in projects.glob("*/.workspace-trusted"):
        try:
            if Path(json.loads(trusted.read_text())["workspacePath"]).resolve() == root and trusted.parent not in found:
                found.append(trusted.parent)
        except (OSError, ValueError, LookupError, TypeError):
            continue
    return found


def _last_line(path):
    """The last line of a file, read from its end."""
    with path.open("rb") as file:
        file.seek(max(0, file.seek(0, os.SEEK_END) - 4096))
        lines = file.read().decode("utf-8", errors="replace").strip().splitlines()
    return lines[-1] if lines else ""


def _state(data, task):
    """What the page shows for a task: its status, or `waiting` or `ready` for a new task."""
    if task["status"] == "new":
        return "waiting" if progress._unfinished_dependencies(data, task) else "ready"
    return task["status"]


def _comments(data, task):
    """Why a task was rejected, oldest first: the agent that rejected it, the attempt, the time and the comment.

    The attempt is the number of moves to `review` made before the comment: each attempt of the developer goes to the
    reviewer once, and the reviewer or the real tester rejects it before the next attempt. It is None when the history
    of the task has no such move (a task started before the tool kept the times).
    """
    reviews = [_time(entry["time"]) for entry in task.get("history", []) if entry["status"] == "review"]
    found = [{"agent": agent, "time": _time(entry["time"]), "comment": entry["comment"]}
             for key, agent in REJECTED_BY.items() for entry in data.get(key, []) if entry["task"] == task["id"]]
    for comment in found:
        at = comment["time"]
        comment["attempt"] = sum(review is not None and at is not None and review <= at for review in reviews) or None
    return sorted(found, key=lambda comment: comment["time"] or 0)


def _created(data, updated):
    """When a feature was created: its field `created`. A file written before this field has the first move of its
    tasks instead, and a file with no move has the time of its last write."""
    times = [_time(entry["time"]) for task in data["tasks"] for entry in task.get("history", [])]
    return _time(data.get("created")) or min(filter(None, times), default=None) or updated


def _real_test(data):
    """The real test of a feature as the page shows it: its state, since when, and each real test, oldest first.

    The state is `testing` when every task is done and the real tester has the whole feature, `passed` when its last
    real test passed, `waiting` while a task is not done, and None when the feature waits for no real test: it has
    none, or it is closed. `since` is when the real tester got the feature: the time of the last move of a task."""
    tests = [{"verdict": test["verdict"], "started": _time(test.get("started")), "time": _time(test["time"]),
              "output": test["output"], "fix_task": test.get("fix_task")} for test in progress._real_tests(data)]
    moves = [_time(entry["time"]) for task in data["tasks"] for entry in task.get("history", [])]
    state = ("testing" if progress._real_test_now(data) else "passed" if tests and tests[-1]["verdict"] == "PASSED"
             else "waiting" if progress._real_test(data) and data["status"] == "open" else None)
    since = max(filter(None, moves), default=None) if state == "testing" else None
    return {"real_test_state": state, "real_test_since": since, "real_tests": tests}


def _summary_file(path):
    """The text of `summary.md` next to a progress file: the summary that the skill tdd-summary wrote. None when
    there is none."""
    try:
        return _cut(path.with_name("summary.md").read_text(encoding="utf-8", errors="replace"), MAX_TEXT)
    except OSError:
        return None


def _spec(folder):
    """The spec of a feature as the page shows it: its title, its status and the time of its last write. None when
    the folder has no `spec.md` that can be read.

    The title is the first heading of the file, else the name of the feature. The status is what its line `Status:`
    says: the skill tdd-elaborate writes `draft`, then `approved`. It is None when the file has no such line."""
    try:
        with (folder / SPEC).open(encoding="utf-8", errors="replace") as file:
            text = file.read(MAX_TEXT)
        updated = (folder / SPEC).stat().st_mtime
    except OSError:
        return None
    title, status = SPEC_TITLE.search(text), SPEC_STATUS.search(text)
    return {"title": title[1] if title else folder.name, "status": status[1] if status else None, "updated": updated}


def _feature(folder):
    """Read the folder of one feature. Return the feature as the page shows it, or with `error` when its progress file
    cannot be used. None when the folder has no progress file and no spec.

    `project` is the name of the folder that holds the feature. `root` is the project root that the progress file
    names, or None. `folder` is the folder of the feature, as the page shows it. `created` is when the feature was
    created: the page shows the newest feature first. `summary` is its summary file. `spec` is its spec, or None.
    `real_test` is False when the progress file says that the feature has no real test, and None with no such file.
    `real_test_state`, `real_test_since` and `real_tests` are the real test of the whole feature: see `_real_test`.
    A feature that has a spec and no progress file has no task yet: its status is None, and it is dated by the last
    write of its spec."""
    path, spec = folder / "progress.json", _spec(folder)
    feature = {"project": folder.parent.name, "feature": folder.name, "root": None, "folder": _short(folder),
               "updated": None, "created": None, "summary": _summary_file(path), "spec": spec, "real_test": None,
               "real_test_state": None, "real_test_since": None, "real_tests": [], "real_test_runs": []}
    if not path.exists():
        return spec and {**feature, "status": None, "test_command": None, "tasks": [],
                         "updated": spec["updated"], "created": spec["updated"]}
    try:
        feature["updated"] = feature["created"] = path.stat().st_mtime
        data = progress._read(path)
        feature["root"] = data.get("root") if isinstance(data.get("root"), str) and data.get("root") else None
        tasks = []
        for task in data["tasks"]:
            state = _state(data, task)
            tasks.append({
                "id": task["id"], "title": task["title"], "status": task["status"], "state": state,
                "agent": AGENTS.get(state), "rejections": task["rejections"],
                "waiting_for": progress._unfinished_dependencies(data, task) if state == "waiting" else [],
                "note": task.get("note", ""), "review": task.get("review", ""),
                "real_testing": task.get("real_testing", ""), "worktree": task.get("worktree"), "since": None,
                "comments": _comments(data, task),
            })
        return {**feature, "status": data["status"], "test_command": data["test_command"], "tasks": tasks,
                "created": _created(data, feature["updated"]), "real_test": progress._real_test(data),
                **_real_test(data)}
    except (OSError, ValueError, LookupError, TypeError, AttributeError, progress.ProgressError) as error:
        reason = f"{type(error).__name__}: {error}"
        return {**feature, "error": f"{feature['folder']}/progress.json cannot be used ({reason})"}


class View:
    """What the page shows: every feature of every project of a folder of specs.

    It keeps the status of each task it saw, to say what changed since, and when."""

    def __init__(self, specs):
        self.specs = Path(specs).expanduser().resolve()
        # (project, feature) -> {None: status of the feature, SPEC: of its spec, task id: of the task, REAL_TEST: the
        # state of its real test}
        self.seen = {}
        self.since = {}   # (project, feature, task id or SPEC) -> time of the last change that was seen
        self.events = []  # The changes that were seen, newest first.
        self.prompts = {}  # transcript -> (feature, task, start) named by its first line, or None: it never changes.
        self.first = {}    # Cursor transcript -> the text of its first line: it never changes.
        self.calls = {}    # Cursor transcript of a main agent -> (its time, the subagents it started: (agent, prompt))
        self.lock = threading.Lock()

    def _run(self, meta, project):
        """Read the metadata of one agent, started in the root of a project. Return its run, or None when it is not an
        agent of the workflow on a task or a feature of this project.

        The task of a run is None when its prompt names a spec and no task file: only the real tester has such a run."""
        agent_id = meta.name.removeprefix("agent-").removesuffix(".meta.json")
        try:
            data = json.loads(meta.read_text())
            agent = str(data.get("agentType", "")).rpartition(":")[2]
            if agent not in (*AGENTS.values(), REAL_TESTER) or not AGENT_ID.fullmatch(agent_id):
                return None
            transcript = meta.with_name(f"agent-{agent_id}.jsonl")
            if transcript not in self.prompts:
                with transcript.open(encoding="utf-8", errors="replace") as lines:
                    first = json.loads(lines.readline())
                found = _named(project, _text(first["message"]["content"]))
                self.prompts[transcript] = found and (*found, _time(first.get("timestamp")))
        except (OSError, ValueError, LookupError, TypeError, AttributeError):
            return None
        if not self.prompts[transcript] or (self.prompts[transcript][1] is None and agent != REAL_TESTER):
            return None
        feature, task, started = self.prompts[transcript]
        return {"id": agent_id, "agent": agent, "project": project, "feature": feature, "task": task,
                "started": started, "finished": data.get("finished") is True, "source": "claude",
                "transcript": transcript, "updated": started}

    def _started(self, path):
        """The subagents that a Cursor main agent started: (agent, prompt), from the tool calls of its transcript."""
        stamp = path.stat().st_mtime_ns
        if self.calls.get(path, (None,))[0] != stamp:
            found = []
            with path.open(encoding="utf-8", errors="replace") as lines:
                for text in lines:
                    if '"subagent_type"' not in text:
                        continue
                    try:
                        for block in json.loads(text)["message"]["content"]:
                            if block.get("type") == "tool_use" and isinstance(block["input"].get("subagent_type"), str):
                                found.append((block["input"]["subagent_type"].rpartition(":")[2],
                                              str(block["input"].get("prompt") or "").strip()))
                    except (ValueError, LookupError, TypeError, AttributeError):
                        continue
            self.calls[path] = (stamp, found)
        return self.calls[path][1]

    def _cursor_run(self, path, project):
        """Read one Cursor subagent, started in the root of a project. Return its run, or None when it is not an agent
        of the workflow on a task of this project.

        Cursor writes neither the agent nor a time in the transcript. The agent comes from the call of the main agent
        whose prompt is in the first line of the subagent: the longest one. With no such call, the agent is None.
        The runs of a task follow one another: the time of the last change of the file gives their order.
        """
        try:
            if path not in self.first:
                with path.open(encoding="utf-8", errors="replace") as lines:
                    self.first[path] = _prompt(_text(json.loads(lines.readline())["message"]["content"]))
            prompt, found = self.first[path], _named(project, self.first[path])
            if not found or not AGENT_ID.fullmatch(path.stem):
                return None
            main = path.parent.parent / f"{path.parent.parent.name}.jsonl"
            calls = sorted((len(text), agent) for agent, text in (self._started(main) if main.exists() else [])
                           if text and text in prompt)
            agent = calls[-1][1] if calls else None
            if (agent is not None and agent not in (*AGENTS.values(), REAL_TESTER)
                    or found[1] is None and agent != REAL_TESTER):
                return None
            stat = path.stat()
            try:
                finished = json.loads(_last_line(path)).get("type") in TURN_END
            except (ValueError, AttributeError):
                finished = False
        except (OSError, ValueError, LookupError, TypeError, AttributeError):
            return None
        return {"id": path.stem, "agent": agent, "project": project, "feature": found[0], "task": found[1],
                "started": None, "finished": finished, "source": "cursor",
                "transcript": path, "updated": stat.st_mtime}

    def _features(self):
        """Read every feature of every project, newest first. Two features of the same time: by project, then by name.

        A feature is a folder that holds a progress file or a spec."""
        folders = sorted({path.parent for name in ("progress.json", SPEC) for path in self.specs.glob(f"*/*/{name}")})
        return sorted(filter(None, map(_feature, folders)), key=lambda feature: -(feature["created"] or 0))

    def _runs(self, features):
        """Every run of an agent of the workflow in the projects of the features, oldest first, by agent id.

        The agents of a project were started in its root: Claude Code and Cursor name the folder of their transcripts
        after it. A feature whose progress file names no root has no run.
        A run of the real tester is a run on the whole feature: its task is None. One exception: a task of a file
        written before, which had its own real test (it keeps its output or its rejection), keeps these runs."""
        own = {(feature["project"], feature["feature"], task["id"])
               for feature in features for task in feature.get("tasks", ())
               if task["real_testing"] or any(comment["agent"] == REAL_TESTER for comment in task["comments"])}
        runs = []
        for project, root in sorted({(feature["project"], feature["root"]) for feature in features if feature["root"]}):
            metas = sorted(meta for folder in _claude_folders(Path(root))
                           for meta in folder.glob("*/subagents/**/agent-*.meta.json"))
            cursor = sorted(path for folder in _cursor_folders(Path(root))
                            for path in folder.glob("agent-transcripts/*/subagents/*.jsonl"))
            runs += [*(self._run(meta, project) for meta in metas), *(self._cursor_run(path, project) for path in cursor)]
        runs = [{**run, "task": None} if run["agent"] == REAL_TESTER
                and (run["project"], run["feature"], run["task"]) not in own else run for run in filter(None, runs)]
        return {run["id"]: run for run in sorted(runs, key=lambda run: run["started"] or run["updated"] or 0)}

    def transcript(self, agent_id):
        """What one agent was told, said, thought and did, and its summary. None when it is not a run of a project.

        The summary of a finished run is its last message, when no tool call comes after it: the output that the agent
        gives back to the main agent. It is None while the agent works."""
        if not isinstance(agent_id, str) or not AGENT_ID.fullmatch(agent_id):
            return None
        with self.lock:
            run = self._runs(self._features()).get(agent_id)
        if run is None:
            return None
        try:
            steps = _steps(run["transcript"])
        except OSError:
            return None
        last = next((step for step in reversed(steps) if step["kind"] in ("text", "tool")), None)
        summary = last["text"] if run["finished"] and last and last["kind"] == "text" else None
        return {**{key: value for key, value in run.items() if key != "transcript"}, "steps": steps, "summary": summary}

    def _compare(self, feature):
        """Record what changed in a feature since the last look: the status of the feature, of its spec and of each
        task, and the state of its real test.

        A status that appears is not a change: a new task, or the status of a feature that gets its tasks. The time of
        a change is the time of the file that holds the status: the spec for its own status, else the progress file.
        The real test comes last: when the last task is done, the real tester gets the feature after it."""
        name, spec = (feature["project"], feature["feature"]), feature["spec"] or {}
        now = {None: feature["status"], SPEC: spec.get("status"),
               **{task["id"]: task["status"] for task in feature["tasks"]}, REAL_TEST: feature["real_test_state"]}
        before, self.seen[name] = self.seen.get(name, now), now
        for key, status in now.items():
            if None not in (before.get(key), status) and before[key] != status:
                at = spec["updated"] if key == SPEC else feature["updated"]
                self.since[(*name, key)] = at
                self.events.insert(0, {"time": at, "project": name[0], "feature": name[1],
                                       "task": None if key in (SPEC, REAL_TEST) else key, "spec": key == SPEC,
                                       "real_test": key == REAL_TEST, "from": before[key], "to": status})
        del self.events[MAX_EVENTS:]
        for task in feature["tasks"]:
            task["since"] = self.since.get((*name, task["id"]))

    def snapshot(self):
        """Read every feature of every project. Return the features, the agents at work and the changes seen."""
        with self.lock:
            features = self._features()
            runs = {}
            for run in self._runs(features).values():
                runs.setdefault((run["project"], run["feature"], run["task"]), []).append(
                    {key: run[key] for key in ("id", "agent", "started", "finished", "source")})
            for feature in features:
                if "error" not in feature:
                    self._compare(feature)
                    feature["real_test_runs"] = runs.get((feature["project"], feature["feature"], None), [])
                for task in feature.get("tasks", ()):
                    task["runs"] = runs.get((feature["project"], feature["feature"], task["id"]), [])
            agents = [{"agent": task["agent"], "project": feature["project"], "feature": feature["feature"],
                       "task": task["id"], "title": task["title"], "rejections": task["rejections"],
                       "worktree": task["worktree"], "since": task["since"]}
                      for feature in features for task in feature.get("tasks", ()) if task["agent"]]
            # The real tester holds a whole feature, not a task: its rejections are the real tests that failed.
            agents += [{"agent": REAL_TESTER, "project": feature["project"], "feature": feature["feature"],
                        "task": None, "title": "The whole feature", "rejections": len(feature["real_tests"]),
                        "worktree": None, "since": feature["real_test_since"]}
                       for feature in features if feature.get("real_test_state") == "testing"]
            return {"specs": _short(self.specs), "time": time.time(),
                    "features": features, "agents": agents, "events": list(self.events)}


def server(specs, host, port):
    """Return the HTTP server of a folder of specs, not started. `/` is the page and `/api/progress` is the snapshot."""
    view = View(specs)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            data = (view.snapshot() if path == "/api/progress"
                    else view.transcript(path.removeprefix("/api/transcript/")) if path.startswith("/api/transcript/")
                    else None)
            if path == "/":
                self.answer(200, "text/html; charset=utf-8", PAGE.read_bytes())
            elif data is not None:
                self.answer(200, "application/json", json.dumps(data).encode())
            else:
                self.answer(404, "text/plain; charset=utf-8", b"Not found. The page is at /\n")

        def answer(self, code, kind, body):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *arguments):
            """Print nothing: the page asks once per second."""

    return ThreadingHTTPServer((host, port), Handler)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--specs", default=Path.home() / "specs", type=Path,
                        help="folder that holds the features of every project (default: ~/specs)")
    parser.add_argument("--host", default="127.0.0.1", help="address to listen on (default: 127.0.0.1, this machine only)")
    parser.add_argument("--port", type=int, default=8765, help="port to listen on (default: 8765). 0 takes a free port")
    parser.add_argument("--open", action="store_true", help="open the page in the browser")
    args = parser.parse_args(argv)
    try:
        http = server(args.specs, args.host, args.port)
    except OSError as error:
        print(f"ERROR: cannot listen on {args.host} port {args.port}: {error}. Give another port with --port.",
              file=sys.stderr)
        return 1
    address = f"http://{args.host}:{http.server_address[1]}/"
    print(f"TDD progress of {args.specs.expanduser().resolve()}: {address} (Ctrl+C stops it)", flush=True)
    if args.open:
        webbrowser.open(address)
    try:
        http.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        http.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
