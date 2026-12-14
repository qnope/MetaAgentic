import json
import unittest
from pathlib import Path

from metaagentic.ui.references import all_references, fields, step_references

ROOT = Path(__file__).resolve().parent.parent


def refs(entries):
    return [e["ref"] for e in entries]


class ReferencesTest(unittest.TestCase):
    def setUp(self):
        self.wf = json.loads((ROOT / "examples" / "interview.json").read_text(encoding="utf-8"))

    def test_fields(self):
        self.assertEqual(fields({"kind": "agentic", "json_schema": {
            "type": "object", "properties": {"score": {}, "transition": {}}}}), ["score"])
        self.assertEqual(fields({"kind": "agentic"}), ["output"])
        self.assertEqual(fields({"kind": "agentic", "json_schema": {
            "type": "object", "properties": {"a": {}}, "oneOf": [
                {"properties": {"b": {}, "a": {}}}, {"allOf": [{"properties": {"c": {}}}]}]}}), ["a", "b", "c"])
        self.assertEqual(fields({"kind": "human", "questions": "a.q"}), ["output", "prompt", "answers"])
        self.assertEqual(fields({"kind": "initial"}), [])

    def test_only_steps_that_can_run_before(self):
        r = step_references(self.wf, "compile")
        self.assertEqual(refs(r["prompt"])[:2], ["previous", "input"])
        self.assertIn("ask.questions", refs(r["prompt"]))
        self.assertIn("history.answer", refs(r["prompt"]))
        self.assertNotIn("compile", refs(r["prompt"]))
        self.assertNotIn("start", refs(r["prompt"]))
        # a condition reads the step's own output
        self.assertIn("compile.output", refs(r["condition"]))

    def test_loop_offers_own_output(self):
        r = step_references(self.wf, "ask")
        self.assertIn("ask.done", refs(r["prompt"]))
        self.assertIn("answer.answers", refs(r["prompt"]))
        self.assertEqual(refs(step_references(self.wf, "start")["prompt"]), ["previous", "input"])

    def test_boxes_are_scoped(self):
        wf = {"steps": [
            {"kind": "initial", "id": "start", "transitions": ["next"]},
            {"kind": "agentic", "id": "plan", "transitions": ["next"]},
            {"kind": "box", "id": "b", "transitions": ["next"], "workflow": {
                "steps": [{"kind": "initial", "id": "s", "transitions": ["next"]},
                          {"kind": "script", "id": "inner", "transitions": ["next"]},
                          {"kind": "final", "id": "e"}],
                "transitions": {"s": {"next": "inner"}, "inner": {"next": "e"}}}},
            {"kind": "final", "id": "end"}],
            "transitions": {"start": {"next": "plan"}, "plan": {"next": "b"}, "b": {"next": "end"}}}
        r = all_references(wf)
        self.assertIn("plan.output", refs(r["b"]["prompt"]))
        self.assertIn("b/inner", r)
        self.assertNotIn("plan", refs(r["b/inner"]["prompt"]))
        self.assertIn("inner.output", refs(r["b/e"]["prompt"]))


if __name__ == "__main__":
    unittest.main()
