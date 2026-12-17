"""Client interface: a wrapper around an agentic harness."""
from __future__ import annotations

import json
from abc import ABC, abstractmethod
from typing import Callable, Sequence

from ..schema import extract_json, validate
from .tool_calls import ToolCallback

#: Takes the harness output, returns a list of error messages (empty = valid).
Validator = Callable[[str], "list[str]"]


class ClientError(RuntimeError):
    """Raised when a harness fails to produce an answer."""


def json_schema_validator(schema: dict) -> Validator:
    """Build a Validator checking that the output is JSON matching `schema`."""
    def check(output: str) -> list[str]:
        try:
            value = extract_json(output)
        except ValueError as e:
            return [str(e)]
        return validate(value, schema)
    return check


class Client(ABC):
    """Takes a prompt and a system prompt, runs a harness, returns its answer."""

    #: Name used to reference this client in workflow JSON.
    name: str = ""
    #: Attempts made when the output does not pass validation.
    max_attempts: int = 3
    #: Suggested model names (offered by the designer; any other name may be given).
    models: tuple[str, ...] = ()
    #: Suggested effort levels; empty when the harness has no effort setting.
    effort_levels: tuple[str, ...] = ()
    #: Whether an effort can only be given together with a model.
    effort_requires_model = False
    #: Called with each `ToolCall` the harness reports (tools it used, MCP or built-in), when
    #: this client can report them (`CliClient.trace_args`); None: tool calls are not traced.
    on_tool_call: "ToolCallback | None" = None

    def list_models(self) -> list[str]:
        """Models this harness can use (by default the `models` suggestions)."""
        return list(self.models)

    @classmethod
    def effort_variants(cls, models: list[str]) -> dict[str, dict[str, str]]:
        """For harnesses whose model listing names one variant per effort:
        `{model: {effort: listed name}}`; empty: every model takes `effort_levels`."""
        return {}

    @classmethod
    def model_efforts(cls, models: list[str]) -> dict[str, list[str]]:
        """Effort levels each model of the listing accepts (see `effort_variants`)."""
        return {model: [e for e in cls.effort_levels if e in efforts]
                for model, efforts in cls.effort_variants(models).items()}

    @abstractmethod
    def complete(self, prompt: str, system_prompt: str | None = None,
                 model: str | None = None, effort: str | None = None,
                 json_schema: dict | None = None, files: Sequence[str] = ()) -> str:
        """Single harness call. `model` and `effort` override the client's defaults.

        `json_schema` is passed to the harness when it supports it natively;
        nothing here checks the output. `files`: paths of files the prompt names (attached by
        the user), which the harness must be allowed to read (`run` passes it only when not
        empty).
        """

    def run(self, prompt: str, system_prompt: str | None = None,
            model: str | None = None, effort: str | None = None,
            json_schema: dict | None = None,
            validator: Validator | None = None, files: Sequence[str] = ()) -> str:
        """Call the harness until the output is valid (at most `max_attempts` times).

        The output must satisfy `json_schema` (if given) and `validator` (if given).
        On failure the next attempt receives the previous answer and its errors.
        """
        checks = [json_schema_validator(json_schema)] if json_schema else []
        if validator:
            checks.append(validator)
        current, errors = prompt, []
        for _ in range(self.max_attempts):
            extra = {"files": list(files)} if files else {}
            output = self.complete(current, system_prompt, model, effort, json_schema, **extra)
            errors = [e for check in checks for e in check(output)]
            if not errors:
                return json.dumps(extract_json(output)) if json_schema else output
            current = (f"{prompt}\n\nYour previous answer was invalid:\n{output}\n"
                       "Problems:\n- " + "\n- ".join(errors) + "\nTry again.")
        raise ClientError(f"{self.name}: no valid output after "
                          f"{self.max_attempts} attempts: {'; '.join(errors)}")
