#!/usr/bin/env python3
"""Move a step to another level (re-parenting): into a box, out of a box, or between boxes.
--path is the box chain the step is in now, --dest the box chain to move it to (empty: top level).
Its transitions are dropped; in the new level it is wired to the final step. Initial and final
steps cannot be moved."""
from _common import run_tool, split_path, tool_parser
from metaagentic.workflow import move_step

parser = tool_parser(__doc__, "box chain the step is in (default: top level)")
parser.add_argument("step_id")
parser.add_argument("--dest", default="", metavar="BOX/BOX",
                    help="destination box chain (default: top level)")
parser.add_argument("--new-id", help="id in the destination (default: unchanged)")


def edit(whole_workflow, arguments):
    source_path = split_path(arguments.path)
    destination_path = split_path(arguments.dest)
    move_step(whole_workflow, source_path, destination_path, arguments.step_id,
              arguments.new_id)
    return f"moved step {arguments.step_id!r} to {arguments.dest or 'top level'!r}"


run_tool(parser, edit, nested=False)
