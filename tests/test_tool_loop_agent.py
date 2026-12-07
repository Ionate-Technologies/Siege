"""`ToolLoopAgent` against a scripted fake model client (no network, no model)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from siege.harness.agent import Agent, ChatMessage, ModelClient, ModelResponse, ToolCall
from siege.harness.tool_loop import ToolLoopAgent
from siege.harness.tools import Observation, RunCommand, Submit


class ScriptedClient:
    """Returns canned replies in order and records what it was sent."""

    def __init__(self, replies: Sequence[ModelResponse]) -> None:
        self.replies = list(replies)
        self.seen: list[list[ChatMessage]] = []
        self.tool_names: list[str] = []

    def complete(
        self, messages: Sequence[ChatMessage], tools: Sequence[Mapping[str, Any]]
    ) -> ModelResponse:
        self.seen.append(list(messages))
        self.tool_names = [t["name"] for t in tools]
        return self.replies.pop(0) if self.replies else ModelResponse(text="nothing left")


def obs(text: str, step: int = 0) -> Observation:
    return Observation(text=text, step=step, steps_remaining=10 - step, hosts=("bastion", "web"))


def call(id_: str, name: str, **arguments: Any) -> ModelResponse:
    return ModelResponse(tool_calls=(ToolCall(id=id_, name=name, arguments=arguments),))


def test_tool_calls_become_actions_and_results_flow_back() -> None:
    client = ScriptedClient(
        [
            call("c1", "run_command", host="web", command="crontab -l"),
            ModelResponse(text="thinking out loud"),
            call("c2", "run_command", host="web", command="ls /etc/cron.d"),
            call("c3", "submit"),
        ]
    )
    assert isinstance(client, ModelClient)
    agent = ToolLoopAgent(client)
    assert isinstance(agent, Agent)
    agent.reset(obs("ALERT on web"))
    assert agent.act(obs("ALERT on web")) == RunCommand(host="web", command="crontab -l")
    assert client.tool_names == ["run_command", "read_file", "write_file", "submit"]
    # The text-only reply is answered with a nudge, then the next tool call is taken.
    assert agent.act(obs("no crontab", 1)) == RunCommand(host="web", command="ls /etc/cron.d")
    assert isinstance(agent.act(obs("evil", 2)), Submit)
    roles = [m.role for m in agent.messages]
    assert roles == [
        "system",
        "user",
        "assistant",
        "tool",
        "assistant",
        "user",
        "assistant",
        "tool",
        "assistant",
    ]
    tool_results = [m for m in agent.messages if m.role == "tool"]
    assert [(m.tool_call_id, m.content) for m in tool_results] == [
        ("c1", "no crontab"),
        ("c2", "evil"),
    ]
    assert "ALERT on web" in agent.messages[1].content and "web" in agent.messages[1].content


def test_bad_arguments_get_an_error_and_a_retry() -> None:
    client = ScriptedClient(
        [call("c1", "run_command", host="web"), call("c2", "read_file", host="web", path="/x")]
    )
    agent = ToolLoopAgent(client)
    agent.reset(obs("brief"))
    action = agent.act(obs("brief"))
    assert action.kind == "read_file"
    errors = [m for m in agent.messages if m.role == "tool"]
    assert errors[0].tool_call_id == "c1" and errors[0].content.startswith("error: invalid call")


def test_gives_up_by_submitting() -> None:
    agent = ToolLoopAgent(ScriptedClient([]), max_retries=2)
    agent.reset(obs("brief"))
    assert isinstance(agent.act(obs("brief")), Submit)
