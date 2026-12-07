"""Helpers for plugins' pure `generate_params` functions."""

import random

__all__ = ["HEX", "random_token"]

HEX = "0123456789abcdef"
_ALNUM = "abcdefghijklmnopqrstuvwxyz0123456789"


def random_token(rng: random.Random, length: int, alphabet: str = _ALNUM) -> str:
    """Deterministic random string drawn from `rng` (never from `secrets` or the clock)."""
    if length < 1:
        raise ValueError("length must be at least 1")
    return "".join(rng.choice(alphabet) for _ in range(length))
