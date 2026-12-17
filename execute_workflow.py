"""Run a workflow JSON file:
python execute_workflow.py workflow.json [--input JSON|TEXT] [--directory DIR]
                            [--log-dir DIR | --no-log] [--ask browser|terminal].

Besides stderr, each run is logged to files (`metaagentic/run_log.py`): a folder per run in
`.metaagentic/logs` of the directory it is launched from (or `--log-dir`), holding `run.log` and one
file per parallel_for_each element, plus `run.json` and `events.jsonl` through which the designer
follows the run live (`metaagentic/runs.py`)."""
import argparse
import json
import os
import sys
import threading

from metaagentic import runs
from metaagentic.ask_user import ASK_MODE_ENV, ASK_MODES
from metaagentic.run_log import RunLog, new_run_directory
from metaagentic.runs import LiveRun
from metaagentic.steps import StepError
from metaagentic.workflow import Workflow, WorkflowError


#: Folder of the log files, relative to the directory execute_workflow is launched from.
DEFAULT_LOG_DIR = os.path.join(".metaagentic", "logs")

_LOG_LOCK = threading.Lock()
_RUN_LOG: RunLog | None = None  # files of the run in progress, if any
_LIVE: LiveRun | None = None  # its live state, followed by the designer (runs.py)


def log(line: str, step_id: str | None = None) -> None:
    """Writes one log line to stderr and to the run's log files (`step_id`: the step it is
    about, to also write it to the files of the for-each elements running it); parallel runs
    (parallel_for_each) never mix lines."""
    with _LOG_LOCK:
        sys.stderr.write(line + "\n")
        sys.stderr.flush()
        if _RUN_LOG is not None:  # under the same lock: lines in the same order
            _RUN_LOG.write(line, step_id)


def log_event(event, step_id, label, target):
    """Logs the events of the workflow and of its sub-workflows, whose step ids are prefixed
    with the step running them: `box/step`, `for_each[2]/step` (run 2 of a for-each)."""
    if _LIVE is not None:
        _LIVE.on_event(event, step_id, label, target)
    if event == "output":  # in events.jsonl only (the designer shows it), not in the logs
        return
    if event == "enter":
        log(f"[step] {step_id}", step_id)
    elif event == "debug":
        text = target if isinstance(target, str) else json.dumps(target, ensure_ascii=False)
        log(f"[debug] {step_id}: {text}", step_id)
    else:
        log(f"[transition] {step_id} --{label}--> {target}", step_id)


def to_json(value) -> str:
    return json.dumps(value, ensure_ascii=False, default=str)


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
    parser.add_argument("--ask", choices=ASK_MODES,
                        help="where scripts ask the user (ask_user): in a browser page where "
                             "images can be pasted and files dropped, or in the terminal "
                             f"(e.g. over SSH) (default: ${ASK_MODE_ENV}, else browser; in "
                             "the terminal, the answer @browser opens the page)")
    logs = parser.add_mutually_exclusive_group()
    logs.add_argument("--log-dir", metavar="DIR",
                      help="folder receiving a folder of log files per run (default: "
                           f"{DEFAULT_LOG_DIR} in the current directory, even with --directory)")
    logs.add_argument("--no-log", action="store_true",
                      help="log to stderr only, write no log files")
    args = parser.parse_args(argv)
    if args.ask:
        os.environ[ASK_MODE_ENV] = args.ask
    if args.directory is not None and not os.path.isdir(args.directory):
        print(f"error: directory {args.directory!r} does not exist", file=sys.stderr)
        return 1
    global _RUN_LOG, _LIVE
    previous_cwd = os.getcwd()
    try:
        initial = parse_input(args.input)
        workflow = Workflow.load(args.workflow)  # the workflow path is relative to the caller's cwd
        if not args.no_log:
            # Relative to the caller's cwd, not to --directory (resolved before the chdir).
            log_dir = os.path.abspath(args.log_dir or DEFAULT_LOG_DIR)
            name = os.path.splitext(os.path.basename(args.workflow))[0]
            _RUN_LOG = RunLog(new_run_directory(log_dir, name))
            sys.stderr.write(f"[log] {_RUN_LOG.path}\n")
            _RUN_LOG.write(f"[workflow] {os.path.abspath(args.workflow)}")
            _RUN_LOG.write(f"[directory] {os.path.abspath(args.directory or '.')}")
            _RUN_LOG.write(f"[input] {to_json(initial)}")
            _LIVE = LiveRun(_RUN_LOG.path, args.workflow,
                            runs.expand(workflow.to_dict(), args.workflow), initial,
                            args.directory)
        if args.directory is not None:
            os.chdir(args.directory)
        result = workflow.run(initial, on_event=log_event)
        if _RUN_LOG is not None:
            _RUN_LOG.write(f"[result] {to_json(result)}")
        if _LIVE is not None:
            _LIVE.finish(runs.DONE, result=result)
    except (WorkflowError, StepError, ValueError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        if _RUN_LOG is not None:
            _RUN_LOG.write(f"[error] {e}")
        if _LIVE is not None:
            _LIVE.finish(runs.FAILED, error=str(e))
        return 1
    except BaseException as e:  # e.g. Ctrl+C: say so in the log, then let it through
        if _RUN_LOG is not None:
            _RUN_LOG.write(f"[error] {type(e).__name__}: {e}")
        if _LIVE is not None:
            _LIVE.finish(runs.INTERRUPTED if isinstance(e, KeyboardInterrupt) else runs.FAILED,
                         error=f"{type(e).__name__}: {e}")
        raise
    finally:
        os.chdir(previous_cwd)
        if _RUN_LOG is not None:
            _RUN_LOG.close()
            _RUN_LOG = None
        _LIVE = None
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
