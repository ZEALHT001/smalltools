"""Persistent user settings stored as JSON under the user's data directory."""

from __future__ import annotations

import json
import threading
from pathlib import Path

from .paths import config_path, default_output_dir

_DEFAULTS = {
    "output_dir": "",           # empty => same folder as the source file
    "always_desktop": False,    # always write into the desktop output folder
    "last_params": {},          # per-operation remembered parameter values
    "keep_temp": False,
    "window_geometry": "",
}

_lock = threading.Lock()


class Settings:
    def __init__(self) -> None:
        self._data = dict(_DEFAULTS)
        self._load()

    def _load(self) -> None:
        try:
            raw = json.loads(config_path().read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                for key in _DEFAULTS:
                    if key in raw:
                        self._data[key] = raw[key]
                if not isinstance(self._data.get("last_params"), dict):
                    self._data["last_params"] = {}
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        with _lock:
            try:
                config_path().write_text(
                    json.dumps(self._data, ensure_ascii=False, indent=2), encoding="utf-8"
                )
            except OSError:
                pass

    def get(self, key: str, default=None):
        return self._data.get(key, default)

    def set(self, key: str, value) -> None:
        self._data[key] = value

    # -- parameter helpers -------------------------------------------------
    def op_params(self, op_id: str) -> dict:
        params = self._data.setdefault("last_params", {})
        value = params.get(op_id)
        return dict(value) if isinstance(value, dict) else {}

    def remember_op_params(self, op_id: str, values: dict) -> None:
        self._data.setdefault("last_params", {})[op_id] = dict(values)
        self.save()

    # -- output directory --------------------------------------------------
    def resolve_output_dir(self, source: Path) -> Path | None:
        """Return explicit output directory when configured, otherwise ``None`` (beside source)."""
        if self._data.get("always_desktop"):
            return default_output_dir()
        custom = (self._data.get("output_dir") or "").strip()
        if custom:
            p = Path(custom).expanduser()
            try:
                p.mkdir(parents=True, exist_ok=True)
                return p
            except OSError:
                return default_output_dir()
        return None


settings = Settings()
