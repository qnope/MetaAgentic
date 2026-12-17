"""Client interface: a wrapper around an agentic harness (claude, cursor, grok...)."""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from typing import Callable, Sequence

from ..schema import extract_json, validate
from .tool_calls import ToolCallback

# A function that takes the answer of the harness and returns a list of error messages
# (empty when the answer is valid).
Validator = Callable[[str], "list[str]"]


class ClientError(RuntimeError):
    """Raised when a harness fails to produce an answer."""


def json_schema_validator(schema: dict) -> Validator:
    """Builds a Validator checking that an answer is JSON matching `schema`."""
    def errors_of(answer: str) -> list[str]:
        try:
            json_value = extract_json(answer)
        except ValueError as error:
            return [str(error)]
        return validate(json_value, schema)
    return errors_of


class Client(ABC):
    """Takes a prompt and a system prompt, runs a harness, returns its answer."""

    # Name used to reference this client in the workflow JSON.
    name: str = ""
    # How many times the harness is called when its answer is not valid.
    max_attempts: int = 3
    # Model names suggested by the designer (any other name may be given).
    models: tuple[str, ...] = ()
    # Effort levels suggested by the designer (empty: the harness has no effort setting).
    effort_levels: tuple[str, ...] = ()
    # Whether an effort can only be given together with a model.
    effort_requires_model = False
    # Function called with each `ToolCall` the harness reports (the tools the agent used).
    # None: tool calls are not reported.
    on_tool_call: "ToolCallback | None" = None

    def list_models(self) -> list[str]:
        """The models this harness can use (by default the suggested `models`)."""
        return list(self.models)

    @classmethod
    def effort_variants(cls, models: list[str]) -> dict[str, dict[str, str]]:
        """For a harness whose model list has one name per effort:
        `{model: {effort: name in the list}}`. Empty: every model takes `effort_levels`."""
        return {}

    @classmethod
    def model_efforts(cls, models: list[str]) -> dict[str, list[str]]:
        """The effort levels each model of the list accepts (see `effort_variants`)."""
        efforts_by_model = {}
        for model, names_by_effort in cls.effort_variants(models).items():
            efforts_by_model[model] = [effort for effort in cls.effort_levels
                                       if effort in names_by_effort]
        return efforts_by_model

    @abstractmethod
    def complete(self, prompt: str, system_prompt: str | None = None,
                 model: str | None = None, effort: str | None = None,
                 json_schema: dict | None = None, files: Sequence[str] = ()) -> str:
        """Calls the harness once and returns its answer, without checking it.

        `model` and `effort` replace the defaults of the client. `json_schema` is given to
        the harness when it supports schemas itself. `files` are the paths of the files
        the prompt names, which the harness must be allowed to read (`run` only passes
        the argument when there are some)."""

    def run(self, prompt: str, system_prompt: str | None = None,
            model: str | None = None, effort: str | None = None,
            json_schema: dict | None = None,
            validator: Validator | None = None, files: Sequence[str] = ()) -> str:
        """Calls the harness until its answer is valid, at most `max_attempts` times.

        The answer must match `json_schema` (if given) and pass `validator` (if given).
        After an invalid answer, the next attempt is told that answer and its errors."""
        validators = []
        if json_schema:
            validators.append(json_schema_validator(json_schema))
        if validator:
            validators.append(validator)
        prompt_of_this_attempt = prompt
        errors: list[str] = []
        for _ in range(self.max_attempts):
            optional_arguments = {"files": list(files)} if files else {}
            answer = self.complete(prompt_of_this_attempt, system_prompt, model, effort,
                                   json_schema, **optional_arguments)
            errors = []
            for check_answer in validators:
                errors.extend(check_answer(answer))
            if not errors:
                return json.dumps(extract_json(answer)) if json_schema else answer
            prompt_of_this_attempt = (
                f"{prompt}\n\nYour previous answer was invalid:\n{answer}\n"
                "Problems:\n- " + "\n- ".join(errors) + "\nTry again.")
        raise ClientError(f"{self.name}: no valid output after "
                          f"{self.max_attempts} attempts: {'; '.join(errors)}")
