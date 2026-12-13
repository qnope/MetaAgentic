import json
import tempfile
import unittest
from pathlib import Path

from metaagentic.clients import Client
from metaagentic.ui.chat import chat
from metaagentic.ui.scxml import to_scxml
from metaagentic.ui.server import App, Store
from metaagentic.workflow import Workflow


class FakeClient(Client):
    name = "fake"

    def __init__(self, answers):
        self.answers = list(answers)

    def complete(self, prompt, system_prompt=None, model=None, effort=None, json_schema=None):
        return self.answers.pop(0)


class UiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.app = App(Store(Path(self.tmp.name)))

    def call(self, method, path, body=None):
        return self.app.handle(method, path, body or {})

    def test_create_list_and_scxml(self):
        status, state = self.call("POST", "/api/workflows", {"name": "demo"})
        self.assertEqual(status, 200)
        self.assertIn('<transition event="next" target="end"', state["scxml"].replace("ns0:", ""))
        self.assertEqual(self.call("GET", "/api/workflows")[1], {"workflows": ["demo"]})
        self.assertEqual([e["ref"] for e in state["references"]["end"]["prompt"]], ["previous", "input"])

    def test_invalid_name_and_duplicate(self):
        self.assertEqual(self.call("POST", "/api/workflows", {"name": "../x"})[0], 400)
        self.call("POST", "/api/workflows", {"name": "a"})
        self.assertEqual(self.call("POST", "/api/workflows", {"name": "a"})[0], 409)

    def test_ops_edit_and_reject_invalid(self):
        self.call("POST", "/api/workflows", {"name": "w"})
        status, state = self.call("POST", "/api/workflows/w/ops", {
            "op": "add_step", "step": {"kind": "human", "id": "ask", "prompt": "?"},
            "wiring": {"next": "end"}})
        self.assertEqual(status, 200)
        self.assertEqual([s["id"] for s in state["workflow"]["steps"]], ["start", "end", "ask"])
        status, error = self.call("POST", "/api/workflows/w/ops", {"op": "remove_step", "step": "end"})
        self.assertEqual(status, 400)
        self.assertEqual(len(Workflow.load(Path(self.tmp.name) / "w.json").steps), 3)

    def test_set_condition_op_and_scxml_cond(self):
        self.call("POST", "/api/workflows", {"name": "w"})
        status, state = self.call("POST", "/api/workflows/w/ops", {
            "op": "set_condition", "step": "start", "label": "next", "condition": "input.n > 1"})
        self.assertEqual(status, 200)
        self.assertEqual(state["workflow"]["steps"][0]["conditions"], {"next": "input.n > 1"})
        self.assertIn('cond="input.n &gt; 1"', state["scxml"])
        status, _ = self.call("POST", "/api/workflows/w/ops", {
            "op": "set_condition", "step": "start", "label": "next", "condition": "nope.x"})
        self.assertEqual(status, 400)
        status, state = self.call("POST", "/api/workflows/w/ops", {
            "op": "set_condition", "step": "start", "label": "next", "condition": ""})
        self.assertNotIn("conditions", state["workflow"]["steps"][0])

    def test_chat_updates_workflow_and_history(self):
        new = {"name": "w", "steps": [{"kind": "initial", "id": "s", "transitions": ["n"]},
                                      {"kind": "final", "id": "f"}],
               "transitions": {"s": {"n": "f"}}}
        self.app.chat_fn = lambda wf, history, msg: ("done", Workflow.from_dict(new))
        self.call("POST", "/api/workflows", {"name": "w"})
        status, state = self.call("POST", "/api/workflows/w/chat", {"message": "hi"})
        self.assertEqual(status, 200)
        self.assertEqual([m["role"] for m in state["chat"]], ["user", "assistant"])
        self.assertEqual(state["workflow"]["steps"][0]["id"], "s")

    def test_chat_retries_on_invalid_workflow(self):
        wf = Workflow.from_dict({"steps": [{"kind": "initial", "id": "s", "transitions": ["n"]},
                                           {"kind": "final", "id": "f"}],
                                 "transitions": {"s": {"n": "f"}}})
        bad = json.dumps({"reply": "x", "workflow": {"steps": [], "transitions": {}}})
        good = json.dumps({"reply": "ok", "workflow": None})
        reply, new = chat(wf, [], "go", client_factory=lambda: FakeClient([bad, good]))
        self.assertEqual((reply, new), ("ok", None))

    def test_ops_inside_box_and_nested_scxml(self):
        self.call("POST", "/api/workflows", {"name": "w"})
        inner = {"steps": [{"kind": "initial", "id": "bs", "transitions": ["n"]},
                           {"kind": "final", "id": "be"}], "transitions": {"bs": {"n": "be"}}}
        status, state = self.call("POST", "/api/workflows/w/ops", {
            "op": "add_step", "step": {"kind": "box", "id": "b", "workflow": inner},
            "wiring": {"next": "end"}})
        self.assertEqual(status, 200)
        status, state = self.call("POST", "/api/workflows/w/ops", {
            "path": ["b"], "op": "add_step",
            "step": {"kind": "human", "id": "ask", "prompt": "?"}, "wiring": {"next": "be"}})
        self.assertEqual(status, 200)
        box = [s for s in state["workflow"]["steps"] if s["id"] == "b"][0]
        self.assertEqual([s["id"] for s in box["workflow"]["steps"]], ["bs", "be", "ask"])
        self.assertIn('id="ask"', state["scxml"])
        self.assertEqual(self.call("POST", "/api/workflows/w/ops", {
            "path": ["start"], "op": "remove_step", "step": "x"})[0], 400)

    def test_move_step_between_levels(self):
        self.call("POST", "/api/workflows", {"name": "w"})
        self.call("POST", "/api/workflows/w/ops", {"op": "add_step", "step": {"kind": "box", "id": "b",
            "workflow": {"steps": [{"kind": "initial", "id": "bs", "transitions": ["next"]},
                                   {"kind": "final", "id": "be"}], "transitions": {"bs": {"next": "be"}}}},
            "wiring": {"next": "end"}})
        self.call("POST", "/api/workflows/w/ops", {"op": "add_step",
            "step": {"kind": "human", "id": "ask", "prompt": "?"}, "wiring": {"next": "end"}})
        status, state = self.call("POST", "/api/workflows/w/ops", {"op": "move_step", "step": "ask", "dest": ["b"]})
        self.assertEqual(status, 200, state)
        ids = [s["id"] for s in state["workflow"]["steps"]]
        self.assertNotIn("ask", ids)
        box = [s for s in state["workflow"]["steps"] if s["id"] == "b"][0]
        self.assertIn("ask", [s["id"] for s in box["workflow"]["steps"]])
        status, state = self.call("POST", "/api/workflows/w/ops", {"op": "move_step", "step": "ask", "path": ["b"], "dest": []})
        self.assertEqual(status, 200, state)
        self.assertEqual(self.call("POST", "/api/workflows/w/ops", {"op": "move_step", "step": "b", "dest": ["b"]})[0], 400)

    def test_scxml_final_state(self):
        wf = Workflow.load(Path(__file__).parent.parent / "workflow.json")
        self.assertIn("final", to_scxml(wf))


if __name__ == "__main__":
    unittest.main()
