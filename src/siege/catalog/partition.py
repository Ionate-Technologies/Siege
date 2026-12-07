"""Catalogue partitions: which plugin ids a split may draw from (used by `siege.splits`)."""

from __future__ import annotations

from siege._model import FrozenModel
from siege.catalog.registry import Catalog, PluginKind

__all__ = ["CataloguePartition"]


class CataloguePartition(FrozenModel):
    """Allowed plugin ids per kind. `None` for a kind means every id of that kind is allowed.

    Held-out tiers (PRD Phase 3) are expressed as partitions: e.g. T2 withholds some service
    apps from training and allows only those in the held-out split.
    """

    name: str = "all"
    services: frozenset[str] | None = None
    entries: frozenset[str] | None = None
    footholds: frozenset[str] | None = None
    noise: frozenset[str] | None = None
    playbooks: frozenset[str] | None = None

    def allowed(self, kind: PluginKind) -> frozenset[str] | None:
        """The allowed ids for `kind`, or None when unrestricted."""
        value: frozenset[str] | None = getattr(self, kind.value)
        return value

    def allows(self, kind: PluginKind, plugin_id: str) -> bool:
        allowed = self.allowed(kind)
        return allowed is None or plugin_id in allowed

    def unknown_ids(self, catalog: Catalog) -> dict[PluginKind, list[str]]:
        """Ids this partition names that the catalogue does not contain (likely typos)."""
        unknown: dict[PluginKind, list[str]] = {}
        for kind in PluginKind:
            allowed = self.allowed(kind)
            if allowed is None:
                continue
            missing = sorted(allowed - set(catalog.registry(kind)))
            if missing:
                unknown[kind] = missing
        return unknown

    def filter(self, catalog: Catalog) -> Catalog:
        """A catalogue restricted to this partition. Raise `ValueError` on unknown ids."""
        unknown = self.unknown_ids(catalog)
        if unknown:
            raise ValueError(f"partition {self.name!r} names unknown plugins: {unknown}")

        def keep(kind: PluginKind) -> frozenset[str]:
            allowed = self.allowed(kind)
            return frozenset(catalog.registry(kind)) if allowed is None else allowed

        return Catalog(
            services=catalog.services.restricted(keep(PluginKind.SERVICES)),
            entries=catalog.entries.restricted(keep(PluginKind.ENTRIES)),
            footholds=catalog.footholds.restricted(keep(PluginKind.FOOTHOLDS)),
            noise=catalog.noise.restricted(keep(PluginKind.NOISE)),
            playbooks=catalog.playbooks.restricted(keep(PluginKind.PLAYBOOKS)),
        )
