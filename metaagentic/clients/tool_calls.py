"""Tool calls reported by a harness: which tools the agent used, and from which MCP server.

Harnesses report them in their streaming JSON output (`ClaudeClient`, `GrokClient`: the
Messages `stream-json` format; `CursorClient`: its own `stream-json`), parsed here.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Callable, Iterable

#: Called with each tool call a harness reports (see `Client.on_tool_call`).
ToolCallback = Callable[["ToolCall"], None]


@dataclass
class ToolCall:
    """One tool call: `name` is the tool's own name (`add_step`, `Read`...), `server` the MCP
    server providing it (None for a tool built into the harness), `error` its error message if
    it failed."""
    name: str
    server: str | None = None
    input: dict = field(default_factory=dict)
    error: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)

    def __str__(self) -> str:
        where = f"MCP {self.server}" if self.server else "built-in"
        return f"{self.name} ({where}){' failed: ' + self.error if self.error else ''}"


def split_mcp_name(name: str, servers: Iterable[str] = ()) -> tuple[str | None, str]:
    """`(server, tool)` of a harness tool name: `mcp__<server>__<tool>` (Claude), or a known
    server's name followed by a separator; `(None, name)` for a built-in tool."""
    for server in sorted(servers, key=len, reverse=True):
        for prefix in (f"mcp__{server}__", f"{server}__", f"{server}-", f"{server}.",
                       f"{server}/", f"{server}:"):
            if name.startswith(prefix) and len(name) > len(prefix):
                return server, name[len(prefix):]
    if name.startswith("mcp__") and "__" in name[5:]:
        server, tool = name[5:].split("__", 1)
        return server, tool
    return None, name


def _events(stdout: str) -> list[dict]:
    events = []
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and "type" in event:
            events.append(event)
    return events


def _text(content) -> str:
    """Text of a tool result's content (a string or a list of blocks)."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict))
    return json.dumps(content) if content is not None else ""


def parse_messages_stream(stdout: str, servers: Iterable[str] = ()
                          ) -> tuple[str, list[ToolCall]] | None:
    """`(answer, tool calls)` of a Messages `stream-json` output (`assistant` messages with
    `tool_use` blocks, `user` messages with `tool_result` blocks, a final `result`); None if
    `stdout` holds no such event."""
    events = _events(stdout)
    if not events:
        return None
    calls: dict[str, ToolCall] = {}
    texts, answer = [], None
    for event in events:
        kind = event["type"]
        content = (event.get("message") or {}).get("content")
        if kind in ("assistant", "user") and isinstance(content, list):
            for i, block in enumerate(b for b in content if isinstance(b, dict)):
                if block.get("type") == "tool_use":
                    server, name = split_mcp_name(str(block.get("name", "")), servers)
                    calls[block.get("id") or f"{len(calls)}:{i}"] = ToolCall(
                        name, server, block.get("input") or {})
                elif block.get("type") == "tool_result" and block.get("is_error"):
                    call = calls.get(block.get("tool_use_id"))
                    if call:
                        call.error = _text(block.get("content")) or "error"
                elif block.get("type") == "text" and kind == "assistant":
                    texts.append(block.get("text", ""))
        elif kind == "result":
            if event.get("structured_output") is not None:
                answer = json.dumps(event["structured_output"])
            elif isinstance(event.get("result"), str):
                answer = event["result"]
    return (answer if answer is not None else "\n".join(texts)), list(calls.values())


def parse_cursor_stream(stdout: str, servers: Iterable[str] = ()
                        ) -> tuple[str, list[ToolCall]] | None:
    """`(answer, tool calls)` of `cursor-agent --output-format stream-json`: `tool_call` events
    (`started`/`completed`) wrapping `{"<kind>ToolCall": {"args"|"result"}}`, MCP calls being
    `mcpToolCall` (`providerIdentifier`, `toolName`, `args`); None if `stdout` holds no event."""
    events = _events(stdout)
    if not events:
        return None
    calls: dict[str, ToolCall] = {}
    texts, answer = [], None
    for event in events:
        kind = event["type"]
        if kind == "tool_call" and isinstance(event.get("tool_call"), dict):
            key, body = next(iter(event["tool_call"].items()), ("", {}))
            body = body if isinstance(body, dict) else {}
            call_id = event.get("call_id") or f"{len(calls)}"
            if event.get("subtype") == "started" or call_id not in calls:
                args = body.get("args") if isinstance(body.get("args"), dict) else {}
                if key == "mcpToolCall":
                    server = args.get("providerIdentifier") or args.get("serverName")
                    name = args.get("toolName") or args.get("name") or "?"
                    if not server:
                        server, name = split_mcp_name(name, servers)
                    tool_input = args.get("args") or args.get("arguments") or {}
                else:
                    server, name = None, key[:-len("ToolCall")] if key.endswith("ToolCall") else key
                    tool_input = args
                calls[call_id] = ToolCall(name, server, tool_input)
            result = body.get("result")
            if isinstance(result, dict) and result.get("error"):
                error = result["error"]
                calls[call_id].error = (error.get("errorMessage") or error.get("message")
                                        or json.dumps(error)) if isinstance(error, dict) else str(error)
        elif kind == "assistant":
            content = (event.get("message") or {}).get("content")
            if isinstance(content, list):
                texts += [b.get("text", "") for b in content
                          if isinstance(b, dict) and b.get("type") == "text"]
        elif kind == "result" and isinstance(event.get("result"), str):
            answer = event["result"]
    return (answer if answer is not None else "".join(texts)), list(calls.values())
