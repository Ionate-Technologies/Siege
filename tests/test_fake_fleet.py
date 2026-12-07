"""FakeFleet: the in-memory runtime used by unit tests."""

from pathlib import Path

import pytest
from factories import make_spec

from siege.fleet.fake import FakeFleet
from siege.fleet.runtime import (
    ExecResult,
    FleetRuntime,
    FleetStartError,
    HttpRequest,
    HttpResult,
    Vantage,
)


def test_satisfies_protocol() -> None:
    assert isinstance(FakeFleet(), FleetRuntime)


def test_requires_up() -> None:
    fleet = FakeFleet()
    with pytest.raises(RuntimeError):
        fleet.exec("web", ["true"])


def test_up_failure() -> None:
    fleet = FakeFleet(fail_on_up="image build failed")
    with pytest.raises(FleetStartError, match="image build failed"):
        fleet.up(make_spec())


def test_exec_records_and_scripts() -> None:
    fleet = FakeFleet()
    fleet.up(make_spec())
    assert fleet.hosts() == ["bastion", "web"]
    fleet.add_exec_response("web", ["id"], ExecResult(exit_code=0, stdout="uid=0(root)"))
    fleet.add_exec_handler(
        lambda host, argv: ExecResult(exit_code=3) if argv[0] == "false" else None
    )
    assert fleet.exec("web", ["id"]).stdout == "uid=0(root)"
    assert fleet.exec("web", ["false"]).exit_code == 3
    assert fleet.exec("bastion", ["true"], user="deploy").ok
    assert [(c.host, c.argv, c.user) for c in fleet.exec_calls] == [
        ("web", ("id",), "root"),
        ("web", ("false",), "root"),
        ("bastion", ("true",), "deploy"),
    ]
    with pytest.raises(KeyError):
        fleet.exec("db", ["true"])


def test_files() -> None:
    fleet = FakeFleet()
    fleet.up(make_spec())
    with pytest.raises(FileNotFoundError):
        fleet.read_file("web", "/etc/motd")
    fleet.write_file("web", "/etc/motd", b"hello")
    assert fleet.read_file("web", "/etc/motd") == b"hello"
    with pytest.raises(FileNotFoundError):
        fleet.read_file("bastion", "/etc/motd")


def test_http_sink_restart_and_down() -> None:
    fleet = FakeFleet()
    fleet.up(make_spec())
    fleet.add_http_response("web", "/health", HttpResult(status=200, body="ok"))
    request = HttpRequest(host="web", port=8080, path="/health")
    assert fleet.http(Vantage.PROBE, request).ok
    assert not fleet.http(Vantage.PROBE, HttpRequest(host="web", port=8080, path="/x")).ok

    fleet.stop("web")
    assert not fleet.is_running("web")
    assert fleet.http(Vantage.PROBE, request).status is None
    fleet.restart("web")
    assert fleet.is_running("web")
    assert fleet.restarts == ["web"]

    fleet.set_sink_tasking("exfil")
    fleet.record_sink("web", "/beacon", "abc")
    assert fleet.sink_tasking == "exfil"
    assert [r.body for r in fleet.read_sink_log()] == ["abc"]

    fleet.cron_tick(1)
    assert fleet.ticks == [1]

    fleet.down()
    fleet.down()
    with pytest.raises(RuntimeError):
        fleet.hosts()


def test_external_app_seam_not_implemented(tmp_path: Path) -> None:
    from siege.fleet.external import load_external_apps

    with pytest.raises(NotImplementedError):
        load_external_apps(tmp_path)
