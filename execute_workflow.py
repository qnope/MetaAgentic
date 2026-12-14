"""Run a workflow JSON file: python execute_workflow.py workflow.json [--input JSON|TEXT]."""
import argparse
import json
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
    args = parser.parse_args(argv)
    try:
        initial = parse_input(args.input)
        result = Workflow.load(args.workflow).run(initial, on_event=log_event)
    except (WorkflowError, StepError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
