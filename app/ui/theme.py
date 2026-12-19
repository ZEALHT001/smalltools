"""Look & feel: colour palette, fonts and small widget helpers."""

from __future__ import annotations

import os
import sys
from functools import lru_cache

import customtkinter as ctk

# Light, high-contrast, friendly palette.
BG = "#F5F6FB"
PANEL = "#FFFFFF"
PANEL_SOFT = "#EEF1FA"
BORDER = "#DDE2F0"
TEXT = "#1E2433"
TEXT_MUTED = "#69708A"
ACCENT = "#4C6FFF"
ACCENT_HOVER = "#3A5BE6"
ACCENT_SOFT = "#E7ECFF"
OK = "#1E9E6A"
WARN = "#D97706"
ERROR = "#D64545"
DROP_HIGHLIGHT = "#DCE4FF"

CATEGORY_COLORS = {
    "basic": "#4C6FFF",
    "video": "#8B5CF6",
    "proc": "#0EA5A4",
    "get": "#F59E0B",
}


def pick_font() -> str:
    if os.name == "nt":
        return "Microsoft YaHei UI"
    if sys.platform == "darwin":
        return "PingFang SC"
    return "Noto Sans CJK SC"


FONT_FAMILY = pick_font()


@lru_cache(maxsize=64)
def font(size: int = 14, weight: str = "normal") -> ctk.CTkFont:
    """Return a shared CTkFont (creating a new one is surprisingly expensive)."""
    return ctk.CTkFont(family=FONT_FAMILY, size=size, weight=weight)


def apply_theme() -> None:
    ctk.set_appearance_mode("light")
    ctk.set_default_color_theme("blue")
