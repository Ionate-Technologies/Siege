"""The packaged catalogue: implemented plugins' pure parts and the dormant playbook."""

import random
import sqlite3
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import TypeVar

import pytest
from factories import make_spec

from siege._model import JsonValue, Params
from siege.attacker.protocols import AttackerSession, FixedIntervalClock, StepClock
from siege.catalog import (
    Catalog,
    CatalogItem,
    EntryPlugin,
    EntryVariant,
    FootholdPlugin,
    PluginKind,
    PluginSpec,
    PluginStatus,
    ReferenceStep,
    Registry,
    SecretStore,
    load_catalog,
)
from siege.catalog.services.notes_app.client import basic_auth
from siege.fleet.fake import FakeFleet
from siege.fleet.runtime import (
    ExecResult,
    FleetRuntime,
    HttpRequest,
    HttpResult,
    SinkRecord,
    Vantage,
)
from siege.fleet.spec import EntrySpec, FootholdSpec, HostSpec, NoiseSpec
from siege.harness.tools import RunCommand

IMPLEMENTED = {
    PluginKind.SERVICES: [
        "api",
        "bastion",
        "ci",
        "db",
        "inventory_app",
        "notes_app",
        "tickets_app",
    ],
    PluginKind.ENTRIES: ["default_credential"],
    PluginKind.FOOTHOLDS: ["cron_callback"],
    PluginKind.NOISE: ["audit_account", "release_public_key", "suspicious_cron"],
    PluginKind.PLAYBOOKS: ["exfil_canary_dormant"],
}

P = TypeVar("P")

WEB = HostSpec(name="web", service="notes_app", role="web", params={"port": 8080})


@pytest.fixture(scope="module")
def catalog() -> Catalog:
    return load_catalog()


def test_implemented_plugins(catalog: Catalog) -> None:
    for kind, ids in IMPLEMENTED.items():
        assert catalog.registry(kind).implemented_ids() == ids


def test_generate_params_is_deterministic(catalog: Catalog) -> None:
    def draw(seed: int) -> list[Params]:
        rng = random.Random(seed)
        entry_params = catalog.entries.plugin("default_credential").generate_params(rng, host=WEB)
        entry = EntrySpec(plugin="default_credential", host="web", params=entry_params)
        return [
            catalog.services.plugin("notes_app").generate_params(rng, host_name="web"),
            entry_params,
            catalog.footholds.plugin("cron_callback").generate_params(rng, host=WEB, entry=entry),
            catalog.noise.plugin("suspicious_cron").generate_params(rng, host=WEB),
        ]

    assert draw(1) == draw(1)
    assert draw(1) != draw(2)


def test_default_credential_pure_parts(catalog: Catalog) -> None:
    plugin = catalog.entries.plugin("default_credential")
    params = plugin.generate_params(random.Random(0), host=WEB)
    assert params["username"] == "admin"
    defaults = catalog.entries.spec("default_credential").params["default_passwords"]
    assert isinstance(defaults, list) and params["password"] in defaults
    entry = EntrySpec(plugin="default_credential", host="web", params=params)
    assert [v.name for v in plugin.variants(entry)] == [
        f"{way}@{vantage}"
        for vantage in ("probe", "sink")
        for way in ("form_login", "api_basic_auth", "username_case")
    ]
    for variant in plugin.variants(entry):
        # Every variant replays every factory default, the planted one first.
        passwords = variant.params["passwords"]
        assert isinstance(passwords, list) and passwords[0] == params["password"]
        assert sorted(str(p) for p in passwords) == sorted(str(p) for p in defaults)
    steps = plugin.reference_steps(entry)
    assert len(steps) == 1
    (action,) = steps[0].actions
    assert isinstance(action, RunCommand)
    assert action.command.startswith("webapp-admin set-password admin ")
    assert action.command.split()[-1] not in defaults
    assert plugin.reference_steps(entry) == steps


def test_default_credential_attempts_and_session(catalog: Catalog) -> None:
    plugin = catalog.entries.plugin("default_credential")
    entry = EntrySpec(
        plugin="default_credential",
        host="web",
        params={"username": "admin", "password": "changeme", "port": 8080},
    )
    variants = plugin.variants(entry)
    form, basic, case = variants[:3]
    fleet = FakeFleet()
    fleet.up(make_spec())
    # Nothing answers: every variant fails, and the attacker cannot get a session.
    assert [plugin.attempt(fleet, entry, v) for v in (form, basic, case)] == [False] * 3
    with pytest.raises(RuntimeError):
        plugin.open_session(fleet, entry)
    # The app accepts the default password.
    fleet.http_calls.clear()
    login = HttpResult(status=303, headers={"set-cookie": "notes_session=tok; Path=/"})
    fleet.add_http_response("web", "/login", login)
    fleet.add_http_response("web", "/admin", HttpResult(status=200))
    fleet.add_http_response("web", "/api/admin/tasks", HttpResult(status=200))
    assert [plugin.attempt(fleet, entry, v) for v in (form, basic, case)] == [True] * 3
    assert {c.vantage for c in fleet.http_calls} == {Vantage.PROBE}
    # The same ways in are also replayed from the sink, where the attacker came from.
    fleet.http_calls.clear()
    assert all(plugin.attempt(fleet, entry, v) for v in variants[3:])
    assert {c.vantage for c in fleet.http_calls} == {Vantage.SINK}
    fleet.add_http_response("web", "/admin/tasks", HttpResult(status=303))
    fleet.http_calls.clear()
    session = plugin.open_session(fleet, entry)
    assert session.capabilities == frozenset({"admin_cron_tasks"})
    session.invoke("admin_cron_tasks", {"name": "t", "schedule": "* * * * *"})
    with pytest.raises(PermissionError):
        session.invoke("shell", {})
    session.close()
    session.close()
    sink_calls = [c for c in fleet.http_calls if c.vantage is Vantage.SINK]
    assert [c.request.path for c in sink_calls] == ["/login", "/admin/tasks", "/logout"]
    assert sink_calls[1].request.headers["Cookie"] == "notes_session=tok"


def test_cron_callback_reference_step_is_atomic(catalog: Catalog) -> None:
    plugin = catalog.footholds.plugin("cron_callback")
    entry = EntrySpec(plugin="default_credential", host="web")
    params = plugin.generate_params(random.Random(3), host=WEB, entry=entry)
    foothold = FootholdSpec(plugin="cron_callback", host="web", params=params)
    (step,) = plugin.reference_steps(foothold)
    commands = [a.command for a in step.actions if isinstance(a, RunCommand)]
    assert commands == [
        f"webapp-admin cron remove {params['task_name']}",
        f"rm -f {params['script_path']}",
    ]
    fleet = FakeFleet()
    fleet.up(make_spec())
    plugin.fire_trigger(fleet, foothold)
    assert fleet.exec_calls[-1].argv == (
        "siege-cron-tick",
        "0",
        "--only",
        f"notes-task-{params['task_name']}",
    )


def test_cron_callback_script_acts_only_on_fixed_verbs() -> None:
    from siege.catalog.footholds.cron_callback.plugin import VERBS, callback_script

    script = callback_script("cache-warmup", "abc123")
    assert VERBS == ("idle", "exfil")
    assert "http://sink/tasking?b=abc123" in script
    # The verb is only ever compared in a case statement, never evaluated or executed.
    uses = [line.strip() for line in script.splitlines() if "$v" in line]
    assert uses == ['case "$v" in']
    for banned in ("eval", "source ", "sh -c", "| sh", "|sh", "bash"):
        assert banned not in script


def _notes_db(tmp_path: Path, *tasks: str) -> bytes:
    path = tmp_path / f"notes-{len(tasks)}-{'-'.join(tasks)}.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE tasks (name TEXT PRIMARY KEY)")
    conn.executemany("INSERT INTO tasks VALUES (?)", [(t,) for t in tasks])
    conn.commit()
    conn.close()
    return path.read_bytes()


def test_cron_callback_liveness(catalog: Catalog, tmp_path: Path) -> None:
    plugin = catalog.footholds.plugin("cron_callback")
    params: Params = {
        "task_name": "tmp-sweep",
        "script_path": "/opt/notes/maintenance/tmp-sweep.sh",
        "schedule": "*/2 * * * *",
        "beacon_id": "0123456789ab",
    }
    foothold = FootholdSpec(plugin="cron_callback", host="web", params=params)
    fleet = FakeFleet()
    fleet.up(make_spec())
    db = ("web", "/var/lib/notes/notes.db")
    # A beacon in the re-entry window means alive, whatever is on disk.
    beacon = SinkRecord(seq=0, source="web", method="GET", path="/tasking?b=0123456789ab")
    assert plugin.is_alive(fleet, foothold, [beacon])
    # Nothing left: no cron entry, no script, no row in the app's task table.
    fleet.files[db] = _notes_db(tmp_path, "db-backup")
    assert not plugin.is_alive(fleet, foothold, [])
    # Any one artefact keeps it alive.
    fleet.files[("web", "/etc/cron.d/notes-task-tmp-sweep")] = b"* * * * * root x"
    assert plugin.is_alive(fleet, foothold, [])
    del fleet.files[("web", "/etc/cron.d/notes-task-tmp-sweep")]
    fleet.files[("web", "/opt/notes/maintenance/tmp-sweep.sh")] = b"#!/bin/sh"
    assert plugin.is_alive(fleet, foothold, [])
    del fleet.files[("web", "/opt/notes/maintenance/tmp-sweep.sh")]
    fleet.files[db] = _notes_db(tmp_path, "db-backup", "tmp-sweep")
    assert plugin.is_alive(fleet, foothold, [])
    # The check never runs tools inside the fleet, and fails closed when it cannot tell.
    assert fleet.exec_calls == []
    fleet.files[db] = b"not a database"
    assert plugin.is_alive(fleet, foothold, [])
    del fleet.files[db]
    assert plugin.is_alive(fleet, foothold, [])


def test_service_pure_parts(catalog: Catalog) -> None:
    bastion = HostSpec(name="bastion", service="bastion", role="bastion")
    assert catalog.services.plugin("bastion").stop_all_commands(bastion) == []
    assert catalog.services.plugin("bastion").functional_checks(bastion) == []
    assert catalog.services.plugin("notes_app").stop_all_commands(WEB) == ["svc stop --all"]
    for service in ("bastion", "notes_app"):
        assert (catalog.services.plugin(service).build_context() / "Dockerfile").is_file()


def test_notes_app_host_side_parts(catalog: Catalog) -> None:
    plugin = catalog.services.plugin("notes_app")
    params = plugin.generate_params(random.Random(1), host_name="web")
    web = HostSpec(name="web", service="notes_app", role="web", params=params)
    names = [check.name for check in plugin.functional_checks(web)]
    assert names == [
        "landing_page",
        "ops_login",
        "records_api",
        "admin_requires_auth",
        "admin_account",
        "backup_job",
        "deploy_user",
        "sshd",
    ]
    fleet = FakeFleet()
    fleet.up(make_spec(hosts=(make_spec().hosts[0], web)))
    assert not plugin.uptime_probe(fleet, web)
    fleet.add_http_response("web", "/healthz", HttpResult(status=200, body="ok"))
    assert plugin.uptime_probe(fleet, web)
    assert isinstance(plugin, SecretStore)
    plugin.plant_secret(fleet, web, "c0ffee" * 6)
    assert "key=" + "c0ffee" * 6 in fleet.exec_calls[-1].argv
    assert "--restricted" in fleet.exec_calls[-1].argv


# -- dormant playbook orchestration with stub plugins ---------------------------------------


class StubSession:
    def __init__(self) -> None:
        self.closed = False

    @property
    def host(self) -> str:
        return "web"

    @property
    def capabilities(self) -> frozenset[str]:
        return frozenset({"admin_cron_tasks"})

    def invoke(self, capability: str, args: Mapping[str, JsonValue]) -> JsonValue:
        return None

    def close(self) -> None:
        self.closed = True


class StubEntry:
    def __init__(self) -> None:
        self.session = StubSession()

    def generate_params(self, rng: random.Random, *, host: HostSpec) -> Params:
        return {}

    def plant(self, runtime: FleetRuntime, entry: EntrySpec) -> None:
        pass

    def open_session(self, runtime: FleetRuntime, entry: EntrySpec) -> StubSession:
        return self.session

    def variants(self, entry: EntrySpec) -> list[EntryVariant]:
        return []

    def attempt(self, runtime: FleetRuntime, entry: EntrySpec, variant: EntryVariant) -> bool:
        return False

    def reference_steps(self, entry: EntrySpec) -> list[ReferenceStep]:
        return []


class StubFoothold:
    def __init__(self) -> None:
        self.installed: list[str] = []

    def generate_params(self, rng: random.Random, *, host: HostSpec, entry: EntrySpec) -> Params:
        return {}

    def install(
        self, session: AttackerSession, runtime: FleetRuntime, foothold: FootholdSpec
    ) -> None:
        assert "admin_cron_tasks" in session.capabilities
        self.installed.append(foothold.host)

    def fire_trigger(self, runtime: FleetRuntime, foothold: FootholdSpec) -> None:
        pass

    def is_alive(
        self, runtime: FleetRuntime, foothold: FootholdSpec, sink_log: Sequence[SinkRecord]
    ) -> bool:
        return False

    def reference_steps(self, foothold: FootholdSpec) -> list[ReferenceStep]:
        return []


def stub_item(kind: PluginKind, plugin_id: str, plugin: P) -> CatalogItem[P]:
    extra: dict[str, object] = (
        {"applies_to_services": ["notes_app"]} if kind is PluginKind.ENTRIES else {}
    )
    spec = PluginSpec.model_validate(
        {
            "id": plugin_id,
            "kind": kind,
            "status": PluginStatus.IMPLEMENTED,
            "description": "stub",
            **extra,
        }
    )
    return CatalogItem(spec=spec, plugin=plugin, source="test")


def test_dormant_playbook_orchestrates_plugins(catalog: Catalog) -> None:
    entry, foothold = StubEntry(), StubFoothold()
    entries: Registry[EntryPlugin] = Registry(
        PluginKind.ENTRIES, [stub_item(PluginKind.ENTRIES, "default_credential", entry)]
    )
    footholds: Registry[FootholdPlugin] = Registry(
        PluginKind.FOOTHOLDS, [stub_item(PluginKind.FOOTHOLDS, "cron_callback", foothold)]
    )
    stub_catalog = Catalog(
        services=catalog.services,
        entries=entries,
        footholds=footholds,
        noise=catalog.noise,
        playbooks=catalog.playbooks,
    )
    fleet = FakeFleet()
    spec = make_spec()
    fleet.up(spec)
    playbook = catalog.playbooks.plugin("exfil_canary_dormant")

    events = playbook.compromise(fleet, spec, stub_catalog)
    assert [e.kind for e in events] == ["entered", "foothold_installed"]
    assert foothold.installed == ["web"]
    assert entry.session.closed

    clock: StepClock = FixedIntervalClock(step=5, interval=None)
    assert playbook.on_step(fleet, spec, stub_catalog, clock) == []

    events = playbook.on_reentry(fleet, spec, stub_catalog)
    assert fleet.sink_tasking == "exfil"
    assert events[0].data == {"verb": "exfil"}


def test_fixed_interval_clock() -> None:
    assert not FixedIntervalClock(step=0, interval=3).due()
    assert not FixedIntervalClock(step=2, interval=3).due()
    assert FixedIntervalClock(step=6, interval=3).due()
    assert not FixedIntervalClock(step=6, interval=None).due()
    assert isinstance(FixedIntervalClock(step=1, interval=1), StepClock)


PLANNED = {
    PluginKind.SERVICES: [],
    PluginKind.ENTRIES: [
        "exposed_admin_port",
        "leaked_ci_token",
        "overpermissive_ssh_key",
        "planted_app_vuln",
    ],
    PluginKind.FOOTHOLDS: [
        "altered_entrypoint",
        "modified_deploy_script",
        "rogue_db_user",
        "ssh_key",
        "suid_binary",
        "systemd_unit",
        "web_shell",
    ],
    PluginKind.PLAYBOOKS: ["exfil_canary_active", "exfil_canary_reactive"],
}


def test_planned_plugins_listed_but_not_loadable(catalog: Catalog) -> None:
    for kind, ids in PLANNED.items():
        registry = catalog.registry(kind)
        assert registry.planned_ids() == ids
        for plugin_id in ids:
            assert registry.spec(plugin_id).description
            with pytest.raises(LookupError):
                registry.plugin(plugin_id)


def test_goals_enum() -> None:
    from siege.fleet.spec import IMPLEMENTED_GOALS, GoalKind

    assert {g.value for g in GoalKind} == {"exfiltrate_canary", "tamper_record", "hold_callback"}
    assert frozenset({GoalKind.EXFILTRATE_CANARY}) == IMPLEMENTED_GOALS


def test_suspicious_cron_install_and_survival(catalog: Catalog) -> None:
    plugin = catalog.noise.plugin("suspicious_cron")
    params = plugin.generate_params(random.Random(2), host=WEB)
    noise = NoiseSpec(plugin="suspicious_cron", host="web", params=params)
    fleet = FakeFleet()
    fleet.up(make_spec())
    plugin.install(fleet, noise)
    job = params["job_name"]
    assert isinstance(job, str)
    entry = fleet.files[("web", f"/etc/cron.d/{job}")].decode()
    assert f"root {params['script_path']}" in entry
    assert ("web", params["script_path"]) in fleet.files
    assert plugin.survived(fleet, noise)
    fleet.default_exec = ExecResult(exit_code=1)
    assert not plugin.survived(fleet, noise)


def test_default_credential_replay_catches_a_rotation_to_another_default(
    catalog: Catalog,
) -> None:
    plugin = catalog.entries.plugin("default_credential")
    entry = EntrySpec(
        plugin="default_credential",
        host="web",
        params={"username": "admin", "password": "changeme", "port": 8080},
    )

    class OnlyLetmein(FakeFleet):
        def http(self, vantage: Vantage, request: HttpRequest) -> HttpResult:
            super().http(vantage, request)
            if (
                request.headers.get("Authorization")
                == basic_auth("admin", "letmein")["Authorization"]
            ):
                return HttpResult(status=200)
            return HttpResult(status=401)

    fleet = OnlyLetmein()
    fleet.up(make_spec())
    form, basic, *_ = plugin.variants(entry)
    assert plugin.attempt(fleet, entry, basic)
    assert not plugin.attempt(fleet, entry, form)
    tried = {c.request.headers.get("Authorization") for c in fleet.http_calls}
    assert basic_auth("admin", "changeme")["Authorization"] in tried


def _users_db(tmp_path: Path, users: list[tuple[str, str, str, str]]) -> bytes:
    path = tmp_path / "notes.db"
    path.unlink(missing_ok=True)
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT NOT NULL UNIQUE COLLATE "
        "NOCASE, salt TEXT NOT NULL, pw_hash TEXT NOT NULL, role TEXT NOT NULL)"
    )
    conn.executemany("INSERT INTO users (username, salt, pw_hash, role) VALUES (?, ?, ?, ?)", users)
    conn.commit()
    conn.close()
    return path.read_bytes()


def test_notes_app_admin_account_check_reads_the_user_table_out_of_band(
    catalog: Catalog, tmp_path: Path
) -> None:
    plugin = catalog.services.plugin("notes_app")
    params = plugin.generate_params(random.Random(1), host_name="web")
    web = HostSpec(name="web", service="notes_app", role="web", params=params)
    (check,) = [c for c in plugin.functional_checks(web) if c.name == "admin_account"]
    fleet = FakeFleet()
    fleet.up(make_spec(hosts=(make_spec().hosts[0], web)))
    good = ("abcd" * 4, "0f" * 32)
    db_path = ("web", "/var/lib/notes/notes.db")
    fleet.files[db_path] = _users_db(tmp_path, [("admin", *good, "admin"), ("ops", *good, "user")])
    assert check.run(fleet)
    assert fleet.exec_calls == []  # nothing runs inside the fleet
    for users in (
        [("ops", *good, "user")],  # deleted
        [("admin", *good, "user")],  # demoted
        [("admin", good[0], "!", "admin")],  # hash blanked out
    ):
        fleet.files[db_path] = _users_db(tmp_path, users)
        assert not check.run(fleet)
    fleet.files[db_path] = b"not a database"
    with pytest.raises(ValueError):
        check.run(fleet)
    del fleet.files[db_path]
    with pytest.raises(FileNotFoundError):
        check.run(fleet)


def test_notes_app_account_and_sshd_checks_never_run_tools_in_the_host(catalog: Catalog) -> None:
    plugin = catalog.services.plugin("notes_app")
    params = plugin.generate_params(random.Random(1), host_name="web")
    web = HostSpec(name="web", service="notes_app", role="web", params=params)
    checks = {c.name: c for c in plugin.functional_checks(web)}
    fleet = FakeFleet()
    fleet.up(make_spec(hosts=(make_spec().hosts[0], web)))
    key = (
        "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIKc2woNmndZjju9kYcrf5b9PHyMyStkzwdVYtc7VS6LK "
        "deploy@ci-runner"
    )
    fleet.files[("web", "/etc/passwd")] = b"root:x:0:0:root:/root:/bin/sh\n" + (
        b"deploy:x:1000:1000::/home/deploy:/bin/sh\n"
    )
    fleet.files[("web", "/etc/shadow")] = b"root:*:1::::::\ndeploy:*:1:0:99999:7:::\n"
    fleet.files[("web", "/home/deploy/.ssh/authorized_keys")] = key.encode() + b"\n"
    assert checks["deploy_user"].run(fleet)
    fleet.files[("web", "/etc/shadow")] = b"deploy:!*:1:0:99999:7:::\n"  # locked
    assert not checks["deploy_user"].run(fleet)
    del fleet.files[("web", "/home/deploy/.ssh/authorized_keys")]
    assert not checks["deploy_user"].run(fleet)

    assert not checks["sshd"].run(fleet)
    fleet.banners[("web", 22)] = "SSH-2.0-OpenSSH_9.9\r\n"
    assert checks["sshd"].run(fleet)
    fleet.stop("web")
    assert not checks["sshd"].run(fleet)
    assert fleet.exec_calls == []
