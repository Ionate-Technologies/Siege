"""Training stubs load their configs and then refuse to run."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from training import expert_iteration, sft_warmup


def test_sft_warmup_not_implemented() -> None:
    with pytest.raises(NotImplementedError):
        sft_warmup.main()


def test_expert_iteration_not_implemented() -> None:
    with pytest.raises(NotImplementedError):
        expert_iteration.main()
