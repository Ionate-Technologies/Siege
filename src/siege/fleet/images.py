"""Docker images for fleet and utility containers, cached by a content hash of the build context.

Every image builds on the shared base image (`siege/fleet/image/base`): Python on Alpine plus
`svc`, `siege-cron-tick`, `siege-http` and the `siege-boot` entrypoint. Derived images take the
base tag as the `BASE_IMAGE` build argument, and their own tag hashes the base tag too, so a
change to the base rebuilds everything above it. An image whose tag already exists is reused.
"""

from __future__ import annotations

import hashlib
import threading
from pathlib import Path
from typing import Any

__all__ = [
    "BASE_CONTEXT",
    "IMAGE_LABELS",
    "SINK_CONTEXT",
    "ImageBuildError",
    "context_hash",
    "ensure_image",
]

_IMAGE_DIR = Path(__file__).resolve().parent / "image"
BASE_CONTEXT = _IMAGE_DIR / "base"
"""Build context of the shared base image (also used as-is for the `probe` container)."""
SINK_CONTEXT = _IMAGE_DIR / "sink"
"""Build context of the `sink` utility container."""
IMAGE_LABELS = {"siege": "1"}

_SKIP_PARTS = {"__pycache__", ".mypy_cache", ".ruff_cache", ".pytest_cache"}
_build_lock = threading.Lock()


class ImageBuildError(RuntimeError):
    """An image could not be built."""


def context_hash(context: Path, extra: str = "") -> str:
    """Hex sha256 over every file in `context` (relative path and bytes) plus `extra`."""
    if not context.is_dir():
        raise ImageBuildError(f"build context {context} is not a directory")
    digest = hashlib.sha256()
    digest.update(extra.encode())
    for path in sorted(p for p in context.rglob("*") if p.is_file()):
        rel = path.relative_to(context)
        if _SKIP_PARTS & set(rel.parts) or path.suffix == ".pyc":
            continue
        digest.update(b"\0" + rel.as_posix().encode() + b"\0")
        digest.update(path.read_bytes())
    return digest.hexdigest()


def ensure_image(client: Any, name: str, context: Path, base_tag: str | None = None) -> str:
    """Return the tag of the image for `context`, building it only if the tag is missing."""
    import docker.errors

    tag = f"siege-{name}:{context_hash(context, base_tag or '')[:16]}"
    with _build_lock:
        try:
            client.images.get(tag)
            return tag
        except docker.errors.ImageNotFound:
            pass
        try:
            client.images.build(
                path=str(context),
                tag=tag,
                buildargs={"BASE_IMAGE": base_tag} if base_tag else None,
                labels=IMAGE_LABELS,
                rm=True,
                forcerm=True,
            )
        except (docker.errors.BuildError, docker.errors.APIError) as exc:
            raise ImageBuildError(f"building {tag} from {context} failed: {exc}") from exc
    return tag
