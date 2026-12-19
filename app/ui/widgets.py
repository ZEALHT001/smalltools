"""Tiny helpers for widget geometry and styling."""

from __future__ import annotations

import tkinter as tk


def center_window(win, width: int, height: int, parent=None) -> None:
    try:
        win.update_idletasks()
        if parent is not None:
            px, py = parent.winfo_rootx(), parent.winfo_rooty()
            pw, ph = parent.winfo_width(), parent.winfo_height()
            x = px + max(0, (pw - width) // 2)
            y = py + max(0, (ph - height) // 2)
        else:
            sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
            x = max(0, (sw - width) // 2)
            y = max(0, (sh - height) // 3)
        win.geometry(f"{width}x{height}+{x}+{y}")
    except Exception:
        pass


def clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))
