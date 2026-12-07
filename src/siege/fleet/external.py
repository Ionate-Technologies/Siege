"""Seam for importing third-party service apps (architecture section 4).

# SEAM: external service apps

Siege's own services (`siege/catalog/services/`) are small synthetic apps written for the
environment. This seam exists so a later phase can import service apps from outside the
repository, for example apps from a sibling project that already ship their own functional
test suites, and use them as fleet services without rewriting them as plugins.

An external app brings its Docker build context, a command that runs its own functional test
suite, and enough metadata to be adapted into a `ServicePlugin`. Hidden functional checks
would then come from the app's suite rather than from hand-written checks.

Not implemented: whether to reuse apps this way is an open decision (PRD Phase 1, "Implement
the external service app import behind the seam"). `load_external_apps` raises until then.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Protocol, runtime_checkable

from siege.catalog.protocols import ServicePlugin

__all__ = ["ExternalServiceApp", "load_external_apps"]


@runtime_checkable
class ExternalServiceApp(Protocol):
    """A service app that lives outside Siege and ships its own functional tests."""

    @property
    def name(self) -> str:
        """Stable id, used as the service plugin id once adapted."""
        ...

    @property
    def role(self) -> str:
        """Service role (`web`, `api`, ...)."""
        ...

    def build_context(self) -> Path:
        """Directory holding the app's Docker build context."""
        ...

    def functional_test_command(self) -> Sequence[str]:
        """argv that runs the app's own functional suite; exit code 0 means it passed."""
        ...

    def as_service_plugin(self) -> ServicePlugin:
        """Adapt the app into a catalogue service plugin."""
        ...


def load_external_apps(source: Path) -> list[ExternalServiceApp]:
    """Discover external service apps under `source`. Not implemented yet."""
    # TODO(Phase 1): implement behind this seam if we decide to reuse external apps.
    raise NotImplementedError("external service app import is a Phase 1 decision")
