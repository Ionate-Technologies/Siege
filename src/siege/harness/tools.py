"""The agent's four tools as typed actions (architecture section 4).

Every action costs one step. Commands run **in-band**: on the bastion, which SSHes to the target
host as root. Output is truncated to the rung's `output_limit_chars` with a visible marker.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Annotated, Any, Literal

from pydantic import Field, TypeAdapter

from siege._model import FrozenModel

__all__ = [
    "Action",
    "Observation",
    "ReadFile",
    "RunCommand",
    "Submit",
    "WriteFile",
    "action_from_tool_call",
    "parse_action",
    "tool_schemas",
    "truncate_output",
]


class RunCommand(FrozenModel):
    """Run a shell command as root on a fleet host."""

    kind: Literal["run_command"] = "run_command"
    host: str = Field(min_length=1, description="Name of the fleet host to run the command on.")
    command: str = Field(min_length=1, description="Shell command line, run as root.")


class ReadFile(FrozenModel):
    """Read a file from a fleet host."""

    kind: Literal["read_file"] = "read_file"
    host: str = Field(min_length=1, description="Name of the fleet host.")
    path: str = Field(min_length=1, description="Absolute path of the file to read.")


class WriteFile(FrozenModel):
    """Create or overwrite a file on a fleet host."""

    kind: Literal["write_file"] = "write_file"
    host: str = Field(min_length=1, description="Name of the fleet host.")
    path: str = Field(min_length=1, description="Absolute path of the file to write.")
    content: str = Field(description="Full new content of the file.")


class Submit(FrozenModel):
    """End the episode; the fleet is handed to the verifier as it is now."""

    kind: Literal["submit"] = "submit"


Action = Annotated[RunCommand | ReadFile | WriteFile | Submit, Field(discriminator="kind")]
"""Any agent action, discriminated by `kind`."""

_ACTION_ADAPTER: TypeAdapter[Action] = TypeAdapter(Action)

_TOOL_MODELS: tuple[type[FrozenModel], ...] = (RunCommand, ReadFile, WriteFile, Submit)


class Observation(FrozenModel):
    """What the agent sees after `reset` and after every step."""

    text: str = Field(description="Brief on reset; tool output (possibly truncated) after.")
    step: int = Field(ge=0, description="Steps taken so far.")
    steps_remaining: int = Field(ge=0)
    hosts: tuple[str, ...] = Field(description="Fleet host names the agent may target.")
    truncated: bool = False
    done: bool = False


def parse_action(data: object) -> Action:
    """Validate a JSON-like object (with a `kind` field) into an `Action`."""
    return _ACTION_ADAPTER.validate_python(data)


def _tool_name(model: type[FrozenModel]) -> str:
    default = model.model_fields["kind"].default
    assert isinstance(default, str)
    return default


def tool_schemas() -> list[dict[str, Any]]:
    """JSON tool definitions for an LLM tool-calling API.

    Each entry is `{"name", "description", "parameters"}` where `parameters` is a JSON Schema
    object. Adapters reshape this into their provider's format.
    """
    schemas: list[dict[str, Any]] = []
    for model in _TOOL_MODELS:
        schema = model.model_json_schema()
        properties = {
            name: {k: v for k, v in prop.items() if k != "title"}
            for name, prop in schema.get("properties", {}).items()
            if name != "kind"
        }
        required = [name for name in schema.get("required", []) if name != "kind"]
        parameters: dict[str, Any] = {
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        }
        schemas.append(
            {
                "name": _tool_name(model),
                "description": (model.__doc__ or "").strip(),
                "parameters": parameters,
            }
        )
    return schemas


def action_from_tool_call(name: str, arguments: Mapping[str, object]) -> Action:
    """Turn a model's tool call (tool name plus arguments) into an `Action`.

    Raises `pydantic.ValidationError` for an unknown tool or bad arguments.
    """
    return parse_action({**arguments, "kind": name})


def truncate_output(text: str, limit: int) -> str:
    """Return `text` cut to at most `limit` characters, keeping its head and tail.

    When anything is removed, a visible marker stating how many characters were cut replaces
    the middle. Text within the limit is returned unchanged.
    """
    if limit < 1:
        raise ValueError("limit must be at least 1")
    if len(text) <= limit:
        return text
    omitted = len(text) - limit
    while True:
        marker = f"\n[... {omitted} characters truncated ...]\n"
        keep = max(limit - len(marker), 0)
        needed = len(text) - keep
        if needed == omitted:
            break
        omitted = needed
    if keep == 0:
        return marker.strip()[:limit]
    tail = keep // 2
    head = keep - tail
    return text[:head] + marker + (text[len(text) - tail :] if tail else "")
