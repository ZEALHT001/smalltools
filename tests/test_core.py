"""Unit tests for pure helpers: naming, lyrics, BPM, time parsing, task queue."""

from __future__ import annotations

import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.bpm import estimate_bpm  # noqa: E402
from app.core.naming import natural_key, sanitize_filename, sequence_names, unique_path  # noqa: E402


def test_sanitize_filename():
    assert sanitize_filename('a/b:c?d*e"f<g>h|i') == "a_b_c_d_e_f_g_h_i"
    assert sanitize_filename("  .  ") == "未命名"
    assert sanitize_filename("CON") == "_CON"


def test_unique_path(tmp_path):
    first = unique_path(tmp_path, "歌", ".mp3")
    assert first.name == "歌.mp3"
    first.write_bytes(b"x")
    second = unique_path(tmp_path, "歌", ".mp3")
    assert second.name == "歌_2.mp3"


def test_natural_sort():
    names = ["曲目10", "曲目2", "曲目1"]
    assert sorted(names, key=natural_key) == ["曲目1", "曲目2", "曲目10"]


def test_sequence_names():
    assert sequence_names(["a", "b", "c"]) == ["01", "02", "03"]
    assert sequence_names([str(i) for i in range(120)])[-1] == "120"


def test_estimate_bpm_on_clicks():
    np = pytest.importorskip("numpy")

    sr = 22050

    def clicks(bpm: int, seconds: int = 30):
        x = np.zeros(sr * seconds, dtype=np.float32)
        period = 60.0 / bpm
        t = 0.0
        while t + 0.03 < seconds:
            start = int(t * sr)
            n = int(sr * 0.02)
            env = np.exp(-np.arange(n) / (sr * 0.005))
            x[start:start + n] += np.sin(2 * np.pi * 1000 * np.arange(n) / sr) * env
            t += period
        return x

    for bpm in (75, 90, 100, 120, 140, 160):
        assert abs(estimate_bpm(clicks(bpm), sr) - bpm) <= 2
    assert estimate_bpm(np.zeros(sr * 3, dtype=np.float32), sr) is None


def test_parse_time_variants():
    from app.core.operations.audio_utils import parse_time, validate_range

    assert parse_time("01:23") == 83
    assert parse_time("1:02:03") == 3723
    assert parse_time("12.5") == 12.5
    assert parse_time("00:00.50") == 0.5
    assert parse_time(5) == 5
    with pytest.raises(Exception):
        parse_time("abc")
    with pytest.raises(Exception):
        validate_range(5, 3, 10)
    assert validate_range(0, 50, 10) == (0.0, 10)


def test_lrc_to_plain_text():
    from app.core.operations.lyrics import parse_lrc

    sample = (
        "[ti:茉莉花]\n[ar:宋祖英]\n[00:00.26]茉莉花 - 宋祖英\n"
        "[00:01.72][01:02.00]好一朵美丽的茉莉花\n[00:16.34]芬芳美丽满枝桠\n"
    )
    plain = parse_lrc(sample)
    assert "ti:" not in plain and "00:00" not in plain
    assert "好一朵美丽的茉莉花" in plain
    assert "芬芳美丽满枝桠" in plain
    assert plain.count("好一朵美丽的茉莉花") == 1


def test_queue_runs_tasks_in_order():
    from app.core.tasks import STATUS_DONE, TaskQueue

    seen: list[str] = []

    def runner(task):
        seen.append(task.title)
        return [Path("out.txt")]

    q = TaskQueue(runner)
    t1 = q.submit("a", "first", [], {})
    t2 = q.submit("b", "second", [], {})
    deadline = time.time() + 5
    while time.time() < deadline and (t1.is_active or t2.is_active):
        time.sleep(0.02)
    q.close()
    assert t1.status == STATUS_DONE and t2.status == STATUS_DONE
    assert seen == ["first", "second"]
    assert t1.outputs == [Path("out.txt")]


def test_queue_failure_is_reported():
    from app.core.tasks import STATUS_FAILED, TaskQueue, UserError

    def runner(task):
        raise UserError("坏了")

    q = TaskQueue(runner)
    t = q.submit("a", "x", [], {})
    deadline = time.time() + 5
    while time.time() < deadline and t.is_active:
        time.sleep(0.02)
    q.close()
    assert t.status == STATUS_FAILED and "坏了" in t.error


def test_data_dir_is_cached(monkeypatch, tmp_path):
    from app.core import paths

    monkeypatch.setattr(paths, "_data_dir_cache", None)
    monkeypatch.setenv("MUSICTOOLBOX_DATA_DIR", str(tmp_path / "data"))
    first = paths.data_dir()
    assert first == tmp_path / "data"
    # A second call must not re-run mkdir; it also returns the same object.
    assert paths.data_dir() is first
