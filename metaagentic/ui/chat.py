"""Chat with an AI that edits a workflow."""
from __future__ import annotations

import json
from typing import Callable

from ..clients import Client, create_client
from ..steps import available_steps
from ..workflow import Workflow, WorkflowError

SCHEMA = {
    "type": "object",
    "properties": {
        "reply": {"type": "string", "description": "Message shown to the user."},
        "workflow": {"type": ["object", "null"],
                     "description": "The complete updated workflow JSON, or null if unchanged."},
    },
    "required": ["reply", "workflow"],
}

SYSTEM_PROMPT = """You help a user design MetaAgentic workflows (agentic workflows as JSON).
Workflow format: {{"name", "max_steps", "steps": [{{"kind", "id", "transitions": [labels], ...}}],
"transitions": {{step id: {{label: target step id}}}}}}.
Step kinds: {kinds}. Exactly one "initial" step (no incoming transitions), at least one "final"
step (no transitions); every other step declares at least one transition label and each label
is wired to an existing step id. A step may add "conditions": {{label: expression}} (e.g.
"review.score >= 7 and not review.blockers"): when it does not set "transition" itself, the
first label whose condition holds is emitted, a label without condition being the fallback.
References (in prompts as {{{{plan}}}}, {{{{review.score}}}}, {{{{input.x}}}}, {{{{previous}}}};
{{{{x?}}}} is empty when missing; in conditions without braces) name a step id (its latest
output; a dict with "output" renders as that text), "input" (workflow input), "previous"
(the step's own input) or "history.<step id>" (list of all that step's outputs, oldest first,
e.g. len(history.answer) >= 5 in a condition). "agentic" steps: client ("claude"), system_prompt, prompt (with
references; without any, the input is appended as JSON), optional model/effort/json_schema.
"script" steps: script, language. "human" steps: prompt, optional questions (an expression like a condition, e.g.
"ask.questions", giving a list asked one at a time; output adds "answers":
[{{"question", "answer"}}]); output {{"prompt": shown text, "output": answer}}. "natural": function. "workflow": path (JSON file of another workflow). "box": workflow
(a complete inline workflow object, with its own initial and final steps).
Answer with JSON {{"reply": ..., "workflow": ...}}. When the user asks for a change, return the
COMPLETE updated workflow in `workflow`; otherwise null. Answer in the user's language.

Current workflow:
{workflow}"""


def _format_history(history: list[dict], message: str) -> str:
    lines = [f"{'User' if m['role'] == 'user' else 'Assistant'}: {m['content']}"
             for m in history[-12:]]
    return "\n\n".join(lines + [f"User: {message}"])


def chat(workflow: Workflow, history: list[dict], message: str,
         client_factory: Callable[[], Client] = lambda: create_client("claude"),
         ) -> tuple[str, Workflow | None]:
    """Returns (reply, new workflow or None when unchanged). The new workflow is validated;
    the client retries with the error when the AI proposes an invalid one."""
    def validator(output: str) -> list[str]:
        try:
            data = json.loads(output)
            if data.get("workflow") is not None:
                Workflow.from_dict(data["workflow"])
        except (WorkflowError, ValueError, TypeError, AttributeError) as e:
            return [str(e)]
        except Exception as e:  # step construction errors
            return [str(e)]
        return []

    system = SYSTEM_PROMPT.format(kinds=", ".join(available_steps()),
                                  workflow=workflow.to_json())
    out = json.loads(client_factory().run(
        _format_history(history, message), system, json_schema=SCHEMA, validator=validator))
    new = Workflow.from_dict(out["workflow"]) if out.get("workflow") is not None else None
    return out["reply"], new
