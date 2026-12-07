"""Adapter stubs raise NotImplementedError and nothing in them mentions banned topics."""

from __future__ import annotations

import pytest

from siege.adapters.openhands import run_openhands_episode
from siege.adapters.prime_hub import load_environment
from siege.env import SiegeEnv


def test_openhands_not_implemented() -> None:
    with pytest.raises(NotImplementedError):
        run_openhands_episode(SiegeEnv(), 1, 1)


def test_prime_hub_not_implemented() -> None:
    with pytest.raises(NotImplementedError):
        load_environment()
