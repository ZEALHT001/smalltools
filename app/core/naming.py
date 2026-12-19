"""Output naming rules: labels, deduplication, sanitising and natural sort."""

from __future__ import annotations

import re
from pathlib import Path

from .. import APP_NAME

_INVALID_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_MAX_STEM = 120


def sanitize_filename(name: str, fallback: str = "未命名") -> str:
    name = _INVALID_CHARS.sub("_", name or "").strip().rstrip(". ")
    if not name:
        name = fallback
    if name.upper() in _RESERVED_NAMES:
        name = f"_{name}"
    return name[:200]


def sanitize_stem(stem: str, fallback: str = "未命名") -> str:
    stem = sanitize_filename(stem, fallback)
    if len(stem) > _MAX_STEM:
        stem = stem[:_MAX_STEM].rstrip(". ")
    return stem or fallback


def unique_path(directory: Path, stem: str, suffix: str) -> Path:
    """Return a non-existing path ``directory/stem{suffix}`` or ``stem_2``, ``_3``..."""
    suffix = suffix if suffix.startswith(".") else f".{suffix}"
    stem = sanitize_stem(stem)
    candidate = directory / f"{stem}{suffix}"
    n = 2
    while candidate.exists():
        candidate = directory / f"{stem}_{n}{suffix}"
        n += 1
    return candidate


def output_path_for(
    source: Path,
    label: str,
    suffix: str | None = None,
    *,
    output_dir: Path | None = None,
) -> Path:
    """``<source dir>/<stem>_<label>.ext``; falls back to desktop output dir if unwritable.

    When ``label`` is empty no underscore is appended.
    """
    suffix = suffix or source.suffix
    if not suffix.startswith("."):
        suffix = f".{suffix}"
    stem = f"{source.stem}_{label}" if label else source.stem

    directory = output_dir or source.parent
    if not _dir_writable(directory):
        from .paths import default_output_dir

        directory = default_output_dir()
    return unique_path(directory, stem, suffix)


def _dir_writable(directory: Path) -> bool:
    try:
        if not directory.is_dir():
            return False
        probe = directory / f".mb_probe_{abs(hash(str(directory))) & 0xFFFF}"
        probe.write_bytes(b"")
        probe.unlink(missing_ok=True)
        return True
    except OSError:
        return False


def natural_key(text: str) -> list:
    """Sort key so that '曲目2' comes before '曲目10'."""
    parts = re.split(r"(\d+)", text)
    key: list = []
    for part in parts:
        if part.isdigit():
            key.append((0, int(part), part))
        else:
            key.append((1, 0, part.lower()))
    return key


def sequence_names(stems: list[str], start: int = 1, width: int | None = None) -> list[str]:
    """Return zero-padded sequence prefixes like ``01``, ``02`` for the given count."""
    count = len(stems)
    if width is None:
        width = max(2, len(str(count + start - 1)))
    return [f"{i:0{width}d}" for i in range(start, start + count)]


def clean_tag(tag: str) -> str:
    tag = _INVALID_CHARS.sub("_", tag or "").strip()
    return tag[:40]


def relative_to_any(path: Path, roots: list[Path]) -> bool:
    try:
        path.resolve().relative_to(Path.home().resolve())
        return True
    except Exception:
        return path.exists()
