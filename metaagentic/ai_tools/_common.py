"""Shared helpers of the ai_tools scripts: load a workflow file, edit it, save it back.

Each tool is a small command an agent can run. When the edit succeeds, the tool prints a
confirmation and exits with code 0. When the edit is invalid, it prints the error on the
error output, exits with code 1 and leaves the file untouched.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Callable

# The scripts are run as files: this makes the `metaagentic` package importable.
REPOSITORY_ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(REPOSITORY_ROOT))

from metaagentic.steps import StepError  # noqa: E402
from metaagentic.workflow import Workflow, WorkflowError, descend  # noqa: E402
from metaagentic.ai_tools.sub_workflows import check_new_paths, sub_workflow_paths  # noqa: E402

DEFAULT_PATH_HELP = ("edit the workflow nested in this chain of box ids "
                     "(default: the top level)")


def json_object(text: str) -> dict:
    """The JSON object written in a command-line argument."""
    try:
        json_value = json.loads(text)
    except json.JSONDecodeError as error:
        raise argparse.ArgumentTypeError(f"invalid JSON: {error}")
    if not isinstance(json_value, dict):
        raise argparse.ArgumentTypeError("expected a JSON object")
    return json_value


def split_path(text: str) -> list[str]:
    """`"box/inner"` -> `["box", "inner"]`."""
    return [box_id for box_id in text.split("/") if box_id]


def tool_parser(description: str, path_help: str = DEFAULT_PATH_HELP
                ) -> argparse.ArgumentParser:
    """A parser with the arguments every tool takes: the workflow file and `--path`."""
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("workflow", help="path of the workflow JSON file (edited in place)")
    parser.add_argument("--path", "-p", default="", metavar="BOX/BOX", help=path_help)
    return parser


def run_tool(parser: argparse.ArgumentParser,
             edit: Callable[[Workflow, argparse.Namespace], str], nested: bool = True) -> None:
    """Reads the command line, loads the workflow file, calls `edit` and saves the file.

    `edit(workflow, arguments)` changes the workflow and returns a confirmation message.
    It receives the workflow selected by `--path`, or the whole workflow when `nested` is
    false. The file is only saved if the workflow stays valid and every sub-workflow file
    it newly names exists (`sub_workflows.py`)."""
    arguments = parser.parse_args()
    try:
        whole_workflow = Workflow.load(arguments.workflow)
        paths_before_the_edit = sub_workflow_paths(whole_workflow)
        if nested:
            edited_workflow = descend(whole_workflow, split_path(arguments.path))
        else:
            edited_workflow = whole_workflow
        message = edit(edited_workflow, arguments)
        check_new_paths(paths_before_the_edit, whole_workflow, Path(arguments.workflow))
        whole_workflow.save(arguments.workflow)
    except (WorkflowError, StepError) as error:
        sys.exit(f"error: {error}")
    print(message)
