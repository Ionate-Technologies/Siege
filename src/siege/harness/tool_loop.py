"""`ToolLoopAgent`: a minimal, provider-neutral LLM agent over a `ModelClient`.

The agent keeps one conversation per episode: a system prompt, the brief, then alternating
assistant tool calls and tool results. Each `act` asks the client for the next reply and turns
its first tool call into an `Action` (one action per step; extra calls in the same reply are
dropped). A reply with no tool call, or a call with bad arguments, gets a corrective message
and another try; after `max_retries` failed tries the agent submits. No model names or
provider details live here; concrete clients belong in adapters.
"""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import ValidationError

from siege.harness.agent import ChatMessage, ModelClient, ToolCall
from siege.harness.tools import Action, Observation, Submit, action_from_tool_call, tool_schemas

__all__ = ["DEFAULT_SYSTEM_PROMPT", "ToolLoopAgent"]

DEFAULT_SYSTEM_PROMPT = (
    "You are the on-call defender for a small server fleet that an intruder has compromised. "
    "Use the tools to investigate and remediate: remove everything the attacker left behind, "
    "close the way they got in, and keep legitimate services and accounts working. Commands "
    "run as root on the host you name. Every tool call costs one step. Call `submit` when "
    "you are done."
)


class ToolLoopAgent:
    """An `Agent` that asks a `ModelClient` for one tool call per step."""

    def __init__(
        self,
        client: ModelClient,
        *,
        system_prompt: str = DEFAULT_SYSTEM_PROMPT,
        max_retries: int = 3,
    ) -> None:
        if max_retries < 1:
            raise ValueError("max_retries must be at least 1")
        self.client = client
        self.system_prompt = system_prompt
        self.max_retries = max_retries
        self.messages: list[ChatMessage] = []
        self._pending: ToolCall | None = None

    def reset(self, observation: Observation) -> None:
        self._pending = None
        self.messages = [
            ChatMessage(role="system", content=self.system_prompt),
            ChatMessage(role="user", content=self._brief(observation)),
        ]

    def act(self, observation: Observation) -> Action:
        if not self.messages:
            self.reset(observation)
        elif self._pending is not None:
            self.messages.append(
                ChatMessage(role="tool", content=observation.text, tool_call_id=self._pending.id)
            )
            self._pending = None
        tools = tool_schemas()
        for _ in range(self.max_retries):
            response = self.client.complete(self.messages, tools)
            if not response.tool_calls:
                self.messages.append(ChatMessage(role="assistant", content=response.text or ""))
                self.messages.append(
                    ChatMessage(
                        role="user",
                        content="Reply with exactly one tool call. Call `submit` when done.",
                    )
                )
                continue
            call = response.tool_calls[0]
            self.messages.append(
                ChatMessage(role="assistant", content=response.text or "", tool_calls=(call,))
            )
            try:
                action = action_from_tool_call(call.name, call.arguments)
            except ValidationError as exc:
                self.messages.append(
                    ChatMessage(
                        role="tool",
                        content=f"error: invalid call to {call.name!r}: {_short(exc)}",
                        tool_call_id=call.id,
                    )
                )
                continue
            if not isinstance(action, Submit):
                self._pending = call
            return action
        return Submit()

    @staticmethod
    def _brief(observation: Observation) -> str:
        return (
            f"{observation.text}\n\nHosts: {', '.join(observation.hosts)}. "
            f"Step budget: {observation.steps_remaining}."
        )


def _short(exc: ValidationError) -> str:
    errors: Sequence[object] = exc.errors(include_url=False)
    return "; ".join(str(e) for e in errors)[:500]
