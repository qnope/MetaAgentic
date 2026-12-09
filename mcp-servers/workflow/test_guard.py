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
        state("plan", transitions=[("planned", "approve")]),
        state("approve", "human", [("approved", "work")]),
        state("work", transitions=[("done", "end")], children=[
            state("work_init", "initial", [("", "develop")]),
            state("develop", transitions=[("developed", "review")]),
            state("review"),
        ]),
        state("end", "final"),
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
        self.runs = self.home / "workflow-runs" / "my-project" / WORKFLOW_ID

    def add_run(self, run, current, finished=False, branches=None, project="my-project"):
        folder = self.home / "workflow-runs" / project / WORKFLOW_ID
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{run}.json").write_text(json.dumps({
            "run": run, "project": project, "workflow": WORKFLOW_ID, "current": current,
            "finished": finished, "branches": branches, "history": []}), encoding="utf-8")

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
