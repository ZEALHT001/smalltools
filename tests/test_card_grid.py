"""Pure layout tests for the canvas card grid (no Tk required)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ui.card_grid import CARD_H, MAX_COLS, compute_layout  # noqa: E402


class _Op:
    def __init__(self, op_id: str):
        self.id = op_id


def _items(n: int):
    return [(_Op(f"op{i}"), "#4C6FFF") for i in range(n)]


def test_columns_three_on_wide_canvas():
    layout = compute_layout([(None, _items(5))], 900)
    assert layout.columns == MAX_COLS
    assert len(layout.boxes) == 5
    # Four cards fill row 0, ... first three fill the first row, the rest wrap
    first_row_y = {box.y for box in layout.boxes[:3]}
    assert len(first_row_y) == 1
    assert layout.boxes[3].y > layout.boxes[0].y


def test_single_column_on_narrow_canvas():
    layout = compute_layout([(None, _items(4))], 260)
    assert layout.columns == 1
    assert [box.y for box in layout.boxes] == sorted(box.y for box in layout.boxes)


def test_heading_adds_height():
    plain = compute_layout([(None, _items(2))], 900)
    titled = compute_layout([("常用", _items(2))], 900)
    assert titled.headings and titled.headings[0][0] == "常用"
    assert titled.height > plain.height
    assert titled.boxes[0].y >= titled.headings[0][2]


def test_empty_sections_are_skipped():
    layout = compute_layout([("", []), (None, _items(1))], 900)
    assert len(layout.boxes) == 1
    assert not layout.headings


def test_boxes_do_not_overlap_and_fit_width():
    layout = compute_layout([(None, _items(8))], 1000)
    for box in layout.boxes:
        assert box.x >= 0 and box.x + box.w <= 1000
        assert box.h == round(CARD_H)
    for i, a in enumerate(layout.boxes):
        for b in layout.boxes[i + 1:]:
            overlap = not (
                a.x + a.w <= b.x or b.x + b.w <= a.x or a.y + a.h <= b.y or b.y + b.h <= a.y
            )
            assert not overlap, (a, b)


def test_scale_changes_geometry():
    normal = compute_layout([(None, _items(3))], 900, 1.0)
    large = compute_layout([(None, _items(3))], 900, 1.5)
    assert large.boxes[0].h > normal.boxes[0].h
