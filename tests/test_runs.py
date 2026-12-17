"""Runs followed live by the designer: run.json, events.jsonl, the registry and the UI API."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path

from execute_workflow import main
from metaagentic import runs
from metaagentic.ui.server import App, Store
from metaagentic.workflow import Workflow

DOC = {"name": "demo",
       "steps": [{"kind": "initial", "id": "start", "transitions": ["go"]},
                 {"kind": "script", "id": "s", "script": "print('{\"n\": 3}')",
                  "transitions": ["done"]},
                 {"kind": "final", "id": "end"}],
       "transitions": {"start": {"go": "s"}, "s": {"done": "end"}}}


class RunsTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)
        old = os.environ.get("METAAGENTIC_HOME", "")
        os.environ["METAAGENTIC_HOME"] = self.home
        self.addCleanup(os.environ.__setitem__, "METAAGENTIC_HOME", old)
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)

    def run_cli(self, doc, *args):
        path = os.path.join(self.d, "demo.json")
        with open(path, "w") as f:
            json.dump(doc, f)
        logs = [] if "--no-log" in args else ["--log-dir", os.path.join(self.d, "logs")]
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            code = main([path, *logs, *args])
        return code, path

    def test_output_event(self):
        seen = []
        Workflow.from_dict(DOC).run({}, on_event=lambda *e: seen.append(e))
        self.assertIn(("output", "s", None, {"n": 3}), seen)
        self.assertLess(seen.index(("enter", "s", None, None)),
                        seen.index(("output", "s", None, {"n": 3})))

    def test_execute_workflow_registers_the_run(self):
        code, path = self.run_cli(DOC, "--input", '{"a": 1}')
        self.assertEqual(code, 0)
        (run,) = runs.list_runs()
        self.assertEqual(run["status"], runs.DONE)
        self.assertEqual(run["name"], "demo")
        self.assertEqual(run["workflow"], os.path.abspath(path))
        self.assertNotIn("definition", run)
        info = runs.load(run["id"])
        self.assertEqual(info["definition"]["steps"][1]["id"], "s")
        self.assertEqual(info["input"], {"a": 1})
        self.assertEqual(info["result"], {"n": 3})
        events, offset = runs.read_events(info)
        self.assertEqual([(e["event"], e["step"]) for e in events][:4],
                         [("enter", "start"), ("output", "start"), ("transition", "start"),
                          ("enter", "s")])
        self.assertIn({"n": 3}, [e["target"] for e in events if e["event"] == "output"])
        self.assertEqual(runs.read_events(info, offset), ([], offset))
        # Only output events are kept out of run.log.
        with open(os.path.join(info["log"], "run.log"), encoding="utf-8") as f:
            self.assertNotIn("output", f.read())

    def test_failed_run(self):
        doc = json.loads(json.dumps(DOC))
        doc["steps"][1]["script"] = "raise SystemExit(3)"
        self.assertEqual(self.run_cli(doc)[0], 1)
        (run,) = runs.list_runs()
        self.assertEqual(run["status"], runs.FAILED)
        self.assertIn("exit", run["error"].lower())

    def test_no_log_no_registry(self):
        self.run_cli(DOC, "--no-log")
        self.assertEqual(runs.list_runs(), [])

    def test_dead_process_is_interrupted_and_old_runs_are_dropped(self):
        os.makedirs(os.path.join(self.d, "r"))
        live = runs.LiveRun(os.path.join(self.d, "r"), "demo.json", DOC)
        dead = subprocess.run([sys.executable, "-c", "import os; print(os.getpid())"],
                              capture_output=True, text=True)
        live.info["pid"] = int(dead.stdout)
        runs._write_json(os.path.join(live.path, runs.RUN_FILE), live.info)
        self.assertEqual(runs.list_runs()[0]["status"], runs.INTERRUPTED)
        live.finish(runs.DONE, result={})
        live.info["ended"] = "2000-01-01T00:00:00+00:00"
        runs._write_json(os.path.join(live.path, runs.RUN_FILE), live.info)
        self.assertEqual(runs.list_runs(), [])
        self.assertTrue(os.path.exists(os.path.join(live.path, runs.EVENTS_FILE)))

    def test_partial_line_is_left_for_later(self):
        os.makedirs(os.path.join(self.d, "r"))
        live = runs.LiveRun(os.path.join(self.d, "r"), "demo.json", DOC)
        live.on_event("enter", "a", None, None)
        with open(os.path.join(live.path, runs.EVENTS_FILE), "a") as f:
            f.write('{"event": "ent')
        events, offset = runs.read_events(live.info)
        self.assertEqual([e["step"] for e in events], ["a"])
        with open(os.path.join(live.path, runs.EVENTS_FILE), "a") as f:
            f.write('er", "step": "b"}\n')
        self.assertEqual([e["step"] for e in runs.read_events(live.info, offset)[0]], ["b"])
        live.finish(runs.DONE)

    def test_sub_workflow_files_are_put_inline(self):
        sub = os.path.join(self.d, "sub")
        os.makedirs(sub)
        with open(os.path.join(sub, "inner.json"), "w") as f:
            json.dump(DOC, f)
        # outer.json (in sub/) runs inner.json, relative to its own folder.
        outer = {"steps": [{"kind": "initial", "id": "i", "transitions": ["go"]},
                           {"kind": "workflow", "id": "w", "path": "inner.json",
                            "transitions": ["go"]},
                           {"kind": "final", "id": "f"}],
                 "transitions": {"i": {"go": "w"}, "w": {"go": "f"}}}
        with open(os.path.join(sub, "outer.json"), "w") as f:
            json.dump(outer, f)
        loop = json.loads(json.dumps(outer))
        loop["steps"][1]["path"] = "loop.json"
        with open(os.path.join(sub, "loop.json"), "w") as f:
            json.dump(loop, f)
        doc = {"steps": [{"kind": "initial", "id": "i", "transitions": ["go"]},
                         {"kind": "parallel_for_each", "id": "each", "items": "input.xs",
                          "path": "sub/outer.json", "transitions": ["go"]},
                         {"kind": "box", "id": "b", "transitions": ["go"], "workflow": {
                             "steps": [{"kind": "initial", "id": "i", "transitions": ["go"]},
                                       {"kind": "workflow", "id": "l", "path": "sub/loop.json",
                                        "transitions": ["go"]},
                                       {"kind": "final", "id": "f"}],
                             "transitions": {"i": {"go": "l"}, "l": {"go": "f"}}}},
                         {"kind": "workflow", "id": "gone", "path": "nope.json",
                          "transitions": ["go"]},
                         {"kind": "final", "id": "f"}],
               "transitions": {"i": {"go": "each"}, "each": {"go": "b"}, "b": {"go": "gone"},
                               "gone": {"go": "f"}}}
        out = runs.expand(doc, os.path.join(self.d, "main.json"))
        each = out["steps"][1]
        self.assertEqual(each["file"], os.path.join(self.d, "sub", "outer.json"))
        w = each["workflow"]["steps"][1]
        self.assertEqual(w["file"], os.path.join(sub, "inner.json"))
        self.assertEqual([s["id"] for s in w["workflow"]["steps"]], ["start", "s", "end"])
        # A cycle stops at the file seen twice.
        l = out["steps"][2]["workflow"]["steps"][1]
        self.assertEqual(l["workflow"]["steps"][1]["file_error"], "reference cycle")
        self.assertIn("file_error", out["steps"][3])
        self.assertNotIn("workflow", out["steps"][3])
        self.assertNotIn("file", doc["steps"][1])  # the definition itself is untouched
        # execute_workflow stores the expanded definition.
        path = os.path.join(sub, "outer.json")
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(main([path, "--log-dir", os.path.join(self.d, "logs")]), 0)
        info = runs.load(runs.list_runs()[0]["id"])
        self.assertEqual(info["definition"]["steps"][1]["workflow"]["steps"][1]["id"], "s")

    def test_ui_api(self):
        root = Path(self.d) / "workflows"
        root.mkdir()
        (root / ".ui").mkdir()
        (root / ".ui" / "demo.json").write_text(json.dumps({"positions": {"s": {"x": 5, "y": 6}}}))
        path = root / "demo.json"
        path.write_text(json.dumps(DOC))
        with redirect_stdout(StringIO()), redirect_stderr(StringIO()):
            self.assertEqual(main([str(path), "--log-dir", os.path.join(self.d, "logs")]), 0)
        app = App(Store(root))
        status, listed = app.handle("GET", "/api/runs", {})
        self.assertEqual(status, 200)
        (run,) = listed["runs"]
        status, state = app.handle("GET", f"/api/runs/{run['id']}", {})
        self.assertEqual(status, 200)
        self.assertEqual(state["workflow"]["name"], "demo")
        self.assertEqual(state["positions"], {"s": {"x": 5, "y": 6}})
        self.assertEqual(state["run"]["result"], {"n": 3})
        self.assertTrue(state["events"])
        status, later = app.handle("GET", f"/api/runs/{run['id']}?since={state['next']}", {})
        self.assertEqual((later["events"], later["next"]), ([], state["next"]))
        self.assertNotIn("workflow", later)
        self.assertEqual(app.handle("GET", "/api/runs/nope", {})[0], 404)
        self.assertEqual(app.handle("GET", "/api/runs/..", {})[0], 404)
        self.assertEqual(app.handle("DELETE", f"/api/runs/{run['id']}", {})[0], 200)
        self.assertEqual(app.handle("GET", "/api/runs", {})[1], {"runs": []})


if __name__ == "__main__":
    unittest.main()
