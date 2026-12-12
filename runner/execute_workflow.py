"""Command line of the runner.

    python3 execute_workflow.py <workflow>.json [--client claude|cursor]
    python3 execute_workflow.py project <command> ...   (the AgenticProject functions, see project_functions.py)

Prints the result of the run and exits with 0 for `done`, 1 for `failed` or an error, 2 for a wrong usage.
"""
import argparse
import json
import sys
from pathlib import Path

_SERVER = Path(__file__).resolve().parent.parent / "mcp-servers" / "workflow"
if _SERVER.is_dir() and str(_SERVER) not in sys.path:
    sys.path.append(str(_SERVER))

import project_functions  # noqa: E402
from clients import CLIENTS  # noqa: E402

USAGE = "usage: execute_workflow.py <workflow>.json [--client claude|cursor]\n       execute_workflow.py project <command> ..."


class _Usage(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise _Usage(message)


def _parse(argv):
    parser = _Parser(add_help=False)
    parser.add_argument("workflow")
    parser.add_argument("--client", default="claude")
    args = parser.parse_args(argv)
    if args.client not in CLIENTS:
        raise _Usage(f"unknown client '{args.client}': use one of {', '.join(CLIENTS)}")
    path = Path(args.workflow)
    if not path.is_file():
        raise _Usage(f"no workflow file {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise _Usage(f"{path} is not a workflow file: {error}") from None
    if not isinstance(data, dict) or not isinstance(data.get("states"), list) or not data.get("id"):
        raise _Usage(f"{path} is not a workflow file")
    return path, args.client


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["project"]:
        return project_functions.main(argv[1:])
    try:
        path, client = _parse(argv)
    except _Usage as error:
        print(f"{error}\n{USAGE}", file=sys.stderr)
        return 2
    from driver import Driver  # Imported here: a usage error needs nothing of the run.
    try:
        result = Driver(path, client).run()
    except Exception as error:  # Any failure of a step fails the run.
        print(f"Error: {error}", file=sys.stderr)
        print("Result: failed")
        return 1
    print(f"Result: {result}")
    return 0 if result == "done" else 1


if __name__ == "__main__":
    sys.exit(main())
