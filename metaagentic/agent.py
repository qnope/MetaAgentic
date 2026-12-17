"""Agent: a named persona (a system prompt) bound to a Client."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .clients import Client


@dataclass(frozen=True)
class Agent:
    name: str
    system_prompt: str
    client: Client
    model: str | None = None
    effort: str | None = None
    json_schema: dict | None = None

    def run(self, prompt: str, files: Sequence[str] = ()) -> str:
        """Runs the client with the system prompt, model and effort of the agent and
        returns its answer. `files`: paths of the files the prompt names, which the
        harness must be able to read."""
        return self.client.run(prompt, self.system_prompt,
                               model=self.model, effort=self.effort,
                               json_schema=self.json_schema, files=files)
