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
from .chat_prompt import SYSTEM_PROMPT

__all__ = ["SYSTEM_PROMPT", "chat", "chat_agent"]

# A function building the client of the chat agent: `factory(name, **client_options)`,
# with the same options as the `client_options` of an agentic step.
ClientFactory = Callable[..., Client]
default_client: ClientFactory = create_client

AGENT_NAME = "designer-chat"
# How many of the latest messages of the conversation are given to the agent.
MESSAGES_REMEMBERED = 12


def format_conversation(history: list[dict], message: str) -> str:
    """The prompt given to the agent: the latest messages of the conversation, each
    starting with who wrote it, then the new `message` of the user."""
    lines = []
    for past_message in history[-MESSAGES_REMEMBERED:]:
        author = "User" if past_message["role"] == "user" else "Assistant"
        lines.append(f"{author}: {past_message['content']}")
    lines.append(f"User: {message}")
    return "\n\n".join(lines)


def chat_agent(system_prompt: str, client: str = "claude", model: str | None = None,
               effort: str | None = None, client_options: dict | None = None,
               client_factory: ClientFactory = default_client) -> Agent:
    """The Agent of the chat. It is built like the one of an agentic step: the client is
    created from its name and `client_options`, the model and effort are set on the
    agent."""
    agent_client = client_factory(client, **(client_options or {}))
    return Agent(AGENT_NAME, system_prompt, agent_client,
                 model=model or None, effort=effort or None)


def chat(path: str | Path, history: list[dict], message: str,
         client_factory: ClientFactory = default_client, mcp_url: str | None = None,
         client: str = "claude", model: str | None = None, effort: str | None = None,
         on_tool_call: ToolCallback | None = None, workflow_name: str | None = None) -> str:
    """Runs the chat AI on the workflow file `path` and returns its reply.

    The AI edits the file itself, through the tools of the ai_tools MCP server:
    - with `mcp_url`, the server the designer already runs (its tools take the workflow
      name: `workflow_name`, `folder/name` for a workflow of a folder; by default the file
      name of `path`);
    - else a server the harness launches itself, bound to the file `path`.

    `client` names the harness (see `available_clients`), `model` and `effort` are its
    options. `on_tool_call` receives each tool the agent used, when the harness reports
    them."""
    if mcp_url:
        mcp_server = {"type": "http", "url": mcp_url}
        workflow_name = workflow_name or Path(path).stem
        which_workflow = (f'The workflow you edit is named "{workflow_name}": pass it as '
                          "`workflow` to every tool, and never edit another one.")
    else:
        _check_mcp_is_installed()
        mcp_server = command(path)
        which_workflow = "The tools edit the current workflow (omit `workflow`)."
    system_prompt = SYSTEM_PROMPT.format(
        kinds=", ".join(available_steps()), target=which_workflow,
        script_help=SCRIPT_HELP, workflow=Workflow.load(path).to_json())
    agent = chat_agent(system_prompt, client, model, effort,
                       client_options={"mcp_servers": {SERVER_NAME: mcp_server}},
                       client_factory=client_factory)
    if on_tool_call:
        agent.client.on_tool_call = on_tool_call
    return agent.run(format_conversation(history, message)).strip()


def _check_mcp_is_installed() -> None:
    """The MCP server the harness launches needs the `mcp` package."""
    try:
        import mcp  # noqa: F401
    except ImportError:
        raise RuntimeError("the chat needs the `mcp` package: pip install -e .[mcp]") from None
