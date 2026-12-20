"""Tool calls reported by a harness: which tools the agent used, and from which MCP server.

A harness reports them as JSON events, one per line of its output. Two formats are read
here: the Messages `stream-json` format (`ClaudeClient`, `GrokClient`) and the one of
`cursor-agent` (`CursorClient`).
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Callable, Iterable

# A function called with each tool call a harness reports (see `Client.on_tool_call`).
ToolCallback = Callable[["ToolCall"], None]

MCP_PREFIX = "mcp__"
CURSOR_TOOL_SUFFIX = "ToolCall"
CURSOR_MCP_TOOL = "mcpToolCall"


@dataclass
class ToolCall:
    """One tool call."""
    # The tool's own name (`add_step`, `Read`...).
    name: str
    # The MCP server providing the tool (None for a tool built into the harness).
    server: str | None = None
    # The arguments the agent gave to the tool.
    input: dict = field(default_factory=dict)
    # The error message when the call failed.
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    def __str__(self) -> str:
        provider = f"MCP {self.server}" if self.server else "built-in"
        failure = f" failed: {self.error}" if self.error else ""
        return f"{self.name} ({provider}){failure}"


def split_mcp_name(name: str, servers: Iterable[str] = ()) -> tuple[str | None, str]:
    """(server, tool) of a tool name as a harness writes it: `mcp__<server>__<tool>`
    (Claude), or the name of a known server followed by a separator. For a tool built into
    the harness: (None, name)."""
    longest_server_names_first = sorted(servers, key=len, reverse=True)
    for server in longest_server_names_first:
        possible_prefixes = (f"{MCP_PREFIX}{server}__", f"{server}__", f"{server}-",
                             f"{server}.", f"{server}/", f"{server}:")
        for prefix in possible_prefixes:
            if name.startswith(prefix) and len(name) > len(prefix):
                return server, name[len(prefix):]
    name_without_prefix = name[len(MCP_PREFIX):]
    if name.startswith(MCP_PREFIX) and "__" in name_without_prefix:
        server, tool = name_without_prefix.split("__", 1)
        return server, tool
    return None, name


def read_json_events(stdout: str) -> list[dict]:
    """The JSON events of an output: its lines that are JSON objects with a `type`."""
    json_events = []
    for line in stdout.splitlines():
        try:
            json_event = json.loads(line)
        except ValueError:
            continue
        if isinstance(json_event, dict) and "type" in json_event:
            json_events.append(json_event)
    return json_events


def _content_of_message(json_event: dict):
    """The `content` of the event's `message`. Some events (a retry or an error the
    harness reports) have a plain text `message` instead of an object: no content."""
    message = json_event.get("message")
    if not isinstance(message, dict):
        return None
    return message.get("content")


def _text_of_tool_result(content) -> str:
    """The text of what a tool returned: `content` is a string or a list of blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(block.get("text", "") for block in content
                         if isinstance(block, dict))
    if content is None:
        return ""
    return json.dumps(content)


def parse_messages_stream(stdout: str, servers: Iterable[str] = ()
                          ) -> tuple[str, list[ToolCall]] | None:
    """(answer, tool calls) of an output in the Messages `stream-json` format; None if
    `stdout` holds no JSON event.

    The events read: `assistant` messages (blocks `text` and `tool_use`), `user` messages
    (blocks `tool_result`) and the final `result`. The answer is the final result, else
    the texts of the assistant."""
    json_events = read_json_events(stdout)
    if not json_events:
        return None
    tool_calls_by_id: dict[str, ToolCall] = {}
    assistant_texts: list[str] = []
    final_answer = None
    for json_event in json_events:
        event_type = json_event["type"]
        content = _content_of_message(json_event)
        if event_type in ("assistant", "user") and isinstance(content, list):
            blocks = [block for block in content if isinstance(block, dict)]
            for block_index, block in enumerate(blocks):
                block_type = block.get("type")
                if block_type == "tool_use":
                    server, tool_name = split_mcp_name(str(block.get("name", "")), servers)
                    call_id = block.get("id") or f"{len(tool_calls_by_id)}:{block_index}"
                    tool_calls_by_id[call_id] = ToolCall(
                        tool_name, server, block.get("input") or {})
                elif block_type == "tool_result" and block.get("is_error"):
                    failed_call = tool_calls_by_id.get(block.get("tool_use_id"))
                    if failed_call:
                        failed_call.error = (_text_of_tool_result(block.get("content"))
                                             or "error")
                elif block_type == "text" and event_type == "assistant":
                    assistant_texts.append(block.get("text", ""))
        elif event_type == "result":
            if json_event.get("structured_output") is not None:
                final_answer = json.dumps(json_event["structured_output"])
            elif isinstance(json_event.get("result"), str):
                final_answer = json_event["result"]
    if final_answer is None:
        final_answer = "\n".join(assistant_texts)
    return final_answer, list(tool_calls_by_id.values())


def parse_cursor_stream(stdout: str, servers: Iterable[str] = ()
                        ) -> tuple[str, list[ToolCall]] | None:
    """(answer, tool calls) of the output of `cursor-agent --output-format stream-json`;
    None if `stdout` holds no JSON event.

    A `tool_call` event (`started`, then `completed`) holds
    `{"<kind>ToolCall": {"args": ..., "result": ...}}`. A call to an MCP tool is a
    `mcpToolCall`, whose `args` name the server, the tool and the tool's own arguments."""
    json_events = read_json_events(stdout)
    if not json_events:
        return None
    tool_calls_by_id: dict[str, ToolCall] = {}
    assistant_texts: list[str] = []
    final_answer = None
    for json_event in json_events:
        event_type = json_event["type"]
        if event_type == "tool_call" and isinstance(json_event.get("tool_call"), dict):
            _read_cursor_tool_call(json_event, tool_calls_by_id, servers)
        elif event_type == "assistant":
            content = _content_of_message(json_event)
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "text":
                        assistant_texts.append(block.get("text", ""))
        elif event_type == "result" and isinstance(json_event.get("result"), str):
            final_answer = json_event["result"]
    if final_answer is None:
        final_answer = "".join(assistant_texts)
    return final_answer, list(tool_calls_by_id.values())


def _read_cursor_tool_call(json_event: dict, tool_calls_by_id: dict[str, ToolCall],
                           servers: Iterable[str]) -> None:
    """Records the tool call of a `tool_call` event of Cursor in `tool_calls_by_id`, and
    its error when the event tells one."""
    tool_kind, details = "", {}
    for first_key, first_value in json_event["tool_call"].items():
        tool_kind, details = first_key, first_value
        break
    if not isinstance(details, dict):
        details = {}
    call_id = json_event.get("call_id") or f"{len(tool_calls_by_id)}"
    if json_event.get("subtype") == "started" or call_id not in tool_calls_by_id:
        arguments = details.get("args") if isinstance(details.get("args"), dict) else {}
        tool_calls_by_id[call_id] = _cursor_tool_call(tool_kind, arguments, servers)
    result = details.get("result")
    if isinstance(result, dict) and result.get("error"):
        tool_calls_by_id[call_id].error = _cursor_error_message(result["error"])


def _cursor_tool_call(tool_kind: str, arguments: dict, servers: Iterable[str]) -> ToolCall:
    if tool_kind == CURSOR_MCP_TOOL:
        server = arguments.get("providerIdentifier") or arguments.get("serverName")
        tool_name = arguments.get("toolName") or arguments.get("name") or "?"
        if not server:
            server, tool_name = split_mcp_name(tool_name, servers)
        tool_input = arguments.get("args") or arguments.get("arguments") or {}
        return ToolCall(tool_name, server, tool_input)
    if tool_kind.endswith(CURSOR_TOOL_SUFFIX):
        tool_name = tool_kind[:-len(CURSOR_TOOL_SUFFIX)]
    else:
        tool_name = tool_kind
    return ToolCall(tool_name, None, arguments)


def _cursor_error_message(error) -> str:
    if isinstance(error, dict):
        return error.get("errorMessage") or error.get("message") or json.dumps(error)
    return str(error)
