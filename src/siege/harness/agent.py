"""Agent and model-client contracts.

An `Agent` turns observations into actions; scripted agents (`reference`, `noop`, `nuke`) and
LLM-backed agents both implement it. A `ModelClient` is the provider-neutral seam between an
LLM agent and whichever API serves the model: messages and tool schemas in, text or tool calls
out. Concrete clients and model names live in adapters and config, never here.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any, Literal, Protocol, runtime_checkable

from pydantic import Field

from siege._model import FrozenModel, JsonValue
from siege.harness.tools import Action, Observation

__all__ = ["Agent", "ChatMessage", "ModelClient", "ModelResponse", "ToolCall"]


@runtime_checkable
class Agent(Protocol):
    """A defender policy."""

    def reset(self, observation: Observation) -> None:
        """Start a new episode. `observation.text` is the brief."""
        ...

    def act(self, observation: Observation) -> Action:
        """Choose the next action given the latest observation."""
        ...


class ToolCall(FrozenModel):
    """A tool invocation requested by the model."""

    id: str
    name: str
    arguments: dict[str, JsonValue] = Field(default_factory=dict)


class ChatMessage(FrozenModel):
    """One message in a provider-neutral conversation."""

    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: str | None = Field(
        default=None, description="For role `tool`: the call this message answers."
    )


class ModelResponse(FrozenModel):
    """The model's reply: free text, tool calls, or both."""

    text: str | None = None
    tool_calls: tuple[ToolCall, ...] = ()


@runtime_checkable
class ModelClient(Protocol):
    """Provider-neutral chat completion with tool calling."""

    def complete(
        self, messages: Sequence[ChatMessage], tools: Sequence[Mapping[str, Any]]
    ) -> ModelResponse:
        """Return the model's next reply. `tools` uses the shape of `tool_schemas()`."""
        ...
