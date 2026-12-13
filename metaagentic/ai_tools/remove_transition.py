#!/usr/bin/env python3
"""Remove a transition LABEL of a step."""
import argparse

from _common import json_object, run_tool

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("workflow", help="path of the workflow JSON file (edited in place)")

parser.add_argument("step_id")
parser.add_argument("label")


def edit(wf, args):
    wf.remove_transition(args.step_id, args.label)
    return f"removed transition {args.label!r} of {args.step_id!r}"
run_tool(parser, edit)
