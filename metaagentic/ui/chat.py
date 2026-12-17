"""Chat with an AI that edits a workflow."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from ..agent import Agent
from ..ai_tools.mcp_server import SERVER_NAME, command
from ..clients import Client, create_client
from ..clients.tool_calls import ToolCallback
from ..steps import available_steps
from ..steps.script import SCRIPT_HELP
from ..workflow import Workflow

#: Builds the chat agent's client: `factory(name, **client_options)`, the same options as an
#: agentic step's `client_options` (the chat passes `mcp_servers`).
ClientFactory = Callable[..., Client]
default_client: ClientFactory = create_client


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
e.g. len(history.answer) >= 5 in a condition). "agentic" steps: client ("claude", "cursor" or "grok"), system_prompt, prompt (with
references; without any, the input is appended as JSON), optional model/effort/json_schema
and client_options (e.g. {{"flags": ["auto-edit"]}}: the agent may edit files without asking;
without it, it cannot write any file).
"script" steps: script, language ("python" by default, "bash", ...).
{script_help}
"human" steps: prompt, optional questions (an expression like a condition, e.g.
"ask.questions", giving a list asked one at a time; output adds "answers":
[{{"question", "answer"}}]); output {{"prompt": shown text, "output": answer}}. "workflow": path (JSON file of another workflow;
a relative path is relative to this workflow's file, e.g. "sub.json" next to it, `~` is expanded;
the file must exist: the tools refuse an unknown file and list the workflow files there, so pick
one of them or ask the user which workflow to run, never invent a file name). "box": workflow
(a complete inline workflow object, with its own initial and final steps).
"parallel_for_each": items (an expression like a condition giving a list, e.g. "plan.tasks"),
the sub-workflow either inline (workflow, like a box; edit its steps with `path`: [step id])
or as a file (path), optional max_parallel (runs at the same time, default 4); each run
gets one element of the list as input: a dict as is ({{{{input.title}}}}), another value as
{{"output": element}} ({{{{input}}}} renders it); output {{"results": [output of
each run, in list order]}}; the step fails if a run fails.
To change the workflow, use the tools of the "metaagentic" MCP server (add_step,
update_step, add_transition, set_condition, ...): each edit is checked and saved at once, and an
invalid edit returns its error without changing anything, so fix it and try again. Do not edit
files any other way. {target} Call get_workflow to see the workflow after your edits. Your final answer is
plain text shown to the user: say briefly what you changed. Answer in the user's language.

Workflow at the start of this message:
{workflow}"""


def _format_history(history: list[dict], message: str) -> str:
    lines = [f"{'User' if m['role'] == 'user' else 'Assistant'}: {m['content']}"
             for m in history[-12:]]
    return "\n\n".join(lines + [f"User: {message}"])


def chat_agent(system_prompt: str, client: str = "claude", model: str | None = None,
               effort: str | None = None, client_options: dict | None = None,
               client_factory: ClientFactory = default_client) -> Agent:
    """The chat's Agent: built like an agentic step's (client by name + `client_options`,
    model and effort on the agent)."""
    return Agent("designer-chat", system_prompt, client_factory(client, **(client_options or {})),
                 model=model or None, effort=effort or None)


def chat(path: str | Path, history: list[dict], message: str,
         client_factory: ClientFactory = default_client, mcp_url: str | None = None,
         client: str = "claude", model: str | None = None, effort: str | None = None,
         on_tool_call: ToolCallback | None = None) -> str:
    """Runs the chat AI on the workflow file `path` and returns its reply. The AI edits the
    file itself through the ai_tools MCP server: the one the UI serves at `mcp_url` (tools
    take the workflow name), else a stdio server launched by the harness, bound to `path`.
    `client` names the harness (see `available_clients`); `model`/`effort` are its options.
    `on_tool_call` receives each tool the agent used (`ToolCall`: MCP or built-in), when the
    harness reports them (`Client.on_tool_call`)."""
    if mcp_url:
        server = {"type": "http", "url": mcp_url}
        target = (f'The workflow you edit is named "{Path(path).stem}": pass it as `workflow` '
                  "to every tool, and never edit another one.")
    else:
        try:
            import mcp  # noqa: F401  (needed by the MCP server the harness launches)
        except ImportError:
            raise RuntimeError("the chat needs the `mcp` package: pip install -e .[mcp]") from None
        server, target = command(path), "The tools edit the current workflow (omit `workflow`)."
    system = SYSTEM_PROMPT.format(kinds=", ".join(available_steps()), target=target,
                                  script_help=SCRIPT_HELP,
                                  workflow=Workflow.load(path).to_json())
    agent = chat_agent(system, client, model, effort,
                       client_options={"mcp_servers": {SERVER_NAME: server}},
                       client_factory=client_factory)
    if on_tool_call:
        agent.client.on_tool_call = on_tool_call
    return agent.run(_format_history(history, message)).strip()
