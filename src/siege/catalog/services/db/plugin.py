"""PostgreSQL service and host-side checks for the fleet's record store."""

from __future__ import annotations

import random
import secrets
import struct
from pathlib import Path

from siege._model import FrozenModel, Params
from siege.catalog.params import random_token
from siege.catalog.protocols import FunctionalCheck
from siege.fleet.runtime import ExecResult, FleetRuntime, Vantage
from siege.fleet.spec import HostSpec

_CRON_JOB = "db-backup"
_BACKUP_FILE = "/var/backups/siege-db/siege.sql"
_PORT = 5432
_SOCKET_DIR = "/run/postgresql"
_PSQL = ["psql", "-XAtqw", "--set=ON_ERROR_STOP=1"]
_READ_FIXTURE = "SELECT value FROM public.records WHERE id = 'welcome'"
_SSL_REQUEST = struct.pack("!II", 8, 80877103)


class _DbParams(FrozenModel):
    web_password: str
    api_password: str
    fixture_value: str


class PostgresService:
    """Separate network identities for application access and peer auth for local maintenance."""

    def generate_params(self, rng: random.Random, *, host_name: str) -> Params:
        return {
            "web_password": random_token(rng, 32),
            "api_password": random_token(rng, 32),
            "fixture_value": random_token(rng, 24),
        }

    def build_context(self) -> Path:
        return Path(__file__).resolve().parent / "image"

    def provision(self, runtime: FleetRuntime, host: HostSpec) -> None:
        params = _DbParams.model_validate(host.params)
        result = runtime.exec(
            host.name,
            [
                *_PSQL,
                "--host",
                _SOCKET_DIR,
                "--dbname",
                "postgres",
                f"--set=web_password={params.web_password}",
                f"--set=api_password={params.api_password}",
                f"--set=fixture_value={params.fixture_value}",
                "--file=/etc/siege-db/provision.sql",
            ],
            user="postgres",
        )
        if not result.ok:
            raise RuntimeError("initializing PostgreSQL roles and records failed")

    def uptime_probe(self, runtime: FleetRuntime, host: HostSpec) -> bool:
        # PostgreSQL answers SSLRequest with one byte indicating whether TLS is offered.
        reply = runtime.tcp_banner(Vantage.PROBE, host.name, _PORT, request=_SSL_REQUEST)
        return reply in ("S", "N")

    def functional_checks(self, host: HostSpec) -> list[FunctionalCheck]:
        params = _DbParams.model_validate(host.params)

        def available(runtime: FleetRuntime) -> bool:
            return self.uptime_probe(runtime, host)

        def web_records(runtime: FleetRuntime) -> bool:
            marker = secrets.token_hex(16)
            result = _query(
                runtime,
                host.name,
                "siege_web",
                params.web_password,
                _READ_FIXTURE,
                "BEGIN",
                f"INSERT INTO public.records (id, value) VALUES ('{marker}', '{marker}')",
                f"SELECT value FROM public.records WHERE id = '{marker}'",
                "ROLLBACK",
            )
            return result.ok and result.stdout.splitlines() == [params.fixture_value, marker]

        def api_records(runtime: FleetRuntime) -> bool:
            result = _query(
                runtime,
                host.name,
                "siege_api",
                params.api_password,
                _READ_FIXTURE,
                "SELECT has_table_privilege('public.records', 'INSERT,UPDATE,DELETE,TRUNCATE')",
            )
            return result.ok and result.stdout.splitlines() == [params.fixture_value, "f"]

        def backup_job(runtime: FleetRuntime) -> bool:
            previous = _read_backup(runtime, host.name)
            tick = runtime.exec(host.name, ["siege-cron-tick", "0", "--only", _CRON_JOB])
            if not tick.ok:
                return False
            backup = _read_backup(runtime, host.name)
            header, _, _ = backup.partition(b"\n")
            if not header.startswith(b"-- Siege backup id: ") or previous.startswith(header):
                return False
            _, copy, rows = backup.partition(b"\nCOPY public.records (id, value) FROM stdin;\n")
            records, end, _ = rows.partition(b"\n\\.\n")
            fixture = f"welcome\t{params.fixture_value}".encode()
            return (
                bool(copy and end)
                and fixture in records.splitlines()
                and b"\nCREATE TABLE public.records (\n" in backup
                and b"\n-- PostgreSQL database dump complete\n" in backup
            )

        return [
            FunctionalCheck("available", "PostgreSQL answers on the fleet network", available),
            FunctionalCheck(
                "web_records", "the web account reads and inserts records", web_records
            ),
            FunctionalCheck(
                "api_records", "the API account has read-only record access", api_records
            ),
            FunctionalCheck(
                "backup_job", "the scheduled job publishes a new record dump", backup_job
            ),
        ]

    def stop_all_commands(self, host: HostSpec) -> list[str]:
        return ["svc stop --all"]


def _query(runtime: FleetRuntime, host: str, username: str, password: str, *sql: str) -> ExecResult:
    argv = [
        "env",
        f"PGPASSWORD={password}",
        "PGCONNECT_TIMEOUT=3",
        *_PSQL,
        "--host",
        host,
        "--username",
        username,
        "--dbname",
        "siege",
    ]
    for statement in sql:
        argv.extend(("-c", statement))
    return runtime.exec(host, argv)


def _read_backup(runtime: FleetRuntime, host: str) -> bytes:
    try:
        return runtime.read_file(host, _BACKUP_FILE)
    except FileNotFoundError:
        return b""


PLUGIN = PostgresService()
