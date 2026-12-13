#!/usr/bin/env python3
"""Add a step. STEP is its JSON object, e.g. {"kind": "script", "id": "lint", "script": "..."}.
Use --transition LABEL=TARGET (repeatable) for its outgoing transitions."""
import argparse

from _common import json_object, run_tool

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("workflow", help="path of the workflow JSON file (edited in place)")

parser.add_argument("step", type=json_object, help="step JSON object (kind, id, options)")
parser.add_argument("--transition", "-t", action="append", default=[], metavar="LABEL=TARGET")


def edit(wf, args):
    from metaagentic.steps import create_step
    wiring = dict(t.split("=", 1) for t in args.transition if "=" in t)
    if len(wiring) != len(args.transition):
        parser.error("--transition expects LABEL=TARGET")
    step = create_step(args.step)
    wf.add_step(step, wiring)
    return f"added step {step.id!r}"
run_tool(parser, edit)
