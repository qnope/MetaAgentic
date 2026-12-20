"""MCP server (stdio) exposing the ai_tools workflow-editing operations.

    python -m metaagentic.ai_tools.mcp_server [--workflow FILE | --directory DIR] [--http PORT]

With `--workflow`, every tool edits that file (and only that one); with `--directory`, each
call names a workflow of that directory (`<name>.json`); otherwise each call gives the file
path in its `workflow` argument. Default transport: stdio; `--http PORT` serves streamable HTTP
on http://127.0.0.1:PORT/mcp (what the designer UI does, see `start_http`).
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


LONGEST_ARGUMENTS_SUMMARY = 120
ERRORS_OF_AN_INVALID_EDIT = (WorkflowError, StepError, ValueError, KeyError, TypeError, OSError)
SECONDS_BETWEEN_START_CHECKS = 0.05


def summarize_arguments(arguments: dict, longest: int = LONGEST_ARGUMENTS_SUMMARY) -> str:
    """The arguments of a tool call on one line (`name=value, ...`), cut when too long.
    Arguments that were not given (None) are left out."""
    written_arguments = []
    for name, value in arguments.items():
        if value is not None:
            value_as_json = json.dumps(value, ensure_ascii=False, default=str)
            written_arguments.append(f"{name}={value_as_json}")
    text = ", ".join(written_arguments)
    if len(text) <= longest:
        return text
    return text[:longest - 1] + "…"


def build_server(workflow: str | Path | None = None, directory: str | Path | None = None,
                 log: Callable[[str], None] | None = None,
                 workflow_tools: WorkflowTools | None = None):
    """Builds the MCP server exposing the tools of `WorkflowTools(workflow, directory)`, or
    of `workflow_tools` when given (the designer keeps them to move them to the folder it
    opens). `log`, if given, receives one line per tool call (name, arguments, outcome)."""
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError

    def reporting_errors(tool_function):
        """Wraps a tool so that an invalid edit comes back to the agent as its error
        message (not as a bare failure), and so that each call is logged."""
        @functools.wraps(tool_function)
        def call_tool(*positional_arguments, **named_arguments):
            outcome = "ok"
            try:
                return tool_function(*positional_arguments, **named_arguments)
            except ERRORS_OF_AN_INVALID_EDIT as error:
                outcome = f"error: {error}"
                raise ToolError(f"error: {error}") from error
            except Exception as error:
                outcome = f"error: {error!r}"
                raise
            finally:
                if log:
                    arguments_summary = summarize_arguments(named_arguments)
                    log(f"[mcp {SERVER_NAME}] {tool_function.__name__}"
                        f"({arguments_summary}) -> {outcome}")
        return call_tool

    workflow_tools = workflow_tools or WorkflowTools(workflow, directory)
    server = MCPServer(SERVER_NAME, instructions=INSTRUCTIONS)
    for tool_name in WorkflowTools.TOOLS:
        tool_function = getattr(workflow_tools, tool_name)
        server.add_tool(reporting_errors(tool_function), name=tool_name)
    return server


def command(workflow: str | Path | None = None) -> dict:
    """The MCP config entry (`{"command", "args", "env"}`) that launches this server with
    the Python running now, e.g. for the `mcp_servers` option of a client."""
    arguments = ["-m", "metaagentic.ai_tools.mcp_server"]
    if workflow:
        arguments += ["--workflow", str(Path(workflow).resolve())]
    repository_root = str(Path(__file__).resolve().parent.parent.parent)
    return {"command": sys.executable, "args": arguments,
            "env": {"PYTHONPATH": repository_root}}


def http_app(directory: str | Path, host: str = "127.0.0.1",
             log: Callable[[str], None] | None = None,
             workflow_tools: WorkflowTools | None = None):
    """The web application (ASGI) serving the tools over streamable HTTP at `/mcp`, for
    the workflows of `directory` (or those `workflow_tools` edit)."""
    server = build_server(directory=directory, log=log, workflow_tools=workflow_tools)
    return server.streamable_http_app(host=host)


def _print_line(line: str) -> None:
    print(line, flush=True)


def _do_nothing() -> None:
    pass


def start_http(directory: str | Path, port: int, host: str = "127.0.0.1",
               log: Callable[[str], None] | None = _print_line,
               workflow_tools: WorkflowTools | None = None):
    """Serves the tools over HTTP in a background thread (used by the designer UI), giving
    each tool call to `log`. Returns `(url, stop)`: calling `stop()` shuts the server
    down."""
    import threading

    import uvicorn

    web_server = uvicorn.Server(uvicorn.Config(
        http_app(directory, host, log, workflow_tools), host=host, port=port, log_level="warning"))
    # Signal handlers can only be installed from the main thread.
    web_server.install_signal_handlers = _do_nothing
    server_thread = threading.Thread(target=web_server.run, name="mcp-http", daemon=True)
    server_thread.start()
    while not web_server.started:
        if not server_thread.is_alive():
            raise RuntimeError(f"MCP server could not start on {host}:{port}")
        server_thread.join(SECONDS_BETWEEN_START_CHECKS)

    def stop():
        web_server.should_exit = True
        server_thread.join()

    return f"http://{host}:{port}/mcp", stop


def main(argv=None) -> int:
    first_line_of_module_doc = __doc__.splitlines()[0]
    parser = argparse.ArgumentParser(description=first_line_of_module_doc)
    edited_files = parser.add_mutually_exclusive_group()
    edited_files.add_argument("--workflow", help="workflow JSON file the tools edit")
    edited_files.add_argument(
        "--directory", help="directory of the workflows the tools edit (by name)")
    parser.add_argument("--http", type=int, metavar="PORT",
                        help="serve streamable HTTP on 127.0.0.1:PORT/mcp instead of stdio")
    arguments = parser.parse_args(argv)
    server = build_server(arguments.workflow, arguments.directory)
    if arguments.http:
        server.run("streamable-http", port=arguments.http)
    else:
        server.run("stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
