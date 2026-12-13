"""Step running an Agent."""
from __future__ import annotations

import json

from ..agent import Agent
from ..clients import create_client
from ..schema import extract_json
from .base import OUTPUT_KEY, Data, Step, StepError
from .registry import register_step



@register_step
class AgenticStep(Step):
    """Runs an Agent. `prompt` may contain `{key}` placeholders filled from the input dict
    (non-string values are JSON-encoded); without any, the input is appended as JSON.

    The output is the agent's JSON object when it returns one (e.g. with `json_schema`),
    otherwise `{"output": <text>}`.
    """
    kind = "agentic"

    def __init__(self, id: str, agent: Agent, prompt: str = ""):
        super().__init__(id)
        self.agent = agent
        self.prompt = prompt

    def run(self, input: Data) -> Data:
        prompt, used = self.prompt, False
        for key, value in input.items():
            placeholder = "{" + key + "}"
            if placeholder in prompt:
                used = True
                prompt = prompt.replace(
                    placeholder, value if isinstance(value, str) else json.dumps(value))
        if not used:
            payload = json.dumps(input, indent=2, ensure_ascii=False)
            prompt = f"{prompt}\n\n{payload}" if prompt else payload
        answer = self.agent.run(prompt)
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
        client_options (kwargs for the client), name (agent name, defaults to id)."""
        data = dict(data)
        try:
            id = data.pop("id")
            client = create_client(data.pop("client"), **data.pop("client_options", {}))
            agent = Agent(data.pop("name", id), data.pop("system_prompt", ""), client,
                          model=data.pop("model", None), effort=data.pop("effort", None),
                          json_schema=data.pop("json_schema", None))
            step = cls(id, agent, data.pop("prompt", ""))
        except (KeyError, TypeError, ValueError) as e:
            raise StepError(f"agentic step {data.get('id')!r}: {e!r}") from e
        if data:
            raise StepError(f"agentic step {id!r}: unknown fields {sorted(data)}")
        return step
