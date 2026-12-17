#!/usr/bin/env python3
"""Set the condition of a transition LABEL of a step, e.g. "review.score >= 7 and not
review.blockers" (references: step ids, input, previous, history.<step id>). When the step does not set
`transition` itself, the first label whose condition holds is emitted; a label without
condition is the fallback. Omit CONDITION (or pass "") to remove it."""
from _common import run_tool, tool_parser

parser = tool_parser(__doc__)
parser.add_argument("step_id")
parser.add_argument("label")
parser.add_argument("condition", nargs="?", default="")


def edit(workflow, arguments):
    step_id, label, condition = arguments.step_id, arguments.label, arguments.condition
    workflow.set_condition(step_id, label, condition)
    if condition.strip():
        return f"transition {label!r} of {step_id!r} now requires {condition!r}"
    return f"removed the condition of transition {label!r} of {step_id!r}"


run_tool(parser, edit)
