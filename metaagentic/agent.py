"""Agent: a named persona (system prompt) bound to a Client."""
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
        """Run the client with this agent's system prompt, model and effort; `files`: paths
        of files the prompt names, that the harness must be able to read."""
        return self.client.run(prompt, self.system_prompt,
                               model=self.model, effort=self.effort,
                               json_schema=self.json_schema, files=files)
