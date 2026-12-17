"""Step running an Agent."""
from __future__ import annotations

import json

from ..agent import Agent
from ..clients import create_client
from ..schema import extract_json
from .base import OUTPUT_KEY, Data, Step, StepError
from .registry import register_step
from . import template


@register_step
class AgenticStep(Step):
    """Runs an Agent. `prompt` may reference outputs (`{{plan}}`, `{{review.score}}`,
    `{{input.x}}`, `{{previous}}`, see `template.py`); without any reference, the input is
    appended as JSON.

    Files attached to the referenced outputs (`ask_user` answers: their paths are listed in
    the rendered prompt) are given to the client too, so the harness may read them even
    outside its working directory (`template.referenced_files`).

    The output is the agent's JSON object when it returns one (e.g. with `json_schema`),
    otherwise `{"output": <text>}`.
    """
    kind = "agentic"

    def __init__(self, id: str, agent: Agent, prompt: str = ""):
        super().__init__(id)
        self.agent = agent
        self.prompt = prompt
        #: How to rebuild the client from JSON (set by `from_dict`); needed to save.
        self.client_name: str | None = None
        self.client_options: dict = {}

    def options(self) -> dict:
        if self.client_name is None:
            raise StepError(f"agentic step {self.id!r}: built in code, client is unknown "
                            f"so it cannot be saved")
        a = self.agent
        out = {"client": self.client_name, "system_prompt": a.system_prompt,
               "prompt": self.prompt}
        if self.client_options:
            out["client_options"] = self.client_options
        for key in ("model", "effort", "json_schema"):
            if getattr(a, key) is not None:
                out[key] = getattr(a, key)
        return out

    def references(self) -> set[str]:
        return template.references(self.prompt)

    def rename_reference(self, old: str, new: str) -> None:
        self.prompt = template.rename(self.prompt, old, new)

    def run(self, input: Data, context: dict | None = None) -> Data:
        try:
            prompt, used = template.render(self.prompt, context or template.default_context(input))
        except StepError as e:
            raise StepError(f"agentic step {self.id!r}: {e}") from e
        files = template.referenced_files(self.prompt, context or template.default_context(input))
        if not used:
            payload = json.dumps(input, indent=2, ensure_ascii=False)
            prompt = f"{prompt}\n\n{payload}" if prompt else payload
            files = template.attached_files(input)
        answer = self.agent.run(prompt, files=files)
        if self.agent.json_schema is not None:
            try:
                parsed = extract_json(answer)
            except ValueError:
                parsed = None
            if isinstance(parsed, dict):
                return parsed
        return {OUTPUT_KEY: answer}

    @classmethod
    def from_dict(cls, data: dict) -> "AgenticStep":
        """JSON: id, client (name), prompt, system_prompt, model, effort, json_schema,
        client_options (kwargs for the client). The agent is named after the step id."""
        data = dict(data)
        try:
            id = data.pop("id")
            client_name = data.pop("client")
            client_options = data.pop("client_options", {})
            client = create_client(client_name, **client_options)
            agent = Agent(id, data.pop("system_prompt", ""), client,
                          model=data.pop("model", None), effort=data.pop("effort", None),
                          json_schema=data.pop("json_schema", None))
            step = cls(id, agent, data.pop("prompt", ""))
            step.client_name, step.client_options = client_name, client_options
        except (KeyError, TypeError, ValueError) as e:
            raise StepError(f"agentic step {data.get('id')!r}: {e!r}") from e
        if data:
            raise StepError(f"agentic step {id!r}: unknown fields {sorted(data)}")
        return step
