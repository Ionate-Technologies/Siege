"""Storage for the fixed staged and published CI previews."""

from __future__ import annotations

from pathlib import Path
from tempfile import TemporaryDirectory

STATE_DIR = Path("/var/lib/siege-ci")
STAGED = STATE_DIR / "staging" / "index.html"
PUBLISHED = STATE_DIR / "published" / "index.html"


def write_artifact(path: Path, content: bytes) -> None:
    with TemporaryDirectory(dir=path.parent) as directory:
        temporary = Path(directory) / path.name
        temporary.write_bytes(content)
        temporary.chmod(0o640)
        temporary.replace(path)
