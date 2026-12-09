"""The Python tools of the workflow tdd-loop: the tasks of a feature and its real test flag.

They are kept in `tdd-loop.state.json`, next to this file, read again at each call. Standard library only.
"""
import argparse
import json
import shlex
from pathlib import Path

_STATE_FILE = Path(__file__).with_name(f"{Path(__file__).stem}.state.json")
_STATUSES = ("todo", "in_progress", "review", "done", "blocked")
_USAGE = """usage of tdd_progress:
  create <id> --title <text> [--description <text>] [--criterion <text>]... [--depends <id>]...
  list [--status <status>]
  ready
  status <id> <status>
  remark <id> <text>
  real-test [yes|no]
  count --not-done
statuses: """ + ", ".join(_STATUSES)


def tdd_progress(command: str):
    """Keeps the tasks of the feature and its real test flag. The command is one of:
    `create <id> --title <text> [--description <text>] [--criterion <text>]... [--depends <id>]...` (the new task),
    `list [--status <status>]` (the tasks in creation order), `ready` (the todo tasks whose dependencies are done),
    `status <id> <status>` (status: todo, in_progress, review, done, blocked), `remark <id> <text>` (adds a remark),
    `real-test [yes|no]` (sets or gives whether the feature has a real test), `count --not-done` (the number of tasks
    not done). Quote a text of several words. A task is {id, title, description, criteria, depends, status, remarks}."""
    arguments = _parse(command)
    return _COMMANDS[arguments.command](_load(), arguments)


class _UsageError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    """A parser that raises an error with the usage of every command instead of printing and exiting."""

    def __init__(self, **kwargs):
        super().__init__(add_help=False, exit_on_error=False, **kwargs)

    def error(self, message):
        raise _UsageError(f"{message}\n{_USAGE}")


def _parser():
    parser = _Parser(prog="tdd_progress")
    commands = parser.add_subparsers(dest="command", required=True, parser_class=_Parser)
    create = commands.add_parser("create")
    create.add_argument("id")
    create.add_argument("--title", required=True)
    create.add_argument("--description", default="")
    create.add_argument("--criterion", action="append", default=[])
    create.add_argument("--depends", action="append", default=[])
    commands.add_parser("list").add_argument("--status")
    commands.add_parser("ready")
    status = commands.add_parser("status")
    status.add_argument("id")
    status.add_argument("status")
    remark = commands.add_parser("remark")
    remark.add_argument("id")
    remark.add_argument("text")
    commands.add_parser("real-test").add_argument("value", nargs="?", choices=("yes", "no"))
    commands.add_parser("count").add_argument("--not-done", action="store_true", required=True)
    return parser


def _parse(command):
    try:
        return _parser().parse_args(shlex.split(command))
    except (argparse.ArgumentError, ValueError) as error:
        raise _UsageError(f"{error}\n{_USAGE}") from error


def _create(state, arguments):
    tasks = state["tasks"]
    known = {task["id"] for task in tasks}
    if arguments.id in known:
        raise ValueError(f'the task "{arguments.id}" exists already')
    unknown = [task for task in arguments.depends if task not in known]
    if unknown:
        raise ValueError(f"the dependencies {', '.join(unknown)} of the task \"{arguments.id}\" are not tasks")
    task = {"id": arguments.id, "title": arguments.title, "description": arguments.description,
            "criteria": arguments.criterion, "depends": arguments.depends, "status": "todo", "remarks": []}
    tasks.append(task)
    _save(state)
    return task


def _list(state, arguments):
    _check_status(arguments.status)
    return [task for task in state["tasks"] if arguments.status in (None, task["status"])]


def _ready(state, arguments):
    done = {task["id"] for task in state["tasks"] if task["status"] == "done"}
    return [task for task in state["tasks"] if task["status"] == "todo" and set(task["depends"]) <= done]


def _status(state, arguments):
    _check_status(arguments.status)
    task = _task(state, arguments.id)
    task["status"] = arguments.status
    _save(state)
    return task


def _remark(state, arguments):
    task = _task(state, arguments.id)
    task["remarks"].append(arguments.text)
    _save(state)
    return task


def _real_test(state, arguments):
    if arguments.value is not None:
        state["real_test"] = arguments.value == "yes"
        _save(state)
    return state["real_test"]


def _count(state, arguments):
    return sum(1 for task in state["tasks"] if task["status"] != "done")


_COMMANDS = {"create": _create, "list": _list, "ready": _ready, "status": _status, "remark": _remark,
             "real-test": _real_test, "count": _count}


def _check_status(status):
    if status is not None and status not in _STATUSES:
        raise ValueError(f'the status "{status}" is not one of {", ".join(_STATUSES)}')


def _task(state, task_id):
    task = next((task for task in state["tasks"] if task["id"] == task_id), None)
    if task is None:
        raise ValueError(f'no task "{task_id}"')
    return task


def _load():
    if not _STATE_FILE.is_file():
        return {"tasks": [], "real_test": False}
    state = json.loads(_STATE_FILE.read_text(encoding="utf-8"))
    state.setdefault("tasks", [])
    state.setdefault("real_test", False)
    return state


def _save(state):
    temporary = _STATE_FILE.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    temporary.replace(_STATE_FILE)  # Atomic: a reader never sees a half-written state.
