#!/usr/bin/env python3
"""Web view of the runs of MetaAgentic workflows: every project, its runs in progress and the graph of each. Standard
library only.

The runs are in `<home>/workflow-runs/<project>/<workflow id>/<run>.json` (see `runs.py`). Each run file names its
workflow file: the page draws the whole graph of this workflow from the positions saved in it, and highlights the
current state of the run and the boxes that hold it. A finished run is not shown.
Start it from any folder: `python3 mcp-servers/workflow/web.py`, then open the address it prints.
`--home <folder>` reads `<folder>/workflow-runs` instead of `~/workflow-runs`.
The page `web.html` asks `/api/runs` every second: the answer is read again from the files each time.
This program changes no file.
"""
import argparse
import json
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

sys.dont_write_bytecode = True  # No __pycache__ in the project.
from runs import _path_to, runs_folder  # noqa: E402

PAGE = Path(__file__).with_name("web.html")
# The geometry of the graph, as in `src/graphLayout.ts`.
NODE_WIDTH, NODE_HEIGHT = 150, 54
INITIAL_SIZE = 20
BOX_HEADER, BOX_MARGIN = 34, 24


def _is_box(state):
    """A state drawn as a box that holds its children: it has children and is not collapsed."""
    return bool(state.get("children")) and not state.get("collapsed")


def _size(state):
    """The size of the element of a state: a circle, a node, or a box that fits its children with a margin."""
    if state["kind"] == "initial":
        return INITIAL_SIZE, INITIAL_SIZE
    if not _is_box(state):
        return NODE_WIDTH, NODE_HEIGHT
    sizes = [(child, _size(child)) for child in state["children"]]
    right = max(child["position"]["x"] + width for child, (width, _) in sizes)
    bottom = max(child["position"]["y"] + height for child, (_, height) in sizes)
    return max(NODE_WIDTH, right + BOX_MARGIN), max(BOX_HEADER + NODE_HEIGHT, bottom + BOX_MARGIN)


def _graph(states):
    """The states of a level as the page draws them: position relative to the parent box, size, transitions and
    the states of the box."""
    graph = []
    for state in states:
        width, height = _size(state)
        box = _is_box(state)
        graph.append({
            "id": state["id"], "name": state.get("name") or state["id"], "kind": state["kind"],
            "x": state["position"]["x"], "y": state["position"]["y"], "width": width, "height": height, "box": box,
            "transitions": [{"event": transition.get("event") or "", "target": transition["target"]}
                            for transition in state.get("transitions", [])],
            "children": _graph(state["children"]) if box else [],
        })
    return graph


def _run(path):
    """Read one run file. Return the run as the page shows it, None when it is finished, or the run with `error`
    when it or its workflow file cannot be used."""
    run = {"run": path.stem, "workflow": path.parent.name, "workflow_file": None, "current": None, "boxes": [],
           "states": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("finished"):
            return None
        run.update(workflow=data["workflow"], workflow_file=data["workflow_file"], current=data["current"])
    except (OSError, ValueError, LookupError, TypeError, AttributeError) as error:
        return {**run, "error": f"the run file {path} cannot be read ({type(error).__name__}: {error})"}
    try:
        workflow = json.loads(Path(run["workflow_file"]).read_text(encoding="utf-8"))
        run["states"] = _graph(workflow["states"])
        run["boxes"] = [box["id"] for box in _path_to(workflow["states"], run["current"])[:-1]]
        run["name"] = workflow.get("name") or run["workflow"]
    except (OSError, ValueError, LookupError, TypeError, AttributeError) as error:
        return {**run, "states": [], "error": f"the workflow file {run['workflow_file']} cannot be read "
                                              f"({type(error).__name__}: {error})"}
    return run


def snapshot(home=None):
    """Every project of `<home>/workflow-runs`, by name, with its runs that are not finished, by workflow then run.

    `running` is False when no run is in progress: `message` then says so, with the full path of the folder."""
    folder = runs_folder(home).expanduser().resolve()
    projects = []
    if folder.is_dir():
        for project in sorted(path for path in folder.iterdir() if path.is_dir()):
            runs = [_run(path) for path in sorted(project.glob("*/*.json"))]
            projects.append({"project": project.name, "runs": [run for run in runs if run]})
    running = any(project["runs"] for project in projects)
    return {"folder": str(folder), "running": running, "projects": projects,
            "message": "" if running else f"No workflow is running: no run in progress in {folder}"}


def server(home, host, port):
    """Return the HTTP server, not started. `/` is the page and `/api/runs` is the snapshot."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/":
                self.answer(200, "text/html; charset=utf-8", PAGE.read_bytes())
            elif path == "/api/runs":
                self.answer(200, "application/json", json.dumps(snapshot(home)).encode())
            else:
                self.answer(404, "text/plain; charset=utf-8", b"Not found. The page is at /\n")

        def answer(self, code, kind, body):
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *arguments):
            """Print nothing: the page asks once per second."""

    return ThreadingHTTPServer((host, port), Handler)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--home", default=Path.home(), type=Path,
                        help="folder that holds workflow-runs (default: the home folder)")
    parser.add_argument("--host", default="127.0.0.1", help="address to listen on (default: 127.0.0.1, this machine only)")
    parser.add_argument("--port", type=int, default=8766, help="port to listen on (default: 8766). 0 takes a free port")
    parser.add_argument("--open", action="store_true", help="open the page in the browser")
    args = parser.parse_args(argv)
    try:
        http = server(args.home, args.host, args.port)
    except OSError as error:
        print(f"ERROR: cannot listen on {args.host} port {args.port}: {error}. Give another port with --port.",
              file=sys.stderr)
        return 1
    address = f"http://{args.host}:{http.server_address[1]}/"
    print(f"Workflow runs of {runs_folder(args.home).expanduser().resolve()}: {address} (Ctrl+C stops it)", flush=True)
    if args.open:
        webbrowser.open(address)
    try:
        http.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        http.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
