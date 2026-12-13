#!/usr/bin/env python3
"""Add a transition LABEL from a step to a target step."""
import argparse

from _common import json_object, run_tool

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("workflow", help="path of the workflow JSON file (edited in place)")

parser.add_argument("step_id")
parser.add_argument("label")
parser.add_argument("target")


def edit(wf, args):
    wf.add_transition(args.step_id, args.label, args.target)
    return f"added transition {args.step_id!r} --{args.label}--> {args.target!r}"
run_tool(parser, edit)
