"""Run a workflow JSON file:
python execute_workflow.py workflow.json [--input JSON|TEXT] [--directory DIR]."""
import argparse
import json
import os
import sys
import threading

from metaagentic.steps import StepError
from metaagentic.workflow import Workflow, WorkflowError


_LOG_LOCK = threading.Lock()


def log(line: str) -> None:
    """Writes one log line to stderr; parallel runs (parallel_for_each) never mix lines."""
    with _LOG_LOCK:
        sys.stderr.write(line + "\n")
        sys.stderr.flush()


def log_event(event, step_id, label, target):
    """Logs the events of the workflow and of its sub-workflows, whose step ids are prefixed
    with the step running them: `box/step`, `for_each[2]/step` (run 2 of a for-each)."""
    if event == "enter":
        log(f"[step] {step_id}")
    elif event == "debug":
        text = target if isinstance(target, str) else json.dumps(target, ensure_ascii=False)
        log(f"[debug] {step_id}: {text}")
    else:
        log(f"[transition] {step_id} --{label}--> {target}")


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
                        help="directory the workflow runs in: agents and scripts use it as "
                             "their current directory (default: the current directory); "
                             "relative sub-workflow paths stay relative to the workflow file")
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
