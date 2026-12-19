"""Runs a workflow JSON file:

python execute_workflow.py workflow.json [--input JSON|TEXT] [--directory DIR]
                            [--log-dir DIR | --no-log] [--ask browser|terminal]
                            [--client NAME] [--run-id ID]

`--client` forces the client of every agentic step, sub-workflows included, whatever the
workflow files say (`metaagentic/steps/forced_client.py`).

What happens is printed on the error output and, unless `--no-log` is given, written to
files (`metaagentic/run_log.py`): one folder per run, in `.metaagentic/logs` of the
directory the command is launched from (or in `--log-dir`). The folder holds `run.log`, one
file per parallel_for_each element, and `run.json` + `events.jsonl`, through which the
designer follows the run live (`metaagentic/runs.py`).

The designer launches runs with this script ("Exécuter", `metaagentic/ui/launcher.py`): it
chooses the id of the run (`--run-id`) and answers the questions of scripts in its window
(`--ask designer`, which needs the log files: questions go through the log folder).
"""
import argparse
import json
import os
import sys
import threading
import time

from metaagentic import events, runs
from metaagentic.clients import available_clients
from metaagentic.clients.usage import Usage, metrics_text
from metaagentic.ask_designer import QUESTIONS_ENV
from metaagentic.ask_user import ASK_MODE_ENV, ASK_MODES, DESIGNER_MODE
from metaagentic.json_files import to_readable_json
from metaagentic.run_log import RunLog, new_run_directory
from metaagentic.runs import LiveRun
from metaagentic.steps import StepError
from metaagentic.steps.forced_client import forced_client
from metaagentic.workflow import Workflow, WorkflowError


# Folder of the log files, relative to the directory the command is launched from.
DEFAULT_LOG_DIR = os.path.join(".metaagentic", "logs")

EXIT_CODE_SUCCESS = 0
EXIT_CODE_ERROR = 1

# A step taking less time than this, without any harness call, gets no `[metrics]` line:
# initial and final steps would otherwise fill the log with "0.0 s".
SECONDS_WORTH_LOGGING = 0.1


class RunReporter:
    """Tells what happens during a run: on the error output, in the log files of the run
    and in its live state, which the designer follows. Without log files (`--no-log`),
    only on the error output."""

    def __init__(self):
        self.run_log: RunLog | None = None
        self.live_run: LiveRun | None = None
        # Parallel runs (parallel_for_each) write one line at a time, in the same order on
        # the error output and in the files.
        self._lock = threading.Lock()
        self._start = time.monotonic()
        # Tokens of the whole run: the sum of the top-level steps (a box's usage already
        # holds the usage of its inner steps).
        self.total_usage = Usage()
        # Whether a step ran: a run failing before (unreadable file...) has no total.
        self._has_steps = False

    def start_log_files(self, log_directory: str, workflow_file: str, workflow: Workflow,
                        workflow_input, run_directory: str | None,
                        run_id: str | None = None) -> None:
        """Creates the log folder of the run and writes what the run is. `run_id`: the id
        the run is registered under (chosen by the designer), else a new one."""
        workflow_file_name = os.path.splitext(os.path.basename(workflow_file))[0]
        self.run_log = RunLog(new_run_directory(log_directory, workflow_file_name))
        sys.stderr.write(f"[log] {self.run_log.path}\n")
        self.run_log.write(f"[workflow] {os.path.abspath(workflow_file)}")
        self.run_log.write(f"[directory] {os.path.abspath(run_directory or '.')}")
        self.run_log.write(f"[input] {to_readable_json(workflow_input)}")
        definition = runs.expand(workflow.to_dict(), workflow_file)
        self.live_run = LiveRun(self.run_log.path, workflow_file, definition,
                                workflow_input, run_directory, run_id=run_id)

    def log(self, line: str, step_id: str | None = None) -> None:
        """Writes one line on the error output and in the log files. `step_id` is the step
        the line is about: the line also goes to the files of the for-each elements that
        step runs in. A line holding indented JSON spans several lines of text: they are
        written together, never mixed with the lines of parallel runs."""
        with self._lock:
            sys.stderr.write(line + "\n")
            sys.stderr.flush()
            if self.run_log is not None:
                self.run_log.write(line, step_id)

    def on_event(self, event, step_id, label, target) -> None:
        """Receives the events of the workflow and of its sub-workflows, whose step ids
        are prefixed with the step running them: `box/step`, `for_each[2]/step`."""
        self._has_steps = True
        if self.live_run is not None:
            self.live_run.on_event(event, step_id, label, target)
        if event == "output":
            # Outputs are only kept in events.jsonl, for the designer.
            return
        if event == "metrics":
            self._on_metrics(step_id, target)
        elif event == "enter":
            self.log(f"[step] {step_id}", step_id)
        elif event == "debug":
            debug_text = target if isinstance(target, str) else to_readable_json(target)
            self.log(f"[debug] {step_id}: {debug_text}", step_id)
        else:
            self.log(f"[transition] {step_id} --{label}--> {target}", step_id)

    def _on_metrics(self, step_id: str, metrics: dict) -> None:
        """Logs how long a step took and the tokens it used; adds them to the total."""
        is_top_level_step = events.SEPARATOR not in step_id
        if is_top_level_step and metrics.get("usage"):
            with self._lock:
                self.total_usage.add(Usage.from_dict(metrics["usage"]))
        if metrics.get("usage") or metrics.get("seconds", 0) >= SECONDS_WORTH_LOGGING:
            self.log(f"[metrics] {step_id}: {metrics_text(metrics)}", step_id)

    def total_metrics(self) -> dict:
        """What the whole run cost: `{"seconds", "usage"}`, like a step's `metrics`."""
        metrics: dict = {"seconds": round(time.monotonic() - self._start, 3)}
        if not self.total_usage.is_empty():
            metrics["usage"] = self.total_usage.to_dict()
        return metrics

    def _log_total(self) -> dict:
        metrics = self.total_metrics()
        if self._has_steps:
            self.log(f"[total] {metrics_text(metrics)}")
        return metrics

    def run_succeeded(self, result) -> None:
        metrics = self._log_total()
        if self.run_log is not None:
            self.run_log.write(f"[result] {to_readable_json(result)}")
        if self.live_run is not None:
            self.live_run.finish(runs.DONE, result=result, metrics=metrics)

    def run_failed(self, error_text: str, status: str = runs.FAILED) -> None:
        metrics = self._log_total()
        if self.run_log is not None:
            self.run_log.write(f"[error] {error_text}")
        if self.live_run is not None:
            self.live_run.finish(status, error=error_text, metrics=metrics)

    def close(self) -> None:
        if self.run_log is not None:
            self.run_log.close()
            self.run_log = None
        self.live_run = None


def parse_input(text: str) -> dict | str:
    """The workflow input written on the command line: a JSON object gives that object, a
    JSON string gives its text, anything else is taken as plain text."""
    try:
        json_value = json.loads(text)
    except ValueError:
        return text
    if isinstance(json_value, (dict, str)):
        return json_value
    return text


def build_argument_parser() -> argparse.ArgumentParser:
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
                             "images can be pasted and files dropped, in the terminal "
                             "(e.g. over SSH), or in the designer window following the run "
                             "(every question, ask_user_terminal's too; needs the log files) "
                             f"(default: ${ASK_MODE_ENV}, else browser; in the terminal, the "
                             "answer @browser opens the page)")
    parser.add_argument("--client", choices=available_clients(),
                        help="client every agentic step runs with, sub-workflows included, "
                             "instead of the one the workflow names; a step moved to another "
                             "client runs with that client's default model (its effort is "
                             "kept when the client takes it without a model)")
    parser.add_argument("--run-id", metavar="ID",
                        help="id the run is registered under, for the designer that "
                             "launches it (default: a new one)")
    log_options = parser.add_mutually_exclusive_group()
    log_options.add_argument(
        "--log-dir", metavar="DIR",
        help="folder receiving a folder of log files per run (default: "
             f"{DEFAULT_LOG_DIR} in the current directory, even with --directory)")
    log_options.add_argument("--no-log", action="store_true",
                             help="log to stderr only, write no log files")
    return parser


def run_workflow(arguments, reporter: RunReporter):
    """Loads the workflow, starts its log files and runs it; returns its result."""
    workflow_input = parse_input(arguments.input)
    # The workflow file and the log folder are relative to the directory of the caller,
    # not to --directory: both are found before changing directory.
    workflow = Workflow.load(arguments.workflow)
    if not arguments.no_log:
        log_directory = os.path.abspath(arguments.log_dir or DEFAULT_LOG_DIR)
        reporter.start_log_files(log_directory, arguments.workflow, workflow,
                                 workflow_input, arguments.directory, arguments.run_id)
        # Questions asked in the designer window go through the log folder of the run.
        os.environ[QUESTIONS_ENV] = reporter.run_log.path
    if arguments.directory is not None:
        os.chdir(arguments.directory)
    return workflow.run(workflow_input, on_event=reporter.on_event)


def main(argv=None) -> int:
    arguments = build_argument_parser().parse_args(argv)
    if arguments.ask:
        os.environ[ASK_MODE_ENV] = arguments.ask
    if arguments.ask == DESIGNER_MODE and arguments.no_log:
        print("error: --ask designer needs the log files (no --no-log)", file=sys.stderr)
        return EXIT_CODE_ERROR
    if arguments.run_id is not None and not runs.is_valid_run_id(arguments.run_id):
        print(f"error: invalid run id {arguments.run_id!r}", file=sys.stderr)
        return EXIT_CODE_ERROR
    if arguments.directory is not None and not os.path.isdir(arguments.directory):
        print(f"error: directory {arguments.directory!r} does not exist", file=sys.stderr)
        return EXIT_CODE_ERROR

    reporter = RunReporter()
    directory_of_the_caller = os.getcwd()
    try:
        # Sub-workflows are loaded while the workflow runs: the forced client must hold
        # during the whole run, not only while loading the main file.
        with forced_client(arguments.client):
            result = run_workflow(arguments, reporter)
        reporter.run_succeeded(result)
    except (WorkflowError, StepError, ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        reporter.run_failed(str(error))
        return EXIT_CODE_ERROR
    except BaseException as error:
        # For instance Ctrl+C: it is written in the log, then raised again.
        was_interrupted = isinstance(error, KeyboardInterrupt)
        reporter.run_failed(f"{type(error).__name__}: {error}",
                            runs.INTERRUPTED if was_interrupted else runs.FAILED)
        raise
    finally:
        os.chdir(directory_of_the_caller)
        reporter.close()
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return EXIT_CODE_SUCCESS


if __name__ == "__main__":
    sys.exit(main())
