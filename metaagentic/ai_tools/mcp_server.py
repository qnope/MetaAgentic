"""MCP server (stdio) exposing the ai_tools workflow-editing operations.

    python -m metaagentic.ai_tools.mcp_server [--workflow FILE]

With `--workflow`, every tool edits that file (and only that one); otherwise each call names
the file in its `workflow` argument. Needs the `mcp` package: `pip install -e .[mcp]`.
"""
from __future__ import annotations

import argparse
import functools
import sys
from pathlib import Path

from ..steps import StepError
from ..workflow import WorkflowError
from .tools import WorkflowTools

SERVER_NAME = "metaagentic"

INSTRUCTIONS = """Edit MetaAgentic workflows (JSON). Each tool applies one edit and saves the
file only if the workflow stays valid; otherwise it returns the error and nothing changes.
`path` selects a box (chain of box ids, e.g. ["review_box"]); omit it for the top level.
Call get_workflow to see the current state."""


def build_server(workflow: str | Path | None = None):
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError

    def reported(fn):
        """Invalid edits come back to the agent as the error message (not a bare failure)."""
        @functools.wraps(fn)
        def call(*args, **kwargs):
            try:
                return fn(*args, **kwargs)
            except (WorkflowError, StepError, ValueError, KeyError, TypeError, OSError) as e:
                raise ToolError(f"error: {e}") from e
        return call

    tools = WorkflowTools(workflow)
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


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--workflow", help="workflow JSON file the tools edit")
    args = parser.parse_args(argv)
    build_server(args.workflow).run("stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
