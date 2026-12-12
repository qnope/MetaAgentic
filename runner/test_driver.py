import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
for folder in (HERE, HERE.parent / "mcp-servers" / "workflow"):
    if folder.is_dir() and str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import project_functions  # noqa: E402
from clients import AgentClient  # noqa: E402
from driver import Driver  # noqa: E402
from runs import RunError  # noqa: E402

TRACK_AGENT = """
import json, os, sys, time
sys.stdin.read()
folder = os.environ["TRACK"]
mine = os.path.join(folder, "running-" + str(os.getpid()))
open(mine, "w").close()
count = len([n for n in os.listdir(folder) if n.startswith("running-")])
with open(os.path.join(folder, "counts"), "a") as f:
    f.write(str(count) + "\\n")
time.sleep(0.4)
os.remove(mine)
print(json.dumps({"is_error": False, "result": "ok", "structured_output": {"event": "ok", "outputs": {}}}))
"""


class FakeClient(AgentClient):
    def build_command(self, tools, max_turns, json_schema=None):
        return [sys.executable, "-c", TRACK_AGENT]


def fake_factory(name, model, effort, default_model="", default_effort=""):
    return FakeClient(model, effort)


def state(id, kind="script", transitions=(), **extra):
    return {"id": id, "name": id, "kind": kind, "transitions": [
        {"event": t[0], "target": t[1], "cond": t[2] if len(t) > 2 else ""} for t in transitions],
        "children": [], "inputs": [], "outputs": [], **extra}


def bash(id, script, transitions, **extra):
    return state(id, "script", transitions, language="bash", script=script, **extra)


def workflow(id, states, **settings):
    return {"id": id, "name": id, "settings": {"default_model": "inherit", "max_iterations": 10,
                                              "mode": "parallel", **settings}, "states": states}


class DriverTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.log = self.root / "log.txt"
        self.output = []

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, data, name="wf"):
        path = self.root / f"{name}.json"
        path.write_text(json.dumps(data))
        return path

    def run_workflow(self, data, **options):
        driver = Driver(self.write(data), "claude", self.root, output_fn=self.output.append,
                        client_factory=options.pop("client_factory", fake_factory), **options)
        return driver.run()

    def logged(self):
        return self.log.read_text().split()

    def say(self, word):
        return f"echo {word} >> {self.log}"

    def test_box_runs_its_level_then_the_transitions_of_the_box(self):
        box = state("box", "box", [("", "b")], children=[
            state("binit", "initial", [("", "a")]),
            bash("a", self.say("a"), [("0", "bfinal")]),
            state("bfinal", "final"),
        ])
        result = self.run_workflow(workflow("w", [
            state("init", "initial", [("", "box")]), box,
            bash("b", self.say("b"), [("0", "end")]), state("end", "final", result="done")]))
        self.assertEqual("done", result)
        self.assertEqual(["a", "b"], self.logged())

    def test_final_failed_is_the_result(self):
        result = self.run_workflow(workflow("w", [
            state("init", "initial", [("", "a")]), bash("a", "exit 1", [("1", "end")]),
            state("end", "final", result="failed")]))
        self.assertEqual("failed", result)

    def test_condition_is_followed_only_when_it_holds(self):
        (self.root / "wf.py").write_text("def is_ready():\n    return True\n\ndef is_late():\n    return False\n")
        bad = state("bad", "final", result="failed")
        make = {**bash("make", "", [("0", "gate")]), "language": "python", "script": 'outputs["v"] = "yes"',
                "outputs": [{"name": "v", "kind": "value", "type": "text"}]}
        states = [
            state("init", "initial", [("", "make")]), make,
            state("gate", "box", [("", "bad", "is_late()"), ("", "gate2", "is_ready()")]),
            state("gate2", "box", [("", "bad", 'output("make.v") == "no"'), ("", "gate3", 'output("make.v") == "yes"')]),
            state("gate3", "box", [("", "bad", 'spec_state("p") == "none"'), ("", "end", 'spec_state("p") == "approved"')]),
            bad, state("end", "final", result="done")]
        with mock.patch.object(project_functions, "call", return_value="approved") as call:
            self.assertEqual("done", self.run_workflow(workflow("w", states)))
        call.assert_called_with("spec_state", ["p"])

    def test_foreach_agent_limits_the_items_at_the_same_time(self):
        (self.root / "wf.py").write_text('def items():\n    return ["a", "b", "c"]\n')
        for mode, expected in (("parallel", 2), ("sequential", 1)):
            with self.subTest(mode=mode):
                track = self.root / mode
                track.mkdir()
                agent = state("work", "agent", [("ok", "end")], foreach="items()", max_parallel=2)
                with mock.patch.dict(os.environ, {"TRACK": str(track)}):
                    result = self.run_workflow(workflow("wf", [
                        state("init", "initial", [("", "work")]), agent, state("end", "final")], mode=mode))
                self.assertEqual("done", result)
                counts = [int(n) for n in (track / "counts").read_text().split()]
                self.assertEqual(3, len(counts))
                self.assertEqual(expected, max(counts))

    def test_foreach_box_with_worktrees_removes_each_when_done(self):
        for command in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                                         "--allow-empty", "-m", "x"]):
            subprocess.run(["git", *command], cwd=self.root, check=True)
        (self.root / "wf.py").write_text('def items():\n    return ["a", "b", "c"]\n')
        box = state("box", "box", [("", "end")], foreach="items()", worktree=True, children=[
            state("binit", "initial", [("", "s")]),
            bash("s", f"pwd >> {self.log}", [("0", "bfinal")]),
            state("bfinal", "final")])
        result = self.run_workflow(workflow("wf", [
            state("init", "initial", [("", "box")]), box, state("end", "final")]))
        self.assertEqual("done", result)
        folders = self.logged()
        self.assertEqual(3, len(set(folders)))
        for folder in folders:
            self.assertIn(".worktrees", folder)
            self.assertFalse(Path(folder).exists())

    def test_subworkflow_outputs_become_the_outputs_of_the_step(self):
        sub = {**workflow("sub", [
            state("init", "initial", [("", "s")]),
            {**state("s", "script", [("0", "end")], language="python", script='outputs["v"] = "42"',
                     outputs=[{"name": "v", "kind": "value", "type": "text"}])},
            state("end", "final")]), "outputs": [{"name": "res", "from": "s.v"}]}
        self.write(sub, "sub")
        step = state("sw", "subworkflow", [("", "after")], subworkflow={"workspace": "w", "workflow": "sub"})
        after = bash("after", f'echo {{{{r}}}} >> {self.log}', [("0", "end")],
                     inputs=[{"name": "r", "from": "sw.res", "cond": ""}])
        result = self.run_workflow(workflow("wf", [
            state("init", "initial", [("", "sw")]), step, after, state("end", "final")]))
        self.assertEqual("done", result)
        self.assertEqual(["42"], self.logged())

    def test_step_entered_more_than_max_iterations_fails(self):
        data = workflow("w", [state("init", "initial", [("", "a")]), bash("a", "exit 0", [("0", "a")]),
                              state("end", "final")], max_iterations=3)
        with self.assertRaisesRegex(RunError, "max_iterations is 3"):
            self.run_workflow(data)


if __name__ == "__main__":
    unittest.main()
