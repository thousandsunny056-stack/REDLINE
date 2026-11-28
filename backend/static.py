"""Resolve a URL path to a file inside the static frontend directory, or to nothing."""
from __future__ import annotations

import mimetypes
from pathlib import Path
from typing import Optional
from urllib.parse import unquote

INDEX = "index.html"
TEXT_TYPES = ("text/", "application/javascript", "application/json")


def resolve_static(root: Path, url_path: str) -> Optional[Path]:
    """The file for ``url_path``: never a hidden file and never anything outside ``root`` (symlinks resolved)."""
    parts = [part for part in unquote(url_path).split("/") if part]
    if any(part.startswith(".") or "\\" in part or "\0" in part for part in parts):
        return None
    try:
        target = root.joinpath(*parts)
        if target.is_dir():
            target = target / INDEX
        resolved, base = target.resolve(), root.resolve()
        if base not in resolved.parents or not resolved.is_file():
            return None
    except (OSError, ValueError):
        return None
    return resolved


def content_type(path: Path) -> str:
    kind = mimetypes.guess_type(path.name)[0]
    if kind is None:
        return "application/octet-stream"
    return kind + "; charset=utf-8" if kind.startswith(TEXT_TYPES) else kind
