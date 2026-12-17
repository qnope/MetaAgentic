"""ParallelForEachStep: one run of a sub-workflow per item of a list, in parallel."""
import json
import os
import tempfile
import threading
import time
import unittest

from metaagentic.ask_user import Asker
from metaagentic.steps import StepError, create_step
from metaagentic.workflow import Workflow, WorkflowError, descend

from tests import fakes  # noqa: F401  (registers the test_function step kind)

# Runs going on right now, the most seen at once, and a hook to fail some items.
_lock = threading.Lock()
_state = {"running": 0, "peak": 0, "started": []}


def _reset():
    _state.update(running=0, peak=0, started=[])


def work(data):
    """Doubles the item (after a short sleep, so runs overlap); item "boom" fails."""
    item = data["output"]
    with _lock:
        _state["running"] += 1
        _state["peak"] = max(_state["peak"], _state["running"])
        _state["started"].append(item)
    try:
        time.sleep(0.05)
        if item == "boom":
            raise RuntimeError("exploded")
        return {"value": item * 2}
    finally:
        with _lock:
            _state["running"] -= 1


INNER = {"steps": [{"kind": "initial", "id": "i", "transitions": ["go"]},
                   {"kind": "test_function", "id": "w", "transitions": ["n"],
                    "function": "tests.test_foreach:work"},
                   {"kind": "final", "id": "f"}],
         "transitions": {"i": {"go": "w"}, "w": {"n": "f"}}}


def outer(**fields):
    step = {"kind": "parallel_for_each", "id": "each", "items": "input.list",
            "workflow": INNER, **fields, "transitions": ["done"]}
    if "path" in fields:
        del step["workflow"]
    return Workflow.from_dict({"steps": [
        {"kind": "initial", "id": "i", "transitions": ["go"]}, step,
        {"kind": "final", "id": "f"}],
        "transitions": {"i": {"go": "each"}, "each": {"done": "f"}}})


class ParallelForEachTest(unittest.TestCase):
    def setUp(self):
        _reset()

    def test_results_in_list_order(self):
        self.assertEqual(outer().run({"list": [3, 1, 2]}), {"results": [
            {"value": 6}, {"value": 2}, {"value": 4}]})

    def test_each_run_gets_the_element(self):
        step = create_step({"kind": "parallel_for_each", "id": "e", "items": "input.list",
                            "workflow": {
                                "steps": [{"kind": "initial", "id": "i", "transitions": ["go"]},
                                          {"kind": "script", "id": "s", "transitions": ["n"],
                                           "script": "print(json.dumps(context['input']))"},
                                          {"kind": "final", "id": "f"}],
                                "transitions": {"i": {"go": "s"}, "s": {"n": "f"}}}})
        out = step.run({"list": [{"title": "a"}, "text", 3, [1, 2]]})
        self.assertEqual(out["results"], [{"title": "a"}, {"output": "text"}, {"output": 3},
                                          {"output": [1, 2]}])

    def test_runs_in_parallel_up_to_max_parallel(self):
        outer().run({"list": list(range(10))})
        self.assertEqual(_state["peak"], 4)  # default
        _reset()
        outer(max_parallel=2).run({"list": list(range(6))})
        self.assertEqual(_state["peak"], 2)
        _reset()
        outer(max_parallel=1).run({"list": [1, 2, 3]})
        self.assertEqual(_state["started"], [1, 2, 3])

    def test_input_of_a_plain_item_renders_as_the_item(self):
        from metaagentic.steps import template
        for item, text in ((3, "3"), ("abc", "abc"), ([1, 2], "[\n  1,\n  2\n]")):
            context = {"input": {"output": item}}
            self.assertEqual(template.render("{{input}}", context)[0], text)

    def test_empty_list(self):
        self.assertEqual(outer().run({"list": []}), {"results": []})

    def test_items_must_be_a_list(self):
        with self.assertRaisesRegex(StepError, "must give a list"):
            outer().run({"list": "abc"})

    def test_failure_stops_starting_new_runs(self):
        with self.assertRaisesRegex(StepError, r"1 of 8 runs failed:\nitem 0: .*exploded"):
            outer(max_parallel=2).run({"list": ["boom"] + list(range(1, 8))})
        self.assertLess(len(_state["started"]), 8)
        self.assertEqual(_state["running"], 0)

    def test_items_reference_a_step_and_rename(self):
        wf = outer(items="input.list")
        wf.update_step("each", {"items": "len(input.list) and input.list"})
        self.assertEqual(wf.steps["each"].references(), {"input"})
        with self.assertRaisesRegex(WorkflowError, "unknown step 'plan'"):
            wf.update_step("each", {"items": "plan.tasks"})

    def test_round_trip_and_descend(self):
        wf = outer(max_parallel=3)
        self.assertEqual(Workflow.from_dict(wf.to_dict()).to_dict(), wf.to_dict())
        self.assertEqual(wf.to_dict()["steps"][1]["max_parallel"], 3)
        self.assertNotIn("max_parallel", outer().to_dict()["steps"][1])
        self.assertEqual(set(descend(wf, ["each"]).steps), {"i", "w", "f"})

    def test_sub_workflow_from_file(self):
        with tempfile.TemporaryDirectory() as d:
            inner = os.path.join(d, "inner.json")
            with open(inner, "w") as f:
                json.dump(INNER, f)
            self.assertEqual(outer(path=inner).run({"list": [5]}),
                             {"results": [{"value": 10}]})
            loop = os.path.join(d, "loop.json")
            outer(path=loop, items="[1, 2]").save(loop)
            with self.assertRaisesRegex(StepError, "cycle"):
                Workflow.load(loop).run({})

    def test_sub_workflow_path_relative_to_parent_file(self):
        with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as elsewhere:
            os.mkdir(os.path.join(d, "lib"))
            with open(os.path.join(d, "lib", "inner.json"), "w") as f:
                json.dump(INNER, f)
            main = os.path.join(d, "main.json")
            outer(path="lib/inner.json").save(main)
            cwd = os.getcwd()
            os.chdir(elsewhere)
            try:
                self.assertEqual(Workflow.load(main).run({"list": [1, 2]}),
                                 {"results": [{"value": 2}, {"value": 4}]})
            finally:
                os.chdir(cwd)

    def test_invalid_definitions(self):
        base = {"kind": "parallel_for_each", "id": "e", "items": "input.list"}
        for fields, message in (({}, "either"), ({"workflow": INNER, "path": "x.json"}, "either"),
                                ({"workflow": INNER, "items": ""}, "items"),
                                ({"workflow": INNER, "items": "open('x')"}, "items"),
                                ({"workflow": INNER, "max_parallel": 0}, "max_parallel"),
                                ({"workflow": {"steps": []}}, "initial")):
            with self.subTest(fields=fields), self.assertRaisesRegex(StepError, message):
                create_step({**base, **fields})

    def test_scripts_ask_the_user_one_at_a_time(self):
        asking, overlap = threading.Lock(), []

        def ask(prompt):
            if not asking.acquire(blocking=False):
                overlap.append(prompt)
                return "x"
            try:
                time.sleep(0.02)
                return "ok"
            finally:
                asking.release()
        step = create_step({"kind": "parallel_for_each", "id": "e", "items": "input.list",
                            "max_parallel": 3, "workflow": {
                                "steps": [{"kind": "initial", "id": "i", "transitions": ["go"]},
                                          {"kind": "script", "id": "h", "transitions": ["n"],
                                           "script": "a = ask_user(context['input']['output'])"
                                                     "\nprint(json.dumps(a.to_dict()))"},
                                          {"kind": "final", "id": "f"}],
                                "transitions": {"i": {"go": "h"}, "h": {"n": "f"}}}})
        step.workflow.steps["h"].asker = Asker(ask)
        out = step.run({"list": ["a", "b", "c"]})
        self.assertEqual([r["output"] for r in out["results"]], ["ok", "ok", "ok"])
        self.assertEqual(overlap, [])


class ForEachToolingTest(unittest.TestCase):
    """The designer and the editing tools treat an inline sub-workflow like a box."""

    def test_references_scxml_and_tools(self):
        from metaagentic.ai_tools.tools import WorkflowTools
        from metaagentic.ui.references import all_references
        from metaagentic.ui.scxml import to_scxml
        wf = outer()
        refs = all_references(wf.to_dict())
        inner = {r["ref"]: r["info"] for r in refs["each/w"]["prompt"]}
        self.assertIn("élément", inner["input"])
        self.assertIn("each.results", [r["ref"] for r in refs["f"]["prompt"]])
        self.assertIn('<state id="each" meta:kind="parallel_for_each" initial="i">', to_scxml(wf))
        with tempfile.TemporaryDirectory() as d:
            file = os.path.join(d, "w.json")
            wf.save(file)
            WorkflowTools(file).rename_step("w", "work", path=["each"])
            self.assertIn("work", Workflow.load(file).steps["each"].workflow.steps)

    def test_client_call_state_is_per_thread(self):
        from metaagentic.clients.grok import GrokClient
        client, seen = GrokClient(), []
        client._temporary_folder = "main"

        def other():
            seen.append(client._temporary_folder)
            client._temporary_folder = "other"
        t = threading.Thread(target=other)
        t.start()
        t.join()
        self.assertEqual((seen, client._temporary_folder), ([None], "main"))


if __name__ == "__main__":
    unittest.main()
