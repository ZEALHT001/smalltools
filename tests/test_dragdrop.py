"""Tests for drop payload parsing and operation routing helpers."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.ui.dragdrop import parse_drop_data  # noqa: E402


def test_single_path():
    assert parse_drop_data("/tmp/a.mp3") == [Path("/tmp/a.mp3")]


def test_multiple_paths():
    assert parse_drop_data("/tmp/a.mp3 /tmp/b.mp3") == [Path("/tmp/a.mp3"), Path("/tmp/b.mp3")]


def test_braced_space_path():
    assert parse_drop_data("{/tmp/音乐 课/a b.mp3}") == [Path("/tmp/音乐 课/a b.mp3")]


def test_backslash_escaped_space():
    assert parse_drop_data("/tmp/a\\ b.mp3") == [Path("/tmp/a b.mp3")]


def test_windows_braced_paths():
    got = parse_drop_data("{C:\\Users\\A B\\x.mp3} C:\\y.mp3")
    assert got == [Path("C:\\Users\\A B\\x.mp3"), Path("C:\\y.mp3")]


def test_file_uri():
    assert parse_drop_data("file:///tmp/a%20b.mp3") == [Path("/tmp/a b.mp3")]


def test_nul_separated():
    assert parse_drop_data("/tmp/a.mp3\x00/tmp/b.mp3") == [Path("/tmp/a.mp3"), Path("/tmp/b.mp3")]


def test_duplicates_removed():
    assert parse_drop_data("/tmp/a.mp3 /tmp/a.mp3") == [Path("/tmp/a.mp3")]


def test_empty():
    assert parse_drop_data("") == []
