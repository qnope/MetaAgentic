import unittest

from metaagentic.steps import StepError, create_step
from metaagentic.steps.condition import evaluate, parse, references, rename
from metaagentic.workflow import Workflow, WorkflowError
import tests.fakes  # noqa: F401  (registers the test_function kind)

CTX = {"input": {"mode": "strict"},
       "review": {"score": 8, "blockers": [], "tags": ["a", "b"], "ok": True}}


class ConditionTest(unittest.TestCase):
    def test_evaluate(self):
        for expr, expected in [
                ("review.score >= 7", True), ("review.score >= 7 and not review.blockers", True),
                ("review.score > 9 or input.mode == 'strict'", True),
                ("'a' in review.tags and 'c' not in review.tags", True),
                ("review.tags[1] == 'b'", True), ("len(review.tags) == 2", True),
                ("review.ok == true", True), ("5 < review.score < 8", False),
                ("review.score % 2 == 0", True), ("review['score'] == 8", True)]:
            self.assertEqual(evaluate(expr, CTX), expected, expr)

    def test_errors(self):
        with self.assertRaisesRegex(StepError, "no key 'nope'"):
            evaluate("review.nope > 1", CTX)
        with self.assertRaisesRegex(StepError, "not run yet"):
            evaluate("fix.score > 1", CTX)
        with self.assertRaises(StepError):
            evaluate("review.tags > 1", CTX)  # TypeError
        for bad in ["__import__('os')", "review.score.__class__()", "[x for x in y]",
                    "review[input.mode]", "lambda: 1", "a if b else c", "review.score >"]:
            with self.assertRaises(StepError, msg=bad):
                parse(bad)

    def test_references_and_rename(self):
        self.assertEqual(references("review.score > input.min and len(x) and true"),
                         {"review", "input", "x"})
        self.assertEqual(rename("review.score >= 7 and reviewer", "review", "check"),
                         "check.score >= 7 and reviewer")
        self.assertEqual(references("len(history.answer) >= 3 and history.ask[0].done"),
                         {"history", "answer", "ask"})
        self.assertEqual(rename("len(history.answer) >= 3 and answer", "answer", "reply"),
                         "len(history.reply) >= 3 and reply")
        self.assertTrue(evaluate("len(history.answer) == 2 and history.answer[1] == 'b'",
                                 {"history": {"answer": ["a", "b"]}}))


def wf(conditions, transitions=("good", "bad")):
    return Workflow.from_dict({"steps": [
        {"kind": "initial", "id": "start", "transitions": ["next"]},
        {"kind": "test_function", "id": "review", "function": "tests.test_condition:score",
         "transitions": list(transitions), "conditions": conditions},
        {"kind": "final", "id": "yes"}, {"kind": "final", "id": "no"}],
        "transitions": {"start": {"next": "review"},
                        "review": {t: ("yes" if t == "good" else "no") for t in transitions}}})


def score(d):
    return {"score": d["n"]}


class TransitionConditionTest(unittest.TestCase):
    def run_to(self, w, n):
        seen = []
        w.run({"n": n}, on_event=lambda e, s, label, t: e == "transition" and seen.append(t))
        return seen[-1]

    def test_conditions_pick_label(self):
        w = wf({"good": "review.score >= 7", "bad": "review.score < 7"})
        self.assertEqual((self.run_to(w, 8), self.run_to(w, 3)), ("yes", "no"))

    def test_fallback_label(self):
        w = wf({"good": "review.score >= input.n and review.score > 5"})
        self.assertEqual((self.run_to(w, 8), self.run_to(w, 3)), ("yes", "no"))

    def test_no_match(self):
        w = wf({"good": "review.score > 100", "bad": "review.score < 0"})
        with self.assertRaisesRegex(WorkflowError, "no transition condition holds"):
            w.run({"n": 1})

    def test_validation_and_round_trip(self):
        with self.assertRaisesRegex(StepError, "undeclared label 'ugly'"):
            wf({"ugly": "true"})
        with self.assertRaises(StepError):
            wf({"good": "import os"})
        with self.assertRaisesRegex(WorkflowError, "unknown step 'reviw'"):
            wf({"good": "reviw.score > 1"})
        w = wf({"good": "review.score >= 7"})
        self.assertEqual(Workflow.from_dict(w.to_dict()).to_dict(), w.to_dict())
        self.assertEqual(w.to_dict()["steps"][1]["conditions"], {"good": "review.score >= 7"})

    def test_rename_and_remove_transition(self):
        w = wf({"good": "review.score >= 7"})
        w.rename_step("review", "check")
        self.assertEqual(w.steps["check"].conditions, {"good": "check.score >= 7"})
        w.add_transition("check", "other", "yes")
        w.remove_transition("check", "good")
        self.assertEqual(w.steps["check"].conditions, {})

    def test_update_step_sets_conditions(self):
        w = wf({})
        w.update_step("review", {"conditions": {"bad": "review.score < 7"}})
        self.assertEqual(self.run_to(w, 3), "no")
        self.assertEqual(self.run_to(w, 9), "yes")
        step = create_step(w.steps["review"].to_dict())
        self.assertEqual(step.conditions, {"bad": "review.score < 7"})


if __name__ == "__main__":
    unittest.main()
