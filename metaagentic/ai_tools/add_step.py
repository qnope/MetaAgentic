#!/usr/bin/env python3
"""Add a step. STEP is its JSON object, e.g. {"kind": "script", "id": "lint", "script": "..."}.
Use --transition LABEL=TARGET (repeatable) for its outgoing transitions."""
from _common import json_object, run_tool, tool_parser
from metaagentic.steps import create_step

parser = tool_parser(__doc__)
parser.add_argument("step", type=json_object, help="step JSON object (kind, id, options)")
parser.add_argument("--transition", "-t", action="append", default=[], metavar="LABEL=TARGET")


def edit(workflow, arguments):
    targets_by_label = {}
    for label_and_target in arguments.transition:
        label, separator, target = label_and_target.partition("=")
        if not separator or label in targets_by_label:
            parser.error("--transition expects LABEL=TARGET")
        targets_by_label[label] = target
    step = create_step(arguments.step)
    workflow.add_step(step, targets_by_label)
    return f"added step {step.id!r}"


run_tool(parser, edit)
