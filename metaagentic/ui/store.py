"""Where the designer keeps its workflows on disk."""
from __future__ import annotations

import json
from pathlib import Path

from ..workflow import Workflow
from ..workflow_names import FOLDER_SEPARATOR, is_valid_workflow_name

SIDECAR_FOLDER_NAME = ".ui"
WORKFLOW_FILE_PATTERN = "*.json"


class ApiError(Exception):
    """An error answered to the browser, with its HTTP status code."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


class Store:
    """The workflows of a directory and of its folders (one level, shown as a tree). The
    workflow `name` is the file `<directory>/<name>.json`, `folder/name` the file
    `<directory>/<folder>/<name>.json` (`workflow_names.py`). What only the designer needs
    (the positions of the nodes in the graph and the chat) is kept apart, in the "sidecar"
    file `.ui/<name>.json` of the folder holding the workflow file."""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / SIDECAR_FOLDER_NAME).mkdir(exist_ok=True)

    def workflow_file(self, name: str) -> Path:
        if not is_valid_workflow_name(name):
            raise ApiError(f"invalid workflow name {name!r}")
        return self.root / f"{name}.json"

    def sidecar_file(self, name: str) -> Path:
        workflow_file = self.workflow_file(name)
        return workflow_file.parent / SIDECAR_FOLDER_NAME / workflow_file.name

    def names(self) -> list[str]:
        """The names of the workflows: those of the directory, then those of each folder
        (by folder name), each group the most recently changed first."""
        names = _workflow_stems(self.root)
        for folder in sorted(self.root.iterdir()):
            if folder.is_dir() and is_valid_workflow_name(folder.name):
                names += [folder.name + FOLDER_SEPARATOR + stem
                          for stem in _workflow_stems(folder)]
        return names

    def load(self, name: str) -> Workflow:
        workflow_file = self.workflow_file(name)
        if not workflow_file.exists():
            raise ApiError(f"unknown workflow {name!r}", 404)
        return Workflow.load(workflow_file)

    def save(self, name: str, workflow: Workflow) -> None:
        workflow_file = self.workflow_file(name)
        workflow_file.parent.mkdir(exist_ok=True)
        workflow.save(workflow_file)

    def create(self, name: str) -> None:
        """Creates the smallest workflow: an initial step leading to a final step."""
        if self.workflow_file(name).exists():
            raise ApiError(f"workflow {name!r} already exists", 409)
        name_without_folder = name.split(FOLDER_SEPARATOR)[-1]
        smallest_workflow = Workflow.from_dict({
            "name": name_without_folder,
            "steps": [{"kind": "initial", "id": "start", "transitions": ["next"]},
                      {"kind": "final", "id": "end"}],
            "transitions": {"start": {"next": "end"}}})
        self.save(name, smallest_workflow)

    def delete(self, name: str) -> None:
        # Called for its check: an unknown workflow raises an error.
        self.load(name)
        self.workflow_file(name).unlink()
        self.sidecar_file(name).unlink(missing_ok=True)

    def load_sidecar(self, name: str) -> dict:
        """`{"positions": {step id: position}, "chat": [messages]}` of a workflow (both
        empty when it has no sidecar file yet)."""
        try:
            sidecar = json.loads(self.sidecar_file(name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            sidecar = {}
        return {"positions": sidecar.get("positions", {}), "chat": sidecar.get("chat", [])}

    def save_sidecar(self, name: str, sidecar: dict) -> None:
        sidecar_json = json.dumps(sidecar, ensure_ascii=False)
        sidecar_file = self.sidecar_file(name)
        sidecar_file.parent.mkdir(parents=True, exist_ok=True)
        sidecar_file.write_text(sidecar_json, encoding="utf-8")


def _workflow_stems(folder: Path) -> list[str]:
    """The names of the workflow files of `folder`, the most recently changed first. Other
    JSON files (settings, data...) are left out, so a folder of a project can be listed."""
    workflow_files = [file for file in folder.glob(WORKFLOW_FILE_PATTERN)
                      if is_valid_workflow_name(file.stem) and _looks_like_workflow(file)]
    workflow_files.sort(key=_time_of_last_change, reverse=True)
    return [workflow_file.stem for workflow_file in workflow_files]


def _looks_like_workflow(file: Path) -> bool:
    """A JSON object with `steps`. A broken workflow file still passes, so that the designer
    shows its error when it is opened."""
    try:
        content = json.loads(file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(content, dict) and "steps" in content


def _time_of_last_change(file: Path) -> float:
    return file.stat().st_mtime
