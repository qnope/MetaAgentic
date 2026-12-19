"""Resuming a failed run: recorded outputs are given back instead of running the steps."""
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO

from execute_workflow import main
from metaagentic import replay, runs
from metaagentic.workflow import Workflow

# A Python script appending its step name to `calls.txt`, so tests count the real runs.
COUNT_CALL = "open('calls.txt', 'a').write('{name}\\n')\n"
FAIL_UNLESS_FIXED = "if not os.path.exists('fixed'): sys.exit('not fixed yet')\n"


def script_step(step_id, body, transitions=("next",)):
    return {"kind": "script", "id": step_id, "language": "python",
            "script": COUNT_CALL.format(name=step_id) + body,
            "transitions": list(transitions)}


def chain(*steps):
    """A workflow running `steps` one after the other."""
    step_ids = ["start"] + [step["id"] for step in steps] + ["end"]
    wiring = {source: {"next": target} for source, target in zip(step_ids, step_ids[1:])}
    return {"name": "demo",
            "steps": [{"kind": "initial", "id": "start", "transitions": ["next"]},
                      *steps, {"kind": "final", "id": "end"}],
            "transitions": wiring}


PLAN_THEN_CHECK = chain(
    script_step("plan", "print(json.dumps({'tasks': [1, 2], 'request': context['input']}))"),
    script_step("check", FAIL_UNLESS_FIXED + "print(json.dumps({'ok': context['plan']}))"))

FOR_EACH = chain(
    script_step("plan", "print(json.dumps({'items': ['a', 'b', 'c']}))"),
    {"kind": "parallel_for_each", "id": "each", "items": "plan.items", "max_parallel": 1,
     "transitions": ["next"],
     "workflow": chain({
         "kind": "script", "id": "work", "language": "python", "transitions": ["next"],
         "script": "item = json.load(sys.stdin)['output']\n"
                   "open('calls.txt', 'a').write('work-' + item + '\\n')\n"
                   "if item == 'b' and not os.path.exists('fixed'): sys.exit('no')\n"
                   "print(json.dumps({'done': item}))"})})


class RecordingTest(unittest.TestCase):
    def test_visits_in_a_loop(self):
        recording = replay.Recording([
            {"event": "enter", "step": "ask"}, {"event": "output", "step": "ask",
                                                "target": {"n": 1}},
            {"event": "enter", "step": "ask"}, {"event": "output", "step": "ask",
                                                "target": {"n": 2}},
            {"event": "enter", "step": "ask"}])
        self.assertEqual(recording.take_output("ask"), (True, {"n": 1}))
        self.assertEqual(recording.take_output("ask"), (True, {"n": 2}))
        self.assertEqual(recording.take_output("ask"), (False, None))
        self.assertEqual(recording.take_output("other"), (False, None))

    def test_a_replayed_box_counts_its_inner_visits_as_done(self):
        recording = replay.Recording([
            {"event": "enter", "step": "box"},
            {"event": "enter", "step": "box/x"},
            {"event": "output", "step": "box/x", "target": 1},
            {"event": "output", "step": "box", "target": "first"},
            {"event": "enter", "step": "box"},
            {"event": "enter", "step": "box/x"},
            {"event": "output", "step": "box/x", "target": 2}])
        self.assertEqual(recording.take_output("box"), (True, "first"))
        self.assertEqual(recording.take_output("box"), (False, None))
        # The second run of the box replays the second visit of its step, not the first.
        self.assertEqual(recording.take_output("box/x"), (True, 2))

    def test_from_step_leaves_out_that_step_and_what_follows(self):
        recorded_events = [
            {"event": "enter", "step": "a"}, {"event": "output", "step": "a", "target": 1},
            {"event": "enter", "step": "b"}, {"event": "output", "step": "b", "target": 2}]
        recording = replay.Recording(recorded_events, "b")
        self.assertTrue(recording.start_step_found)
        self.assertEqual(recording.take_output("a"), (True, 1))
        self.assertEqual(recording.take_output("b"), (False, None))
        self.assertFalse(replay.Recording(recorded_events, "nope").start_step_found)

    def test_workflow_run_reuses_the_outputs(self):
        recording = replay.Recording([
            {"event": "enter", "step": "start"},
            {"event": "output", "step": "start", "target": {"x": 1}}])
        workflow = Workflow.from_dict(chain())
        seen = []
        with replay.replaying(recording):
            result = workflow.run({"x": 0}, on_event=lambda *event: seen.append(event[:2]))
        self.assertEqual(result, {"x": 1})
        self.assertIn(("reused", "start"), seen)


class ResumeCommandTest(unittest.TestCase):
    def setUp(self):
        self.home = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.home, True)
        old_home = os.environ.get("METAAGENTIC_HOME", "")
        os.environ["METAAGENTIC_HOME"] = self.home
        self.addCleanup(os.environ.__setitem__, "METAAGENTIC_HOME", old_home)
        self.folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.folder, True)
        self.work_directory = os.path.join(self.folder, "work")
        os.mkdir(self.work_directory)
        self.log_directory = os.path.join(self.folder, "logs")

    def execute(self, *arguments):
        output, errors = StringIO(), StringIO()
        with redirect_stdout(output), redirect_stderr(errors):
            exit_code = main([*arguments, "--log-dir", self.log_directory])
        self.errors = errors.getvalue()
        return exit_code, output.getvalue()

    def first_run(self, workflow_data, workflow_input='{"request": "r"}'):
        workflow_path = os.path.join(self.folder, "demo.json")
        with open(workflow_path, "w") as workflow_file:
            json.dump(workflow_data, workflow_file)
        exit_code, _ = self.execute(workflow_path, "--input", workflow_input,
                                    "-C", self.work_directory)
        self.assertEqual(exit_code, 1)
        (failed_run,) = runs.list_runs()
        self.assertEqual(failed_run["status"], runs.FAILED)
        return failed_run["id"]

    def calls(self):
        with open(os.path.join(self.work_directory, "calls.txt")) as calls_file:
            return calls_file.read().split()

    def fix(self):
        open(os.path.join(self.work_directory, "fixed"), "w").close()

    def test_resume_goes_on_from_the_failed_step(self):
        failed_run_id = self.first_run(PLAN_THEN_CHECK)
        self.assertEqual(self.calls(), ["plan", "check"])
        self.fix()
        exit_code, output = self.execute("--resume", failed_run_id)
        self.assertEqual(exit_code, 0, self.errors)
        self.assertEqual(self.calls(), ["plan", "check", "check"])
        # The input and the output of `plan` come from the resumed run.
        self.assertEqual(json.loads(output), {"ok": {"tasks": [1, 2],
                                                     "request": {"request": "r"}}})
        self.assertIn("[reused] plan", self.errors)
        resumed_run = [run for run in runs.list_runs() if run["id"] != failed_run_id][0]
        self.assertEqual(resumed_run["resumed_from"], failed_run_id)
        self.assertEqual(resumed_run["status"], runs.DONE)

    def test_resume_by_log_folder_and_from_a_step(self):
        failed_run_id = self.first_run(PLAN_THEN_CHECK)
        self.fix()
        log_folder = runs.load(failed_run_id)["log"]
        exit_code, _ = self.execute("--resume", log_folder, "--from", "plan")
        self.assertEqual(exit_code, 0, self.errors)
        self.assertEqual(self.calls(), ["plan", "check", "plan", "check"])

    def test_resume_by_the_name_of_the_log_folder(self):
        failed_run_id = self.first_run(PLAN_THEN_CHECK)
        self.fix()
        folder_name = os.path.basename(runs.load(failed_run_id)["log"])
        self.assertNotEqual(folder_name, failed_run_id)
        exit_code, _ = self.execute("--resume", folder_name)
        self.assertEqual(exit_code, 0, self.errors)
        self.assertEqual(self.calls(), ["plan", "check", "check"])

    def test_find_run_by_the_name_of_its_log_folder(self):
        failed_run_id = self.first_run(PLAN_THEN_CHECK)
        folder_name = os.path.basename(runs.load(failed_run_id)["log"])
        # Among the registered runs, wherever its log folder is.
        self.assertEqual(replay.find_run(folder_name)["id"], failed_run_id)
        # In the log directory, even when the run is no longer registered.
        runs.forget(failed_run_id)
        with self.assertRaisesRegex(ValueError, "no run"):
            replay.find_run(folder_name)
        self.assertEqual(replay.find_run(folder_name, self.log_directory)["id"],
                         failed_run_id)

    def test_several_log_folders_of_the_same_name(self):
        failed_run_id = self.first_run(PLAN_THEN_CHECK)
        log_folder = runs.load(failed_run_id)["log"]
        other_folder = os.path.join(self.folder, "elsewhere", os.path.basename(log_folder))
        shutil.copytree(log_folder, other_folder)
        other_run_id = failed_run_id + "-copy"
        with open(os.path.join(other_folder, runs.RUN_FILE)) as run_file:
            other_info = json.load(run_file)
        other_info.update(id=other_run_id, log=other_folder)
        with open(os.path.join(other_folder, runs.RUN_FILE), "w") as run_file:
            json.dump(other_info, run_file)
        with open(os.path.join(runs.registry(), other_run_id + ".json"), "w") as entry_file:
            json.dump({"log": other_folder}, entry_file)
        with self.assertRaisesRegex(ValueError, "several runs.*" + other_run_id):
            replay.find_run(os.path.basename(log_folder))

    def test_a_resumed_run_can_be_resumed(self):
        failed_run_id = self.first_run(PLAN_THEN_CHECK)
        self.execute("--resume", failed_run_id)
        second_run = [run for run in runs.list_runs() if run["id"] != failed_run_id][0]
        self.fix()
        exit_code, _ = self.execute("--resume", second_run["id"])
        self.assertEqual(exit_code, 0, self.errors)
        self.assertEqual(self.calls(), ["plan", "check", "check", "check"])

    def test_for_each_runs_again_only_the_unfinished_elements(self):
        failed_run_id = self.first_run(FOR_EACH)
        self.assertEqual(self.calls()[:3], ["plan", "work-a", "work-b"])
        self.fix()
        exit_code, output = self.execute("--resume", failed_run_id)
        self.assertEqual(exit_code, 0, self.errors)
        # `a` is reused, `b` (failed) runs again, `c` ran at most once in each run (it may
        # have started before the failure of `b` stopped new runs).
        calls = self.calls()
        self.assertEqual(calls.count("plan"), 1)
        self.assertEqual(calls.count("work-a"), 1)
        self.assertEqual(calls.count("work-b"), 2)
        self.assertEqual(json.loads(output), {"results": [{"done": "a"}, {"done": "b"},
                                                          {"done": "c"}]})

    def test_wrong_uses(self):
        failed_run_id = self.first_run(PLAN_THEN_CHECK)
        self.assertEqual(self.execute("--resume", failed_run_id, "--input", "{}")[0], 1)
        self.assertIn("--input", self.errors)
        self.assertEqual(self.execute("--resume", failed_run_id, "--from", "nope")[0], 1)
        self.assertIn("nope", self.errors)
        self.assertEqual(self.execute("--resume", "no-such-run")[0], 1)
        self.assertEqual(self.execute("--from", "plan",
                                      os.path.join(self.folder, "demo.json"))[0], 1)
        self.assertEqual(self.execute()[0], 1)


if __name__ == "__main__":
    unittest.main()
