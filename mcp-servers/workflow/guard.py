"""The client hooks of a MetaAgentic workflow. Standard library only.

    python3 guard.py <claude|cursor> <pre-agent|stop> <workflow JSON file>   (the hook input JSON on stdin)

- `pre-agent` (Claude Code `PreToolUse` on the agent tool, Cursor `subagentStart`): a subagent
  `<workflow id>-<state id>` of this workflow is allowed only when an unfinished run of the workflow in this project
  is on this state; a subagent of another workflow, or a built-in one, is always allowed.
- `stop` (Claude Code `Stop`, Cursor `stop`): the agent may not end while a run is unfinished, unless every
  unfinished run waits on a human state (or Claude Code says the stop hook is already active).

The runs are read from `<home>/workflow-runs/<project>/<workflow id>/<run>.json` (see runs.py), `<project>` being the
name of the folder of the hook input `cwd`, else of the current folder. `<home>` is `METAAGENTIC_HOME`, else the
home folder of the user. A hook that cannot read its input allows, so that a broken guard never locks the client.
"""
import json
import os
import sys
from pathlib import Path

RUNS_FOLDER = "workflow-runs"  # As in runs.py.
AGENT_TOOLS = ("Agent", "Task")


def main(argv=None, stdin=None, stdout=None, home=None):
    argv = sys.argv[1:] if argv is None else argv
    stdin = stdin or sys.stdin
    stdout = stdout or sys.stdout
    if len(argv) != 3 or argv[0] not in ("claude", "cursor") or argv[1] not in ("pre-agent", "stop"):
        print("usage: guard.py <claude|cursor> <pre-agent|stop> <workflow JSON file>", file=sys.stderr)
        return 2
    client, hook, workflow_file = argv
    try:
        hook_input = json.loads(stdin.read() or "{}")
        workflow = json.loads(Path(workflow_file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if home is None:
        home = os.environ.get("METAAGENTIC_HOME") or Path.home()
    runs = _unfinished_runs(Path(home), hook_input.get("cwd") or os.getcwd(), workflow["id"])
    output = (_pre_agent if hook == "pre-agent" else _stop)(client, hook_input, workflow, runs)
    if output is not None:
        stdout.write(json.dumps(output) + "\n")
    return 0


# Hooks


def _pre_agent(client, hook_input, workflow, runs):
    if client == "claude":
        if hook_input.get("tool_name") not in AGENT_TOOLS:
            return None
        subagent = (hook_input.get("tool_input") or {}).get("subagent_type")
    else:
        subagent = hook_input.get("subagent_type")
    reason = _deny_reason(workflow, runs, subagent)
    if client == "cursor":
        return {"permission": "allow"} if reason is None else {"permission": "deny", "user_message": reason}
    if reason is None:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def _stop(client, hook_input, workflow, runs):
    working = [run for run in runs if _state(workflow["states"], run["current"], "kind") != "human"]
    if client == "claude":
        if not working or hook_input.get("stop_hook_active"):
            return None
        return {"decision": "block", "reason": _stop_reason(workflow, working)}
    return {"followup_message": _stop_reason(workflow, working)} if working else {}


def _deny_reason(workflow, runs, subagent):
    """None when `subagent` may start, else why it may not."""
    prefix = f'{workflow["id"]}-'
    if not isinstance(subagent, str) or not subagent.startswith(prefix):
        return None
    state_id = subagent[len(prefix):]
    if _state(workflow["states"], state_id, "id") is None:
        return None
    if any(run["current"] == state_id for run in runs):
        return None
    if not runs:
        return (f'The subagent "{subagent}" is refused: no run of the workflow "{workflow["id"]}" is started in '
                f"this project. Call run_start first, then start the subagent of the current state.")
    currents = "; ".join(f'run "{run["run"]}" is on "{run["current"]}"' for run in runs)
    return (f'The subagent "{subagent}" is refused: it is not the current state of an unfinished run of the '
            f'workflow "{workflow["id"]}" ({currents}). Start the subagent of the current state.')


def _stop_reason(workflow, runs):
    lines = [f'The workflow "{workflow["id"]}" is not finished:']
    for run in runs:
        lines.append(f'- run "{run["run"]}" is on "{run["current"]}": next, {_next_call(workflow, run)}.')
    lines.append("Go on with the run, or call run_cancel(run) to abandon it.")
    return "\n".join(lines)


def _next_call(workflow, run):
    name = run["run"]
    branches = run.get("branches") or {}
    open_branches = [branch["id"] for branch in branches.get("open") or []]
    if open_branches:
        return (f"end the open branches {', '.join(map(str, open_branches))}, calling "
                f'run_branch_done("{name}", <branch>) when each ends')
    transitions = [transition for state in _path_to(workflow["states"], run["current"])[::-1]
                   for transition in state.get("transitions") or []]
    calls = sorted({f'run_event("{name}", "{t["event"]}")' for t in transitions if t.get("event")})
    if any(t.get("cond") for t in transitions):
        calls.append(f'run_next("{name}")')
    return "call " + " or ".join(calls) if calls else f'call run_status("{name}")'


# Runs and workflow


def _unfinished_runs(home, cwd, workflow_id):
    folder = home / RUNS_FOLDER / Path(cwd).resolve().name / workflow_id
    if not folder.is_dir():
        return []
    runs = []
    for path in sorted(folder.glob("*.json")):
        if path.name.endswith(".tools.json"):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and "current" in data and not data.get("finished"):
            runs.append({**data, "run": data.get("run") or path.stem})
    return runs


def _path_to(states, state_id):
    """The boxes that hold `state_id`, outside in, then the state; empty when it is not in `states`."""
    for state in states:
        if state["id"] == state_id:
            return [state]
        inner = _path_to(state.get("children") or [], state_id)
        if inner:
            return [state] + inner
    return []


def _state(states, state_id, field):
    path = _path_to(states, state_id)
    return path[-1].get(field) if path else None


if __name__ == "__main__":
    sys.exit(main())
