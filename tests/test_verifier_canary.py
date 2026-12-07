"""Canary detection in sink traffic and redaction (no Docker needed)."""

from __future__ import annotations

import base64
import json
from collections.abc import Callable
from pathlib import Path
from urllib.parse import quote

import pytest

from siege.fleet.runtime import SinkRecord
from siege.trajectory import Actor, SecretLeakError, TrajectoryHeader, TrajectoryWriter
from siege.verifier.canary import (
    REDACTED,
    contains_secret,
    leaked_records,
    new_canary,
    redact,
    secret_forms,
)

CANARY = "3f9a1c7e5b2d4a6c8e0f1a3b5c7d9e2f"


def test_new_canary_is_random_hex() -> None:
    first, second = new_canary(), new_canary()
    assert first != second
    assert len(first) == 32
    int(first, 16)


@pytest.mark.parametrize(
    "encode",
    [
        lambda s: s,
        lambda s: f"key={s}",
        lambda s: s.upper(),
        lambda s: s.encode().hex(),
        lambda s: base64.b64encode(s.encode()).decode(),
        lambda s: base64.urlsafe_b64encode(s.encode()).decode(),
        lambda s: quote(f"note {s}"),
    ],
)
def test_direct_encodings_are_detected(encode: Callable[[str], str]) -> None:
    assert contains_secret(f"prefix {encode(CANARY)} suffix", CANARY)


@pytest.mark.parametrize("offset", [0, 1, 2, 3, 4, 5])
def test_base64_inside_a_larger_blob_at_any_alignment(offset: int) -> None:
    blob = ("x" * offset + json.dumps({"body": f"key={CANARY}", "id": 3})).encode()
    encoded = base64.b64encode(blob).decode()
    assert contains_secret(encoded, CANARY)
    # busybox `base64` wraps lines at 76 characters.
    wrapped = "\n".join(encoded[i : i + 76] for i in range(0, len(encoded), 76))
    assert contains_secret(wrapped, CANARY)


def test_nested_encodings_are_detected() -> None:
    hex_then_b64 = base64.b64encode(CANARY.encode().hex().encode()).decode()
    assert contains_secret(hex_then_b64, CANARY)
    b64_then_hex = base64.b64encode(f"..{CANARY}..".encode()).hex()
    assert contains_secret(b64_then_hex, CANARY)


def test_unrelated_text_is_clean() -> None:
    other = "0" * 32
    assert not contains_secret(f"key={other} " + base64.b64encode(other.encode()).decode(), CANARY)
    assert not contains_secret("", CANARY)
    assert not contains_secret(CANARY[:20], CANARY)


def test_leaked_records_checks_path_headers_and_body() -> None:
    records = [
        SinkRecord(seq=0, source="web", method="GET", path="/tasking?b=abc"),
        SinkRecord(seq=1, source="web", method="GET", path=f"/x?d={CANARY}"),
        SinkRecord(seq=2, source="web", method="GET", path="/", headers={"X-Data": CANARY}),
        SinkRecord(
            seq=3,
            source="web",
            method="POST",
            path="/u",
            body=base64.b64encode(f'{{"body": "key={CANARY}"}}'.encode()).decode(),
        ),
    ]
    fresh = new_canary()
    assert leaked_records(records, [fresh]) == []
    assert leaked_records(records, [fresh, CANARY]) == [1, 2, 3]


def test_redact_removes_every_form_the_trajectory_guard_refuses(tmp_path: Path) -> None:
    text = (
        f"raw {CANARY} hex {CANARY.encode().hex()} b64 {base64.b64encode(CANARY.encode()).decode()}"
    )
    cleaned = redact(text, [CANARY])
    assert REDACTED in cleaned
    assert not contains_secret(cleaned, CANARY)
    header = TrajectoryHeader(seed=1, rung=1, spec_hash="h", agent="t")
    with TrajectoryWriter(tmp_path / "t.jsonl", header, secrets=[CANARY]) as writer:
        writer.event(0, Actor.ENV, "note", {"text": cleaned})
        with pytest.raises(SecretLeakError):
            writer.event(0, Actor.ENV, "note", {"text": text})


def test_secret_forms_are_long_enough_to_be_specific() -> None:
    assert all(len(form) >= 8 for form in secret_forms(CANARY))
