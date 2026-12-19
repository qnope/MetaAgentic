"""Usage of the harness calls: read from their JSON events, added up per step and per run."""
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

from execute_workflow import RunReporter
from metaagentic.clients import ClaudeClient, CursorClient, GrokClient
from metaagentic.clients.usage import (Usage, measure, metrics_text, read_usage,
                                       report_usage)
from metaagentic.steps import Data, StepError
from metaagentic.workflow import Workflow
import tests.fakes  # noqa: F401  (registers the test_function step kind)

CLAUDE_RESULT = {"type": "result", "subtype": "success", "result": "hello",
                 "total_cost_usd": 0.0123,
                 "usage": {"input_tokens": 10, "output_tokens": 20,
                           "cache_read_input_tokens": 300,
                           "cache_creation_input_tokens": 40}}
CURSOR_RESULT = {"type": "result", "subtype": "success", "result": "hello",
                 "usage": {"inputTokens": 3, "outputTokens": 5, "cacheReadTokens": 12260,
                           "cacheWriteTokens": 2896}}


def stream(*json_events) -> str:
    return "\n".join(json.dumps(json_event) for json_event in json_events) + "\n"


class Runner:
    def __init__(self, stdout, returncode=0):
        self.stdout, self.returncode = stdout, returncode

    def __call__(self, argv, input=None, timeout=None):
        return subprocess.CompletedProcess(argv, self.returncode, self.stdout, "")


class ReadUsageTest(unittest.TestCase):
    def test_claude_and_grok_result(self):
        self.assertEqual(read_usage(stream({"type": "system"}, CLAUDE_RESULT)),
                         Usage(10, 20, 300, 40, 0.0123))

    def test_cursor_result(self):
        self.assertEqual(read_usage(stream(CURSOR_RESULT)), Usage(3, 5, 12260, 2896))

    def test_no_result_event(self):
        self.assertIsNone(read_usage("plain answer"))
        self.assertIsNone(read_usage(stream({"type": "result", "result": "x"})))

    def test_text(self):
        self.assertEqual(str(Usage(10, 20, 300, 40, 0.0123)),
                         "10 in / 20 out tokens (+340 cache), $0.0123")
        self.assertEqual(metrics_text({"seconds": 2.04, "usage": {"input_tokens": 1}}),
                         "2.0 s, 1 in / 0 out tokens")
        self.assertEqual(metrics_text({"seconds": 0.5}), "0.5 s")


class MeterTest(unittest.TestCase):
    def test_nested_blocks_add_up(self):
        with measure() as outer:
            report_usage(Usage(input_tokens=1))
            with measure() as inner:
                report_usage(Usage(output_tokens=2, cost_usd=0.5))
        self.assertEqual(inner.usage, Usage(output_tokens=2, cost_usd=0.5))
        self.assertEqual(outer.usage, Usage(1, 2, cost_usd=0.5))

    def test_outside_a_block_nothing_happens(self):
        report_usage(Usage(input_tokens=1))

    def test_threads_report_to_the_block_that_started_them(self):
        import contextvars
        with measure() as meter:
            threads = [threading.Thread(target=contextvars.copy_context().run,
                                        args=(report_usage, Usage(input_tokens=1)))
                       for _ in range(5)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
        self.assertEqual(meter.usage.input_tokens, 5)


class ClientReportsUsageTest(unittest.TestCase):
    def test_each_client_reports_its_usage(self):
        clients = [ClaudeClient(runner=Runner(stream(CLAUDE_RESULT))),
                   GrokClient(runner=Runner(stream(CLAUDE_RESULT))),
                   CursorClient(runner=Runner(stream(CURSOR_RESULT)))]
        for client in clients:
            with self.subTest(client.name), measure() as meter:
                self.assertEqual(client.run("hi"), "hello")
            self.assertFalse(meter.usage.is_empty())

    def test_retries_and_failures_count(self):
        client = ClaudeClient(runner=Runner(stream(CLAUDE_RESULT), returncode=1),
                              max_attempts=1)
        with measure() as meter:
            with self.assertRaises(Exception):
                client.run("hi")
        self.assertEqual(meter.usage.input_tokens, 10)


def spend(tokens):
    def run(data: Data) -> Data:
        report_usage(Usage(input_tokens=tokens, cost_usd=0.01))
        return data
    return run


def spend_then_fail(data: Data) -> Data:
    report_usage(Usage(input_tokens=4, cost_usd=0.02))
    raise StepError("boom")


spend_ten = spend(10)
spend_five = spend(5)
spend_seven = spend(7)


def spending_step(step_id: str, function_name: str) -> dict:
    return {"kind": "test_function", "id": step_id, "transitions": ["go"],
            "function": f"tests.test_usage:{function_name}"}


def workflow_spending() -> Workflow:
    return Workflow.from_dict({
        "steps": [{"kind": "initial", "id": "i", "transitions": ["go"]},
                  spending_step("one", "spend_ten"), spending_step("two", "spend_five"),
                  {"kind": "final", "id": "f"}],
        "transitions": {"i": {"go": "one"}, "one": {"go": "two"}, "two": {"go": "f"}}})


def record_metrics(workflow: Workflow) -> dict:
    metrics_by_step = {}

    def on_event(event, step_id, label, target):
        if event == "metrics":
            metrics_by_step[step_id] = target
    workflow.run({}, on_event=on_event)
    return metrics_by_step


class WorkflowMetricsTest(unittest.TestCase):
    def test_each_step_reports_its_metrics(self):
        seen = record_metrics(workflow_spending())
        self.assertEqual(seen["one"]["usage"], {"input_tokens": 10, "cost_usd": 0.01})
        self.assertEqual(seen["two"]["usage"]["input_tokens"], 5)
        self.assertNotIn("usage", seen["i"])
        self.assertGreaterEqual(seen["i"]["seconds"], 0)

    def test_a_box_counts_its_inner_steps(self):
        inner = {"steps": [{"kind": "initial", "id": "a", "transitions": ["go"]},
                           spending_step("s", "spend_seven"),
                           {"kind": "final", "id": "z"}],
                 "transitions": {"a": {"go": "s"}, "s": {"go": "z"}}}
        workflow = Workflow.from_dict({
            "steps": [{"kind": "initial", "id": "i", "transitions": ["go"]},
                      {"kind": "box", "id": "b", "workflow": inner, "transitions": ["done"]},
                      {"kind": "final", "id": "f"}],
            "transitions": {"i": {"go": "b"}, "b": {"done": "f"}}})
        seen = record_metrics(workflow)
        self.assertEqual(seen["b/s"]["usage"]["input_tokens"], 7)
        self.assertEqual(seen["b"]["usage"]["input_tokens"], 7)

    def test_a_failing_step_reports_what_it_spent(self):
        inner = {"steps": [{"kind": "initial", "id": "a", "transitions": ["go"]},
                           spending_step("s", "spend_then_fail"),
                           {"kind": "final", "id": "z"}],
                 "transitions": {"a": {"go": "s"}, "s": {"go": "z"}}}
        workflow = Workflow.from_dict({
            "steps": [{"kind": "initial", "id": "i", "transitions": ["go"]},
                      spending_step("one", "spend_ten"),
                      {"kind": "box", "id": "b", "workflow": inner, "transitions": ["done"]},
                      {"kind": "final", "id": "f"}],
            "transitions": {"i": {"go": "one"}, "one": {"go": "b"}, "b": {"done": "f"}}})
        events_seen = []

        def on_event(event, step_id, label, target):
            events_seen.append((event, step_id, target))
        with self.assertRaisesRegex(StepError, "boom"):
            workflow.run({}, on_event=on_event)
        metrics_by_step = {step_id: target for event, step_id, target in events_seen
                           if event == "metrics"}
        self.assertEqual(metrics_by_step["b/s"]["usage"], {"input_tokens": 4, "cost_usd": 0.02})
        self.assertEqual(metrics_by_step["b"]["usage"], {"input_tokens": 4, "cost_usd": 0.02})
        # A failed step gives no output: resuming the run runs it again.
        self.assertNotIn(("output", "b/s"), [(event, step_id)
                                             for event, step_id, _ in events_seen])



class RunTotalTest(unittest.TestCase):
    def test_total_of_the_top_level_steps(self):
        reporter = RunReporter()
        errors = StringIO()
        with redirect_stderr(errors):
            reporter.on_event("metrics", "b/s", None, {"seconds": 1, "usage": {"input_tokens": 7}})
            reporter.on_event("metrics", "b", None, {"seconds": 1, "usage": {"input_tokens": 7}})
            reporter.on_event("metrics", "one", None, {"seconds": 2,
                                                       "usage": {"input_tokens": 3,
                                                                 "cost_usd": 0.5}})
            reporter.on_event("metrics", "i", None, {"seconds": 0.0})
            reporter.run_succeeded({})
        self.assertEqual(reporter.total_usage, Usage(input_tokens=10, cost_usd=0.5))
        lines = errors.getvalue().splitlines()
        self.assertIn("[metrics] one: 2.0 s, 3 in / 0 out tokens, $0.5000", lines)
        self.assertFalse(any(line.startswith("[metrics] i:") for line in lines))
        self.assertTrue(lines[-1].startswith("[total] "))
        self.assertIn("10 in / 0 out tokens, $0.5000", lines[-1])

    def test_run_json_holds_the_total(self):
        from execute_workflow import main
        from metaagentic import runs
        home, directory = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)
        self.addCleanup(shutil.rmtree, directory, True)
        old_home = os.environ.get("METAAGENTIC_HOME", "")
        os.environ["METAAGENTIC_HOME"] = home
        self.addCleanup(os.environ.__setitem__, "METAAGENTIC_HOME", old_home)
        path = os.path.join(directory, "w.json")
        with open(path, "w", encoding="utf-8") as file:
            json.dump({"steps": [{"kind": "initial", "id": "i", "transitions": ["go"]},
                                 spending_step("s", "spend_seven"),
                                 {"kind": "final", "id": "f"}],
                       "transitions": {"i": {"go": "s"}, "s": {"go": "f"}}}, file)
        with redirect_stderr(StringIO()), redirect_stdout(StringIO()):
            self.assertEqual(main([path, "--log-dir", os.path.join(directory, "logs")]), 0)
        (run,) = runs.list_runs()
        info = runs.load(run["id"])
        self.assertEqual(info["metrics"]["usage"], {"input_tokens": 7, "cost_usd": 0.01})
        self.assertIn("seconds", info["metrics"])

    def test_total_of_a_failed_run_counts_the_failed_step(self):
        from execute_workflow import main
        from metaagentic import runs
        home, directory = tempfile.mkdtemp(), tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, home, True)
        self.addCleanup(shutil.rmtree, directory, True)
        old_home = os.environ.get("METAAGENTIC_HOME", "")
        os.environ["METAAGENTIC_HOME"] = home
        self.addCleanup(os.environ.__setitem__, "METAAGENTIC_HOME", old_home)
        path = os.path.join(directory, "w.json")
        with open(path, "w", encoding="utf-8") as file:
            json.dump({"steps": [{"kind": "initial", "id": "i", "transitions": ["go"]},
                                 spending_step("one", "spend_ten"),
                                 spending_step("two", "spend_then_fail"),
                                 {"kind": "final", "id": "f"}],
                       "transitions": {"i": {"go": "one"}, "one": {"go": "two"},
                                       "two": {"go": "f"}}}, file)
        errors = StringIO()
        with redirect_stderr(errors), redirect_stdout(StringIO()):
            self.assertEqual(main([path, "--log-dir", os.path.join(directory, "logs")]), 1)
        (run,) = runs.list_runs()
        info = runs.load(run["id"])
        self.assertEqual(info["status"], runs.FAILED)
        self.assertEqual(info["metrics"]["usage"], {"input_tokens": 14, "cost_usd": 0.03})
        self.assertIn("[metrics] two: ", errors.getvalue())
        self.assertIn(f"--resume {run['id']}", errors.getvalue())
