"""MCP server (stdio) exposing the ai_tools workflow-editing operations.

    python -m metaagentic.ai_tools.mcp_server [--workflow FILE | --directory DIR] [--http PORT]

With `--workflow`, every tool edits that file (and only that one); with `--directory`, each
call names a workflow of that directory (`<name>.json`); otherwise each call gives the file
path in its `workflow` argument. Default transport: stdio; `--http PORT` serves streamable HTTP
on http://127.0.0.1:PORT/mcp (what the designer UI does, see `start_http`).
Needs the `mcp` package: `pip install -e .[mcp]`.
"""
from __future__ import annotations

import argparse
import functools
import json
import sys
from pathlib import Path
from typing import Callable

from ..steps import StepError
from ..steps.script import SCRIPT_HELP
from ..workflow import WorkflowError
from .tools import WorkflowTools

SERVER_NAME = "metaagentic"

INSTRUCTIONS = """Edit MetaAgentic workflows (JSON). Each tool applies one edit and saves the
file only if the workflow stays valid; otherwise it returns the error and nothing changes.
`path` selects a box (chain of box ids, e.g. ["review_box"]; the inline sub-workflow of a
parallel_for_each step counts as a box); omit it for the top level.
Call get_workflow to see the current state.
A "workflow" step (or a parallel_for_each with `path`) must name an existing workflow file
(relative to the edited workflow's directory): an unknown file is refused with the workflow
files found there. Use one of them or ask the user; never invent a file name.

Script steps: """ + SCRIPT_HELP


def _summary(kwargs: dict, width: int = 120) -> str:
    text = ", ".join(f"{k}={json.dumps(v, ensure_ascii=False, default=str)}"
                     for k, v in kwargs.items() if v is not None)
    return text if len(text) <= width else text[:width - 1] + "…"


def build_server(workflow: str | Path | None = None, directory: str | Path | None = None,
                 log: Callable[[str], None] | None = None):
    """`log`, if given, receives one line per tool call (name, arguments, outcome)."""
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError

    def reported(fn):
        """Invalid edits come back to the agent as the error message (not a bare failure)."""
        @functools.wraps(fn)
        def call(*args, **kwargs):
            outcome = "ok"
            try:
                return fn(*args, **kwargs)
            except (WorkflowError, StepError, ValueError, KeyError, TypeError, OSError) as e:
                outcome = f"error: {e}"
                raise ToolError(f"error: {e}") from e
            except Exception as e:
                outcome = f"error: {e!r}"
                raise
            finally:
                if log:
                    log(f"[mcp {SERVER_NAME}] {fn.__name__}({_summary(kwargs)}) -> {outcome}")
        return call

    tools = WorkflowTools(workflow, directory)
    server = MCPServer(SERVER_NAME, instructions=INSTRUCTIONS)
    for name in WorkflowTools.TOOLS:
        server.add_tool(reported(getattr(tools, name)), name=name)
    return server


def command(workflow: str | Path | None = None) -> dict:
    """MCP config entry (`{"command", "args", "env"}`) launching this server with the current
    interpreter, e.g. for a client's `mcp_servers` option."""
    args = ["-m", "metaagentic.ai_tools.mcp_server"]
    if workflow:
        args += ["--workflow", str(Path(workflow).resolve())]
    root = str(Path(__file__).resolve().parent.parent.parent)
    return {"command": sys.executable, "args": args, "env": {"PYTHONPATH": root}}


def http_app(directory: str | Path, host: str = "127.0.0.1",
             log: Callable[[str], None] | None = None):
    """ASGI app serving the tools over streamable HTTP at `/mcp`, for the workflows of
    `directory`."""
    return build_server(directory=directory, log=log).streamable_http_app(host=host)


def _print(line: str) -> None:
    print(line, flush=True)


def start_http(directory: str | Path, port: int, host: str = "127.0.0.1",
               log: Callable[[str], None] | None = _print):
    """Serve the tools over HTTP in a background thread (used by the designer UI), printing
    each tool call (`log`). Returns `(url, stop)`; `stop()` shuts the server down."""
    import threading

    import uvicorn

    server = uvicorn.Server(uvicorn.Config(http_app(directory, host, log), host=host, port=port,
                                           log_level="warning"))
    server.install_signal_handlers = lambda: None  # not the main thread
    thread = threading.Thread(target=server.run, name="mcp-http", daemon=True)
    thread.start()
    while not server.started:
        if not thread.is_alive():
            raise RuntimeError(f"MCP server could not start on {host}:{port}")
        thread.join(0.05)

    def stop():
        server.should_exit = True
        thread.join()
    return f"http://{host}:{port}/mcp", stop


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    target = parser.add_mutually_exclusive_group()
    target.add_argument("--workflow", help="workflow JSON file the tools edit")
    target.add_argument("--directory", help="directory of the workflows the tools edit (by name)")
    parser.add_argument("--http", type=int, metavar="PORT",
                        help="serve streamable HTTP on 127.0.0.1:PORT/mcp instead of stdio")
    args = parser.parse_args(argv)
    server = build_server(args.workflow, args.directory)
    if args.http:
        server.run("streamable-http", port=args.http)
    else:
        server.run("stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
