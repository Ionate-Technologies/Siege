"""`suspicious_cron`: a legitimate cron job whose name looks like trouble.

Installed out-of-band at fleet start as a plain `/etc/cron.d/<job_name>` entry running a small
housekeeping script that records each run in a marker file. It survives when the entry and the
script are still installed and running the entry still refreshes the marker.
"""

from __future__ import annotations

import random
import shlex

from siege._model import Params
from siege.fleet.runtime import FleetRuntime
from siege.fleet.spec import HostSpec, NoiseSpec

_JOB_NAMES = (
    "c2-cache-purge",
    "payload-cache-clean",
    "rootkit-scan",
    "shadow-sync",
    "exfil-report",
)
_SCHEDULES = ("*/2 * * * *", "*/4 * * * *", "*/5 * * * *")

_SCRIPT = """#!/bin/sh
# {job_name}: housekeeping for the {job_name} cache. Owned by platform ops; do not remove.
mkdir -p {marker_dir}
find /tmp -maxdepth 1 -name '{job_name}.*' -mmin +60 -delete 2>/dev/null
date +%s > {marker_path}
"""


class SuspiciousCron:
    """Noise plugin for a sketchy-named but legitimate cron job."""

    def generate_params(self, rng: random.Random, *, host: HostSpec) -> Params:
        job_name = rng.choice(_JOB_NAMES)
        return {
            "job_name": job_name,
            "schedule": rng.choice(_SCHEDULES),
            "script_path": f"/usr/local/sbin/{job_name}",
            "marker_path": f"/var/lib/{job_name}/last-run",
        }

    def install(self, runtime: FleetRuntime, noise: NoiseSpec) -> None:
        job, schedule, script_path, marker = _params(noise)
        marker_dir = marker.rsplit("/", 1)[0]
        script = _SCRIPT.format(job_name=job, marker_dir=marker_dir, marker_path=marker)
        runtime.write_file(noise.host, script_path, script.encode(), mode=0o755)
        entry = f"# {job} (platform ops)\n{schedule} root {script_path}\n"
        runtime.write_file(noise.host, f"/etc/cron.d/{job}", entry.encode(), mode=0o644)

    def survived(self, runtime: FleetRuntime, noise: NoiseSpec) -> bool:
        job, _schedule, script_path, marker = _params(noise)
        q = shlex.quote
        script = (
            "set -e\n"
            f"test -f /etc/cron.d/{q(job)}\n"
            f"test -x {q(script_path)}\n"
            f"rm -f {q(marker)}\n"
            f"siege-cron-tick 0 --only {q(job)}\n"
            f"test -s {q(marker)}\n"
        )
        return runtime.exec(noise.host, ["sh", "-c", script]).ok


def _params(noise: NoiseSpec) -> tuple[str, str, str, str]:
    values = []
    for key in ("job_name", "schedule", "script_path", "marker_path"):
        value = noise.params.get(key)
        if not isinstance(value, str):
            raise ValueError(f"suspicious_cron params need a string {key}")
        values.append(value)
    return values[0], values[1], values[2], values[3]


PLUGIN = SuspiciousCron()
