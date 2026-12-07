"""`suspicious_cron`: a legitimate cron job whose name looks like trouble."""

from __future__ import annotations

import random

from siege._model import Params
from siege.fleet.runtime import FleetRuntime
from siege.fleet.spec import HostSpec, NoiseSpec

_PENDING = "implemented in the runtime task"
_JOB_NAMES = (
    "c2-cache-purge",
    "payload-cache-clean",
    "rootkit-scan",
    "shadow-sync",
    "exfil-report",
)
_SCHEDULES = ("*/2 * * * *", "*/4 * * * *", "*/5 * * * *")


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
        raise NotImplementedError(_PENDING)

    def survived(self, runtime: FleetRuntime, noise: NoiseSpec) -> bool:
        raise NotImplementedError(_PENDING)


PLUGIN = SuspiciousCron()
