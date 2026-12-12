"""The AgenticProject functions for the runner.

- `call(function, args)`: the value of `available_tasks(project)`, `tasks(project)` or `spec_state(project)`,
  for a condition or a "for each"; the tasks are `{id, name, state, depends_on}` with the index as text `id`.
- `main(argv)`: the `project` command of the command line (`execute_workflow.py project <command> ...`); prints
  the result as JSON and returns the exit code; the message of a refused call goes to stderr with the code 1.
"""
import argparse
import json
import sys

import agentic_project

NAMES = ("available_tasks", "tasks", "spec_state")


def call(function, args):
    if function not in NAMES:
        raise ValueError(f'"{function}" is not a project function: the functions are {", ".join(NAMES)}')
    if len(args) != 1:
        raise ValueError(f"{function} takes the name of the project")
    project = agentic_project.create_or_get_project(args[0])
    if function == "spec_state":
        return project.spec_state
    source = project.available_tasks if function == "available_tasks" else project.tasks
    return [_task(task, str(task.index), "id") for task in source]


def _task(task, ident, key):
    return {key: ident, "name": task.name, "state": task.state, "depends_on": task.depends_on}


def _indexed(task):
    return _task(task, task.index, "index")


def _project_json(project):
    return {
        "name": project.name,
        "spec_state": project.spec_state,
        "tasks": [_task(t, str(t.index), "id") for t in project.tasks],
    }


def _task_at(project, index):
    tasks = project.tasks
    if not 0 <= index < len(tasks):
        raise ValueError(f"Unknown task index {index}")
    return tasks[index]


def _create_or_get_project(args):
    return _project_json(agentic_project.create_or_get_project(args.project))


def _create_task(args):
    project = agentic_project.create_or_get_project(args.project)
    return _indexed(project.create_task(args.content, args.depends, args.name))


def _list(attribute):
    def run(args):
        project = agentic_project.create_or_get_project(args.project)
        return [_indexed(t) for t in getattr(project, attribute)]

    return run


def _specification(args):
    return agentic_project.create_or_get_project(args.project).specification


def _create_specification(args):
    agentic_project.create_or_get_project(args.project).create_specification(args.content)


def _approve_specification(args):
    agentic_project.create_or_get_project(args.project).approve_specification()


def _change_state(args):
    _task_at(agentic_project.create_or_get_project(args.project), args.index).change_state(args.state)


def _mark_as_done(args):
    _task_at(agentic_project.create_or_get_project(args.project), args.index).mark_as_done()


# command: (function, [(argument, options)...])
_PROJECT = ("project", {})
_COMMANDS = {
    "create_or_get_project": (_create_or_get_project, [_PROJECT]),
    "create_task": (
        _create_task,
        [
            _PROJECT,
            ("content", {}),
            ("--depends", {"type": int, "action": "append", "default": []}),
            ("--name", {"default": None}),
        ],
    ),
    "available_tasks": (_list("available_tasks"), [_PROJECT]),
    "tasks": (_list("tasks"), [_PROJECT]),
    "specification": (_specification, [_PROJECT]),
    "create_specification": (_create_specification, [_PROJECT, ("content", {})]),
    "approve_specification": (_approve_specification, [_PROJECT]),
    "change_state": (_change_state, [_PROJECT, ("index", {"type": int}), ("state", {})]),
    "mark_as_done": (_mark_as_done, [_PROJECT, ("index", {"type": int})]),
}


class _Refused(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _Refused(message)


def _parse(argv):
    parser = _Parser(prog="execute_workflow.py project", add_help=False)
    commands = parser.add_subparsers(dest="command", parser_class=_Parser)
    for name, (_, arguments) in _COMMANDS.items():
        sub = commands.add_parser(name, add_help=False)
        for argument, options in arguments:
            sub.add_argument(argument, **options)
    if not argv:
        raise _Refused(f"missing command: the commands are {', '.join(_COMMANDS)}")
    if argv[0] not in _COMMANDS:
        raise _Refused(f"unknown command {argv[0]}: the commands are {', '.join(_COMMANDS)}")
    return parser.parse_args(argv)


def main(argv):
    try:
        args = _parse(argv)
        result = _COMMANDS[args.command][0](args)
    except Exception as error:  # bad usage, or AgenticProject refuses with its own errors
        print(error, file=sys.stderr)
        return 1
    print(json.dumps(result))
    return 0
