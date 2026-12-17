#!/usr/bin/env python3
"""Update kind-specific fields of a step. FIELDS is a JSON object, e.g. {"prompt": "..."}.
`id`, `kind` and `transitions` cannot be changed here."""
from _common import json_object, run_tool, tool_parser

parser = tool_parser(__doc__)
parser.add_argument("step_id")
parser.add_argument("fields", type=json_object, help="JSON object of fields to set")


def edit(workflow, arguments):
    workflow.update_step(arguments.step_id, arguments.fields)
    return f"updated step {arguments.step_id!r}"


run_tool(parser, edit)
