"""Run a workflow JSON file:
python execute_workflow.py workflow.json [--input JSON|TEXT] [--directory DIR]."""
import argparse
import json
import os
import sys

from metaagentic.steps import StepError
from metaagentic.workflow import Workflow, WorkflowError


def log_event(event, step_id, label, target):
    if event == "enter":
        print(f"[step] {step_id}", file=sys.stderr, flush=True)
    elif event == "debug":
        text = target if isinstance(target, str) else json.dumps(target, ensure_ascii=False)
        print(f"[debug] {step_id}: {text}", file=sys.stderr, flush=True)
    else:
        print(f"[transition] {step_id} --{label}--> {target}", file=sys.stderr, flush=True)


def parse_input(text: str) -> dict | str:
    """A JSON object as is; a JSON string as its value; any other text as is (a string)."""
    try:
        value = json.loads(text)
    except ValueError:
        return text
    return value if isinstance(value, (dict, str)) else text


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Execute a MetaAgentic workflow.")
    parser.add_argument("workflow", help="path to the workflow JSON file")
    parser.add_argument("--input", default="{}",
                        help="initial input: a JSON object, or any other text, passed as a "
                             "string ({{input}} renders it) (default: {})")
    parser.add_argument("--directory", "-C", metavar="DIR",
                        help="directory the workflow runs in: agents, scripts and relative "
                             "workflow-step paths use it as their current directory "
                             "(default: the current directory)")
    args = parser.parse_args(argv)
    if args.directory is not None and not os.path.isdir(args.directory):
        print(f"error: directory {args.directory!r} does not exist", file=sys.stderr)
        return 1
    previous_cwd = os.getcwd()
    try:
        initial = parse_input(args.input)
        workflow = Workflow.load(args.workflow)  # the workflow path is relative to the caller's cwd
        if args.directory is not None:
            os.chdir(args.directory)
        result = workflow.run(initial, on_event=log_event)
    except (WorkflowError, StepError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    finally:
        os.chdir(previous_cwd)
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
