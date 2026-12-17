"""Shared helpers for the ai_tools scripts: load a workflow file, edit it, save it back.

Each tool is a small CLI an agent can call. Success: prints a confirmation, exit 0.
Failure (invalid edit): prints the error on stderr, exit 1, and the file is left untouched.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Callable

sys.path.insert(0, str(Path(__file__).resolve().parent.parent.parent))

from metaagentic.steps import StepError  # noqa: E402
from metaagentic.workflow import Workflow, WorkflowError, descend  # noqa: E402
from metaagentic.ai_tools.sub_workflows import check_new_paths, sub_workflow_paths  # noqa: E402


def json_object(text: str) -> dict:
    try:
        value = json.loads(text)
    except json.JSONDecodeError as e:
        raise argparse.ArgumentTypeError(f"invalid JSON: {e}")
    if not isinstance(value, dict):
        raise argparse.ArgumentTypeError("expected a JSON object")
    return value


def split_path(text: str) -> list[str]:
    """`"box/inner"` -> `["box", "inner"]`."""
    return [p for p in text.split("/") if p]


def tool_parser(doc: str, path_help: str = "edit the workflow nested in this chain of box ids "
                                           "(default: the top level)") -> argparse.ArgumentParser:
    """Parser with what every tool takes: the workflow file and `--path`."""
    parser = argparse.ArgumentParser(description=doc)
    parser.add_argument("workflow", help="path of the workflow JSON file (edited in place)")
    parser.add_argument("--path", "-p", default="", metavar="BOX/BOX", help=path_help)
    return parser


def run_tool(parser: argparse.ArgumentParser,
             edit: Callable[[Workflow, argparse.Namespace], str], nested: bool = True) -> None:
    """`edit` mutates the workflow selected by `--path` (the whole one when `nested` is
    false) and returns a confirmation message; the file is saved only if it stays valid and
    every sub-workflow file it newly names exists (`sub_workflows.py`)."""
    args = parser.parse_args()
    try:
        workflow = Workflow.load(args.workflow)
        before = sub_workflow_paths(workflow)
        message = edit(descend(workflow, split_path(args.path)) if nested else workflow, args)
        check_new_paths(before, workflow, Path(args.workflow))
        workflow.save(args.workflow)
    except (WorkflowError, StepError) as e:
        sys.exit(f"error: {e}")
    print(message)
