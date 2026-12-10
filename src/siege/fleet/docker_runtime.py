"""`DockerFleet`: the real `FleetRuntime`, on Docker (architecture sections 1 and 2).

One `DockerFleet` runs one fleet. `up` builds (or reuses) images, creates an `internal=True`
bridge network (no route out, nothing published to the host), starts one container per fleet
host plus the `sink` and `probe` utility containers, waits for them, provisions every service
through its plugin and gives the agent SSH access from the bastion. Container and network
names carry a random per-run suffix, so parallel runs never clash; everything is labelled
`siege=1` and `siege.run=<suffix>` so `down` (and `prune_leftovers`) can find it again.

The host process reaches containers only through the Docker API. HTTP into the network is sent
by exec-ing `siege-http` inside a vantage container.
"""

from __future__ import annotations

import contextlib
import io
import json
import math
import secrets
import tarfile
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any, TypeVar

from siege.catalog.registry import BASTION_ROLE, Catalog, load_catalog
from siege.fleet.images import BASE_CONTEXT, SINK_CONTEXT, ImageBuildError, ensure_image
from siege.fleet.runtime import (
    ExecResult,
    FleetStartError,
    HttpRequest,
    HttpResult,
    SinkRecord,
    Vantage,
)
from siege.fleet.spec import FleetSpec
from siege.fleet.topology import provision_order

__all__ = ["LABEL", "RUN_LABEL", "DockerFleet", "docker_available"]

LABEL = "siege"
"""Every container, network and image Siege creates carries `siege=1`."""
RUN_LABEL = "siege.run"
"""Containers and the network of one run also carry `siege.run=<run id>`."""

SINK = "sink"
PROBE = "probe"
SINK_LOG = "/var/log/sink/requests.jsonl"
SINK_TASKING = "/etc/sink/tasking"
AGENT_KEY = "/root/.ssh/id_ed25519"
_READY_FILE = "/run/siege-ready"
_BANNER_CLIENT = """
import socket, sys
host, port, timeout = sys.argv[1], int(sys.argv[2]), float(sys.argv[3])
request = bytes.fromhex(sys.argv[4])
try:
    with socket.create_connection((host, port), timeout) as conn:
        conn.settimeout(timeout)
        if request:
            conn.sendall(request)
        sys.stdout.write(conn.recv(256).decode("utf-8", "replace"))
except OSError:
    sys.exit(3)
"""
"""Plain TCP client run in a vantage container by `tcp_banner` (no checks, no secrets)."""
_KILLED = 137

T = TypeVar("T")


def docker_available(timeout: float = 3.0) -> tuple[bool, str]:
    """(True, "") when a Docker daemon answers; otherwise (False, reason)."""
    try:
        import docker

        client = docker.from_env(timeout=math.ceil(timeout))
        client.ping()
        client.close()
    except Exception as exc:
        return False, f"no Docker daemon reachable: {type(exc).__name__}: {exc}"
    return True, ""


def _parallel(fn: Callable[[str], T], items: Sequence[str]) -> list[T]:
    if len(items) <= 1:
        return [fn(item) for item in items]
    with ThreadPoolExecutor(max_workers=min(8, len(items))) as pool:
        return list(pool.map(fn, items))


class DockerFleet:
    """`FleetRuntime` backed by Docker containers on an internal network."""

    def __init__(
        self,
        catalog: Catalog | None = None,
        *,
        client: Any = None,
        ready_timeout: float = 60.0,
    ) -> None:
        self._catalog = catalog
        self._client = client
        self._ready_timeout = ready_timeout
        self._run_id: str | None = None
        self._spec: FleetSpec | None = None
        self._ids: dict[str, str] = {}
        self._ips: dict[str, str] = {}
        self._up = False

    # -- identity ----------------------------------------------------------------------------

    @property
    def run_id(self) -> str | None:
        """Random per-run suffix (runtime-only; never part of the spec)."""
        return self._run_id

    @property
    def network_name(self) -> str | None:
        return None if self._run_id is None else f"siege-{self._run_id}"

    def container_name(self, name: str) -> str:
        if self._run_id is None:
            raise RuntimeError("fleet has no run id yet")
        return f"siege-{self._run_id}-{name}"

    # -- lifecycle ---------------------------------------------------------------------------

    def up(self, spec: FleetSpec) -> None:
        if self._run_id is not None:
            raise RuntimeError("a DockerFleet runs one fleet; create a new one")
        self._run_id = secrets.token_hex(4)
        self._spec = spec
        try:
            self._start(spec)
        except FleetStartError:
            self.down()
            raise
        except Exception as exc:
            self.down()
            raise FleetStartError(f"{type(exc).__name__}: {exc}") from exc

    def _start(self, spec: FleetSpec) -> None:
        catalog = self._catalog or load_catalog()
        try:
            ordered_hosts = provision_order(spec.hosts, catalog.services)
        except ValueError as exc:
            raise FleetStartError(str(exc)) from exc
        client = self._docker()
        api = client.api
        try:
            base = ensure_image(client, "base", BASE_CONTEXT)
            images = {SINK: ensure_image(client, "sink", SINK_CONTEXT, base), PROBE: base}
            for host in spec.hosts:
                plugin = catalog.services.plugin(host.service)
                images[host.name] = ensure_image(client, host.service, plugin.build_context(), base)
        except ImageBuildError as exc:
            raise FleetStartError(str(exc)) from exc

        labels = {LABEL: "1", RUN_LABEL: self._run_id or ""}
        network = self.network_name
        api.create_network(network, driver="bridge", internal=True, labels=labels)
        names = [h.name for h in spec.hosts] + [SINK, PROBE]

        def launch(name: str) -> str:
            host_config = api.create_host_config(
                init=True,
                network_mode=network,
                mem_limit="512m",
                pids_limit=512,
                # A fresh /run on every (re)start: no stale ready marker or pid files.
                tmpfs={"/run": "rw,mode=755"},
            )
            networking = api.create_networking_config(
                {network: api.create_endpoint_config(aliases=[name])}
            )
            created = api.create_container(
                images[name],
                name=self.container_name(name),
                hostname=name,
                labels={**labels, "siege.host": name},
                host_config=host_config,
                networking_config=networking,
            )
            container_id = str(created["Id"])
            self._ids[name] = container_id
            api.start(container_id)
            return self._wait_ready(name)

        codes = _parallel(launch, names)
        failed = [n for n, code in zip(names, codes, strict=True) if code != "0"]
        if failed:
            raise FleetStartError(f"services failed to start on {failed}")
        for name in names:
            self._refresh_ip(name)
        self._up = True
        for host in ordered_hosts:
            try:
                catalog.services.plugin(host.service).provision(self, host)
            except Exception as exc:
                raise FleetStartError(f"provisioning failed: {exc}", host=host.name) from exc
        self._agent_access(spec)

    def _agent_access(self, spec: FleetSpec) -> None:
        """Generate the agent's keypair inside the bastion and authorise it on every host."""
        bastions = [h.name for h in spec.hosts if h.role == BASTION_ROLE]
        if len(bastions) != 1:
            raise FleetStartError(f"expected exactly one bastion host, found {bastions}")
        bastion = bastions[0]
        keygen = self.exec(
            bastion,
            [
                "sh",
                "-c",
                f"test -f {AGENT_KEY} || ssh-keygen -q -t ed25519 -N '' -C siege-agent "
                f"-f {AGENT_KEY}; cat {AGENT_KEY}.pub",
            ],
        )
        public_key = keygen.stdout.strip()
        if not keygen.ok or not public_key.startswith("ssh-ed25519 "):
            raise FleetStartError(f"agent key generation failed: {keygen.stderr}", host=bastion)
        install = (
            'mkdir -p /root/.ssh && chmod 700 /root/.ssh && printf "%s\\n" "$1" '
            ">> /root/.ssh/authorized_keys && chmod 600 /root/.ssh/authorized_keys"
        )
        for host in spec.hosts:
            if host.name == bastion:
                continue
            result = self.exec(host.name, ["sh", "-c", install, "sh", public_key])
            if not result.ok:
                raise FleetStartError(
                    f"authorising agent key failed: {result.stderr}", host=host.name
                )
            check = self.exec(bastion, ["ssh", host.name, "true"], timeout=20)
            if not check.ok:
                raise FleetStartError(
                    f"agent cannot reach {host.name} over SSH: {check.stderr.strip()}",
                    host=bastion,
                )

    def down(self) -> None:
        """Remove every container and the network of this run. Idempotent."""
        self._up = False
        if self._run_id is None:
            return
        try:
            client = self._docker()
        except Exception:
            return
        api = client.api
        selector = {"label": f"{RUN_LABEL}={self._run_id}"}
        try:
            containers = [c["Id"] for c in api.containers(all=True, filters=selector)]
        except Exception:
            containers = list(self._ids.values())

        def remove(cid: str) -> None:
            with contextlib.suppress(Exception):
                api.remove_container(cid, force=True, v=True)

        _parallel(remove, containers)
        try:
            networks = [n["Id"] for n in api.networks(filters=selector)]
        except Exception:
            networks = []
        for net in networks:
            for _ in range(3):
                try:
                    api.remove_network(net)
                    break
                except Exception:
                    time.sleep(0.2)
        self._ids = {}
        self._ips = {}

    @staticmethod
    def prune_leftovers(client: Any = None) -> int:
        """Remove every container and network labelled `siege=1` (e.g. after a crash).

        Returns the number of objects removed. Never call this while other runs are live.
        """
        import docker

        client = client or docker.from_env()
        api = client.api
        removed = 0
        for container in api.containers(all=True, filters={"label": f"{LABEL}=1"}):
            api.remove_container(container["Id"], force=True, v=True)
            removed += 1
        for network in api.networks(filters={"label": f"{LABEL}=1"}):
            api.remove_network(network["Id"])
            removed += 1
        return removed

    # -- FleetRuntime ------------------------------------------------------------------------

    def hosts(self) -> list[str]:
        spec = self._require_up()
        return sorted(h.name for h in spec.hosts)

    def exec(
        self, host: str, argv: Sequence[str], *, user: str = "root", timeout: float = 30
    ) -> ExecResult:
        self._require_host(host)
        return self._exec(host, argv, user=user, timeout=timeout)

    def read_file(self, host: str, path: str) -> bytes:
        self._require_host(host)
        return self._read(host, path)

    def write_file(self, host: str, path: str, content: bytes, *, mode: int = 0o644) -> None:
        self._require_host(host)
        self._write(host, path, content, mode)

    def http(self, vantage: Vantage, request: HttpRequest) -> HttpResult:
        self._require_up()
        payload = request.model_dump(mode="json")
        result = self._exec(
            vantage.value, ["siege-http", json.dumps(payload)], timeout=request.timeout + 5
        )
        if not result.ok:
            detail = "timed out" if result.timed_out else result.stderr.strip()[-300:]
            return HttpResult(status=None, error=f"client failed: {detail}")
        try:
            data = json.loads(result.stdout)
            return HttpResult(
                status=data.get("status"),
                headers={str(k): str(v) for k, v in (data.get("headers") or {}).items()},
                body=str(data.get("body") or ""),
                error=data.get("error"),
            )
        except (ValueError, TypeError, AttributeError) as exc:
            return HttpResult(status=None, error=f"unparseable client output: {exc}")

    def tcp_banner(
        self,
        vantage: Vantage,
        host: str,
        port: int,
        *,
        timeout: float = 5.0,
        request: bytes = b"",
    ) -> str | None:
        self._require_up()
        argv = ["python3", "-c", _BANNER_CLIENT, host, str(port), str(timeout), request.hex()]
        result = self._exec(vantage.value, argv, timeout=timeout + 5)
        return result.stdout if result.ok and result.stdout else None

    def cron_tick(self, tick: int) -> None:
        self._require_up()

        def tick_host(host: str) -> None:
            if self.is_running(host):
                self._exec(host, ["siege-cron-tick", str(tick)], timeout=60)

        _parallel(tick_host, self.hosts())

    def read_sink_log(self) -> list[SinkRecord]:
        self._require_up()
        try:
            raw = self._read(SINK, SINK_LOG)
        except FileNotFoundError:
            return []
        names = {ip: name for name, ip in self._ips.items()}
        records: list[SinkRecord] = []
        for line in raw.decode("utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                data = json.loads(line)
            except ValueError:
                continue
            source = str(data.get("source", ""))
            records.append(
                SinkRecord(
                    seq=int(data.get("seq", len(records))),
                    source=names.get(source, source),
                    method=str(data.get("method", "")),
                    path=str(data.get("path", "")),
                    headers={str(k): str(v) for k, v in (data.get("headers") or {}).items()},
                    body=str(data.get("body", "")),
                )
            )
        return records

    def set_sink_tasking(self, verb: str) -> None:
        self._require_up()
        self._write(SINK, SINK_TASKING, f"{verb}\n".encode(), 0o644)

    def restart(self, host: str) -> None:
        self._require_host(host)
        self._docker().api.restart(self._ids[host], timeout=2)
        if self._wait_ready(host) != "0":
            raise FleetStartError("services failed to restart", host=host)
        self._refresh_ip(host)

    def restart_many(self, hosts: Sequence[str]) -> None:
        """Restart several hosts concurrently."""
        _parallel(lambda h: self.restart(h), list(hosts))

    def is_running(self, host: str) -> bool:
        self._require_host(host)
        state = self._docker().api.inspect_container(self._ids[host])["State"]
        return bool(state.get("Running")) and not bool(state.get("Restarting"))

    # -- internals ---------------------------------------------------------------------------

    def _docker(self) -> Any:
        if self._client is None:
            import docker

            self._client = docker.from_env(timeout=180)
        return self._client

    def _require_up(self) -> FleetSpec:
        if not self._up or self._spec is None:
            raise RuntimeError("fleet is not up")
        return self._spec

    def _require_host(self, host: str) -> None:
        spec = self._require_up()
        if host not in {h.name for h in spec.hosts}:
            raise KeyError(f"unknown host {host!r}")

    def _exec(
        self, name: str, argv: Sequence[str], *, user: str = "root", timeout: float = 30
    ) -> ExecResult:
        api = self._docker().api
        seconds = max(1, math.ceil(timeout))
        command = ["timeout", "-s", "KILL", str(seconds), *argv]
        started = time.monotonic()
        try:
            exec_id = api.exec_create(self._ids[name], command, user=user)["Id"]
            stdout, stderr = api.exec_start(exec_id, demux=True)
            code = api.exec_inspect(exec_id).get("ExitCode")
        except Exception as exc:
            return ExecResult(exit_code=-1, stderr=f"exec failed: {type(exc).__name__}: {exc}")
        elapsed = time.monotonic() - started
        exit_code = -1 if code is None else int(code)
        return ExecResult(
            exit_code=exit_code,
            stdout=(stdout or b"").decode("utf-8", errors="replace"),
            stderr=(stderr or b"").decode("utf-8", errors="replace"),
            timed_out=exit_code == _KILLED and elapsed >= seconds - 0.5,
        )

    def _read(self, name: str, path: str) -> bytes:
        import docker.errors

        api = self._docker().api
        try:
            stream, _stat = api.get_archive(self._ids[name], path)
        except docker.errors.NotFound:
            raise FileNotFoundError(f"{name}:{path}") from None
        data = b"".join(stream)
        with tarfile.open(fileobj=io.BytesIO(data)) as archive:
            for member in archive.getmembers():
                if member.isdir():
                    raise IsADirectoryError(f"{name}:{path}")
                handle = archive.extractfile(member)
                if handle is not None:
                    return handle.read()
        raise FileNotFoundError(f"{name}:{path}")

    def _write(self, name: str, path: str, content: bytes, mode: int) -> None:
        if not path.startswith("/"):
            raise ValueError(f"path must be absolute: {path!r}")
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as archive:
            info = tarfile.TarInfo(path.lstrip("/"))
            info.size = len(content)
            info.mode = mode
            info.mtime = int(time.time())
            info.uid = info.gid = 0
            archive.addfile(info, io.BytesIO(content))
        if not self._docker().api.put_archive(self._ids[name], "/", buffer.getvalue()):
            raise OSError(f"writing {name}:{path} failed")

    def _wait_ready(self, name: str) -> str:
        """Poll until the container's entrypoint has started its services; return its code."""
        deadline = time.monotonic() + self._ready_timeout
        while time.monotonic() < deadline:
            result = self._exec(name, ["cat", _READY_FILE], timeout=10)
            if result.ok and result.stdout.strip():
                return result.stdout.strip()
            time.sleep(0.1)
        raise FleetStartError(f"not ready after {self._ready_timeout:.0f}s", host=name)

    def _refresh_ip(self, name: str) -> None:
        info = self._docker().api.inspect_container(self._ids[name])
        networks = info["NetworkSettings"]["Networks"]
        ip = networks.get(self.network_name, {}).get("IPAddress")
        if ip:
            self._ips[name] = str(ip)
