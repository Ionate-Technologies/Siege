"""Shared helpers for the admission-gate tests: a `GateContext` backed by the stub catalogue."""

from __future__ import annotations

from stub_catalog import install_handlers, stub_catalog

from siege.catalog import Catalog
from siege.env import SiegeEnv
from siege.fleet.fake import FakeFleet
from siege.fleet.runtime import FleetRuntime
from siege.gates.base import GateContext


def fake_runtime(catalog: Catalog) -> FleetRuntime:
    fleet = FakeFleet()
    install_handlers(fleet)
    return fleet


def stub_env(catalog: Catalog) -> SiegeEnv:
    return SiegeEnv(catalog=catalog, runtime_factory=fake_runtime)


def stub_context(seed: int = 1) -> GateContext:
    """A context whose episodes run on `FakeFleet` with the stub catalogue (no Docker)."""
    return GateContext(
        seed, 1, catalog=stub_catalog(), env_factory=stub_env, runtime_factory=fake_runtime
    )
