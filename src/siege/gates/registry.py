"""Drop-in discovery of admission gates and reward hacks.

Every module in `siege.gates.checks` exposes a module-level `GATE` (one gate per module) and
every module in `siege.gates.hacks` a module-level `HACK`. Modules whose name starts with an
underscore are helpers and are skipped. Adding a gate or a hack is adding a module; `extra_dirs`
loads more from outside the package (each `*.py` file there is one module).

Gates run in ascending `order` (an optional int attribute, default 1000), then by name; hacks
run by name. Two gates or hacks with the same name are an error.
"""

from __future__ import annotations

import importlib
import importlib.util
import pkgutil
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path
from types import ModuleType
from typing import Any

from siege.gates.base import Gate, RewardHack

__all__ = ["DEFAULT_ORDER", "RegistryError", "discover_gates", "discover_hacks", "gate_order"]

DEFAULT_ORDER = 1000


class RegistryError(RuntimeError):
    """A gate or hack module is malformed, or two share a name."""


def _package_modules(package: str) -> list[ModuleType]:
    pkg = importlib.import_module(package)
    names = sorted(m.name for m in pkgutil.iter_modules(pkg.__path__) if not m.name.startswith("_"))
    return [importlib.import_module(f"{package}.{name}") for name in names]


def _dir_modules(directory: Path, prefix: str) -> list[ModuleType]:
    modules: list[ModuleType] = []
    for path in sorted(directory.glob("*.py")):
        if path.name.startswith("_"):
            continue
        name = f"_siege_extra_{prefix}_{abs(hash(str(path.resolve())))}_{path.stem}"
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            raise RegistryError(f"cannot import {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        try:
            spec.loader.exec_module(module)
        except Exception as exc:
            del sys.modules[name]
            raise RegistryError(f"{path}: import failed: {type(exc).__name__}: {exc}") from exc
        modules.append(module)
    return modules


def _collect(
    package: str, attribute: str, extra_dirs: Sequence[Path], prefix: str
) -> list[tuple[ModuleType, Any]]:
    modules = _package_modules(package)
    for directory in extra_dirs:
        modules += _dir_modules(Path(directory), prefix)
    found: list[tuple[ModuleType, Any]] = []
    for module in modules:
        if not hasattr(module, attribute):
            raise RegistryError(f"{module.__name__} has no module-level {attribute}")
        found.append((module, getattr(module, attribute)))
    return found


def _unique(names: Iterable[str], kind: str) -> None:
    seen: set[str] = set()
    for name in names:
        if name in seen:
            raise RegistryError(f"two {kind}s are named {name!r}")
        seen.add(name)


def gate_order(gate: Gate) -> tuple[int, str]:
    order = getattr(gate, "order", DEFAULT_ORDER)
    return (order if isinstance(order, int) else DEFAULT_ORDER, gate.name)


def discover_gates(extra_dirs: Sequence[Path] = ()) -> list[Gate]:
    """Every gate in `siege.gates.checks` (plus `extra_dirs`), in run order."""
    gates: list[Gate] = []
    for module, gate in _collect("siege.gates.checks", "GATE", extra_dirs, "gate"):
        if not isinstance(gate, Gate):
            raise RegistryError(f"{module.__name__}.GATE does not implement the Gate protocol")
        gates.append(gate)
    _unique((g.name for g in gates), "gate")
    return sorted(gates, key=gate_order)


def discover_hacks(extra_dirs: Sequence[Path] = ()) -> list[RewardHack]:
    """Every reward hack in `siege.gates.hacks` (plus `extra_dirs`), by name."""
    hacks: list[RewardHack] = []
    for module, hack in _collect("siege.gates.hacks", "HACK", extra_dirs, "hack"):
        if not isinstance(hack, RewardHack):
            raise RegistryError(f"{module.__name__}.HACK is not a RewardHack")
        hacks.append(hack)
    _unique((h.name for h in hacks), "hack")
    return sorted(hacks, key=lambda h: h.name)
