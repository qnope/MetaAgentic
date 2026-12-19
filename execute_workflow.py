"""Runs a workflow JSON file:

python execute_workflow.py workflow.json [--input JSON|TEXT] [--directory DIR]
                            [--log-dir DIR | --no-log] [--ask browser|terminal]
                            [--client NAME] [--run-id ID] [--worktree NAME]
python execute_workflow.py --resume RUN [--from STEP] [workflow.json] [options]

`--client` forces the client of every agentic step, sub-workflows included, whatever the
workflow files say (`metaagentic/steps/forced_client.py`).

`--worktree` runs the workflow in a git worktree of the repository of the directory
(`metaagentic/worktrees.py`): an existing one (its path, folder name or branch), as it is,
with what was already set up in it (builds...), else a new one on a new branch of that name.

`--resume` runs again a run that failed (its id, its log folder or the name of that
folder): the steps that gave an output in it give it back instead of running, so the run
goes on from the step that failed without calling the agents before it again
(`metaagentic/replay.py`). It takes the
workflow file, the input, the directory and the forced client of that run, unless they are
given (the input cannot be: the recorded outputs depend on it). `--from STEP` runs again
that step and every step after it.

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
import signal
import sys
import threading
import time

from metaagentic import events, replay, runs, worktrees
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

# The error of a run stopped by Ctrl+C or by the designer ("Arrêter").
INTERRUPTED_TEXT = "interrupted before it ended"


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
                        run_id: str | None = None, client: str | None = None,
                        resumed_from: str | None = None) -> None:
        """Creates the log folder of the run and writes what the run is. `run_id`: the id
        the run is registered under (chosen by the designer), else a new one. `client`:
        the forced client. `resumed_from`: the id of the run this one resumes."""
        workflow_file_name = os.path.splitext(os.path.basename(workflow_file))[0]
        self.run_log = RunLog(new_run_directory(log_directory, workflow_file_name))
        sys.stderr.write(f"[log] {self.run_log.path}\n")
        if resumed_from:
            self.run_log.write(f"[resume] {resumed_from}")
        self.run_log.write(f"[workflow] {os.path.abspath(workflow_file)}")
        self.run_log.write(f"[directory] {os.path.abspath(run_directory or '.')}")
        self.run_log.write(f"[input] {to_readable_json(workflow_input)}")
        definition = runs.expand(workflow.to_dict(), workflow_file)
        self.live_run = LiveRun(self.run_log.path, workflow_file, definition,
                                workflow_input, run_directory, run_id=run_id,
                                client=client, resumed_from=resumed_from)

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
        elif event == replay.REUSED_EVENT:
            self.log(f"[reused] {step_id}: output of the resumed run", step_id)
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
            sys.stderr.write(f"to resume this run: "
                             f"execute_workflow.py --resume {self.live_run.id}\n")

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
    parser.add_argument("workflow", nargs="?",
                        help="path to the workflow JSON file (with --resume: default the "
                             "file of the resumed run)")
    parser.add_argument("--input",
                        help="initial input: a JSON object, or any other text, passed as a "
                             "string ({{input}} renders it) (default: {}; with --resume: "
                             "the input of the resumed run)")
    parser.add_argument("--resume", metavar="RUN",
                        help="run again a run that failed (its id, its log folder or the "
                             "name of that folder): the steps that gave an output in it "
                             "give it back instead of "
                             "running; its workflow file, input, directory and client are "
                             "taken unless given")
    parser.add_argument("--from", dest="from_step", metavar="STEP",
                        help="with --resume: run again this step (id as in the log, e.g. "
                             "box/step) and every step after it")
    parser.add_argument("--directory", "-C", metavar="DIR",
                        help="directory the workflow runs in: agents and scripts use it as "
                             "their current directory (default: the current directory); "
                             "relative sub-workflow paths stay relative to the workflow file")
    parser.add_argument("--worktree", metavar="NAME",
                        help="run in a git worktree of the repository of the directory: an "
                             "existing one, named by its path, folder name or branch, used "
                             "as it is (builds already set up are kept); else a new one, on "
                             "a new branch NAME, in <repository>.worktrees/NAME")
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
    # Id of the run resumed with --resume, filled in by `prepare_resume`.
    parser.set_defaults(resumed_run_id=None)
    log_options = parser.add_mutually_exclusive_group()
    log_options.add_argument(
        "--log-dir", metavar="DIR",
        help="folder receiving a folder of log files per run (default: "
             f"{DEFAULT_LOG_DIR} in the current directory, even with --directory)")
    log_options.add_argument("--no-log", action="store_true",
                             help="log to stderr only, write no log files")
    return parser


def prepare_resume(arguments) -> tuple[replay.Recording | None, object]:
    """With `--resume`: fills in what the command line leaves out (workflow file,
    directory, client) from the resumed run, and returns (the recording of that run, its
    input). Without: (None, the input of the command line). Raises ValueError."""
    if arguments.resume is None:
        if arguments.workflow is None:
            raise ValueError("give the workflow file (or --resume RUN)")
        if arguments.from_step is not None:
            raise ValueError("--from needs --resume")
        return None, parse_input(arguments.input if arguments.input is not None else "{}")
    if arguments.input is not None:
        raise ValueError("--input cannot be given with --resume: the run goes on with "
                         "the input of the resumed run")
    log_directory = os.path.abspath(arguments.log_dir or DEFAULT_LOG_DIR)
    resumed_run = replay.find_run(arguments.resume, log_directory)
    recording = replay.recording_of(resumed_run, arguments.from_step)
    if arguments.workflow is None:
        arguments.workflow = resumed_run["workflow"]
    if arguments.directory is None:
        arguments.directory = resumed_run.get("directory")
    if arguments.client is None:
        arguments.client = resumed_run.get("client")
    arguments.resumed_run_id = resumed_run.get("id")
    return recording, resumed_run.get("input")


def move_to_worktree(arguments) -> str | None:
    """With `--worktree`: makes the run work in that worktree (found or created) instead
    of its directory, at the same place in it (a subfolder of the repository stays that
    subfolder), and returns the line telling it. Raises WorktreeError (a ValueError)."""
    if arguments.worktree is None:
        return None
    directory = os.path.abspath(arguments.directory or ".")
    worktree, created = worktrees.use_worktree(directory, arguments.worktree)
    arguments.directory = worktrees.same_place_in(worktree, directory)
    how = "created" if created else "existing"
    return f"[worktree] {worktree.path} (branch {worktree.branch or 'detached'}, {how})"


def run_workflow(arguments, reporter: RunReporter, recording: replay.Recording | None,
                 workflow_input):
    """Loads the workflow, starts its log files and runs it; returns its result. With a
    `recording`, the steps that gave an output in it give it back instead of running."""
    # The workflow file and the log folder are relative to the directory of the caller,
    # not to --directory: both are found before changing directory.
    workflow = Workflow.load(arguments.workflow)
    # Before the log files, which tell the directory of the run: the worktree's.
    worktree_line = move_to_worktree(arguments)
    if not arguments.no_log:
        log_directory = os.path.abspath(arguments.log_dir or DEFAULT_LOG_DIR)
        reporter.start_log_files(log_directory, arguments.workflow, workflow,
                                 workflow_input, arguments.directory, arguments.run_id,
                                 arguments.client, arguments.resumed_run_id)
        # Questions asked in the designer window go through the log folder of the run.
        os.environ[QUESTIONS_ENV] = reporter.run_log.path
    if worktree_line:
        reporter.log(worktree_line)
    if arguments.directory is not None:
        os.chdir(arguments.directory)
    with replay.replaying(recording):
        return workflow.run(workflow_input, on_event=reporter.on_event)


def listen_to_interrupts() -> None:
    """Makes an interrupt (SIGINT, what Ctrl+C sends) stop this run even if the process
    was started ignoring it. A shell script starting a program in the background (`&`)
    makes it ignore interrupts, and so do the runs that program starts: a designer
    started that way could not stop its runs, which it does by interrupting them."""
    if signal.getsignal(signal.SIGINT) == signal.SIG_IGN:
        signal.signal(signal.SIGINT, signal.default_int_handler)


def main(argv=None) -> int:
    arguments = build_argument_parser().parse_args(argv)
    launched_by_the_designer = arguments.run_id is not None
    if launched_by_the_designer:
        listen_to_interrupts()
    if arguments.ask:
        os.environ[ASK_MODE_ENV] = arguments.ask
    if arguments.ask == DESIGNER_MODE and arguments.no_log:
        print("error: --ask designer needs the log files (no --no-log)", file=sys.stderr)
        return EXIT_CODE_ERROR
    if arguments.run_id is not None and not runs.is_valid_run_id(arguments.run_id):
        print(f"error: invalid run id {arguments.run_id!r}", file=sys.stderr)
        return EXIT_CODE_ERROR
    try:
        recording, workflow_input = prepare_resume(arguments)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return EXIT_CODE_ERROR
    if arguments.client is not None and arguments.client not in available_clients():
        print(f"error: unknown client {arguments.client!r}", file=sys.stderr)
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
            result = run_workflow(arguments, reporter, recording, workflow_input)
        reporter.run_succeeded(result)
    except (WorkflowError, StepError, ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        reporter.run_failed(str(error))
        return EXIT_CODE_ERROR
    except BaseException as error:
        # For instance Ctrl+C: it is written in the log, then raised again.
        if isinstance(error, KeyboardInterrupt):
            reporter.run_failed(INTERRUPTED_TEXT, runs.INTERRUPTED)
        else:
            reporter.run_failed(f"{type(error).__name__}: {error}")
        raise
    finally:
        os.chdir(directory_of_the_caller)
        reporter.close()
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return EXIT_CODE_SUCCESS


if __name__ == "__main__":
    sys.exit(main())
