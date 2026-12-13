"""Run a workflow JSON file: python execute_workflow.py workflow.json [--input JSON]."""
import argparse
import json
import sys

from metaagentic.steps import StepError
from metaagentic.workflow import Workflow, WorkflowError


def log_event(event, step_id, label, target):
    if event == "enter":
        print(f"[step] {step_id}", file=sys.stderr, flush=True)
    else:
        print(f"[transition] {step_id} --{label}--> {target}", file=sys.stderr, flush=True)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Execute a MetaAgentic workflow.")
    parser.add_argument("workflow", help="path to the workflow JSON file")
    parser.add_argument("--input", default="{}",
                        help="initial input, a JSON object (default: {})")
    args = parser.parse_args(argv)
    try:
        initial = json.loads(args.input)
        if not isinstance(initial, dict):
            raise ValueError("--input must be a JSON object")
        result = Workflow.load(args.workflow).run(initial, on_event=log_event)
    except (WorkflowError, StepError, ValueError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
