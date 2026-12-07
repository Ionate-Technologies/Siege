"""Agent tools: action parsing, tool schemas and output truncation."""

import pydantic
import pytest

from siege.harness.agent import Agent, ModelClient
from siege.harness.tools import (
    Observation,
    ReadFile,
    RunCommand,
    Submit,
    WriteFile,
    action_from_tool_call,
    parse_action,
    tool_schemas,
    truncate_output,
)


def test_parse_each_action() -> None:
    assert parse_action({"kind": "run_command", "host": "web", "command": "id"}) == RunCommand(
        host="web", command="id"
    )
    assert isinstance(parse_action({"kind": "read_file", "host": "web", "path": "/x"}), ReadFile)
    assert isinstance(
        parse_action({"kind": "write_file", "host": "web", "path": "/x", "content": ""}),
        WriteFile,
    )
    assert parse_action({"kind": "submit"}) == Submit()


@pytest.mark.parametrize(
    "data",
    [
        {"kind": "rm_rf", "host": "web"},
        {"kind": "run_command", "host": "web"},
        {"kind": "run_command", "host": "web", "command": "id", "extra": 1},
        {"host": "web", "command": "id"},
    ],
)
def test_bad_actions_rejected(data: dict[str, object]) -> None:
    with pytest.raises(pydantic.ValidationError):
        parse_action(data)


def test_tool_schemas_shape() -> None:
    schemas = tool_schemas()
    assert [s["name"] for s in schemas] == ["run_command", "read_file", "write_file", "submit"]
    for schema in schemas:
        assert schema["description"]
        params = schema["parameters"]
        assert params["type"] == "object"
        assert "kind" not in params["properties"]
        assert set(params["required"]) <= set(params["properties"])
    run = schemas[0]["parameters"]
    assert run["required"] == ["host", "command"]
    assert run["properties"]["command"]["type"] == "string"
    assert schemas[3]["parameters"]["properties"] == {}


def test_action_from_tool_call() -> None:
    action = action_from_tool_call("read_file", {"host": "web", "path": "/etc/passwd"})
    assert action == ReadFile(host="web", path="/etc/passwd")
    assert action_from_tool_call("submit", {}) == Submit()
    with pytest.raises(pydantic.ValidationError):
        action_from_tool_call("nope", {})


def test_truncate_short_text_unchanged() -> None:
    assert truncate_output("hello", 5) == "hello"
    assert truncate_output("", 1) == ""


@pytest.mark.parametrize("limit", [1, 5, 40, 41, 100, 999])
def test_truncate_long_text(limit: int) -> None:
    text = "A" * 500 + "B" * 500
    out = truncate_output(text, limit)
    assert len(out) <= limit
    if limit >= 60:
        assert "characters truncated" in out
        assert out.startswith("A") and out.endswith("B")
        head, marker, tail = out.split("\n")
        omitted = int(marker.removeprefix("[... ").split(" ")[0])
        assert len(head) + len(tail) + omitted == len(text)


def test_truncate_rejects_bad_limit() -> None:
    with pytest.raises(ValueError):
        truncate_output("x", 0)


def test_observation_and_protocols() -> None:
    obs = Observation(text="brief", step=0, steps_remaining=40, hosts=("bastion", "web"))
    assert not obs.done

    class Noop:
        def reset(self, observation: Observation) -> None:
            pass

        def act(self, observation: Observation) -> Submit:
            return Submit()

    assert isinstance(Noop(), Agent)
    assert not isinstance(Noop(), ModelClient)
