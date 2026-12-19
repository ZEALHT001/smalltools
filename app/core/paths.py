"""Small helpers shared across the application."""

from __future__ import annotations

import os
import sys
from pathlib import Path

APP_FOLDER = "MusicToolbox"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"))


def resource_root() -> Path:
    """Directory that contains bundled read-only resources."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS")) / "resources"
    return Path(__file__).resolve().parent.parent / "resources"


def resource_path(*parts: str) -> Path:
    return resource_root().joinpath(*parts)


_data_dir_cache: tuple[str, Path] | None = None


def data_dir() -> Path:
    """Per-user writable data directory (%APPDATA%\\MusicToolbox on Windows).

    The resolved path is cached: every settings read used to recompute the
    platform directory and call ``mkdir`` again.
    """
    global _data_dir_cache
    override = os.environ.get("MUSICTOOLBOX_DATA_DIR") or ""
    if _data_dir_cache is not None and _data_dir_cache[0] == override:
        return _data_dir_cache[1]
    if override:
        base = Path(override)
    elif os.name == "nt":
        base = Path(os.environ.get("APPDATA") or Path.home()) / APP_FOLDER
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / APP_FOLDER
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / APP_FOLDER
    try:
        base.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    _data_dir_cache = (override, base)
    return base


def config_path() -> Path:
    return data_dir() / "config.json"


def log_dir() -> Path:
    d = data_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cache_dir() -> Path:
    d = data_dir() / "cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def desktop_dir() -> Path:
    if os.name == "nt":
        try:
            import ctypes

            buf = ctypes.create_unicode_buffer(260)
            # CSIDL_DESKTOPDIRECTORY = 0x10
            if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) == 0:
                return Path(buf.value)
        except Exception:
            pass
    return Path.home() / "Desktop"


def default_output_dir() -> Path:
    p = desktop_dir() / "音乐工具箱输出"
    try:
        p.mkdir(parents=True, exist_ok=True)
    except OSError:
        p = data_dir() / "output"
        p.mkdir(parents=True, exist_ok=True)
    return p


def human_duration(seconds: float | None) -> str:
    if seconds is None or seconds <= 0:
        return "--:--"
    total = int(round(seconds))
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def human_size(num: float | None) -> str:
    if not num or num <= 0:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if num < 1024 or unit == "GB":
            return f"{num:.0f} {unit}" if unit == "B" else f"{num:.1f} {unit}"
        num /= 1024.0
    return ""
