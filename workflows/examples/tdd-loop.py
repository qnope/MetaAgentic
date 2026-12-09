"""The Python tools of the workflow tdd-loop: the tasks of a feature and its real test flag.

They are kept in the state file of the run, read again at each call: the workflow server replaces the parameter
`state_file` by a required `run` and passes `<runs folder>/<project>/<workflow id>/<run>.tools.json`, so that two
runs never share their tasks. Standard library only.
"""
import argparse
import json
import shlex
from pathlib import Path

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


def tdd_progress(command: str, state_file: str):
    """Keeps the tasks of the feature and its real test flag. The command is one of:
    `create <id> --title <text> [--description <text>] [--criterion <text>]... [--depends <id>]...` (the new task),
    `list [--status <status>]` (the tasks in creation order), `ready` (the todo tasks whose dependencies are done),
    `status <id> <status>` (status: todo, in_progress, review, done, blocked), `remark <id> <text>` (adds a remark),
    `real-test [yes|no]` (sets or gives whether the feature has a real test), `count --not-done` (the number of tasks
    not done). Quote a text of several words. A task is {id, title, description, criteria, depends, status, remarks}.
    The tasks and the flag are those of the run."""
    arguments = _parse(command)
    state_file = Path(state_file)
    return _COMMANDS[arguments.command](_load(state_file), arguments, lambda state: _save(state, state_file))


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


def _create(state, arguments, save):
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
    save(state)
    return task


def _list(state, arguments, save):
    _check_status(arguments.status)
    return [task for task in state["tasks"] if arguments.status in (None, task["status"])]


def _ready(state, arguments, save):
    done = {task["id"] for task in state["tasks"] if task["status"] == "done"}
    return [task for task in state["tasks"] if task["status"] == "todo" and set(task["depends"]) <= done]


def _status(state, arguments, save):
    _check_status(arguments.status)
    task = _task(state, arguments.id)
    task["status"] = arguments.status
    save(state)
    return task


def _remark(state, arguments, save):
    task = _task(state, arguments.id)
    task["remarks"].append(arguments.text)
    save(state)
    return task


def _real_test(state, arguments, save):
    if arguments.value is not None:
        state["real_test"] = arguments.value == "yes"
        save(state)
    return state["real_test"]


def _count(state, arguments, save):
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


def _load(state_file):
    if not state_file.is_file():
        return {"tasks": [], "real_test": False}
    state = json.loads(state_file.read_text(encoding="utf-8"))
    state.setdefault("tasks", [])
    state.setdefault("real_test", False)
    return state


def _save(state, state_file):
    state_file.parent.mkdir(parents=True, exist_ok=True)
    temporary = state_file.with_name(state_file.name + ".tmp")
    temporary.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    temporary.replace(state_file)  # Atomic: a reader never sees a half-written state.
