"""Shared test factories."""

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
    """A valid rung-1-shaped spec; keyword arguments replace fields."""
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
