#!/usr/bin/env python3
"""Remove a step with the transitions leaving it and those targeting it."""
import argparse

from _common import json_object, run_tool

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("workflow", help="path of the workflow JSON file (edited in place)")

parser.add_argument("step_id")


def edit(wf, args):
    wf.remove_step(args.step_id)
    return f"removed step {args.step_id!r}"
run_tool(parser, edit)
