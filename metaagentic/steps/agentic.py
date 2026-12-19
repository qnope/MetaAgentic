"""Step running an Agent."""
from __future__ import annotations

import json

from ..agent import Agent
from ..clients import ClientError, create_client
from ..schema import extract_json
from .base import OUTPUT_KEY, Data, Step, StepError
from .forced_client import with_forced_client
from .registry import register_step
from . import template

OPTIONAL_AGENT_FIELDS = ("model", "effort", "json_schema")


@register_step
class AgenticStep(Step):
    """Runs an Agent with `prompt`.

    The prompt may reference outputs (`{{plan}}`, `{{review.score}}`, `{{input.x}}`,
    `{{previous}}`, see `template.py`). Without any reference, the step's input is added
    after the prompt as JSON.

    The files attached to the referenced outputs (`ask_user` answers) are given to the
    client too, so the harness may read them even outside its working directory.

    The output is the JSON object the agent returns when it has a `json_schema`, otherwise
    `{"output": <text of the answer>}`.
    """
    kind = "agentic"

    def __init__(self, id: str, agent: Agent, prompt: str = ""):
        super().__init__(id)
        self.agent = agent
        self.prompt = prompt
        # How to rebuild the client from JSON (set by `from_dict`). Needed to save the step.
        self.client_name: str | None = None
        self.client_options: dict = {}

    def options(self) -> dict:
        if self.client_name is None:
            raise StepError(f"agentic step {self.id!r}: built in code, client is unknown "
                            f"so it cannot be saved")
        fields = {"client": self.client_name, "system_prompt": self.agent.system_prompt,
                  "prompt": self.prompt}
        if self.client_options:
            fields["client_options"] = self.client_options
        for field_name in OPTIONAL_AGENT_FIELDS:
            field_value = getattr(self.agent, field_name)
            if field_value is not None:
                fields[field_name] = field_value
        return fields

    def references(self) -> set[str]:
        return template.references(self.prompt)

    def rename_reference(self, old: str, new: str) -> None:
        self.prompt = template.rename(self.prompt, old, new)

    def run(self, input: Data, context: dict | None = None) -> Data:
        context = context or template.default_context(input)
        try:
            prompt, prompt_has_references = template.render(self.prompt, context)
        except StepError as error:
            raise StepError(f"agentic step {self.id!r}: {error}") from error
        if prompt_has_references:
            files = template.referenced_files(self.prompt, context)
        else:
            input_as_json = json.dumps(input, indent=2, ensure_ascii=False)
            prompt = f"{prompt}\n\n{input_as_json}" if prompt else input_as_json
            files = template.attached_files(input)
        try:
            answer = self.agent.run(prompt, files=files)
        except ClientError as error:
            raise StepError(f"agentic step {self.id!r}: {error}") from error
        json_object = self._json_object_of(answer)
        if json_object is not None:
            return json_object
        return {OUTPUT_KEY: answer}

    def _json_object_of(self, answer: str) -> dict | None:
        """The JSON object of `answer` when the agent has a `json_schema` and answered
        with one, else None."""
        if self.agent.json_schema is None:
            return None
        try:
            parsed_answer = extract_json(answer)
        except ValueError:
            return None
        return parsed_answer if isinstance(parsed_answer, dict) else None

    @classmethod
    def from_dict(cls, data: dict) -> "AgenticStep":
        """JSON fields: id, client (its name), prompt, system_prompt, model, effort,
        json_schema, client_options (arguments for the client). The agent is named after
        the step id. Under a forced client (`forced_client.py`, `execute_workflow.py
        --client`), the step uses that client instead of its own."""
        remaining_fields = with_forced_client(dict(data))
        try:
            step_id = remaining_fields.pop("id")
            client_name = remaining_fields.pop("client")
            client_options = remaining_fields.pop("client_options", {})
            client = create_client(client_name, **client_options)
            agent = Agent(
                name=step_id,
                system_prompt=remaining_fields.pop("system_prompt", ""),
                client=client,
                model=remaining_fields.pop("model", None),
                effort=remaining_fields.pop("effort", None),
                json_schema=remaining_fields.pop("json_schema", None))
            step = cls(step_id, agent, remaining_fields.pop("prompt", ""))
            step.client_name = client_name
            step.client_options = client_options
        except (KeyError, TypeError, ValueError) as error:
            raise StepError(
                f"agentic step {remaining_fields.get('id')!r}: {error!r}") from error
        if remaining_fields:
            raise StepError(
                f"agentic step {step_id!r}: unknown fields {sorted(remaining_fields)}")
        return step
