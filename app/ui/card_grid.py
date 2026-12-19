"""Lightweight operation card grid drawn on a single Tk canvas.

The old implementation created five CustomTkinter widgets per card (24 cards
at startup plus another 24 on every category switch).  Drawing directly on one
canvas keeps the whole grid to a single Tk widget, so window creation, category
switching and hover highlighting stay in the low-millisecond range.
"""

from __future__ import annotations

import math
import sys
import tkinter as tk
from dataclasses import dataclass, field
from typing import Callable, Sequence

from . import theme

# Base sizes in CSS-like pixels (before DPI scaling).
CARD_H = 126
CARD_GAP = 12
GRID_PAD = 6
MIN_COL_W = 230
MAX_COLS = 3
HEADER_H = 30
HEADER_GAP = 2


@dataclass(frozen=True)
class CardBox:
    op: object
    color: str
    x: int
    y: int
    w: int
    h: int


@dataclass
class Layout:
    boxes: list[CardBox] = field(default_factory=list)
    headings: list[tuple[str, int, int]] = field(default_factory=list)
    height: int = 0
    columns: int = 1


def compute_layout(
    sections: Sequence[tuple[str | None, Sequence[tuple[object, str]]]],
    width: int,
    scale: float = 1.0,
) -> Layout:
    """Lay out card sections for a canvas of ``width`` pixels.

    ``sections`` is a list of ``(heading, [(op, color), ...])``.  The function
    is pure (no Tk required) so it can be unit tested.
    """
    scale = scale if scale and scale > 0 else 1.0
    gap = max(1, round(CARD_GAP * scale))
    pad = max(0, round(GRID_PAD * scale))
    card_h = max(1, round(CARD_H * scale))
    header_h = max(1, round(HEADER_H * scale))
    min_col_w = max(1, round(MIN_COL_W * scale))
    width = max(1, int(width))
    available = max(1, width - 2 * pad)
    columns = max(1, min(MAX_COLS, int((available + gap) // (min_col_w + gap))))
    col_w = round((available - gap * (columns - 1)) / columns)

    layout = Layout(columns=columns)
    y = pad
    for title, items in sections:
        items = [(op, color) for op, color in items]
        if not items:
            continue
        if title:
            layout.headings.append((title, pad + round(6 * scale), y))
            y += header_h
        for index, (op, color) in enumerate(items):
            row, col = divmod(index, columns)
            x = pad + col * (col_w + gap)
            box_y = y + row * (card_h + gap)
            layout.boxes.append(CardBox(op=op, color=color, x=x, y=box_y, w=col_w, h=card_h))
        rows = math.ceil(len(items) / columns)
        y += rows * (card_h + gap)
    layout.height = y + pad
    return layout


def _font_tuple(size: int, weight: str, scale: float):
    font = theme.font(size, weight)
    return font.create_scaled_tuple(scale)


def _rounded_rect(canvas: tk.Canvas, x1: int, y1: int, x2: int, y2: int, radius: int, **kwargs):
    r = max(1, min(radius, (x2 - x1) // 2, (y2 - y1) // 2))
    points = [
        x1 + r, y1,
        x2 - r, y1,
        x2, y1,
        x2, y1 + r,
        x2, y2 - r,
        x2, y2,
        x2 - r, y2,
        x1 + r, y2,
        x1, y2,
        x1, y2 - r,
        x1, y1 + r,
        x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=10, **kwargs)


class CardGrid(tk.Canvas):
    """Scrollable canvas showing every operation as a draggable/clickable card."""

    def __init__(
        self,
        parent,
        on_click: Callable[[object], None],
        on_hover: Callable[[object | None], None] | None = None,
    ):
        super().__init__(
            parent,
            bg=theme.BG,
            highlightthickness=0,
            bd=0,
        )
        self._on_click = on_click
        self._on_hover = on_hover
        self._sections: list[tuple[str | None, list[tuple[object, str]]]] = []
        self._layout = Layout()
        self._bg_items: dict[str, int] = {}
        self._colors: dict[str, str] = {}
        self._hovered: object | None = None
        self._drop_target: object | None = None
        self._redraw_job: str | None = None
        self._drawn_width = 0

        # Register with CustomTkinter's scaling tracker so switching DPI
        # monitors rescales the canvas drawing like the rest of the UI.
        try:
            from customtkinter.windows.widgets.scaling import ScalingTracker

            self._scale = ScalingTracker.get_widget_scaling(self)
            ScalingTracker.add_widget(self._set_scaling, self)
            self._track_scaling = True
        except Exception:
            self._scale = 1.0
            self._track_scaling = False

        self.bind("<Configure>", self._on_configure)
        self.bind("<Motion>", self._on_motion)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click_event)
        # Mouse wheel is bound globally in Tk on Windows/macOS and follows the
        # pointer location, so filter by whether the pointer is over us.
        self.bind_all("<MouseWheel>", self._on_wheel, add="+")
        self.bind_all("<Button-4>", self._on_wheel_linux, add="+")
        self.bind_all("<Button-5>", self._on_wheel_linux, add="+")

    # ------------------------------------------------------------ scaling
    def _set_scaling(self, widget_scaling: float, _window_scaling: float) -> None:
        new_scale = widget_scaling or 1.0
        if abs(new_scale - self._scale) < 1e-6:
            return
        self._scale = new_scale
        self._drawn_width = 0
        self._schedule_redraw()

    # ------------------------------------------------------------ content
    def set_sections(self, sections: Sequence[tuple[str | None, Sequence[tuple[object, str]]]]) -> None:
        self._sections = [(title, list(items)) for title, items in sections]
        self._drawn_width = 0
        self._hovered = None
        try:
            self.yview_moveto(0.0)
        except Exception:
            pass
        if self._drop_target is not None and not any(
            box.op is self._drop_target for box in self._layout.boxes
        ):
            self._drop_target = None
        self._schedule_redraw()

    def _schedule_redraw(self) -> None:
        if self._redraw_job is None:
            try:
                self._redraw_job = self.after_idle(self._redraw_now)
            except Exception:
                self._redraw_job = None

    def _redraw_now(self) -> None:
        self._redraw_job = None
        try:
            width = self.winfo_width()
        except Exception:
            return
        if width <= 1:
            width = max(1, self.winfo_reqwidth() or 900)
        if width == self._drawn_width and self._layout.boxes:
            # Height-only resizes do not change the grid; skip repainting.
            canvas_h = max(self._layout.height, self.winfo_height() or 1)
            self.configure(scrollregion=(0, 0, width, canvas_h))
            return
        self._drawn_width = width
        self._layout = compute_layout(self._sections, width, self._scale)
        self.delete("all")
        self._bg_items.clear()
        self._colors.clear()
        canvas_w = width
        canvas_h = max(self._layout.height, self.winfo_height() or 1)
        for title, x, y in self._layout.headings:
            self.create_text(
                x,
                y,
                text=title,
                anchor="nw",
                fill=theme.TEXT,
                font=_font_tuple(15, "bold", self._scale),
            )
        for box in self._layout.boxes:
            self._draw_card(box)
        self.configure(scrollregion=(0, 0, canvas_w, canvas_h))
        if self._drop_target is not None:
            self._apply_highlight(self._drop_target, True)
        elif self._hovered is not None:
            self._apply_hover(self._hovered, True)

    def _draw_card(self, box: CardBox) -> None:
        s = self._scale
        op = box.op
        x1, y1 = box.x, box.y
        x2, y2 = box.x + box.w, box.y + box.h
        radius = round(16 * s)
        bg = _rounded_rect(
            self, x1, y1, x2, y2, radius,
            fill=theme.PANEL, outline=theme.BORDER, width=1,
        )
        key = getattr(op, "id", str(id(op)))
        self._bg_items[key] = bg
        self._colors[key] = box.color

        pad = round(14 * s)
        icon_size = round(44 * s)
        _rounded_rect(
            self, x1 + pad, y1 + round(12 * s), x1 + pad + icon_size, y1 + round(12 * s) + icon_size,
            round(10 * s), fill=theme.PANEL_SOFT, outline=theme.PANEL_SOFT,
        )
        self.create_text(
            x1 + pad + icon_size / 2, y1 + round(12 * s) + icon_size / 2,
            text=op.icon, fill=box.color,
            font=_font_tuple(24, "normal", s),
        )
        self.create_text(
            x1 + pad + icon_size + round(10 * s), y1 + round(14 * s),
            text=op.title, anchor="nw", fill=theme.TEXT,
            font=_font_tuple(16, "bold", s),
            width=max(20, box.w - (pad * 2 + icon_size + round(10 * s))),
        )
        self.create_text(
            x1 + round(16 * s), y1 + round(64 * s),
            text=op.subtitle, anchor="nw", fill=theme.TEXT_MUTED,
            font=_font_tuple(12, "normal", s),
            width=max(20, box.w - round(32 * s)),
            justify="left",
        )

    def _apply_highlight(self, op: object, on: bool) -> None:
        key = getattr(op, "id", "")
        item = self._bg_items.get(key)
        if item is None:
            return
        if on:
            self.itemconfigure(item, outline=self._colors.get(key, theme.ACCENT), width=2, fill=theme.DROP_HIGHLIGHT)
        else:
            self.itemconfigure(item, outline=theme.BORDER, width=1, fill=theme.PANEL)

    def _apply_hover(self, op: object | None, on: bool) -> None:
        if op is None:
            return
        if self._drop_target is op:
            return
        item = self._bg_items.get(getattr(op, "id", ""))
        if item is None:
            return
        if on:
            self.itemconfigure(item, outline=theme.ACCENT, fill="#FAFBFF")
        else:
            self.itemconfigure(item, outline=theme.BORDER, fill=theme.PANEL)

    # ------------------------------------------------------------ lookup
    def box_at(self, x: float, y: float) -> CardBox | None:
        for box in self._layout.boxes:
            if box.x <= x <= box.x + box.w and box.y <= y <= box.y + box.h:
                return box
        return None

    def op_at_root(self, x_root: int, y_root: int) -> object | None:
        """Return the operation whose card is under the given screen position."""
        try:
            if not self.winfo_exists() or not self.winfo_ismapped():
                return None
            x0, y0 = self.winfo_rootx(), self.winfo_rooty()
            w, h = self.winfo_width(), self.winfo_height()
        except Exception:
            return None
        if not (x0 <= x_root < x0 + w and y0 <= y_root < y0 + h):
            return None
        cx = self.canvasx(x_root - x0)
        cy = self.canvasy(y_root - y0)
        box = self.box_at(cx, cy)
        return box.op if box is not None else None

    def set_drop_target(self, op: object | None) -> None:
        if op is self._drop_target:
            return
        old = self._drop_target
        self._drop_target = op
        if old is not None:
            self._apply_highlight(old, False)
        if op is not None:
            self._apply_highlight(op, True)

    # ------------------------------------------------------------ events
    def _on_configure(self, _event) -> None:
        self._schedule_redraw()

    def _on_motion(self, event) -> None:
        box = self.box_at(self.canvasx(event.x), self.canvasy(event.y))
        op = box.op if box is not None else None
        if op is self._hovered:
            return
        if self._hovered is not None:
            self._apply_hover(self._hovered, False)
        self._hovered = op
        if op is not None:
            self._apply_hover(op, True)
            self.configure(cursor="hand2")
        else:
            self.configure(cursor="")
        if self._on_hover is not None:
            try:
                self._on_hover(op)
            except Exception:
                pass

    def _on_leave(self, _event) -> None:
        if self._hovered is not None:
            self._apply_hover(self._hovered, False)
            self._hovered = None
        self.configure(cursor="")
        if self._on_hover is not None:
            try:
                self._on_hover(None)
            except Exception:
                pass

    def _on_click_event(self, event) -> None:
        box = self.box_at(self.canvasx(event.x), self.canvasy(event.y))
        if box is not None:
            self._on_click(box.op)

    def _pointer_over_canvas(self, event) -> bool:
        try:
            widget = self.winfo_containing(event.x_root, event.y_root)
        except Exception:
            return False
        while widget is not None:
            if widget is self:
                return True
            widget = getattr(widget, "master", None)
        return False

    def _scroll_pixels(self, dy: float) -> None:
        """Scroll content by ``dy`` pixels (positive = down)."""
        try:
            total = max(1, self._layout.height)
            first, last = self.yview()
            view = max(1e-9, last - first)
            if view >= 1.0:
                return
            self.yview_moveto(max(0.0, min(1.0 - view, first + dy / total)))
        except Exception:
            pass

    def _on_wheel(self, event) -> None:
        if not self._pointer_over_canvas(event):
            return
        delta = getattr(event, "delta", 0)
        if not delta:
            return
        if sys.platform.startswith("win"):
            self._scroll_pixels(-delta / 120 * 110)
        elif sys.platform == "darwin":
            self._scroll_pixels(-delta * 14)
        else:
            self._scroll_pixels(-delta / 2 * 110)

    def _on_wheel_linux(self, event) -> None:
        if not self._pointer_over_canvas(event):
            return
        self._scroll_pixels(70 if event.num == 4 else -70)

    def destroy(self) -> None:
        try:
            if self._track_scaling:
                from customtkinter.windows.widgets.scaling import ScalingTracker

                ScalingTracker.remove_widget(self._set_scaling, self)
        except Exception:
            pass
        super().destroy()
