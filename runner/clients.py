"""Agent clients: build the command line of an agent for Claude Code or Cursor."""
import sys
from abc import ABC, abstractmethod


def _is_inherit(value):
    return not value or value == "inherit"


class AgentClient(ABC):
    def __init__(self, model, effort, default_model="", default_effort=""):
        self.model = default_model if _is_inherit(model) else model
        self.effort = effort or default_effort
        if self.effort == "minimal":
            self.effort = "low"

    def _model_args(self):
        return [] if _is_inherit(self.model) else ["--model", self.model]

    def prepare_prompt(self, prompt, json_schema=None):
        return prompt

    @abstractmethod
    def build_command(self, tools, max_turns, json_schema=None):
        ...


class ClaudeClient(AgentClient):
    def build_command(self, tools, max_turns, json_schema=None):
        command = ["claude", "-p", *self._model_args()]
        if self.effort:
            command += ["--effort", self.effort]
        kept = [t for t in tools if not t.startswith("run_")]
        if kept:
            command += ["--tools", ",".join(kept)]
        if max_turns:
            command += ["--max-turns", str(max_turns)]
        command += ["--permission-mode", "bypassPermissions", "--output-format", "json"]
        if json_schema:
            command += ["--json-schema", json_schema]
        return command


class CursorClient(AgentClient):
    warned = False

    def build_command(self, tools, max_turns, json_schema=None):
        if self.effort and not CursorClient.warned:
            CursorClient.warned = True
            print("Warning: Cursor does not take an effort; the effort is ignored.", file=sys.stderr)
        return ["cursor-agent", "-p", *self._model_args(), "--output-format", "json"]

    def prepare_prompt(self, prompt, json_schema=None):
        text = prompt + "\n\nEnd your answer with a JSON object on the last line, with the keys event and outputs."
        if json_schema:
            text += " It must follow this JSON schema: " + json_schema
        return text


CLIENTS = {"claude": ClaudeClient, "cursor": CursorClient}


def create_client(name, model, effort, default_model="", default_effort=""):
    if name not in CLIENTS:
        raise ValueError(f"Unknown client '{name}'. Use one of: {', '.join(CLIENTS)}")
    return CLIENTS[name](model, effort, default_model, default_effort)
