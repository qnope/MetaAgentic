#!/usr/bin/env python3
"""Change the kind of a step (e.g. script -> agentic), keeping its id and transitions.
FIELDS is the JSON object of the new kind's options, e.g. {"prompt": "..."}."""
from _common import json_object, run_tool, tool_parser

parser = tool_parser(__doc__)
parser.add_argument("step_id")
parser.add_argument("kind", help="new step kind")
parser.add_argument("fields", type=json_object, nargs="?", default={},
                    help="JSON object of the new kind's options")


def edit(workflow, arguments):
    workflow.change_step_kind(arguments.step_id, arguments.kind, arguments.fields)
    return f"step {arguments.step_id!r} is now of kind {arguments.kind!r}"


run_tool(parser, edit)
