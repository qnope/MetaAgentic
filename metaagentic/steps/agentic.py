"""Step running an Agent."""
from __future__ import annotations

from ..agent import Agent
from ..clients import create_client
from .base import Step, StepError
from .registry import register_step



@register_step
class AgenticStep(Step):
    """Runs an Agent. `prompt` may contain `{input}`; otherwise the input is appended."""
    kind = "agentic"

    def __init__(self, id: str, agent: Agent, prompt: str = ""):
        super().__init__(id)
        self.agent = agent
        self.prompt = prompt

    def run(self, input: str) -> str:
        if "{input}" in self.prompt:
            prompt = self.prompt.replace("{input}", input)
        else:
            prompt = f"{self.prompt}\n\n{input}" if self.prompt else input
        return self.agent.run(prompt)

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
