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


def json_object(text: str) -> dict:
    try:
        value = json.loads(text)
    except json.JSONDecodeError as e:
        raise argparse.ArgumentTypeError(f"invalid JSON: {e}")
    if not isinstance(value, dict):
        raise argparse.ArgumentTypeError("expected a JSON object")
    return value


def add_path_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--path", "-p", default="", metavar="BOX/BOX",
                        help="edit the workflow nested in this chain of box ids (default: the top level)")


def run_tool(parser: argparse.ArgumentParser,
             edit: Callable[[Workflow, argparse.Namespace], str]) -> None:
    """`parser` must define a positional `workflow` (path). `edit` mutates the workflow and
    returns a confirmation message; the file is saved only if the workflow stays valid."""
    if not any(a.dest == "path" for a in parser._actions) and not getattr(parser, "no_path", False):
        add_path_option(parser)
    args = parser.parse_args()
    try:
        workflow = Workflow.load(args.workflow)
        target = descend(workflow, [p for p in args.path.split("/") if p]) if getattr(args, "path", "") and not getattr(parser, "no_path", False) else workflow
        message = edit(target, args)
        workflow.save(args.workflow)
    except (WorkflowError, StepError) as e:
        sys.exit(f"error: {e}")
    print(message)
