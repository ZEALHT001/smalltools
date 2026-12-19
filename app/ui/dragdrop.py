"""Drag-and-drop helpers built on tkinterdnd2."""

from __future__ import annotations

from pathlib import Path
from typing import Callable

try:
    import tkinterdnd2
except Exception:  # pragma: no cover - optional at runtime
    tkinterdnd2 = None

DND_AVAILABLE = tkinterdnd2 is not None


def enable_dnd(widget) -> bool:
    """Initialise the TkDND machinery on a Toplevel/Tk root (idempotent)."""
    if tkinterdnd2 is None:
        return False
    try:
        if not getattr(widget, "_dnd_ready", False):
            widget.TkdndVersion = tkinterdnd2.TkinterDnD._require(widget)
            widget._dnd_ready = True
        return True
    except Exception:
        return False


def _split_tcl_list(text: str) -> list[str]:
    """Parse a TkDND ``%D`` payload using Tcl list rules (braces and backslashes)."""
    items: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        while i < n and text[i] in " \t\r\n":
            i += 1
        if i >= n:
            break
        if text[i] == "{":
            depth = 0
            buf: list[str] = []
            i += 1
            while i < n:
                ch = text[i]
                if ch == "\\" and i + 1 < n and text[i + 1] in "\\{}":
                    buf.append(text[i + 1])
                    i += 2
                    continue
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    if depth == 0:
                        i += 1
                        break
                    depth -= 1
                buf.append(ch)
                i += 1
            items.append("".join(buf))
        else:
            buf = []
            while i < n and text[i] not in " \t\r\n":
                ch = text[i]
                if ch == "\\" and i + 1 < n and text[i + 1] in " \\{}":
                    buf.append(text[i + 1])
                    i += 2
                    continue
                buf.append(ch)
                i += 1
            items.append("".join(buf))
    return items


def _normalise(raw: str) -> Path | None:
    raw = raw.strip().strip('"')
    if not raw:
        return None
    if raw.startswith("file://"):
        from urllib.parse import unquote, urlparse

        parsed = urlparse(raw)
        path = unquote(parsed.path)
        if os.name == "nt" and len(path) >= 3 and path[0] == "/" and path[2] == ":":
            path = path[1:]
        raw = path
    return Path(raw)


def parse_drop_data(data) -> list[Path]:
    """Convert TkDND's ``%D`` payload into a list of ``Path`` objects.

    Handles multiple files, brace-quoted names with spaces, backslash-escaped
    spaces, ``file://`` URIs and NUL-separated payloads.
    """
    paths: list[Path] = []
    if not data:
        return paths
    if isinstance(data, (list, tuple)):
        raw_items = [str(x) for x in data]
    else:
        text = str(data)
        if "\x00" in text:
            raw_items = text.split("\x00")
        else:
            try:
                raw_items = _split_tcl_list(text)
            except Exception:
                raw_items = [text]
    for item in raw_items:
        path = _normalise(item)
        if path is not None:
            paths.append(path)
    # De-duplicate while keeping order (Windows can deliver the same file twice
    # when both the window and a child widget are registered).
    seen: set[str] = set()
    unique: list[Path] = []
    for p in paths:
        key = str(p)
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


import os  # noqa: E402  (used by parse_drop_data on some platforms)
