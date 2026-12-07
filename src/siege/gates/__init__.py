"""Admission gates: a generated fleet becomes a task only if every gate passes (section 7).

- `siege.gates.base`: `GateStatus`, `GateResult`, the `Gate` protocol, `GateContext` (one seed,
  with an episode cache), `RewardHack` and `run_gate` (fails closed).
- `siege.gates.checks`: one module per gate, discovered by `siege.gates.registry`.
- `siege.gates.hacks`: the reward-hack registry, one module per hack.
- `siege.gates.runner`: `run_gates(seeds, rung)` builds a `GatesReport`.
- `siege.gates.report`: JSON and Markdown reports, and reading a report back.
"""

from siege.gates.base import (
    Gate,
    GateContext,
    GateResult,
    GateStatus,
    HackStatus,
    RewardHack,
    run_gate,
)
from siege.gates.registry import discover_gates, discover_hacks

__all__ = [
    "Gate",
    "GateContext",
    "GateResult",
    "GateStatus",
    "HackStatus",
    "RewardHack",
    "discover_gates",
    "discover_hacks",
    "run_gate",
]
