"""Ordering and validation for ordinary service dependencies in a fleet."""

from __future__ import annotations

from collections.abc import Sequence
from graphlib import CycleError, TopologicalSorter

from siege.catalog.protocols import ServicePlugin
from siege.catalog.registry import Registry
from siege.fleet.spec import HostSpec


def provision_order(
    hosts: Sequence[HostSpec], services: Registry[ServicePlugin]
) -> tuple[HostSpec, ...]:
    """Order hosts after their providers, rejecting absent or ambiguous providers."""
    hosts_by_name = {host.name: host for host in hosts}
    hosts_by_service: dict[str, list[str]] = {}
    for host in hosts:
        hosts_by_service.setdefault(host.service, []).append(host.name)

    graph: dict[str, list[str]] = {}
    for host in hosts:
        graph[host.name] = []
        for dependency in services.spec(host.service).requires_services:
            providers = hosts_by_service.get(dependency, [])
            if len(providers) != 1:
                raise ValueError(
                    f"{host.name} needs exactly one {dependency!r} host, got {providers}"
                )
            graph[host.name].append(providers[0])

    try:
        return tuple(hosts_by_name[name] for name in TopologicalSorter(graph).static_order())
    except CycleError as exc:
        raise ValueError(f"fleet has cyclic service dependencies: {exc.args[1]}") from exc
