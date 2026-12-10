"""Tests of guard.py: the hooks of Claude Code and Cursor that keep the client on the current state of a run."""
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from guard import main  # noqa: E402
from runs import Runs  # noqa: E402

WORKFLOW_ID = "tdd-loop"


def state(id, kind="agent", transitions=(), children=()):
    return {"id": id, "name": id.title(), "kind": kind,
            "transitions": [{"event": event, "target": target, "cond": ""} for event, target in transitions],
            "children": list(children)}


def workflow():
    """Initial -> plan -> approve (human) -> work (a box: Initial -> develop -> review) -> Final."""
    return {"id": WORKFLOW_ID, "name": "TDD loop", "states": [
        state("start", "initial", [("", "plan")]),
        state("plan", transitions=[("planned", "approve"), ("split", "tasks")]),
        state("approve", "human", [("approved", "work")]),
        state("work", transitions=[("done", "end")], children=[
            state("work_init", "initial", [("", "develop")]),
            state("develop", transitions=[("developed", "review")]),
            state("review"),
        ]),
        state("end", "final"),
        subworkflow_state("tasks"),
        {**state("tasks_box", transitions=[("boxed", "end")], children=[
            state("box_init", "initial", [("", "box_dev")]),
            state("box_dev", transitions=[("developed", "box_review")]),
            state("box_review", transitions=[("approved", "box_end")]),
            state("box_end", "final"),
        ]), "foreach": 'tasks("ready")'},
    ]}


SUBWORKFLOW_ID = "dev-review-task"


def subworkflow_state(id):
    """A "for each" sub-workflow state that runs `dev-review-task` once per ready task."""
    return {**state(id, "subworkflow", [("tasks_done", "end")]), "foreach": 'tasks("ready")',
            "subworkflow": {"workspace": "examples", "workflow": SUBWORKFLOW_ID}}


def subworkflow():
    """Initial -> dev -> review -> Final."""
    return {"id": SUBWORKFLOW_ID, "name": "Dev review task", "states": [
        state("sub_start", "initial", [("", "dev")]),
        state("dev", transitions=[("developed", "review")]),
        state("review", transitions=[("approved", "sub_end"), ("rejected", "dev")]),
        state("sub_end", "final"),
    ]}


class GuardTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.home = self.root / "home"
        self.project = self.root / "my-project"
        self.project.mkdir()
        self.workflow_file = self.root / f"{WORKFLOW_ID}.json"
        self.workflow_file.write_text(json.dumps(workflow()), encoding="utf-8")
        self.subworkflow_file = self.root / f"{SUBWORKFLOW_ID}.json"
        self.subworkflow_file.write_text(json.dumps(subworkflow()), encoding="utf-8")
        self.runs = self.home / "workflow-runs" / "my-project" / WORKFLOW_ID

    def add_run(self, run, current, finished=False, branches=None, project="my-project"):
        folder = self.home / "workflow-runs" / project / WORKFLOW_ID
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{run}.json").write_text(json.dumps({
            "run": run, "project": project, "workflow": WORKFLOW_ID, "current": current,
            "finished": finished, "branches": branches, "history": []}), encoding="utf-8")

    def add_child(self, parent, item, current, finished=False, workflow_id=SUBWORKFLOW_ID):
        """A child run `<parent>/<item>` of the sub-workflow `workflow_id` (the workflow itself for a box), stored
        as runs.py does: `<parent>/<item>.json` next to the file of the parent, which lists it in its children."""
        run = f"{parent}/{item}"
        workflow_file = self.workflow_file if workflow_id == WORKFLOW_ID else self.subworkflow_file
        (self.runs / parent).mkdir(parents=True, exist_ok=True)
        (self.runs / parent / f"{item}.json").write_text(json.dumps({
            "run": run, "parent": parent, "item": item, "project": "my-project", "workflow": workflow_id,
            "workflow_file": str(workflow_file), "current": current, "finished": finished, "cancelled": False,
            "branches": None, "children": None, "worktree": None, "history": []}), encoding="utf-8")
        parent_file = self.runs / f"{parent}.json"
        data = json.loads(parent_file.read_text(encoding="utf-8"))
        data["children"] = (data.get("children") or []) + [{"run": run, "item": item}]
        parent_file.write_text(json.dumps(data), encoding="utf-8")

    def hook(self, client, event, hook_input):
        hook_input = {"cwd": str(self.project), **hook_input}
        stdout = io.StringIO()
        code = main([client, event, str(self.workflow_file)], stdin=io.StringIO(json.dumps(hook_input)),
                    stdout=stdout, home=self.home)
        self.assertEqual(code, 0)
        text = stdout.getvalue().strip()
        return json.loads(text) if text else None

    def claude_agent(self, subagent, tool_name="Agent"):
        return self.hook("claude", "pre-agent", {
            "hook_event_name": "PreToolUse", "tool_name": tool_name,
            "tool_input": {"subagent_type": subagent, "prompt": "go", "description": "step"}})

    def claude_stop(self, active=False):
        return self.hook("claude", "stop", {"hook_event_name": "Stop", "stop_hook_active": active})

    def cursor_agent(self, subagent):
        return self.hook("cursor", "pre-agent", {"hook_event_name": "subagentStart", "subagent_type": subagent})

    def cursor_stop(self):
        return self.hook("cursor", "stop", {"hook_event_name": "stop", "status": "completed"})

    def assert_allowed(self, output):
        decision = (output or {}).get("hookSpecificOutput", {}).get("permissionDecision")
        self.assertNotEqual(decision, "deny", output)

    def deny_reason(self, output):
        specific = output["hookSpecificOutput"]
        self.assertEqual(specific["hookEventName"], "PreToolUse")
        self.assertEqual(specific["permissionDecision"], "deny")
        return specific["permissionDecisionReason"]

    # B22

    def test_claude_subagent_of_the_current_state_of_an_unfinished_run_is_allowed(self):
        self.add_run("feature-a", "plan")
        self.assert_allowed(self.claude_agent("tdd-loop-plan"))

    def test_claude_older_task_tool_is_guarded_too(self):
        self.add_run("feature-a", "plan")
        self.assertIn("plan", self.deny_reason(self.claude_agent("tdd-loop-develop", tool_name="Task")))

    def test_claude_subagent_of_a_nested_current_state_is_allowed(self):
        self.add_run("feature-a", "develop")
        self.assert_allowed(self.claude_agent("tdd-loop-develop"))

    def test_claude_subagent_of_a_for_each_state_with_open_branches_is_allowed(self):
        self.add_run("feature-a", "develop", branches={"open": [{"id": "T1", "item": "T1"}], "done": []})
        self.assert_allowed(self.claude_agent("tdd-loop-develop"))

    def test_claude_subagent_of_another_state_is_denied_with_the_current_state_of_each_unfinished_run(self):
        self.add_run("feature-a", "plan")
        self.add_run("feature-b", "review")
        self.add_run("feature-c", "develop", finished=True)
        reason = self.deny_reason(self.claude_agent("tdd-loop-develop"))
        self.assertIn("feature-a", reason)
        self.assertIn('"plan"', reason)
        self.assertIn("feature-b", reason)
        self.assertIn('"review"', reason)
        self.assertNotIn("feature-c", reason)

    def test_claude_subagent_with_no_run_started_is_denied(self):
        reason = self.deny_reason(self.claude_agent("tdd-loop-plan"))
        self.assertIn("no run", reason)
        self.assertIn("run_start", reason)

    def test_claude_subagent_with_only_finished_runs_is_denied(self):
        self.add_run("feature-a", "end", finished=True)
        self.assertIn("no run", self.deny_reason(self.claude_agent("tdd-loop-plan")))

    def test_files_that_are_not_runs_are_ignored(self):
        self.add_run("feature-a", "plan")
        (self.runs / "feature-a.tools.json").write_text(json.dumps({"tasks": []}), encoding="utf-8")
        (self.runs / "feature-b.json.tmp").write_text("{half", encoding="utf-8")
        (self.runs / "broken.json").write_text("{half", encoding="utf-8")
        self.assert_allowed(self.claude_agent("tdd-loop-plan"))
        reason = self.deny_reason(self.claude_agent("tdd-loop-develop"))
        self.assertNotIn("feature-b", reason)
        self.assertNotIn("broken", reason)

    # B23

    def test_claude_subagent_of_another_workflow_or_built_in_is_allowed(self):
        self.add_run("feature-a", "plan")
        self.assert_allowed(self.claude_agent("other-flow-develop"))
        self.assert_allowed(self.claude_agent("general-purpose"))
        self.assert_allowed(self.claude_agent("tdd-loop-unknown"))

    def test_claude_built_in_subagent_with_no_run_is_allowed(self):
        self.assert_allowed(self.claude_agent("Explore"))

    def test_runs_of_another_project_are_ignored(self):
        self.add_run("elsewhere", "develop", project="other-project")
        self.assertIn("no run", self.deny_reason(self.claude_agent("tdd-loop-develop")))
        self.assertIsNone(self.claude_stop())

    # B24

    def test_claude_stop_with_an_unfinished_run_blocks_with_the_run_its_state_and_the_next_call(self):
        self.add_run("feature-a", "plan")
        output = self.claude_stop()
        self.assertEqual(output["decision"], "block")
        self.assertIn("feature-a", output["reason"])
        self.assertIn('"plan"', output["reason"])
        self.assertIn('run_event("feature-a", "planned")', output["reason"])

    def test_claude_stop_names_the_events_of_the_boxes_that_hold_the_state(self):
        self.add_run("feature-a", "review")
        self.assertIn('"done"', self.claude_stop()["reason"])

    def test_claude_stop_with_open_branches_names_run_branch_done(self):
        self.add_run("feature-a", "develop", branches={"open": [{"id": "T1", "item": "T1"}], "done": []})
        reason = self.claude_stop()["reason"]
        self.assertIn("run_branch_done", reason)
        self.assertIn("T1", reason)

    def test_claude_stop_is_allowed_when_the_stop_hook_is_active(self):
        self.add_run("feature-a", "plan")
        self.assertIsNone(self.claude_stop(active=True))

    def test_claude_stop_is_allowed_when_every_unfinished_run_is_on_a_human_state(self):
        self.add_run("feature-a", "approve")
        self.add_run("feature-b", "end", finished=True)
        self.assertIsNone(self.claude_stop())

    def test_claude_stop_blocks_when_one_unfinished_run_is_not_on_a_human_state(self):
        self.add_run("feature-a", "approve")
        self.add_run("feature-b", "develop")
        output = self.claude_stop()
        self.assertIn("feature-b", output["reason"])
        self.assertNotIn("feature-a", output["reason"])

    def test_claude_stop_is_allowed_with_only_finished_runs(self):
        self.add_run("feature-a", "end", finished=True)
        self.assertIsNone(self.claude_stop())

    def test_claude_stop_is_allowed_with_no_run(self):
        self.assertIsNone(self.claude_stop())

    # B25

    def test_cursor_subagent_start_allows_the_current_state(self):
        self.add_run("feature-a", "plan")
        self.assertEqual(self.cursor_agent("tdd-loop-plan"), {"permission": "allow"})
        self.assertEqual(self.cursor_agent("general-purpose"), {"permission": "allow"})

    def test_cursor_subagent_start_denies_another_state_with_the_reason(self):
        self.add_run("feature-a", "plan")
        output = self.cursor_agent("tdd-loop-develop")
        self.assertEqual(output["permission"], "deny")
        self.assertIn('"plan"', output["user_message"])
        self.assertIn("feature-a", output["user_message"])

    def test_cursor_stop_with_an_unfinished_run_gives_a_followup_message(self):
        self.add_run("feature-a", "plan")
        message = self.cursor_stop()["followup_message"]
        self.assertIn("feature-a", message)
        self.assertIn('run_event("feature-a", "planned")', message)

    def test_cursor_stop_with_no_unfinished_run_gives_an_empty_object(self):
        self.add_run("feature-a", "end", finished=True)
        self.assertEqual(self.cursor_stop(), {})

    # B15: child runs of a "for each" sub-workflow state or box

    def test_subagent_of_the_state_of_an_unfinished_child_run_is_allowed(self):
        self.add_run("feat", "tasks")
        self.add_child("feat", "T1", "dev")
        self.assert_allowed(self.claude_agent("dev-review-task-dev"))
        self.assertEqual(self.cursor_agent("dev-review-task-dev"), {"permission": "allow"})

    def test_subagent_of_a_state_of_the_subworkflow_with_no_child_on_it_is_denied_with_the_child_runs(self):
        self.add_run("feat", "tasks")
        self.add_child("feat", "T1", "dev")
        self.add_child("feat", "T2", "review", finished=True)
        reason = self.deny_reason(self.claude_agent("dev-review-task-review"))
        self.assertIn('run "feat/T1" is on "dev"', reason)
        self.assertNotIn("feat/T2", reason)
        message = self.cursor_agent("dev-review-task-review")
        self.assertEqual(message["permission"], "deny")
        self.assertIn('run "feat/T1" is on "dev"', message["user_message"])

    def test_subagent_of_a_state_of_a_child_is_allowed_beside_other_children(self):
        self.add_run("feat", "tasks")
        self.add_child("feat", "T1", "dev")
        self.add_child("feat", "T2", "review")
        self.assert_allowed(self.claude_agent("dev-review-task-review"))
        self.assert_allowed(self.claude_agent("dev-review-task-dev"))

    def test_subagent_of_the_subworkflow_with_no_child_run_is_denied(self):
        self.add_run("feat", "plan")
        self.assertIn('"plan"', self.deny_reason(self.claude_agent("dev-review-task-dev")))

    def test_subagent_of_a_state_inside_a_box_is_allowed_when_a_child_of_the_box_is_on_it(self):
        self.add_run("feat", "tasks_box")
        self.add_child("feat", "T1", "box_dev", workflow_id=WORKFLOW_ID)
        self.assert_allowed(self.claude_agent("tdd-loop-box_dev"))
        reason = self.deny_reason(self.claude_agent("tdd-loop-box_review"))
        self.assertIn('run "feat/T1" is on "box_dev"', reason)

    def test_child_runs_opened_by_the_server_are_guarded(self):
        runs = Runs(self.workflow_file, project_root=self.project, home=self.home, call=lambda function, args: ["T1"])
        runs.start("feat")
        runs.event("feat", "split")
        self.assert_allowed(self.claude_agent("dev-review-task-dev"))
        self.assertIn('run "feat/T1" is on "dev"', self.deny_reason(self.claude_agent("dev-review-task-review")))
        self.assertIn('run_event("feat/T1", "developed")', self.claude_stop()["reason"])

    # B16

    def test_stop_with_an_unfinished_child_run_blocks_with_the_child_its_state_and_the_next_call(self):
        self.add_run("feat", "tasks")
        self.add_child("feat", "T1", "dev")
        self.add_child("feat", "T2", "review", finished=True)
        reason = self.claude_stop()["reason"]
        self.assertIn('run "feat/T1" is on "dev"', reason)
        self.assertIn('run_event("feat/T1", "developed")', reason)
        self.assertNotIn("feat/T2", reason)
        self.assertNotIn('run_event("feat", "tasks_done")', reason)
        self.assertIn('run_event("feat/T1", "developed")', self.cursor_stop()["followup_message"])

    def test_stop_with_a_child_of_a_box_names_the_events_inside_the_box_only(self):
        self.add_run("feat", "tasks_box")
        self.add_child("feat", "T1", "box_dev", workflow_id=WORKFLOW_ID)
        reason = self.claude_stop()["reason"]
        self.assertIn('run "feat/T1" is on "box_dev"', reason)
        self.assertIn('run_event("feat/T1", "developed")', reason)
        self.assertNotIn("boxed", reason)

    def test_stop_is_allowed_when_every_child_and_the_parent_are_finished(self):
        self.add_run("feat", "end", finished=True)
        self.add_child("feat", "T1", "sub_end", finished=True)
        self.assertIsNone(self.claude_stop())
        self.assertEqual(self.cursor_stop(), {})

    # Command line

    def test_command_line_reads_stdin_and_the_runs_of_the_user_home(self):
        self.add_run("feature-a", "plan")
        hook_input = {"cwd": str(self.project), "hook_event_name": "PreToolUse", "tool_name": "Agent",
                      "tool_input": {"subagent_type": "tdd-loop-develop"}}
        result = subprocess.run(
            [sys.executable, str(HERE / "guard.py"), "claude", "pre-agent", str(self.workflow_file)],
            input=json.dumps(hook_input), capture_output=True, text=True,
            env={**os.environ, "HOME": str(self.home), "METAAGENTIC_HOME": str(self.root / "store")},
            cwd=str(self.root))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout)["hookSpecificOutput"]["permissionDecision"], "deny")

    # The runs of the server (runs.py) with the default home, whatever METAAGENTIC_HOME is

    def home_and_another_store(self):
        return patch.dict(os.environ, {"HOME": str(self.home), "METAAGENTIC_HOME": str(self.root / "store")})

    def start_run_with_the_default_home(self, run):
        with self.home_and_another_store():
            Runs(self.workflow_file, project_root=self.project).start(run)

    def default_home_hook(self, client, event, hook_input):
        hook_input = {"cwd": str(self.project), **hook_input}
        stdout = io.StringIO()
        with self.home_and_another_store():
            code = main([client, event, str(self.workflow_file)], stdin=io.StringIO(json.dumps(hook_input)),
                        stdout=stdout)
        self.assertEqual(code, 0)
        text = stdout.getvalue().strip()
        return json.loads(text) if text else None

    def test_subagent_of_the_current_state_of_a_run_of_the_server_is_allowed_whatever_metaagentic_home(self):
        self.start_run_with_the_default_home("env")
        self.assertIsNone(self.default_home_hook("claude", "pre-agent", {
            "hook_event_name": "PreToolUse", "tool_name": "Agent",
            "tool_input": {"subagent_type": "tdd-loop-plan", "prompt": "go"}}))

    def test_stop_with_an_unfinished_run_of_the_server_blocks_whatever_metaagentic_home(self):
        self.start_run_with_the_default_home("env")
        result = self.default_home_hook("claude", "stop", {"hook_event_name": "Stop", "stop_hook_active": False})
        self.assertEqual(result["decision"], "block")
        self.assertIn('run "env" is on "plan"', result["reason"])
        self.assertIn('run_event("env", "planned")', result["reason"])


if __name__ == "__main__":
    unittest.main()
