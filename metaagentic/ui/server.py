"""Web server of the designer: the JSON API (`app.py`) and the files of the front end."""
from __future__ import annotations

import argparse
import json
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

from ..ai_tools.mcp_server import start_http
from ..ai_tools.tools import WorkflowTools
from .app import App, FileContent
from .operations import apply_op
from .store import ApiError, Store

__all__ = ["ApiError", "App", "Store", "apply_op", "main", "make_handler"]

STATIC = Path(__file__).parent / "static"
CONTENT_TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}
JSON_CONTENT_TYPE = "application/json"
DEFAULT_PORT = 8765


def make_handler(app: App):
    """The class answering the HTTP requests with `app`."""

    class Handler(BaseHTTPRequestHandler):
        def send_content(self, status: int, content: bytes, content_type: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def answer_api_request(self, method: str) -> None:
            body_length = int(self.headers.get("Content-Length") or 0)
            try:
                body = json.loads(self.rfile.read(body_length) or b"{}")
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return self.send_content(400, b'{"error": "invalid JSON body"}',
                                         JSON_CONTENT_TYPE)
            status, answer = app.handle(method, self.path, body)
            if isinstance(answer, FileContent):
                return self.send_content(status, answer.content, answer.content_type)
            answer_json = json.dumps(answer, ensure_ascii=False)
            self.send_content(status, answer_json.encode(), JSON_CONTENT_TYPE)

        def send_static_file(self, url_path: str) -> None:
            """Sends a file of the front end (`index.html` for the root address). A path
            leaving the `static` folder is answered as not found."""
            file = (STATIC / (url_path.lstrip("/") or "index.html")).resolve()
            is_inside_static_folder = STATIC.resolve() in file.parents
            if not is_inside_static_folder or not file.is_file():
                return self.send_content(404, b"not found", "text/plain")
            content_type = CONTENT_TYPES.get(file.suffix, "application/octet-stream")
            self.send_content(200, file.read_bytes(), content_type)

        def do_GET(self):
            url_path = urlparse(self.path).path
            if url_path.startswith("/api/"):
                return self.answer_api_request("GET")
            self.send_static_file(url_path)

        def do_POST(self):
            self.answer_api_request("POST")

        def do_PUT(self):
            self.answer_api_request("PUT")

        def do_DELETE(self):
            self.answer_api_request("DELETE")

        def log_message(self, *arguments):
            """Prints nothing: requests are not logged on the terminal."""

    return Handler


def _do_nothing() -> None:
    pass


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="MetaAgentic designer UI.")
    parser.add_argument("directory", nargs="?", default="workflows",
                        help="directory holding the workflow JSON files (default: workflows)")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--mcp-port", type=int, default=None,
                        help="port of the ai_tools MCP server started with the UI "
                             "(default: --port + 1; 0: do not start it)")
    parser.add_argument("--no-browser", action="store_true")
    arguments = parser.parse_args(argv)

    store = Store(arguments.directory)
    mcp_port = arguments.port + 1 if arguments.mcp_port is None else arguments.mcp_port
    mcp_url = None
    stop_mcp_server = _do_nothing
    # Kept by the app, which moves them to the folder of workflows the designer opens.
    mcp_tools = WorkflowTools(directory=store.root)
    if mcp_port:
        mcp_url, stop_mcp_server = start_http(store.root, mcp_port, workflow_tools=mcp_tools)
        print(f"ai_tools MCP server on {mcp_url}")

    app = App(store, mcp_url=mcp_url, mcp_tools=mcp_tools)
    web_server = ThreadingHTTPServer(("127.0.0.1", arguments.port), make_handler(app))
    url = f"http://127.0.0.1:{arguments.port}"
    print(f"MetaAgentic UI on {url} (workflows: {arguments.directory})")
    if not arguments.no_browser:
        webbrowser.open(url)
    try:
        web_server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop_mcp_server()
    return 0
