"""Tests of runs.py with a "for each" over a series of files (a `files` output)."""
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_runs_io import RunsCase, needs, state, task_workflow, value, workflow  # noqa: E402


def files(name, path):
    return {"name": name, "kind": "files", "path": path}


def series_workflow(box=False, mode="parallel", max_parallel=None, planned=True):
    """Initial -> Planify (outputs the series tasks_{N}.md) -> Tasks (a "for each" over it) -> Final. Without
    `planned`, Initial goes to Tasks at once, so that no file is written when it is entered."""
    tasks = state("tasks", "box" if box else "subworkflow", [("", "final")],
                  inputs=[needs("tasks", "planify.tasks")], foreach='input("tasks")', max_parallel=max_parallel)
    if box:
        tasks["children"] = [state("box_init", "initial", [("", "work")]), state("work")]
    else:
        tasks["subworkflow"] = {"workspace": "ws", "workflow": "task"}
    return workflow("feature", [
        state("init", "initial", [("", "planify" if planned else "tasks")]),
        state("planify", transitions=[("planned", "tasks")], outputs=[files("tasks", "{run}/tasks_{N}.md")]),
        tasks,
        state("final", "final"),
    ], settings={"mode": mode})


class SeriesCase(RunsCase):
    def start(self, count=3, planned=True, **options):
        (self.workspace / "task.json").write_text(json.dumps(task_workflow()))
        self.runs = self.runs_of(series_workflow(planned=planned, **options))
        self.runs.start("feat")
        self.paths = [self.project_root / "feat" / f"tasks_{n}.md" for n in range(count)]
        self.write(count)
        return self.runs.event("feat", "planned") if planned else self.runs.status("feat")

    def write(self, count):
        for n in range(count):
            path = self.project_root / "feat" / f"tasks_{n}.md"
            path.parent.mkdir(exist_ok=True)
            path.write_text(f"task {n}")

    def end(self, n):
        self.runs.run_output(f"feat/{n}", "report", "r")
        self.runs.event(f"feat/{n}", "developed")
        self.runs.event(f"feat/{n}", "approved")


class SeriesForEachTest(SeriesCase):
    # B13
    def test_entering_the_state_opens_one_child_run_per_file_with_the_path_as_its_item(self):
        status = self.start()
        self.assertEqual(status["current"], "tasks")
        self.assertEqual(self.opened, ["feat/0", "feat/1", "feat/2"])
        self.assertEqual([item["id"] for item in status["items"]], [0, 1, 2])
        for n, path in enumerate(self.paths):
            self.assertEqual(self.runs.run_input(f"feat/{n}", "item"), str(path))

    def test_a_box_opens_one_child_run_per_file(self):
        (self.workspace / "task.json").write_text(json.dumps(task_workflow()))
        self.runs = self.runs_of(series_workflow(box=True))
        self.runs.start("feat")
        self.write(3)
        self.runs.event("feat", "planned")
        self.assertEqual(self.opened, ["feat/0", "feat/1", "feat/2"])
        self.assertEqual(self.runs.run_input("feat/2", "item"), str(self.paths_of(3)[2]))

    def paths_of(self, count):
        return [self.project_root / "feat" / f"tasks_{n}.md" for n in range(count)]

    # B14
    def test_max_parallel_opens_two_and_the_third_when_one_ends(self):
        self.start(max_parallel=2)
        self.assertEqual(self.opened, ["feat/0", "feat/1"])
        self.end(0)
        self.assertEqual(self.opened, ["feat/0", "feat/1", "feat/2"])
        self.assertEqual({item["id"]: item["status"] for item in self.runs.status("feat")["items"]},
                         {0: "done", 1: "running", 2: "running"})

    def test_the_mode_sequential_opens_one_child_run_at_a_time(self):
        self.start(mode="sequential")
        self.assertEqual(self.opened, ["feat/0"])
        self.end(0)
        self.assertEqual(self.opened, ["feat/0", "feat/1"])

    # B15
    def test_with_no_file_the_state_waits_and_starts_once_a_file_exists(self):
        status = self.start(count=0, planned=False)
        self.assertEqual(status["current"], "tasks")
        self.assertTrue(status["waiting"])
        self.assertEqual(status["waiting_for"], ["tasks"])
        self.assertEqual(self.opened, [])
        self.write(2)
        status = self.runs.status("feat")
        self.assertFalse(status["waiting"])
        self.assertEqual(self.opened, ["feat/0", "feat/1"])
        self.assertEqual([item["id"] for item in status["items"]], [0, 1])


if __name__ == "__main__":
    unittest.main()
