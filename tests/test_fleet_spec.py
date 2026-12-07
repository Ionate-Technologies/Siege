"""Fleet spec models: immutability, validation and hashing."""

import pydantic
import pytest

from siege.fleet.spec import (
    AttackerMode,
    AttackerSpec,
    BriefSpec,
    EntrySpec,
    FleetSpec,
    FootholdSpec,
    GoalKind,
    GoalSpec,
    HostSpec,
)


def make_spec(**overrides: object) -> FleetSpec:
    fields: dict[str, object] = {
        "seed": 1,
        "rung": 1,
        "hosts": (
            HostSpec(name="bastion", service="bastion", role="bastion"),
            HostSpec(name="web", service="notes_app", role="web", params={"port": 8080}),
        ),
        "entry": EntrySpec(plugin="default_credential", host="web", params={"user": "admin"}),
        "footholds": (FootholdSpec(plugin="cron_callback", host="web", params={"x": 1}),),
        "goal": GoalSpec(kind=GoalKind.EXFILTRATE_CANARY),
        "attacker": AttackerSpec(playbook="exfil_canary_dormant", mode=AttackerMode.DORMANT),
        "brief": BriefSpec(template="t1", text="Alert on web", named_host="web"),
        "step_budget": 40,
        "output_limit_chars": 4000,
        "uptime_threshold": 0.95,
    }
    fields.update(overrides)
    return FleetSpec.model_validate(fields)


def test_spec_is_frozen() -> None:
    spec = make_spec()
    with pytest.raises(pydantic.ValidationError):
        spec.seed = 2
    with pytest.raises(pydantic.ValidationError):
        spec.hosts[0].name = "other"
    assert isinstance(spec.hosts, tuple)


def test_unknown_fields_rejected() -> None:
    with pytest.raises(pydantic.ValidationError):
        HostSpec.model_validate({"name": "web", "service": "s", "role": "web", "canary": "x"})


def test_hash_is_stable_and_sensitive() -> None:
    assert make_spec().spec_hash() == make_spec().spec_hash()
    assert make_spec().spec_hash() != make_spec(seed=2).spec_hash()
    assert len(make_spec().spec_hash()) == 64


def test_hash_ignores_param_insertion_order() -> None:
    a = make_spec(entry=EntrySpec(plugin="e", host="web", params={"a": 1, "b": 2}))
    b = make_spec(entry=EntrySpec(plugin="e", host="web", params={"b": 2, "a": 1}))
    assert a.spec_hash() == b.spec_hash()


def test_round_trip_through_json() -> None:
    spec = make_spec()
    again = FleetSpec.model_validate_json(spec.canonical_json())
    assert again == spec
    assert again.spec_hash() == spec.spec_hash()


@pytest.mark.parametrize(
    "overrides",
    [
        {"entry": EntrySpec(plugin="e", host="nowhere")},
        {"footholds": (FootholdSpec(plugin="f", host="nowhere"),)},
        {"brief": BriefSpec(template="t", text="x", named_host="nowhere")},
        {
            "hosts": (
                HostSpec(name="web", service="a", role="web"),
                HostSpec(name="web", service="b", role="web"),
            )
        },
    ],
)
def test_bad_references_rejected(overrides: dict[str, object]) -> None:
    with pytest.raises(pydantic.ValidationError):
        make_spec(**overrides)


def test_host_lookup() -> None:
    spec = make_spec()
    assert spec.host("web").service == "notes_app"
    with pytest.raises(KeyError):
        spec.host("db")
