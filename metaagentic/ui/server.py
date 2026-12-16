"""HTTP server of the UI: JSON API over a workflows directory + static React front end."""
from __future__ import annotations

import argparse
import json
import re
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlparse

from .. import runs
from ..clients import available_clients, client_class, create_client
from ..steps import StepError, available_steps, create_step
from ..workflow import Workflow, WorkflowError, descend, move_step
from ..ai_tools.mcp_server import start_http
from .chat import chat
from .references import all_references
from .scxml import to_scxml

STATIC = Path(__file__).parent / "static"
NAME_RE = re.compile(r"^[A-Za-z0-9_.-]+$")
TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class Store:
    """Workflows are `<dir>/<name>.json`; positions and chat live in `<dir>/.ui/<name>.json`."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / ".ui").mkdir(exist_ok=True)

    def _path(self, name: str) -> Path:
        if not NAME_RE.match(name) or name.startswith("."):
            raise ApiError(f"invalid workflow name {name!r}")
        return self.root / f"{name}.json"

    def _side(self, name: str) -> Path:
        self._path(name)
        return self.root / ".ui" / f"{name}.json"

    def names(self) -> list[str]:
        files = sorted(self.root.glob("*.json"), key=lambda p: -p.stat().st_mtime)
        return [p.stem for p in files]

    def load(self, name: str) -> Workflow:
        path = self._path(name)
        if not path.exists():
            raise ApiError(f"unknown workflow {name!r}", 404)
        return Workflow.load(path)

    def save(self, name: str, workflow: Workflow) -> None:
        workflow.save(self._path(name))

    def create(self, name: str) -> None:
        if self._path(name).exists():
            raise ApiError(f"workflow {name!r} already exists", 409)
        self.save(name, Workflow.from_dict({
            "name": name,
            "steps": [{"kind": "initial", "id": "start", "transitions": ["next"]},
                      {"kind": "final", "id": "end"}],
            "transitions": {"start": {"next": "end"}}}))

    def delete(self, name: str) -> None:
        self.load(name)
        self._path(name).unlink()
        self._side(name).unlink(missing_ok=True)

    def side(self, name: str) -> dict:
        try:
            data = json.loads(self._side(name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        return {"positions": data.get("positions", {}), "chat": data.get("chat", [])}

    def save_side(self, name: str, side: dict) -> None:
        self._side(name).write_text(json.dumps(side, ensure_ascii=False), encoding="utf-8")


def apply_op(wf: Workflow, op: dict) -> None:
    """Editing operations of the graph (one per `Workflow` mutation method)."""
    kind = op.get("op")
    if kind == "add_step":
        step = create_step(op["step"])
        wf.add_step(step, op.get("wiring") or {})
    elif kind == "remove_step":
        wf.remove_step(op["step"])
    elif kind == "update_step":
        wf.update_step(op["step"], op["fields"])
    elif kind == "rename_step":
        wf.rename_step(op["step"], op["new_id"])
    elif kind == "change_step_kind":
        wf.change_step_kind(op["step"], op["kind"], op.get("fields"))
    elif kind == "add_transition":
        wf.add_transition(op["step"], op["label"], op["target"])
    elif kind == "remove_transition":
        wf.remove_transition(op["step"], op["label"])
    elif kind == "retarget_transition":
        wf.retarget_transition(op["step"], op["label"], op["target"])
    elif kind == "set_condition":
        wf.set_condition(op["step"], op["label"], op.get("condition"))
    elif kind == "set_properties":
        wf.name = op.get("name", wf.name)
        wf.max_steps = int(op.get("max_steps", wf.max_steps))
    else:
        raise ApiError(f"unknown operation {kind!r}")


class App:
    def __init__(self, store: Store, chat_fn: Callable = chat, mcp_url: str | None = None):
        """`mcp_url`: the ai_tools MCP server serving the store's directory (see `main`);
        without it, the chat lets the harness launch its own stdio server."""
        self.store, self.chat_fn, self.mcp_url = store, chat_fn, mcp_url
        self._models: dict[str, list[str]] = {}

    def client_info(self, name: str) -> dict:
        """What the designer offers for the client `name` (chat picker, agentic steps):
        models, effort levels and permission flags (`client_options.flags`) with their args."""
        cls = client_class(name)
        return {"name": name, "models": list(cls.models), "efforts": list(cls.effort_levels),
                "effort_requires_model": cls.effort_requires_model,
                "mcp": getattr(cls, "supports_mcp", True),
                "flags": {f: list(args) for f, args in getattr(cls, "FLAGS", {}).items()}}

    def models(self, name: str) -> list[str]:
        """Models the harness lists itself (may run its CLI), cached per client."""
        if name not in self._models:
            self._models[name] = create_client(name).list_models()
        return self._models[name]

    def model_choices(self, name: str) -> dict:
        """Models offered by the chat's picker and, per model, the efforts it accepts
        (`efforts`; a model missing from it takes the client's `efforts`). When the harness
        lists one variant per effort, the picker offers the base model instead of the variants."""
        listed, cls = self.models(name), client_class(name)
        variants = {v for names in cls.effort_variants(listed).values() for v in names.values()}
        efforts = cls.model_efforts(listed)
        models = [*efforts, *[m for m in listed if m not in variants and m not in efforts]]
        return {"models": models, "efforts": efforts}

    def state(self, name: str, wf: Workflow | None = None) -> dict:
        wf = wf or self.store.load(name)
        data = wf.to_dict()
        return {"name": name, "workflow": data, "scxml": to_scxml(wf),
                "references": all_references(data), **self.store.side(name)}

    def run_state(self, run_id: str, since: int = 0) -> dict:
        """A run followed live (`runs.py`): its `run` info and its `events` after byte offset
        `since`, with `next`, the offset to ask from next. From offset 0 it also gives the
        workflow as it was when the run started (`workflow`, `references`) and the node
        positions of the designer's file of the same name, if it is this workflow."""
        info = runs.load(run_id)
        if info is None:
            raise ApiError(f"unknown run {run_id!r}", 404)
        events, offset = runs.read_events(info, since)
        state = {"run": runs.summary(info), "events": events, "next": offset}
        if info["status"] != runs.RUNNING:
            state["run"]["result"] = info.get("result")
        if not since:
            definition = info.get("definition") or {"steps": [], "transitions": {}}
            state.update(workflow=definition, input=info.get("input"), positions={})
            name = Path(info.get("workflow", "")).stem
            if NAME_RE.match(name) and Path(info["workflow"]).resolve() == \
                    self.store._path(name).resolve():
                state["positions"] = self.store.side(name)["positions"]
        return state

    def handle(self, method: str, path: str, body: dict) -> tuple[int, object]:
        """`path` may hold a query string (`?since=N`), given to the route in `body`."""
        url = urlparse(path)
        query = {k: v[-1] for k, v in parse_qs(url.query).items()}
        parts = [p for p in url.path.split("/") if p]
        try:
            return 200, self._route(method, parts, {**query, **body})
        except ApiError as e:
            return e.status, {"error": str(e)}
        except (WorkflowError, StepError, KeyError, TypeError, ValueError) as e:
            return 400, {"error": f"{type(e).__name__}: {e}" if isinstance(e, KeyError) else str(e)}
        except Exception as e:  # harness failures, etc.
            return 500, {"error": str(e)}

    def _route(self, method: str, parts: list[str], body: dict):
        s = self.store
        if parts[:1] != ["api"]:
            raise ApiError("not found", 404)
        parts = parts[1:]
        if parts == ["meta"]:
            return {"steps": available_steps(), "clients": available_clients(),
                    "chat_clients": [self.client_info(c) for c in available_clients()],
                    "mcp_url": self.mcp_url}
        if len(parts) == 3 and parts[0] == "clients" and parts[2] == "models":
            return self.model_choices(parts[1])
        if parts == ["runs"]:
            return {"runs": runs.list_runs()}
        if len(parts) == 2 and parts[0] == "runs":
            if method == "DELETE":
                if runs.load(parts[1]) is None:
                    raise ApiError(f"unknown run {parts[1]!r}", 404)
                runs.forget(parts[1])
                return {"ok": True}
            return self.run_state(parts[1], int(body.get("since") or 0))
        if parts == ["workflows"]:
            if method == "POST":
                s.create(body.get("name", ""))
                return self.state(body["name"])
            return {"workflows": s.names()}
        if len(parts) >= 2 and parts[0] == "workflows":
            name, rest = parts[1], parts[2:]
            if not rest:
                if method == "DELETE":
                    s.delete(name)
                    return {"ok": True}
                return self.state(name)
            if rest == ["ops"] and method == "POST" and body.get("op") == "move_step":
                wf = s.load(name)
                move_step(wf, body.get("path") or [], body.get("dest") or [], body["step"], body.get("new_id"))
                s.save(name, wf)
                return self.state(name, wf)
            if rest == ["ops"] and method == "POST":
                wf = s.load(name)
                side = s.side(name)
                path = body.get("path") or []
                prefix = "".join(f"{p}/" for p in path)
                target = descend(wf, path)
                for op in body["ops"] if "ops" in body else [body]:
                    apply_op(target, op)
                    if op.get("op") == "rename_step" and prefix + op["step"] in side["positions"]:
                        side["positions"][prefix + op["new_id"]] = \
                            side["positions"].pop(prefix + op["step"])
                s.save(name, wf)
                s.save_side(name, side)
                return self.state(name, wf)
            if rest == ["positions"] and method == "PUT":
                side = s.side(name)
                side["positions"] = body["positions"]
                s.save_side(name, side)
                return {"ok": True}
            if rest == ["chat"] and method == "POST":
                s.load(name)
                side = s.side(name)
                message = body["message"]
                options = {k: body[k] for k in ("client", "model", "effort") if body.get(k)}
                tools = []

                def on_tool_call(call):  # tools the agent used, MCP or built into the harness
                    tools.append(call.to_dict())
                    print(f"[chat {name}] tool: {call}", flush=True)
                reply = self.chat_fn(s._path(name), side["chat"], message,
                                     mcp_url=self.mcp_url, on_tool_call=on_tool_call, **options)
                side["chat"] += [{"role": "user", "content": message},
                                 {"role": "assistant", "content": reply, "tools": tools}]
                s.save_side(name, side)
                return self.state(name)  # reloaded: the AI edited the file through its tools
            if rest == ["chat"] and method == "DELETE":
                side = s.side(name)
                side["chat"] = []
                s.save_side(name, side)
                return self.state(name)
        raise ApiError("not found", 404)


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        def _send(self, status: int, payload: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", f"{ctype}; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def _api(self, method: str) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self._send(400, b'{"error": "invalid JSON body"}', "application/json")
            status, payload = app.handle(method, self.path, body)
            self._send(status, json.dumps(payload, ensure_ascii=False).encode(),
                       "application/json")

        def do_GET(self):
            path = urlparse(self.path).path
            if path.startswith("/api/"):
                return self._api("GET")
            file = (STATIC / (path.lstrip("/") or "index.html")).resolve()
            if STATIC.resolve() not in file.parents or not file.is_file():
                return self._send(404, b"not found", "text/plain")
            self._send(200, file.read_bytes(), TYPES.get(file.suffix, "application/octet-stream"))

        def do_POST(self): self._api("POST")
        def do_PUT(self): self._api("PUT")
        def do_DELETE(self): self._api("DELETE")

        def log_message(self, *args): pass

    return Handler


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="MetaAgentic designer UI.")
    parser.add_argument("directory", nargs="?", default="workflows",
                        help="directory holding the workflow JSON files (default: workflows)")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--mcp-port", type=int, default=None,
                        help="port of the ai_tools MCP server started with the UI "
                             "(default: --port + 1; 0: do not start it)")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)
    store = Store(args.directory)
    mcp_port = args.port + 1 if args.mcp_port is None else args.mcp_port
    mcp_url, stop_mcp = None, lambda: None
    if mcp_port:
        try:
            mcp_url, stop_mcp = start_http(store.root, mcp_port)
            print(f"ai_tools MCP server on {mcp_url}")
        except ImportError:
            print("ai_tools MCP server not started: pip install -e .[mcp] (needed by the chat)")
    server = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(App(store, mcp_url=mcp_url)))
    url = f"http://127.0.0.1:{args.port}"
    print(f"MetaAgentic UI on {url} (workflows: {args.directory})")
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_mcp()
    return 0
