"""Agent step: runs an agent with a client, asks a structured result, reads the event and the outputs.

- `run_agent_step(step, client, inputs, item, folder, run, home=None)`: returns `(event, outputs)`; raises
  `AgentStepError` (a message naming the step) when the agent ends with an error, gives an event that no
  transition has, or leaves an output missing. `inputs` is `{name: value}` (a file input is its path).
"""
import json
import os
import subprocess
import sys

try:
    from outputs import missing
except ImportError:  # In the repository, the module lives with the workflow server.
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mcp-servers", "workflow"))
    from outputs import missing

JSON_TYPES = {"text": {"type": "string"}, "list": {"type": "array"}, "json": {}}


class AgentStepError(RuntimeError):
    pass


def _text(value):
    return value if isinstance(value, str) else json.dumps(value)


def build_prompt(step, inputs, item=None):
    lines = [f"{name}: {_text(value)}" for name, value in inputs.items()]
    if item is not None:
        lines.append(f"item: {_text(item)}")
    return "\n".join([step.get("prompt", ""), *([""] + lines if lines else [])])


def _events(step):
    events = []
    for transition in step.get("transitions", []):
        if transition["event"] and transition["event"] not in events:
            events.append(transition["event"])
    return events


def _value_outputs(step):
    return [output for output in step.get("outputs") or [] if output.get("kind") == "value"]


def build_schema(step):
    values = _value_outputs(step)
    return json.dumps({
        "type": "object",
        "properties": {
            "event": {"type": "string", "enum": _events(step)},
            "outputs": {
                "type": "object",
                "properties": {output["name"]: JSON_TYPES.get(output.get("type"), {}) for output in values},
                "required": [output["name"] for output in values],
            },
        },
        "required": ["event", "outputs"],
    })


def _parse_result(stdout):
    """The `{event, outputs}` of the answer, or the text of the agent when it is an error: (result, error)."""
    try:
        answer = json.loads(stdout)
    except ValueError:
        answer = None
    if not isinstance(answer, dict):
        return None, stdout.strip()
    text = answer.get("result") if isinstance(answer.get("result"), str) else ""
    if answer.get("is_error"):
        return None, text or stdout.strip()
    if isinstance(answer.get("structured_output"), dict):
        return answer["structured_output"], None
    for line in reversed(text.strip().splitlines()):
        try:
            found = json.loads(line)
        except ValueError:
            break
        if isinstance(found, dict) and "event" in found:
            return found, None
        break
    return None, text or stdout.strip()


def run_agent_step(step, client, inputs, item, folder, run, home=None):
    name = step["id"]
    schema = build_schema(step)
    command = client.build_command(step.get("tools") or [], step.get("max_turns"), schema)
    prompt = client.prepare_prompt(build_prompt(step, inputs, item), schema)
    done = subprocess.run(command, input=prompt, capture_output=True, text=True, cwd=folder)
    if done.returncode != 0:
        raise AgentStepError(f'the agent of the step "{name}" ended with an error: '
                             f'{(done.stdout + done.stderr).strip()}')
    result, error = _parse_result(done.stdout)
    if result is None:
        raise AgentStepError(f'the agent of the step "{name}" gave no result: {error}')
    event = result.get("event")
    if event not in _events(step):
        raise AgentStepError(f'the agent of the step "{name}" gave the event "{event}", which no transition has '
                             f'(events: {", ".join(_events(step))}): {_text(result)}')
    outputs = result.get("outputs") or {}
    declared = step.get("outputs") or []
    absent = missing(declared, outputs, run, folder, item_id(item), home)
    if absent:
        raise AgentStepError(f'the step "{name}" ended without its outputs: {", ".join(absent)}')
    return event, outputs


def item_id(item):
    return item.get("id") if isinstance(item, dict) else item
