import unittest

from metaagentic.agent import Agent
from metaagentic.steps import (AgenticStep, FinalStep, HumanStep, InitialStep, NaturalStep,
                               StepError)
from metaagentic.steps.template import references, rename, render
from metaagentic.workflow import Workflow, WorkflowError
from tests.test_steps import Echo

CTX = {"input": {"request": "r"}, "previous": {"output": "prev"},
       "plan": {"output": "the plan"},
       "review": {"output": "text", "score": 4, "items": ["a", {"b": 1}]}}


class TemplateTest(unittest.TestCase):
    def test_render(self):
        self.assertEqual(render("{{plan}} / {{ review.score }} / {{input.request}}", CTX),
                         ("the plan / 4 / r", True))
        self.assertEqual(render("{{review}}|{{previous}}|{{review.items.0}}", CTX)[0],
                         "text|prev|a")
        self.assertEqual(render("{{review.items.1}}", CTX)[0], '{\n  "b": 1\n}')
        self.assertEqual(render("no ref {{\"json\": 1}} {x}", CTX),
                         ('no ref {{"json": 1}} {x}', False))

    def test_missing(self):
        self.assertEqual(render("[{{fix?}}][{{review.nope?}}]", CTX)[0], "[][]")
        with self.assertRaisesRegex(StepError, "not run yet"):
            render("{{fix}}", CTX)
        with self.assertRaisesRegex(StepError, "no key 'nope'"):
            render("{{review.nope}}", CTX)
        with self.assertRaises(StepError):
            render("{{review.items.9}}", CTX)

    def test_references_and_rename(self):
        text = "{{plan}} {{plan.x?}} {{ input }} {{planner}}"
        self.assertEqual(references(text), {"plan", "input", "planner"})
        self.assertEqual(rename(text, "plan", "draft"),
                         "{{draft}} {{draft.x?}} {{ input }} {{planner}}")

    def test_human_prompt(self):
        asked = []
        step = HumanStep("h", "Approve {{previous.plan}}?", ask=lambda m: asked.append(m) or "y")
        step.run({"plan": "p"})
        self.assertEqual(asked, ["Approve p?\n> "])


def loop_workflow(client):
    """plan -> review -> (retry -> plan | ok -> end); review approves on the second pass."""
    passes = []

    def review(d):
        passes.append(d)
        ok = len(passes) == 2
        return {"transition": "ok" if ok else "retry", "score": 8 if ok else 3,
                "comments": f"c{len(passes)}"}
    plan = AgenticStep("plan", Agent("plan", "", client),
                       "Plan for {{input.request}}. Notes: {{review.comments?}}")
    plan.transitions = ["next"]
    rev = NaturalStep("review", review)
    rev.transitions = ["ok", "retry"]
    start = InitialStep("start")
    start.transitions = ["next"]
    wf = Workflow([start, plan, rev, FinalStep("end")],
                  {"start": {"next": "plan"}, "plan": {"next": "review"},
                   "review": {"ok": "end", "retry": "plan"}})
    return wf, passes


class WorkflowReferencesTest(unittest.TestCase):
    def test_run_with_loop(self):
        client = Echo()
        wf, passes = loop_workflow(client)
        self.assertEqual(wf.run({"request": "migrate"}), {"score": 8, "comments": "c2"})
        self.assertEqual(client.prompts, ["Plan for migrate. Notes: ",
                                          "Plan for migrate. Notes: c1"])
        self.assertEqual(passes, [{"output": "answer"}] * 2)

    def test_unknown_reference_rejected(self):
        def build(prompt):
            return Workflow.from_dict({"steps": [
                {"kind": "initial", "id": "start", "transitions": ["next"]},
                {"kind": "human", "id": "h", "prompt": prompt, "transitions": ["n"]},
                {"kind": "final", "id": "end"}],
                "transitions": {"start": {"next": "h"}, "h": {"n": "end"}}})
        with self.assertRaisesRegex(WorkflowError, "references unknown step 'reviw'"):
            build("{{reviw}}")
        wf = build("{{start}}")
        with self.assertRaisesRegex(WorkflowError, "unknown step 'reviw'"):
            wf.update_step("h", {"prompt": "{{reviw.comments}}"})
        self.assertEqual(wf.steps["h"].prompt, "{{start}}")

    def test_reserved_ids(self):
        with self.assertRaisesRegex(WorkflowError, "reserved"):
            Workflow.from_dict({"steps": [
                {"kind": "initial", "id": "input", "transitions": ["n"]},
                {"kind": "final", "id": "f"}], "transitions": {"input": {"n": "f"}}})

    def test_rename_and_remove_step_update_references(self):
        wf, _ = loop_workflow(Echo())
        wf.rename_step("review", "check")
        self.assertEqual(wf.steps["plan"].prompt,
                         "Plan for {{input.request}}. Notes: {{check.comments?}}")
        with self.assertRaisesRegex(WorkflowError, "references unknown step 'check'"):
            wf.remove_step("check")
        self.assertIn("check", wf.steps)  # left unchanged

    def test_box_has_its_own_scope(self):
        inner = {"steps": [
            {"kind": "initial", "id": "i", "transitions": ["n"]},
            {"kind": "human", "id": "h", "prompt": "{{input.q}}|{{outer?}}", "transitions": ["n"]},
            {"kind": "final", "id": "f"}], "transitions": {"i": {"n": "h"}, "h": {"n": "f"}}}
        with self.assertRaisesRegex(StepError, "unknown step 'outer'"):
            Workflow.from_dict({"steps": [
                {"kind": "initial", "id": "outer", "transitions": ["n"]},
                {"kind": "box", "id": "b", "workflow": inner, "transitions": ["n"]},
                {"kind": "final", "id": "f"}],
                "transitions": {"outer": {"n": "b"}, "b": {"n": "f"}}})


if __name__ == "__main__":
    unittest.main()
