"""The JSON API of the designer: what the browser asks, and what it is answered."""
from __future__ import annotations

import mimetypes
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, unquote, urlparse

from .. import ask_designer, runs, worktrees
from ..ai_tools.tools import WorkflowTools
from ..clients import available_clients, client_class, create_client
from ..steps import StepError, available_steps
from ..steps.script import INTERPRETER_COMMANDS
from ..workflow import Workflow, WorkflowError, descend, move_step
from .chat import chat
from .launcher import RunLauncher
from .operations import apply_op
from .references import all_references
from .scxml import to_scxml
from .store import ApiError, Store

OK = {"ok": True}
CHAT_HARNESS_OPTIONS = ("client", "model", "effort")
EMPTY_DEFINITION = {"steps": [], "transitions": {}}
ANY_FILE = "application/octet-stream"


@dataclass
class FileContent:
    """An answer of the API that is a file rather than JSON (a file shown with a question)."""
    content: bytes
    content_type: str


class App:
    """Answers the requests of the API. `handle` receives each request and returns
    (HTTP status code, data to send back as JSON)."""

    def __init__(self, store: Store, chat_fn: Callable = chat, mcp_url: str | None = None,
                 launcher: RunLauncher | None = None, mcp_tools: WorkflowTools | None = None):
        """`chat_fn`: the function answering a chat message (`chat.chat`).
        `mcp_url`: the address of the ai_tools MCP server serving the directory of the
        store (see `server.main`). Without it, the chat lets the harness launch its own
        server. `mcp_tools`: the tools that server exposes, moved to the folder the
        designer opens (`open_folder`). `launcher`: starts the runs asked by the
        "Exécuter" button."""
        self.store = store
        self.chat_fn = chat_fn
        self.mcp_url = mcp_url
        self.mcp_tools = mcp_tools
        self.launcher = launcher or RunLauncher()
        self._listed_models_by_client: dict[str, list[str]] = {}

    # ---- Clients

    def client_info(self, name: str) -> dict:
        """What the designer offers for the client `name` (in the chat and in agentic
        steps): its models, its effort levels and its permission flags
        (`client_options.flags`) with the arguments each one stands for."""
        client = client_class(name)
        arguments_by_flag = getattr(client, "FLAGS", {})
        return {
            "name": name,
            "models": list(client.models),
            "efforts": list(client.effort_levels),
            "effort_requires_model": client.effort_requires_model,
            "mcp": getattr(client, "supports_mcp", True),
            "flags": {flag: list(arguments) for flag, arguments in arguments_by_flag.items()},
        }

    def models(self, name: str) -> list[str]:
        """The models the harness of the client `name` lists itself. Listing may run its
        command-line program, so the answer is kept for the next calls."""
        if name not in self._listed_models_by_client:
            self._listed_models_by_client[name] = create_client(name).list_models()
        return self._listed_models_by_client[name]

    def model_choices(self, name: str) -> dict:
        """The models the chat offers and, under `efforts`, the efforts each model accepts
        (a model missing from `efforts` takes the efforts of the client).

        When the harness lists one name per effort of a model, the chat offers the model
        once instead of each of those names."""
        listed_models = self.models(name)
        client = client_class(name)
        names_holding_an_effort = set()
        for names_by_effort in client.effort_variants(listed_models).values():
            names_holding_an_effort.update(names_by_effort.values())
        efforts_by_model = client.model_efforts(listed_models)
        offered_models = list(efforts_by_model)
        for model in listed_models:
            if model not in names_holding_an_effort and model not in efforts_by_model:
                offered_models.append(model)
        return {"models": offered_models, "efforts": efforts_by_model}

    # ---- The folder of workflows shown

    def workflows(self) -> dict:
        """The workflows of the folder the designer shows, and that folder (absolute)."""
        return {"workflows": self.store.names(), "folder": str(self.store.root.resolve())}

    def open_folder(self, path: str) -> dict:
        """Shows the workflows of another folder (`path`: absolute, `~/...`, or relative
        to the designer's cwd) instead of those of the current one; returns them as
        `workflows` does. The chat's MCP server then edits the workflows of that folder."""
        if not str(path or "").strip():
            raise ApiError("give the folder to open")
        folder = Path(os.path.expanduser(str(path).strip())).resolve()
        if not folder.is_dir():
            raise ApiError(f"no folder {str(folder)!r}", 404)
        self.store = Store(folder)
        if self.mcp_tools is not None:
            self.mcp_tools.directory = folder
        return self.workflows()

    # ---- States sent to the browser

    def state(self, name: str, workflow: Workflow | None = None) -> dict:
        """Everything the designer shows for the workflow `name` (loaded if not given)."""
        workflow = workflow or self.store.load(name)
        workflow_data = workflow.to_dict()
        state = {"name": name, "workflow": workflow_data, "scxml": to_scxml(workflow),
                 "references": all_references(workflow_data)}
        state.update(self.store.load_sidecar(name))
        return state

    def run_state(self, run_id: str, since: int = 0) -> dict:
        """A run followed live (`runs.py`): the summary of the run (`run`), its `events`
        written after the position `since` of its events file, and `next`, the position to
        ask from next time, the `questions` of its scripts waiting for an answer, and
        whether this designer can stop it (`can_stop`: it launched it).

        The first time (`since` is 0), the answer also holds the `workflow` as it was when
        the run started and its `input`."""
        info = self._load_run(run_id)
        events, next_position = runs.read_events(info, since)
        is_running = info["status"] == runs.RUNNING
        state = {"run": runs.summary(info), "events": events, "next": next_position,
                 "questions": ask_designer.pending_questions(info["log"]) if is_running else [],
                 "can_stop": is_running and self.launcher.can_stop(run_id)}
        if not is_running:
            state["run"]["result"] = info.get("result")
        if not since:
            state["workflow"] = info.get("definition") or EMPTY_DEFINITION
            state["input"] = info.get("input")
        return state

    # ---- Requests

    def handle(self, method: str, path: str, body: dict) -> tuple[int, object]:
        """Answers one request: returns (HTTP status code, data). `path` may end with a
        query (`?since=N`), whose values are added to `body`."""
        url = urlparse(path)
        query_values = {name: values[-1] for name, values in parse_qs(url.query).items()}
        # Each part is decoded after the split: a workflow name holds `/` (`folder/name`),
        # written `%2F` by the browser.
        path_parts = [unquote(part) for part in url.path.split("/") if part]
        request_values = dict(query_values)
        request_values.update(body)
        try:
            return 200, self._route(method, path_parts, request_values)
        except ApiError as error:
            return error.status, {"error": str(error)}
        except KeyError as error:
            # The text of a KeyError is only the missing key: its type is added.
            return 400, {"error": f"{type(error).__name__}: {error}"}
        except (WorkflowError, StepError, TypeError, ValueError) as error:
            return 400, {"error": str(error)}
        except Exception as error:
            # For instance a harness that failed.
            return 500, {"error": str(error)}

    def _route(self, method: str, path_parts: list[str], body: dict):
        """Finds what the request asks for from its path, `/api/...`."""
        if path_parts[:1] != ["api"]:
            raise ApiError("not found", 404)
        path_parts = path_parts[1:]
        if path_parts == ["meta"]:
            return self._meta()
        if len(path_parts) == 3 and path_parts[0] == "clients" and path_parts[2] == "models":
            return self.model_choices(path_parts[1])
        if path_parts == ["runs"]:
            if method == "POST":
                return self._start_run(body)
            return {"runs": runs.list_runs()}
        if len(path_parts) >= 2 and path_parts[0] == "runs":
            return self._route_run(method, path_parts[1], path_parts[2:], body)
        if path_parts == ["directories"]:
            return list_directories(body.get("path") or os.getcwd())
        if path_parts == ["worktrees"]:
            return list_worktrees_of(body.get("path") or os.getcwd())
        if path_parts == ["folder"] and method == "POST":
            return self.open_folder(body.get("path", ""))
        if path_parts == ["workflows"]:
            if method == "POST":
                self.store.create(body.get("name", ""))
                return self.state(body["name"])
            return self.workflows()
        if len(path_parts) >= 2 and path_parts[0] == "workflows":
            return self._route_workflow(method, path_parts[1], path_parts[2:], body)
        raise ApiError("not found", 404)

    def _meta(self) -> dict:
        """What the designer needs to know once: step kinds, script languages, clients, MCP server."""
        client_names = available_clients()
        return {"steps": available_steps(), "script_languages": sorted(INTERPRETER_COMMANDS),
                "clients": client_names,
                "chat_clients": [self.client_info(name) for name in client_names],
                "mcp_url": self.mcp_url, "directory": os.getcwd(),
                "workflows_folder": str(self.store.root.resolve())}

    # ---- Runs launched and followed by the designer

    def _load_run(self, run_id: str) -> dict:
        info = runs.load(run_id)
        if info is None:
            raise ApiError(f"unknown run {run_id!r}", 404)
        return info

    def _start_run(self, body: dict) -> dict:
        """Runs the workflow `body["workflow"]` (a name of the store) with the `input`
        (text: a JSON object, or plain text), `client` (forced), `directory` and
        `worktree` of `body`; returns the id of the run."""
        workflow_file = self.store.workflow_file(body["workflow"])
        # Called for its check: an invalid workflow is refused before starting a process.
        self.store.load(body["workflow"])
        run_id = self.launcher.start(workflow_file, str(body.get("input") or ""),
                                     body.get("client") or None,
                                     body.get("directory") or None,
                                     body.get("worktree") or None)
        return {"id": run_id}

    def _route_run(self, method: str, run_id: str, rest_of_path: list[str], body: dict):
        """`/api/runs/<id>`: DELETE removes the run from the list, GET gives its state;
        `.../stop` stops it, `.../resume` starts a run resuming it (it failed or was
        stopped; gives the new run's `id`), `.../answer` answers one of its questions and
        `.../questions/<question>/files/<n>` sends a file shown with a question."""
        if rest_of_path == ["stop"] and method == "POST":
            self.launcher.stop(run_id)
            return OK
        if rest_of_path == ["resume"] and method == "POST":
            return {"id": self.launcher.resume(run_id)}
        if rest_of_path == ["answer"] and method == "POST":
            info = self._load_run(run_id)
            ask_designer.answer_question(info["log"], str(body["question"]),
                                         str(body.get("text") or ""), body.get("files") or [],
                                         body.get("answers") or [], bool(body.get("stopped")))
            return OK
        if (len(rest_of_path) == 4 and rest_of_path[0] == "questions"
                and rest_of_path[2] == "files"):
            return self._question_file(run_id, rest_of_path[1], rest_of_path[3])
        if rest_of_path:
            raise ApiError("not found", 404)
        if method == "DELETE":
            self._load_run(run_id)
            runs.forget(run_id)
            return OK
        return self.run_state(run_id, int(body.get("since") or 0))

    def _question_file(self, run_id: str, question_id: str, file_number: str) -> FileContent:
        """The file number `file_number` shown with a question (an image previewed in the
        window...). Only the files the script gave with the question can be read."""
        question = ask_designer.load_question(self._load_run(run_id)["log"], question_id)
        shown_files = question.get("files", []) if question else []
        if not file_number.isdigit() or int(file_number) >= len(shown_files):
            raise ApiError("not found", 404)
        path = shown_files[int(file_number)]
        try:
            with open(path, "rb") as shown_file:
                content = shown_file.read()
        except OSError as error:
            raise ApiError(f"cannot read {path}: {error.strerror or error}", 404)
        return FileContent(content, mimetypes.guess_type(path)[0] or ANY_FILE)

    def _route_workflow(self, method: str, name: str, rest_of_path: list[str], body: dict):
        """`/api/workflows/<name>` and what follows it."""
        if not rest_of_path:
            if method == "DELETE":
                self.store.delete(name)
                return OK
            return self.state(name)
        if rest_of_path == ["ops"] and method == "POST":
            if body.get("op") == "move_step":
                return self._move_step(name, body)
            return self._apply_operations(name, body)
        if rest_of_path == ["positions"] and method == "PUT":
            sidecar = self.store.load_sidecar(name)
            sidecar["positions"] = body["positions"]
            self.store.save_sidecar(name, sidecar)
            return OK
        if rest_of_path == ["chat"] and method == "POST":
            return self._chat(name, body)
        if rest_of_path == ["chat"] and method == "DELETE":
            sidecar = self.store.load_sidecar(name)
            sidecar["chat"] = []
            self.store.save_sidecar(name, sidecar)
            return self.state(name)
        raise ApiError("not found", 404)

    def _move_step(self, name: str, body: dict) -> dict:
        workflow = self.store.load(name)
        move_step(workflow, body.get("path") or [], body.get("dest") or [], body["step"],
                  body.get("new_id"))
        self.store.save(name, workflow)
        return self.state(name, workflow)

    def _apply_operations(self, name: str, body: dict) -> dict:
        """Applies the editing operations of `body` (one operation, or several under
        `ops`) to the box selected by `path`, then saves the workflow."""
        workflow = self.store.load(name)
        sidecar = self.store.load_sidecar(name)
        box_path = body.get("path") or []
        edited_workflow = descend(workflow, box_path)
        # Positions are kept by prefixed step id: `box/inner/step`.
        position_prefix = "".join(f"{box_id}/" for box_id in box_path)
        positions = sidecar["positions"]
        operations = body["ops"] if "ops" in body else [body]
        for operation in operations:
            apply_op(edited_workflow, operation)
            if operation.get("op") == "rename_step":
                old_position_key = position_prefix + operation["step"]
                if old_position_key in positions:
                    new_position_key = position_prefix + operation["new_id"]
                    positions[new_position_key] = positions.pop(old_position_key)
        self.store.save(name, workflow)
        self.store.save_sidecar(name, sidecar)
        return self.state(name, workflow)

    def _chat(self, name: str, body: dict) -> dict:
        """Sends a message of the user to the chat agent and keeps the conversation."""
        # Called for its check: an unknown workflow raises an error.
        self.store.load(name)
        sidecar = self.store.load_sidecar(name)
        message = body["message"]
        harness_options = {option: body[option] for option in CHAT_HARNESS_OPTIONS
                           if body.get(option)}
        tools_used = []

        def on_tool_call(tool_call):
            tools_used.append(tool_call.to_dict())
            print(f"[chat {name}] tool: {tool_call}", flush=True)

        reply = self.chat_fn(self.store.workflow_file(name), sidecar["chat"], message,
                             mcp_url=self.mcp_url, workflow_name=name,
                             on_tool_call=on_tool_call,
                             **harness_options)
        sidecar["chat"] += [
            {"role": "user", "content": message},
            {"role": "assistant", "content": reply, "tools": tools_used}]
        self.store.save_sidecar(name, sidecar)
        # The workflow is loaded again: the agent edited its file through its tools.
        return self.state(name)


def list_directories(path: str) -> dict:
    """The folders of the folder `path` (hidden ones left out), to pick the directory a run
    works in: `{"path": absolute path, "parent": its parent folder,
    "directories": [{"name", "path"}]}`."""
    absolute_path = os.path.abspath(os.path.expanduser(path))
    try:
        entries = list(os.scandir(absolute_path))
    except OSError as error:
        raise ApiError(f"cannot read the folder {absolute_path!r}: {error.strerror or error}")
    directory_names = sorted((entry.name for entry in entries
                              if _is_visible_directory(entry)), key=str.lower)
    directories = [{"name": name, "path": os.path.join(absolute_path, name)}
                   for name in directory_names]
    return {"path": absolute_path, "parent": os.path.dirname(absolute_path),
            "directories": directories}


def list_worktrees_of(path: str) -> dict:
    """The git worktrees of the repository holding the folder `path`, to pick the one a
    run works in: `{"worktrees": [{"path", "branch", "head", "main"}], "error"}`; outside a
    git repository, no worktrees and the reason in `error` (not an API error: the dialog
    then simply offers none)."""
    absolute_path = os.path.abspath(os.path.expanduser(path))
    try:
        found_worktrees = worktrees.list_worktrees(absolute_path)
    except worktrees.WorktreeError as error:
        return {"worktrees": [], "error": str(error)}
    return {"worktrees": [worktree.to_dict() for worktree in found_worktrees], "error": ""}


def _is_visible_directory(entry: os.DirEntry) -> bool:
    try:
        return entry.is_dir() and not entry.name.startswith(".")
    except OSError:
        return False
