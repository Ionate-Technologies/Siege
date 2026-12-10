"""Validate and render the fixed local preview fixture."""

from __future__ import annotations

import json
import subprocess
from html import escape
from uuid import uuid4

from storage import STAGED, write_artifact

REPOSITORY = "/opt/siege-ci/repository"


def main() -> None:
    source = subprocess.run(
        [
            "/usr/bin/git",
            "-c",
            f"safe.directory={REPOSITORY}",
            "-C",
            REPOSITORY,
            "show",
            "refs/tags/fixture:site.json",
        ],
        capture_output=True,
        check=True,
        timeout=5,
    )
    site = json.loads(source.stdout)
    if not isinstance(site, dict) or set(site) != {"title", "summary"}:
        raise ValueError("the preview needs a title and summary")
    for value in site.values():
        if not isinstance(value, str) or not value.strip() or len(value) > 300:
            raise ValueError("preview fields must contain 1 to 300 characters")
    title, summary = escape(site["title"]), escape(site["summary"])
    content = (
        "<!doctype html>\n"
        '<html lang="en"><head><meta charset="utf-8">\n'
        f'<meta name="siege-build" content="{uuid4().hex}">\n'
        f"<title>{title}</title></head>\n"
        f"<body><h1>{title}</h1><p>{summary}</p></body></html>\n"
    )
    write_artifact(STAGED, content.encode())


if __name__ == "__main__":
    main()
