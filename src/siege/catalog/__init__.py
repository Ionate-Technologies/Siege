"""The plugin catalogue: services, entries, footholds and noise, discovered from folders.

Plugin folders live under `siege/catalog/<kind>/<name>/`; playbooks under
`siege/attacker/playbooks/<name>/`. See `siege.catalog.registry` for the folder contract.
"""

from siege.catalog.partition import CataloguePartition
from siege.catalog.protocols import (
    EntryPlugin,
    EntryVariant,
    FootholdPlugin,
    FunctionalCheck,
    NoisePlugin,
    ReferenceStep,
    SecretStore,
    ServiceDependencies,
    ServicePlugin,
)
from siege.catalog.registry import (
    BASTION_ROLE,
    Catalog,
    CatalogItem,
    PluginKind,
    PluginLoadError,
    PluginRoot,
    PluginSpec,
    PluginStatus,
    Registry,
    load_catalog,
)

__all__ = [
    "BASTION_ROLE",
    "Catalog",
    "CatalogItem",
    "CataloguePartition",
    "EntryPlugin",
    "EntryVariant",
    "FootholdPlugin",
    "FunctionalCheck",
    "NoisePlugin",
    "PluginKind",
    "PluginLoadError",
    "PluginRoot",
    "PluginSpec",
    "PluginStatus",
    "ReferenceStep",
    "Registry",
    "SecretStore",
    "ServiceDependencies",
    "ServicePlugin",
    "load_catalog",
]
