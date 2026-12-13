#!/usr/bin/env python3
"""Point an existing transition of a step to another target step."""
import argparse

from _common import json_object, run_tool

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("workflow", help="path of the workflow JSON file (edited in place)")

parser.add_argument("step_id")
parser.add_argument("label")
parser.add_argument("target", help="new target step id")


def edit(wf, args):
    wf.retarget_transition(args.step_id, args.label, args.target)
    return f"transition {args.step_id!r} --{args.label}--> {args.target!r}"
run_tool(parser, edit)
