"""Tests of runs.py with inputs, outputs, waiting and the scheduled child runs of a "for each" over an input."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from runs import RunError, Runs  # noqa: E402


def state(id, kind="agent", transitions=(), inputs=(), outputs=(), **extra):
    """A state of the workflow file; each transition is `(event, target)` or `(event, target, condition)`."""
    return {
        "id": id, "name": id.title(), "kind": kind, "position": {"x": 0, "y": 0}, "tools": [], "prompt": "",
        "subworkflow": None, "foreach": None,
        "transitions": [{"event": t[0], "target": t[1], "cond": t[2] if len(t) > 2 else ""} for t in transitions],
        "children": [], "inputs": list(inputs), "outputs": list(outputs), **extra,
    }


def value(name, type="text"):
    return {"name": name, "kind": "value", "type": type}


def file(name, path):
    return {"name": name, "kind": "file", "path": path}


def needs(name, source, cond=""):
    return {"name": name, "from": source, "cond": cond}


def workflow(id, states, settings=None, outputs=()):
    return {"id": id, "name": id.title(), "updated": 0, "settings": settings or {}, "messages": [],
            "states": states, "outputs": list(outputs)}


def io_workflow():
    """Initial -> Plan (outputs tasks, notes, spec file) -> Review (reads them, and the verdict of Check never
    produced) -> Gate (waits for approved() and for the verdict "ok" of Review) -> Final."""
    return workflow("io", [
        state("init", "initial", [("", "plan")]),
        state("plan", transitions=[("planned", "review"), ("", "review", "flag() == 1")],
              outputs=[value("tasks", "list"), value("notes"), file("spec", "{run}/spec.md")]),
        state("review", transitions=[("reviewed", "gate"), ("", "gate", "flag() == 1")],
              inputs=[needs("tasks", "plan.tasks"), needs("spec", "plan.spec"), needs("later", "check.verdict")],
              outputs=[value("verdict")]),
        state("gate", transitions=[("go", "check")],
              inputs=[needs("verdict", "review.verdict", 'output("review.verdict") == "ok"'),
                      needs("approval", "review.verdict", "approved()")]),
        state("check", transitions=[("checked", "final")], outputs=[value("verdict")]),
        state("final", "final"),
    ])


def tasks_workflow(mode="parallel", max_parallel=None, foreach='input("tasks")'):
    """Initial -> Planify (outputs tasks) -> Tasks (a "for each" over the input tasks running `task`) -> Final."""
    tasks = state("tasks", "subworkflow", [("", "final", 'items("tasks", "todo") >= 0'), ("all_done", "final")],
                  inputs=[needs("tasks", "planify.tasks", "ready(item)")], foreach=foreach,
                  subworkflow={"workspace": "ws", "workflow": "task"}, max_parallel=max_parallel)
    return workflow("feature", [
        state("init", "initial", [("", "planify")]),
        state("planify", transitions=[("planned", "tasks")], outputs=[value("tasks", "list")]),
        tasks,
        state("final", "final"),
    ], settings={"mode": mode})


def task_workflow():
    """Initial -> Dev (outputs report) -> Review -> Final done by `approved`, Final failed by `failed`; the workflow
    output `report` comes from `dev.report`."""
    return workflow("task", [
        state("task_init", "initial", [("", "dev")]),
        state("dev", transitions=[("developed", "review")], outputs=[value("report")]),
        state("review", transitions=[("approved", "done_end"), ("failed", "failed_end")]),
        state("done_end", "final", result="done"),
        state("failed_end", "final", result="failed"),
    ], outputs=[{"name": "report", "from": "dev.report"}])


T1_T2_T3 = [{"id": "T1"}, {"id": "T2"}, {"id": "T3", "depends": ["T1"]}]


class RunsCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.home = self.base / "home"
        self.project_root = self.base / "my-project"
        self.project_root.mkdir()
        self.workspace = self.base / "ws"
        self.workspace.mkdir()
        self.approved = False
        self.opened = []

    def tearDown(self):
        self.tmp.cleanup()

    def call(self, name, args):
        return {"flag": lambda: 1, "approved": lambda: self.approved, "tasks": lambda: ["A", "B"]}[name]()

    def runs_of(self, data):
        file = self.workspace / f'{data["id"]}.json'
        file.write_text(json.dumps(data))
        return Runs(file, project_root=self.project_root, home=self.home, call=self.call,
                    on_child_open=lambda child: self.opened.append(child["run"]))

    def run_file(self, workflow_id, run):
        return self.home / "workflow-runs" / "my-project" / workflow_id / f"{run}.json"

    def refused(self, request, *expected, file=None):
        """Asserts that `request` is an error naming `expected` and that `file` does not change."""
        before = file.read_text() if file else None
        with self.assertRaises(RunError) as error:
            request()
        for text in expected:
            self.assertIn(text, str(error.exception))
        if file:
            self.assertEqual(file.read_text(), before)


class OutputsAndInputsTest(RunsCase):
    def setUp(self):
        super().setUp()
        self.runs = self.runs_of(io_workflow())
        self.runs.start("first")
        self.file = self.run_file("io", "first")

    def write_plan(self):
        self.runs.run_output("first", "tasks", T1_T2_T3)
        self.runs.run_output("first", "notes", "short")
        spec = self.project_root / "first" / "spec.md"
        spec.parent.mkdir()
        spec.write_text("spec")
        return spec

    # B12
    def test_run_output_keeps_the_value_and_run_status_shows_it(self):
        self.runs.run_output("first", "notes", "short")
        status = self.runs.status("first")
        self.assertEqual(status["outputs"], {"plan.notes": "short"})
        self.assertEqual(json.loads(self.file.read_text())["outputs"], {"plan.notes": "short"})

    def test_run_output_of_an_undeclared_output_or_a_wrong_type_is_an_error_and_nothing_is_kept(self):
        self.refused(lambda: self.runs.run_output("first", "verdict", "ok"), "verdict", file=self.file)
        self.refused(lambda: self.runs.run_output("first", "notes", 3), "notes", file=self.file)
        self.assertEqual(self.runs.status("first")["outputs"], {})

    # B15
    def test_run_event_leaving_a_state_with_missing_outputs_is_an_error_naming_them_and_the_run_does_not_move(self):
        self.runs.run_output("first", "notes", "short")
        self.refused(lambda: self.runs.event("first", "planned"), "tasks", "spec", file=self.file)
        message = self.message(lambda: self.runs.event("first", "planned"))
        self.assertNotIn("notes", message)
        self.assertEqual(self.runs.status("first")["current"], "plan")

    def test_run_next_leaving_a_state_with_a_missing_file_output_is_an_error_naming_it(self):
        self.runs.run_output("first", "tasks", T1_T2_T3)
        self.runs.run_output("first", "notes", "short")
        self.refused(lambda: self.runs.next("first"), "spec", file=self.file)

    def test_once_every_output_is_there_the_state_can_be_left(self):
        self.write_plan()
        self.assertEqual(self.runs.event("first", "planned")["current"], "review")

    # B16
    def test_run_input_gives_the_last_value_written_and_for_a_file_its_path_and_whether_it_exists(self):
        self.runs.run_output("first", "tasks", [{"id": "old"}])
        spec = self.write_plan()
        self.runs.event("first", "planned")
        self.assertEqual(self.runs.run_input("first", "tasks"), T1_T2_T3)
        self.assertEqual(self.runs.run_input("first", "spec"), {"path": str(spec), "exists": True})
        spec.unlink()
        self.assertEqual(self.runs.run_input("first", "spec"), {"path": str(spec), "exists": False})

    def test_run_input_never_produced_with_no_condition_is_none_and_does_not_block(self):
        self.write_plan()
        status = self.runs.event("first", "planned")
        self.assertFalse(status["waiting"])
        self.assertIsNone(self.runs.run_input("first", "later"))

    def test_run_input_of_an_input_the_state_does_not_declare_is_an_error(self):
        self.refused(lambda: self.runs.run_input("first", "tasks"), "tasks")

    # B17
    def enter_gate(self, verdict):
        self.write_plan()
        self.runs.event("first", "planned")
        self.runs.run_output("first", "verdict", verdict)
        return self.runs.event("first", "reviewed")

    def test_entering_a_state_whose_input_condition_is_false_waits_for_its_inputs(self):
        status = self.enter_gate("ko")
        self.assertEqual(status["current"], "gate")
        self.assertTrue(status["waiting"])
        self.assertEqual(status["waiting_for"], ["verdict", "approval"])
        self.assertTrue(self.runs.status("first")["waiting"])

    def test_run_input_run_output_and_run_event_on_a_waiting_run_are_errors_naming_the_inputs(self):
        self.enter_gate("ko")
        for request in (lambda: self.runs.run_input("first", "verdict"),
                        lambda: self.runs.run_output("first", "verdict", "ok"),
                        lambda: self.runs.event("first", "go")):
            self.refused(request, "verdict", "approval", file=self.file)

    # B18
    def test_a_waiting_run_whose_conditions_became_true_is_not_waiting_at_the_next_call(self):
        self.enter_gate("ko")
        self.approved = True
        self.assertEqual(self.runs.status("first")["waiting_for"], ["verdict"])
        data = json.loads(self.file.read_text())
        data["outputs"]["review.verdict"] = "ok"  # Written by another writer of the run.
        self.file.write_text(json.dumps(data))
        status = self.runs.status("first")
        self.assertFalse(status["waiting"])
        self.assertEqual(status["waiting_for"], [])
        self.assertEqual(self.runs.event("first", "go")["current"], "check")

    def test_a_state_whose_conditions_hold_at_once_does_not_wait(self):
        self.approved = True
        status = self.enter_gate("ok")
        self.assertFalse(status["waiting"])
        self.assertEqual(self.runs.run_input("first", "verdict"), "ok")

    def message(self, request):
        with self.assertRaises(RunError) as error:
            request()
        return str(error.exception)


class ScheduledChildRunsTest(RunsCase):
    def start(self, items=T1_T2_T3, inputs=True, **options):
        (self.workspace / "task.json").write_text(json.dumps(task_workflow()))
        data = tasks_workflow(**options)
        if not inputs:
            data["states"][2]["inputs"] = []
        self.runs = self.runs_of(data)
        self.runs.start("feat")
        self.runs.run_output("feat", "tasks", items)
        self.file = self.run_file("feature", "feat")
        return self.runs.event("feat", "planned")

    def end(self, task, event="approved", report=None):
        self.runs.run_output(f"feat/{task}", "report", report or f"report of {task}")
        self.runs.event(f"feat/{task}", "developed")
        return self.runs.event(f"feat/{task}", event)

    def statuses(self):
        return {item["id"]: item["status"] for item in self.runs.status("feat")["items"]}

    # B19
    def test_entering_a_for_each_over_an_input_opens_the_ready_items_in_list_order_with_their_item(self):
        status = self.start()
        self.assertEqual(status["current"], "tasks")
        self.assertEqual(self.opened, ["feat/T1", "feat/T2"])
        self.assertEqual(self.runs.status("feat/T1")["item"], {"id": "T1"})
        self.assertEqual(self.runs.run_input("feat/T1", "item"), {"id": "T1"})
        self.assertEqual(self.runs.status("feat/T2")["current"], "dev")
        self.assertEqual(self.statuses(), {"T1": "running", "T2": "running", "T3": "todo"})

    # B21
    def test_a_child_at_a_final_done_sets_its_item_done_and_opens_its_dependents(self):
        self.start()
        self.end("T1")
        self.assertEqual(self.statuses(), {"T1": "done", "T2": "running", "T3": "running"})
        self.assertEqual(self.opened, ["feat/T1", "feat/T2", "feat/T3"])
        self.assertEqual(self.runs.run_input("feat/T3", "item"), {"id": "T3", "depends": ["T1"]})

    def test_a_child_at_a_final_failed_sets_its_item_failed_and_its_dependents_never_open(self):
        self.start()
        self.end("T1", "failed")
        self.assertEqual(self.statuses(), {"T1": "failed", "T2": "running", "T3": "todo"})
        self.assertEqual(self.opened, ["feat/T1", "feat/T2"])

    def test_a_cancelled_child_sets_its_item_failed(self):
        self.start()
        self.runs.cancel("feat/T1")
        self.assertEqual(self.statuses(), {"T1": "failed", "T2": "running", "T3": "todo"})

    # B22
    def test_event_and_next_on_the_parent_with_an_open_child_are_errors_naming_the_open_children(self):
        self.start()
        self.end("T1")
        for request in (lambda: self.runs.event("feat", "all_done"), lambda: self.runs.next("feat")):
            self.refused(request, "feat/T2", "feat/T3", file=self.file)

    def test_with_no_child_open_and_none_that_can_open_next_follows_the_transitions(self):
        self.start()
        self.end("T1", "failed")
        self.end("T2")
        self.assertEqual(self.statuses(), {"T1": "failed", "T2": "done", "T3": "todo"})
        status = self.runs.next("feat")
        self.assertEqual(status["current"], "final")
        self.assertTrue(status["finished"])

    # B23
    def test_status_of_the_parent_holds_the_items_in_list_order_and_max_parallel(self):
        self.start(items=[{"id": "T1"}, {"id": "T2"}, {"id": "T3"}, {"id": "T4", "depends": ["T1"]}],
                   max_parallel=2)
        status = self.runs.status("feat")
        self.assertEqual(status["max_parallel"], 2)
        self.assertEqual(status["items"], [
            {"id": "T1", "status": "running", "depends": [], "run": "feat/T1"},
            {"id": "T2", "status": "running", "depends": [], "run": "feat/T2"},
            {"id": "T3", "status": "todo", "depends": [], "run": None},
            {"id": "T4", "status": "todo", "depends": ["T1"], "run": None},
        ])
        self.end("T2")
        self.assertEqual(self.opened, ["feat/T1", "feat/T2", "feat/T3"])

    # B20
    def test_the_mode_sequential_opens_one_child_at_a_time(self):
        self.start(mode="sequential")
        self.assertEqual(self.opened, ["feat/T1"])
        self.assertEqual(self.runs.status("feat")["max_parallel"], 1)
        self.end("T1")
        self.assertEqual(self.opened, ["feat/T1", "feat/T2"])

    def test_a_for_each_over_an_input_not_produced_waits_for_it(self):
        (self.workspace / "task.json").write_text(json.dumps(task_workflow()))
        data = tasks_workflow()
        data["states"][1]["outputs"] = []
        runs = self.runs_of(data)
        runs.start("feat")
        status = runs.event("feat", "planned")
        self.assertTrue(status["waiting"])
        self.assertEqual(status["waiting_for"], ["tasks"])
        self.assertEqual(self.opened, [])

    # B25
    def test_the_sub_workflow_output_holds_one_value_per_child_that_reached_a_final_keyed_by_item(self):
        self.start()
        self.end("T1")
        self.end("T2", "failed")
        self.runs.cancel("feat/T3")
        status = self.runs.status("feat")
        self.assertEqual(status["outputs"]["tasks.report"], {"T1": "report of T1", "T2": "report of T2"})

    # B14
    def test_a_file_output_of_a_child_run_expands_run_as_the_root_run_and_item_as_its_item_id(self):
        task = task_workflow()
        task["states"][1]["outputs"].append(file("notes", "~/work/{run}/tasks/{item}.md"))
        (self.workspace / "task.json").write_text(json.dumps(task))
        self.runs = self.runs_of(tasks_workflow())
        self.runs.start("feat")
        self.runs.run_output("feat", "tasks", T1_T2_T3)
        self.runs.event("feat", "planned")
        self.runs.run_output("feat/T1", "report", "report of T1")
        notes = self.home / "work" / "feat" / "tasks" / "T1.md"
        notes.parent.mkdir(parents=True)
        notes.write_text("notes")
        self.assertEqual(self.runs.event("feat/T1", "developed")["current"], "review")

    def start_single(self, subworkflow_outputs=True):
        """Initial -> Tasks (a sub-workflow state with no "for each" running `task`) -> Final."""
        task = task_workflow()
        if not subworkflow_outputs:
            task["outputs"] = []
        (self.workspace / "task.json").write_text(json.dumps(task))
        tasks = state("tasks", "subworkflow", [("all_done", "final")],
                      subworkflow={"workspace": "ws", "workflow": "task"})
        self.runs = self.runs_of(workflow("feature", [
            state("init", "initial", [("", "tasks")]), tasks, state("final", "final")]))
        self.file = self.run_file("feature", "feat")
        return self.runs.start("feat")

    def test_without_for_each_the_sub_workflow_output_is_the_value_of_the_single_child(self):
        status = self.start_single()
        self.assertEqual(status["current"], "tasks")
        self.assertEqual(self.opened, ["feat/tasks"])
        self.assertEqual(self.runs.status("feat/tasks")["current"], "dev")
        self.refused(lambda: self.runs.event("feat", "all_done"), "feat/tasks", file=self.file)
        self.end("tasks", report="the report")
        self.assertEqual(self.runs.status("feat")["outputs"]["tasks.report"], "the report")
        self.assertEqual(self.runs.event("feat", "all_done")["current"], "final")

    def test_without_for_each_and_without_sub_workflow_outputs_no_child_run_opens(self):
        status = self.start_single(subworkflow_outputs=False)
        self.assertEqual(self.opened, [])
        self.assertIsNone(status["children"])
        self.assertEqual(self.runs.event("feat", "all_done")["current"], "final")

    def test_a_for_each_over_a_python_call_works_as_before_and_gets_the_sub_workflow_output(self):
        status = self.start(foreach="tasks()", inputs=False)
        self.assertEqual([child["run"] for child in status["children"]], ["feat/A", "feat/B"])
        self.assertIsNone(status["items"])
        self.end("A")
        self.end("B")
        self.assertEqual(self.runs.status("feat")["outputs"]["tasks.report"],
                         {"A": "report of A", "B": "report of B"})
        self.assertEqual(self.runs.event("feat", "all_done")["current"], "final")


if __name__ == "__main__":
    unittest.main()
