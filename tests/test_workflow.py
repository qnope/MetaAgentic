import unittest

from metaagentic.steps import FinalStep, HumanStep, InitialStep, StepError
from metaagentic.workflow import Workflow, WorkflowError
from tests.fakes import FunctionStep


def step(s, *labels):
    s.transitions = list(labels)
    return s


def build(steps, transitions=None):
    return Workflow.from_dict({"steps": steps, "transitions": transitions or {}})


class WorkflowTest(unittest.TestCase):
    def test_linear_implicit_transition(self):
        wf = build([{"kind": "initial", "id": "i", "transitions": ["next"]},
                    {"kind": "final", "id": "f"}],
                   {"i": {"next": "f"}})
        self.assertEqual(wf.run({"a": 1}), {"a": 1})

    def test_string_input(self):
        shown = []
        ask = step(HumanStep("ask", "Request: {{input}}", ask=lambda p: shown.append(p) or "ok"),
                   "done")
        wf = Workflow([step(InitialStep("i"), "go"), ask, FinalStep("f")],
                      {"i": {"go": "ask"}, "ask": {"done": "f"}})
        self.assertEqual(wf.run("write a haiku")["output"], "ok")
        self.assertTrue(shown[0].startswith("Request: write a haiku"))

    def test_step_picks_transition(self):
        def route(d):
            return {"transition": "yes" if d["n"] > 0 else "no", "n": d["n"]}
        r = step(FunctionStep("r", route), "yes", "no")
        wf = Workflow([step(InitialStep("i"), "go"), r, FinalStep("a"), FinalStep("b")],
                      {"i": {"go": "r"}, "r": {"yes": "a", "no": "b"}})
        self.assertEqual(wf.run({"n": 1}), {"n": 1})
        self.assertEqual(wf.resolve_transition(r, {"transition": "no", "x": 1}), ("no", {"x": 1}))

    def test_ambiguous_or_unknown_transition(self):
        wf = Workflow([step(InitialStep("i"), "go"),
                       step(FunctionStep("r", lambda d: d), "yes", "no"), FinalStep("f")],
                      {"i": {"go": "r"}, "r": {"yes": "f", "no": "f"}})
        with self.assertRaises(WorkflowError):  # several transitions, none chosen
            wf.run({})
        with self.assertRaises(WorkflowError):  # unknown label
            wf.run({"transition": "maybe"})

    def test_loop_and_max_steps(self):
        inc = FunctionStep("inc", lambda d: {"n": d["n"] + 1,
                                            "transition": "done" if d["n"] + 1 >= 3 else "again"})
        wf = Workflow([step(InitialStep("i"), "go"), step(inc, "done", "again"), FinalStep("f")],
                      {"i": {"go": "inc"}, "inc": {"done": "f", "again": "inc"}})
        self.assertEqual(wf.run({"n": 0}), {"n": 3})
        loop = Workflow([step(InitialStep("i"), "go"),
                         step(FunctionStep("n", lambda d: {"transition": "again"}), "again", "out"),
                         FinalStep("f")],
                        {"i": {"go": "n"}, "n": {"again": "n", "out": "f"}}, max_steps=5)
        with self.assertRaises(WorkflowError):
            loop.run()

    def test_validation(self):
        i = {"kind": "initial", "id": "i", "transitions": ["x"]}
        f = {"kind": "final", "id": "f"}
        ok = {"i": {"x": "f"}}
        with self.assertRaises(WorkflowError):  # no initial
            build([f])
        with self.assertRaises(WorkflowError):  # no final
            build([i], {"i": {"x": "i"}})
        with self.assertRaises(WorkflowError):  # unknown target
            build([i, f], {"i": {"x": "zz"}})
        with self.assertRaises(WorkflowError):  # unknown source in wiring
            build([i, f], {"i": {"x": "f"}, "zz": {"x": "f"}})
        with self.assertRaises(WorkflowError):  # declared label not wired
            build([i, f], {"i": {}})
        with self.assertRaises(WorkflowError):  # wired label not declared
            build([i, f], {"i": {"x": "f", "y": "f"}})
        with self.assertRaises(WorkflowError):  # dead end: no declared transition
            build([dict(i, transitions=[]), f])
        with self.assertRaises(WorkflowError):  # duplicate id
            build([i, f, f], ok)
        with self.assertRaises(WorkflowError):  # transition leaving a final
            build([i, f], {"i": {"x": "f"}, "f": {"x": "i"}})
        with self.assertRaises(WorkflowError):  # transition into initial
            Workflow([step(InitialStep("i"), "x"),
                      step(FunctionStep("n", lambda d: d), "back", "out"), FinalStep("f")],
                     {"i": {"x": "n"}, "n": {"back": "i", "out": "f"}})
        with self.assertRaises(WorkflowError):  # final unreachable
            Workflow([step(InitialStep("i"), "x"), step(FunctionStep("n", lambda d: d), "x"),
                      FinalStep("f")], {"i": {"x": "n"}, "n": {"x": "n"}})
        with self.assertRaises(StepError):  # unknown kind
            build([{"kind": "nope", "id": "x"}])
        with self.assertRaises(StepError):  # malformed label list
            build([dict(i, transitions={"x": "f"}), f], ok)
        with self.assertRaises(WorkflowError):  # malformed wiring
            build([i, f], {"i": ["f"]})


if __name__ == "__main__":
    unittest.main()


class RemovalTest(unittest.TestCase):
    def make(self):
        return Workflow([step(InitialStep("i"), "go"),
                         step(FunctionStep("r", lambda d: d), "yes", "no"),
                         step(FunctionStep("x", lambda d: d), "end"),
                         FinalStep("f")],
                        {"i": {"go": "r"}, "r": {"yes": "f", "no": "x"}, "x": {"end": "f"}})

    def test_remove_transition(self):
        wf = self.make()
        wf.remove_transition("r", "no")
        self.assertEqual(wf.wiring["r"], {"yes": "f"})
        self.assertEqual(wf.steps["r"].transitions, ["yes"])

    def test_remove_transition_invalid_rolls_back(self):
        wf = self.make()
        with self.assertRaises(WorkflowError):  # initial would have no transition
            wf.remove_transition("i", "go")
        self.assertEqual(wf.wiring["i"], {"go": "r"})
        self.assertEqual(wf.steps["i"].transitions, ["go"])
        with self.assertRaises(WorkflowError):
            wf.remove_transition("r", "nope")

    def test_rename_step_updates_wiring(self):
        wf = self.make()
        wf.rename_step("r", "review")
        self.assertIn("review", wf.steps)
        self.assertEqual(wf.steps["review"].id, "review")
        self.assertEqual(wf.wiring["i"], {"go": "review"})
        self.assertIn("review", wf.wiring)
        self.assertNotIn("r", wf.wiring)
        wf.rename_step("i", "begin")
        self.assertEqual(wf.initial, "begin")
        with self.assertRaises(WorkflowError):
            wf.rename_step("review", "f")
        with self.assertRaises(WorkflowError):
            wf.rename_step("zzz", "q")

    def test_remove_step_drops_incoming_transitions(self):
        wf = self.make()
        wf.remove_step("x")
        self.assertNotIn("x", wf.steps)
        self.assertNotIn("x", wf.wiring)
        self.assertEqual(wf.wiring["r"], {"yes": "f"})
        self.assertEqual(wf.steps["r"].transitions, ["yes"])

    def test_remove_step_invalid_rolls_back(self):
        wf = self.make()
        with self.assertRaises(WorkflowError):
            wf.remove_step("r")  # initial would be left without transition
        self.assertIn("r", wf.steps)
        self.assertEqual(wf.wiring["i"], {"go": "r"})
        self.assertEqual(wf.steps["i"].transitions, ["go"])
        with self.assertRaises(WorkflowError):
            wf.remove_step("zzz")

    def test_retarget_transition(self):
        wf = self.make()
        wf.retarget_transition("r", "no", "f")
        self.assertEqual(wf.wiring["r"], {"yes": "f", "no": "f"})

    def test_retarget_invalid(self):
        wf = self.make()
        with self.assertRaises(WorkflowError):  # initial cannot be a target
            wf.retarget_transition("r", "no", "i")
        self.assertEqual(wf.wiring["r"]["no"], "x")
        with self.assertRaises(WorkflowError):
            wf.retarget_transition("r", "no", "zzz")
        with self.assertRaises(WorkflowError):
            wf.retarget_transition("r", "nope", "f")


class EditTest(unittest.TestCase):
    def make(self):
        return build([{"kind": "initial", "id": "i", "transitions": ["next"]},
                      {"kind": "script", "id": "s", "script": "print(1)", "transitions": ["next"]},
                      {"kind": "final", "id": "f"}],
                     {"i": {"next": "s"}, "s": {"next": "f"}})

    def test_add_step_and_transition(self):
        wf = self.make()
        wf.add_step(FinalStep("g"))
        wf.add_transition("s", "alt", "g")
        self.assertEqual(wf.wiring["s"], {"next": "f", "alt": "g"})
        self.assertIn("alt", wf.steps["s"].transitions)

    def test_add_step_invalid_leaves_unchanged(self):
        wf = self.make()
        with self.assertRaises(WorkflowError):
            wf.add_step(FunctionStep("n", lambda d: d))  # no transition
        self.assertNotIn("n", wf.steps)

    def test_update_step(self):
        wf = self.make()
        wf.update_step("s", {"script": "print(2)"})
        self.assertEqual(wf.steps["s"].script, "print(2)")
        with self.assertRaises(WorkflowError):
            wf.update_step("s", {"kind": "human"})

    def test_change_step_kind(self):
        wf = self.make()
        wf.change_step_kind("s", "human", {"prompt": "?"})
        self.assertEqual(wf.steps["s"].kind, "human")
        self.assertEqual(wf.wiring["s"], {"next": "f"})
        with self.assertRaises(WorkflowError):
            wf.change_step_kind("s", "final")
        self.assertEqual(wf.steps["s"].kind, "human")


class NestedWorkflowTest(unittest.TestCase):
    INNER = {"steps": [{"kind": "initial", "id": "i", "transitions": ["go"]},
                       {"kind": "script", "id": "s", "transitions": ["n"],
                        "script": "import json,sys; d=json.load(sys.stdin); print(json.dumps({'x': d['x']+1}))"},
                       {"kind": "final", "id": "f"}],
             "transitions": {"i": {"go": "s"}, "s": {"n": "f"}}}

    def outer(self, step):
        return Workflow.from_dict({"steps": [
            {"kind": "initial", "id": "i", "transitions": ["go"]},
            {**step, "transitions": ["n"]}, {"kind": "final", "id": "f"}],
            "transitions": {"i": {"go": "b"}, "b": {"n": "f"}}})

    def test_box(self):
        wf = self.outer({"kind": "box", "id": "b", "workflow": self.INNER})
        self.assertEqual(wf.run({"x": 1}), {"x": 2})
        self.assertEqual(Workflow.from_dict(wf.to_dict()).to_dict(), wf.to_dict())

    def test_invalid_box(self):
        with self.assertRaises(StepError):
            self.outer({"kind": "box", "id": "b", "workflow": {"steps": []}})

    def test_workflow_step_and_cycle(self):
        import json, os, tempfile
        with tempfile.TemporaryDirectory() as d:
            inner = os.path.join(d, "inner.json")
            json.dump(self.INNER, open(inner, "w"))
            self.assertEqual(self.outer({"kind": "workflow", "id": "b", "path": inner}).run({"x": 1}), {"x": 2})
            loop = os.path.join(d, "loop.json")
            self.outer({"kind": "workflow", "id": "b", "path": loop}).save(loop)
            with self.assertRaisesRegex(StepError, "cycle"):
                Workflow.load(loop).run({})

    def test_workflow_step_paths_relative_to_parent_file(self):
        import json, os, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as elsewhere:
            sub = Path(d, "sub")
            sub.mkdir()
            json.dump(self.INNER, open(sub / "leaf.json", "w"))
            # sub/mid.json reaches leaf.json from a box: relative to sub/, not to main.json.
            box = self.outer({"kind": "workflow", "id": "b", "path": "leaf.json"}).to_dict()
            self.outer({"kind": "box", "id": "b", "workflow": box}).save(sub / "mid.json")
            self.outer({"kind": "workflow", "id": "b", "path": "sub/mid.json"}).save(Path(d, "main.json"))
            cwd = os.getcwd()
            os.chdir(elsewhere)  # the current directory plays no part
            try:
                self.assertEqual(Workflow.load(Path(d, "main.json")).run({"x": 1}), {"x": 2})
                # Not loaded from a file: relative to the current directory.
                json.dump(self.INNER, open("here.json", "w"))
                self.assertEqual(self.outer({"kind": "workflow", "id": "b", "path": "here.json"})
                                 .run({"x": 5}), {"x": 6})
                # Absolute paths still work.
                self.assertEqual(self.outer({"kind": "workflow", "id": "b",
                                             "path": str(sub / "leaf.json")}).run({"x": 0}), {"x": 1})
            finally:
                os.chdir(cwd)

    def test_workflow_step_path_expands_home(self):
        import json, os, tempfile
        from unittest import mock
        with tempfile.TemporaryDirectory() as d:
            json.dump(self.INNER, open(os.path.join(d, "inner.json"), "w"))
            with mock.patch.dict(os.environ, {"HOME": d, "USERPROFILE": d}):
                self.assertEqual(self.outer({"kind": "workflow", "id": "b", "path": "~/inner.json"})
                                 .run({"x": 1}), {"x": 2})
