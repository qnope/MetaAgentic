#!/usr/bin/env python3
"""Set the condition of a transition LABEL of a step, e.g. "review.score >= 7 and not
review.blockers" (references: step ids, input, previous, history.<step id>). When the step does not set
`transition` itself, the first label whose condition holds is emitted; a label without
condition is the fallback. Omit CONDITION (or pass "") to remove it."""
import argparse

from _common import run_tool

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("workflow", help="path of the workflow JSON file (edited in place)")

parser.add_argument("step_id")
parser.add_argument("label")
parser.add_argument("condition", nargs="?", default="")


def edit(wf, args):
    wf.set_condition(args.step_id, args.label, args.condition)
    if args.condition.strip():
        return f"transition {args.label!r} of {args.step_id!r} now requires {args.condition!r}"
    return f"removed the condition of transition {args.label!r} of {args.step_id!r}"
run_tool(parser, edit)
