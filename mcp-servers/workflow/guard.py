"""The client hooks of a MetaAgentic workflow. Standard library only.

    python3 guard.py <claude|cursor> <pre-agent|stop> <workflow JSON file>   (the hook input JSON on stdin)

- `pre-agent` (Claude Code `PreToolUse` on the agent tool, Cursor `subagentStart`): a subagent
  `<workflow id>-<state id>` of this workflow or of one of its sub-workflows is allowed only when an unfinished run
  (or child run) of this workflow in this project is on this state; a subagent of another workflow, or a built-in
  one, is always allowed.
- `stop` (Claude Code `Stop`, Cursor `stop`): the agent may not end while a run or a child run is unfinished, unless
  every unfinished one waits on a human state (or Claude Code says the stop hook is already active).

The runs are read from `<home>/workflow-runs/<project>/<workflow id>/<run>.json` (see runs.py), and their child runs
`<run>/<item>` from `<run>/<item>.json` next to them, `<project>` being the name of the folder of the hook input
`cwd`, else of the current folder. A sub-workflow `{workspace, workflow}` is `<workflow>.json` next to the workflow
file, else `<folder of the workflow file>/../<workspace>/<workflow>.json`, else the `workflow_file` of its child runs;
a child run of a box walks the level inside the box, whose own events it does not follow. `<home>` is the home folder of the user, as
for the server. A hook that cannot read its input allows, so that a broken guard never locks the client.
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
    home = Path(home if home is not None else Path.home())
    runs = _unfinished_runs(home, hook_input.get("cwd") or os.getcwd(), workflow["id"])
    workflows = _workflows(Path(workflow_file), workflow, runs)
    output = (_pre_agent if hook == "pre-agent" else _stop)(client, hook_input, workflows, runs)
    if output is not None:
        stdout.write(json.dumps(output) + "\n")
    return 0


# Hooks


def _pre_agent(client, hook_input, workflows, runs):
    if client == "claude":
        if hook_input.get("tool_name") not in AGENT_TOOLS:
            return None
        subagent = (hook_input.get("tool_input") or {}).get("subagent_type")
    else:
        subagent = hook_input.get("subagent_type")
    reason = _deny_reason(workflows, runs, subagent)
    if client == "cursor":
        return {"permission": "allow"} if reason is None else {"permission": "deny", "user_message": reason}
    if reason is None:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def _stop(client, hook_input, workflows, runs):
    working = [run for run in runs if _state(_level(workflows, runs, run), run["current"], "kind") != "human"]
    if client == "claude":
        if not working or hook_input.get("stop_hook_active"):
            return None
        return {"decision": "block", "reason": _stop_reason(workflows, runs, working)}
    return {"followup_message": _stop_reason(workflows, runs, working)} if working else {}


def _deny_reason(workflows, runs, subagent):
    """None when `subagent` may start, else why it may not."""
    if not isinstance(subagent, str):
        return None
    named = {(workflow_id, subagent[len(workflow_id) + 1:]) for workflow_id in workflows
             if subagent.startswith(f"{workflow_id}-")}
    states = {(workflow_id, state_id) for workflow_id, state_id in named
              if _state(workflows[workflow_id]["states"], state_id, "id") is not None}
    if not states or any((run["workflow"], run["current"]) in states for run in runs):
        return None
    root_id = next(iter(workflows))
    if not runs:
        return (f'The subagent "{subagent}" is refused: no run of the workflow "{root_id}" is started in '
                f"this project. Call run_start first, then start the subagent of the current state.")
    currents = "; ".join(f'run "{run["run"]}" is on "{run["current"]}"' for run in runs)
    return (f'The subagent "{subagent}" is refused: it is not the current state of an unfinished run of the '
            f'workflow "{root_id}" ({currents}). Start the subagent of the current state.')


def _stop_reason(workflows, runs, working):
    lines = [f'The workflow "{next(iter(workflows))}" is not finished:']
    for run in working:
        lines.append(f'- run "{run["run"]}" is on "{run["current"]}": next, {_next_call(workflows, runs, run)}.')
    lines.append("Go on with the run, or call run_cancel(run) to abandon it.")
    return "\n".join(lines)


def _next_call(workflows, runs, run):
    name = run["run"]
    children = [child["run"] for child in runs if child.get("parent") == name]
    if children:
        return (f"drive its child runs {', '.join(children)}; each ends at a Final step of its sub-workflow, "
                f"then this run goes on")
    branches = run.get("branches") or {}
    open_branches = [branch["id"] for branch in branches.get("open") or []]
    if open_branches:
        return (f"end the open branches {', '.join(map(str, open_branches))}, calling "
                f'run_branch_done("{name}", <branch>) when each ends')
    transitions = [transition for state in _path_to(_level(workflows, runs, run), run["current"])[::-1]
                   for transition in state.get("transitions") or []]
    calls = sorted({f'run_event("{name}", "{t["event"]}")' for t in transitions if t.get("event")})
    if any(t.get("cond") for t in transitions):
        calls.append(f'run_next("{name}")')
    return "call " + " or ".join(calls) if calls else f'call run_status("{name}")'


# Runs and workflow


def _unfinished_runs(home, cwd, workflow_id):
    """The unfinished runs and child runs of the workflow, each with its `run` name and its `workflow` id."""
    folder = home / RUNS_FOLDER / Path(cwd).resolve().name / workflow_id
    if not folder.is_dir():
        return []
    runs = []
    for path in sorted(folder.rglob("*.json")):
        if path.name.endswith(".tools.json"):
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and "current" in data and not data.get("finished"):
            name = data.get("run") or path.relative_to(folder).with_suffix("").as_posix()
            runs.append({**data, "run": name, "workflow": data.get("workflow") or workflow_id})
    return runs


def _workflows(workflow_file, workflow, runs):
    """The workflow then its sub-workflows, by id: next to the workflow file, in the folder of their workspace, else
    the file named by their child runs."""
    workflows = {workflow["id"]: workflow}
    folder = workflow_file.parent
    files = [file for state in _all_states(workflow["states"]) if state.get("kind") == "subworkflow"
             and isinstance(state.get("subworkflow"), dict)
             for file in _subworkflow_files(folder, state["subworkflow"])]
    files += [Path(run["workflow_file"]) for run in runs if run.get("parent") and run.get("workflow_file")]
    for file in files:
        try:
            subworkflow = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(subworkflow, dict) and "id" in subworkflow:
            workflows.setdefault(subworkflow["id"], subworkflow)
    return workflows


def _subworkflow_files(folder, ref):
    """The files that may hold the sub-workflow `ref`, first found first (as in runs.py)."""
    candidates = [folder / f'{ref.get("workflow")}.json', folder.parent / str(ref.get("workspace")) /
                  f'{ref.get("workflow")}.json']
    return [file for file in candidates if file.is_file()][:1]


def _level(workflows, runs, run):
    """The states that `run` walks: those of its workflow, or, for a child run of a box, those inside the box."""
    states = (workflows.get(run["workflow"]) or {}).get("states") or []
    parent = next((other for other in runs if other["run"] == run.get("parent")), None)
    if parent is not None and parent["workflow"] == run["workflow"]:
        return _state(states, parent["current"], "children") or states
    return states


def _all_states(states):
    for state in states:
        yield state
        yield from _all_states(state.get("children") or [])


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
