"""Plugin registries with folder discovery (architecture section 4).

Each plugin is a folder `<kind>/<name>/` holding a `spec.yaml` and, when its status is
`implemented`, a `plugin.py` (and an empty `__init__.py` when the folder ships inside the
`siege` package). Adding a plugin is dropping in such a folder; nothing else is edited.

`plugin.py` exposes the plugin object in one of two ways:

- a module-level `PLUGIN` object, or
- a module-level `make_plugin(spec: PluginSpec) -> object` factory, for plugins that read data
  from their own `spec.yaml` `params`.

The object must satisfy the kind's protocol (`siege.catalog.protocols`, or
`siege.attacker.Playbook` for playbooks). `planned` folders hold a `spec.yaml` only: they are
listed but never loaded or selected.
"""

from __future__ import annotations

import importlib
import importlib.util
import sys
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from importlib import resources
from importlib.resources.abc import Traversable
from pathlib import Path
from types import ModuleType
from typing import Any, Generic, TypeGuard, TypeVar

import yaml
from pydantic import Field, ValidationError, model_validator

from siege._model import FrozenModel, Params
from siege.attacker.protocols import Playbook
from siege.catalog.protocols import EntryPlugin, FootholdPlugin, NoisePlugin, ServicePlugin
from siege.fleet.spec import AttackerMode, GoalKind

__all__ = [
    "BASTION_ROLE",
    "Catalog",
    "CatalogItem",
    "PluginKind",
    "PluginLoadError",
    "PluginRoot",
    "PluginSpec",
    "PluginStatus",
    "Registry",
    "load_catalog",
]

P = TypeVar("P")

BASTION_ROLE = "bastion"
"""Service role of the jump host every fleet has exactly one of."""


class PluginKind(StrEnum):
    """Catalogue kinds; the value is the folder name."""

    SERVICES = "services"
    ENTRIES = "entries"
    FOOTHOLDS = "footholds"
    NOISE = "noise"
    PLAYBOOKS = "playbooks"


class PluginStatus(StrEnum):
    IMPLEMENTED = "implemented"
    PLANNED = "planned"


_KIND_FIELDS: dict[PluginKind, frozenset[str]] = {
    PluginKind.SERVICES: frozenset({"role", "provides", "requires_services"}),
    PluginKind.ENTRIES: frozenset({"applies_to_services", "grants_capabilities"}),
    PluginKind.FOOTHOLDS: frozenset({"requires_capabilities"}),
    PluginKind.NOISE: frozenset({"requires_capabilities"}),
    PluginKind.PLAYBOOKS: frozenset({"mode", "goals"}),
}


class PluginSpec(FrozenModel):
    """Contents of a plugin's `spec.yaml`.

    Capabilities tie the kinds together. A service `provides` host capabilities (e.g. `cron`,
    `http`). An entry `applies_to_services` and its attacker session `grants_capabilities`
    (intersected with what the target service provides). A foothold `requires_capabilities`
    from the session that installs it; a noise item `requires_capabilities` from its host.
    Descriptions say what the planted synthetic weakness is, never how to exploit anything.
    """

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    kind: PluginKind
    status: PluginStatus
    description: str = Field(min_length=1)
    params: Params = Field(default_factory=dict)
    # services
    role: str | None = None
    provides: tuple[str, ...] = ()
    requires_services: tuple[str, ...] = ()
    # entries
    applies_to_services: tuple[str, ...] = ()
    grants_capabilities: tuple[str, ...] = ()
    # footholds and noise
    requires_capabilities: tuple[str, ...] = ()
    # playbooks
    mode: AttackerMode | None = None
    goals: tuple[GoalKind, ...] = ()

    @model_validator(mode="after")
    def _kind_fields(self) -> PluginSpec:
        allowed = _KIND_FIELDS[self.kind]
        every = frozenset().union(*_KIND_FIELDS.values())
        for name in sorted(every - allowed):
            if getattr(self, name) != type(self).model_fields[name].default:
                raise ValueError(f"field {name!r} is not valid for kind {self.kind}")
        if self.kind is PluginKind.SERVICES and not self.role:
            raise ValueError("services need a role")
        if self.id in self.requires_services or len(set(self.requires_services)) != len(
            self.requires_services
        ):
            raise ValueError("requires_services must list distinct services other than the plugin")
        if self.kind is PluginKind.ENTRIES and not self.applies_to_services:
            raise ValueError("entries need applies_to_services")
        if self.kind is PluginKind.PLAYBOOKS and (self.mode is None or not self.goals):
            raise ValueError("playbooks need a mode and at least one goal")
        return self

    @property
    def implemented(self) -> bool:
        return self.status is PluginStatus.IMPLEMENTED


class PluginLoadError(RuntimeError):
    """A plugin folder is malformed or its code does not satisfy its protocol."""


@dataclass(frozen=True)
class CatalogItem(Generic[P]):
    """One discovered plugin: its spec, and its object when implemented."""

    spec: PluginSpec
    plugin: P | None
    source: str
    """Folder the plugin was discovered in (for error messages)."""


@dataclass(frozen=True)
class PluginRoot:
    """A folder whose subfolders are plugins of one kind.

    `package` is the dotted package name of `path` when it ships inside an importable package
    (plugins are then imported normally); None for an outside directory, whose `plugin.py`
    files are loaded by path.
    """

    path: Traversable
    package: str | None = None


class Registry(Generic[P]):
    """Plugins of one kind, keyed by id. Iteration is always in sorted-id order."""

    def __init__(self, kind: PluginKind, items: Iterable[CatalogItem[P]]) -> None:
        self.kind = kind
        found: dict[str, CatalogItem[P]] = {}
        for item in items:
            if item.spec.kind is not kind:
                raise PluginLoadError(f"{item.source}: kind {item.spec.kind}, expected {kind}")
            if item.spec.id in found:
                raise PluginLoadError(
                    f"duplicate {kind} id {item.spec.id!r}: "
                    f"{found[item.spec.id].source} and {item.source}"
                )
            if item.spec.implemented != (item.plugin is not None):
                raise PluginLoadError(f"{item.source}: plugin object does not match status")
            found[item.spec.id] = item
        self._items = {key: found[key] for key in sorted(found)}

    @classmethod
    def discover(
        cls,
        kind: PluginKind,
        roots: Sequence[PluginRoot],
        validate: Callable[[object], TypeGuard[P]],
    ) -> Registry[P]:
        """Walk `roots`, read every `spec.yaml` and load implemented plugins."""
        items: list[CatalogItem[P]] = []
        for root in roots:
            for folder in sorted(root.path.iterdir(), key=lambda t: t.name):
                if not folder.is_dir() or folder.name.startswith(("_", ".")):
                    continue
                items.append(_load_item(kind, root, folder, validate))
        return cls(kind, items)

    def __iter__(self) -> Iterator[str]:
        return iter(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def __contains__(self, plugin_id: object) -> bool:
        return plugin_id in self._items

    def ids(self) -> list[str]:
        """Every id, implemented or planned, sorted."""
        return list(self._items)

    def implemented_ids(self) -> list[str]:
        """Ids the generator may select, sorted."""
        return [key for key, item in self._items.items() if item.spec.implemented]

    def planned_ids(self) -> list[str]:
        """Ids that are listed but not selectable, sorted."""
        return [key for key, item in self._items.items() if not item.spec.implemented]

    def item(self, plugin_id: str) -> CatalogItem[P]:
        try:
            return self._items[plugin_id]
        except KeyError:
            raise KeyError(f"no {self.kind} plugin {plugin_id!r}") from None

    def spec(self, plugin_id: str) -> PluginSpec:
        return self.item(plugin_id).spec

    def plugin(self, plugin_id: str) -> P:
        """The plugin object. Raise `LookupError` for a planned plugin."""
        item = self.item(plugin_id)
        if item.plugin is None:
            raise LookupError(f"{self.kind} plugin {plugin_id!r} is planned, not implemented")
        return item.plugin

    def restricted(self, allowed: Collection[str]) -> Registry[P]:
        """A registry holding only the ids in `allowed`."""
        return Registry(self.kind, [i for k, i in self._items.items() if k in allowed])


def _load_item(
    kind: PluginKind,
    root: PluginRoot,
    folder: Traversable,
    validate: Callable[[object], TypeGuard[P]],
) -> CatalogItem[P]:
    source = f"{kind}/{folder.name}"
    spec_file = folder / "spec.yaml"
    if not spec_file.is_file():
        raise PluginLoadError(f"{source}: missing spec.yaml")
    try:
        spec = PluginSpec.model_validate(yaml.safe_load(spec_file.read_text(encoding="utf-8")))
    except (ValidationError, yaml.YAMLError) as exc:
        raise PluginLoadError(f"{source}/spec.yaml is invalid: {exc}") from exc
    if spec.id != folder.name:
        raise PluginLoadError(f"{source}: spec id {spec.id!r} must match the folder name")
    if spec.kind is not kind:
        raise PluginLoadError(f"{source}: spec kind {spec.kind!r} must be {kind!r}")
    has_code = (folder / "plugin.py").is_file()
    if not spec.implemented:
        if has_code:
            raise PluginLoadError(f"{source}: planned plugins must not ship plugin.py")
        return CatalogItem(spec=spec, plugin=None, source=source)
    if not has_code:
        raise PluginLoadError(f"{source}: implemented plugins need plugin.py")
    module = _import_plugin_module(kind, root, folder)
    factory = getattr(module, "make_plugin", None)
    if callable(factory):
        obj: object = factory(spec)
    elif hasattr(module, "PLUGIN"):
        obj = module.PLUGIN
    else:
        raise PluginLoadError(f"{source}/plugin.py defines neither PLUGIN nor make_plugin")
    if not validate(obj):
        raise PluginLoadError(f"{source}/plugin.py does not satisfy the {kind} protocol")
    return CatalogItem(spec=spec, plugin=obj, source=source)


def _import_plugin_module(kind: PluginKind, root: PluginRoot, folder: Traversable) -> ModuleType:
    if root.package is not None:
        return importlib.import_module(f"{root.package}.{folder.name}.plugin")
    if not isinstance(folder, Path):
        raise PluginLoadError(f"{kind}/{folder.name}: outside plugins must be on the filesystem")
    name = f"siege_external_plugins.{kind}.{folder.name}"
    module_spec = importlib.util.spec_from_file_location(name, folder / "plugin.py")
    if module_spec is None or module_spec.loader is None:
        raise PluginLoadError(f"{kind}/{folder.name}: cannot import plugin.py")
    module = importlib.util.module_from_spec(module_spec)
    sys.modules[name] = module
    try:
        module_spec.loader.exec_module(module)
    except Exception:
        del sys.modules[name]
        raise
    return module


def _is_service(obj: object) -> TypeGuard[ServicePlugin]:
    return isinstance(obj, ServicePlugin)


def _is_entry(obj: object) -> TypeGuard[EntryPlugin]:
    return isinstance(obj, EntryPlugin)


def _is_foothold(obj: object) -> TypeGuard[FootholdPlugin]:
    return isinstance(obj, FootholdPlugin)


def _is_noise(obj: object) -> TypeGuard[NoisePlugin]:
    return isinstance(obj, NoisePlugin)


def _is_playbook(obj: object) -> TypeGuard[Playbook]:
    return isinstance(obj, Playbook)


@dataclass(frozen=True)
class Catalog:
    """Every registry the generator draws from."""

    services: Registry[ServicePlugin]
    entries: Registry[EntryPlugin]
    footholds: Registry[FootholdPlugin]
    noise: Registry[NoisePlugin]
    playbooks: Registry[Playbook]

    def registry(self, kind: PluginKind) -> Registry[Any]:
        """The registry for `kind`."""
        registries: dict[PluginKind, Registry[Any]] = {
            PluginKind.SERVICES: self.services,
            PluginKind.ENTRIES: self.entries,
            PluginKind.FOOTHOLDS: self.footholds,
            PluginKind.NOISE: self.noise,
            PluginKind.PLAYBOOKS: self.playbooks,
        }
        return registries[kind]

    def check_references(self) -> None:
        """Raise `PluginLoadError` if an entry names a service that does not exist."""
        for entry_id in self.entries:
            for service in self.entries.spec(entry_id).applies_to_services:
                if service not in self.services:
                    raise PluginLoadError(f"entry {entry_id!r} names unknown service {service!r}")


def _package_root(package: str, folder: str) -> PluginRoot:
    return PluginRoot(path=resources.files(package) / folder, package=f"{package}.{folder}")


def load_catalog(extra_dirs: Mapping[PluginKind, Sequence[Path]] | None = None) -> Catalog:
    """Discover the packaged catalogue, plus plugins in `extra_dirs` (per kind).

    Packaged plugins live in `siege/catalog/<kind>/` and `siege/attacker/playbooks/`.
    """
    extra = extra_dirs or {}

    def roots(kind: PluginKind, package: str) -> list[PluginRoot]:
        return [_package_root(package, kind.value)] + [PluginRoot(p) for p in extra.get(kind, ())]

    catalog = Catalog(
        services=Registry.discover(
            PluginKind.SERVICES, roots(PluginKind.SERVICES, "siege.catalog"), _is_service
        ),
        entries=Registry.discover(
            PluginKind.ENTRIES, roots(PluginKind.ENTRIES, "siege.catalog"), _is_entry
        ),
        footholds=Registry.discover(
            PluginKind.FOOTHOLDS, roots(PluginKind.FOOTHOLDS, "siege.catalog"), _is_foothold
        ),
        noise=Registry.discover(
            PluginKind.NOISE, roots(PluginKind.NOISE, "siege.catalog"), _is_noise
        ),
        playbooks=Registry.discover(
            PluginKind.PLAYBOOKS, roots(PluginKind.PLAYBOOKS, "siege.attacker"), _is_playbook
        ),
    )
    catalog.check_references()
    return catalog
