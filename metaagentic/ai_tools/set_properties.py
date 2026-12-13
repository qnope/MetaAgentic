#!/usr/bin/env python3
"""Change the name and/or max_steps of a workflow (or of the box selected with --path)."""
import argparse

from _common import run_tool

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("workflow", help="path of the workflow JSON file (edited in place)")
parser.add_argument("--name")
parser.add_argument("--max-steps", type=int)


def edit(wf, args):
    if args.name is None and args.max_steps is None:
        parser.error("give --name and/or --max-steps")
    if args.name is not None:
        wf.name = args.name
    if args.max_steps is not None:
        wf.max_steps = args.max_steps
    return f"properties: name={wf.name!r} max_steps={wf.max_steps}"
run_tool(parser, edit)
