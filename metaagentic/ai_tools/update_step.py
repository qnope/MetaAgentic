#!/usr/bin/env python3
"""Update kind-specific fields of a step. FIELDS is a JSON object, e.g. {"prompt": "..."}.
`id`, `kind` and `transitions` cannot be changed here."""
import argparse

from _common import json_object, run_tool

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("workflow", help="path of the workflow JSON file (edited in place)")

parser.add_argument("step_id")
parser.add_argument("fields", type=json_object, help="JSON object of fields to set")


def edit(wf, args):
    wf.update_step(args.step_id, args.fields)
    return f"updated step {args.step_id!r}"
run_tool(parser, edit)
