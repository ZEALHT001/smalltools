"""Rotating textual log written under the user data directory."""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from .core.paths import log_dir

LOG_FILE = "music_toolbox.log"
_configured = False


def get_logger(name: str = "music_toolbox") -> logging.Logger:
    global _configured
    logger = logging.getLogger(name)
    if not _configured:
        try:
            handler = RotatingFileHandler(
                log_dir() / LOG_FILE, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
            )
            handler.setFormatter(
                logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
            )
            root = logging.getLogger("music_toolbox")
            root.setLevel(logging.INFO)
            root.addHandler(handler)
            root.propagate = False
        except Exception:
            pass
        _configured = True
    return logging.getLogger(name)
