"""PRD non-goal: no trainable attacker or self-play, even as a stub."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATTERN = re.compile(r"self[-_ ]?play", re.IGNORECASE)


def test_no_self_play_in_training_or_adapters() -> None:
    files = sorted((ROOT / "training").glob("*.py"))
    files += sorted((ROOT / "src" / "siege" / "adapters").rglob("*.py"))
    assert files
    offenders = [
        f"{path.relative_to(ROOT)}:{n}"
        for path in files
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        if PATTERN.search(line)
    ]
    assert not offenders, offenders
