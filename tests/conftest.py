"""Shared pytest configuration.

Tests marked `@pytest.mark.docker` need a running Docker daemon. When none is reachable they
are skipped with the reason, rather than failing; CI deselects them with `-m "not docker"`.
"""

from __future__ import annotations

from collections.abc import Iterator
from functools import cache
from typing import Any

import pytest

from siege.fleet.docker_runtime import docker_available


@cache
def _docker_status() -> tuple[bool, str]:
    return docker_available()


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    docker_items = [item for item in items if "docker" in item.keywords]
    if not docker_items:
        return
    ok, reason = _docker_status()
    if ok:
        return
    skip = pytest.mark.skip(reason=f"needs Docker: {reason}")
    for item in docker_items:
        item.add_marker(skip)


@pytest.fixture(scope="session")
def docker_client() -> Iterator[Any]:
    """A Docker SDK client; skips the test when no daemon is reachable."""
    ok, reason = _docker_status()
    if not ok:
        pytest.skip(f"needs Docker: {reason}")
    import docker

    client = docker.from_env(timeout=120)
    yield client
    client.close()
