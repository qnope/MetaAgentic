#!/usr/bin/env python3
"""Change the kind of a step (e.g. script -> agentic), keeping its id and transitions.
FIELDS is the JSON object of the new kind's options, e.g. {"prompt": "..."}."""
import argparse

from _common import json_object, run_tool

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("workflow", help="path of the workflow JSON file (edited in place)")
parser.add_argument("step_id")
parser.add_argument("kind", help="new step kind")
parser.add_argument("fields", type=json_object, nargs="?", default={},
                    help="JSON object of the new kind's options")


def edit(wf, args):
    wf.change_step_kind(args.step_id, args.kind, args.fields)
    return f"step {args.step_id!r} is now of kind {args.kind!r}"


run_tool(parser, edit)
