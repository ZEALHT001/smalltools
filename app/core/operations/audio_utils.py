"""Helpers used by several operations: input validation, filter chains, loudness."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .. import ffmpeg
from ..naming import output_path_for
from ..probe import inspect
from ..settings import settings
from ..tasks import Task, UserError
from .base import Ctx, guard_audio, parse_format

# --- time parsing ----------------------------------------------------------


def parse_time(value) -> float:
    """Parse ``mm:ss(.ms)``, ``hh:mm:ss(.ms)``, ``ss(.ms)`` or a number into seconds."""
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value or "").strip().replace("：", ":").replace("。", ".")
    if not text:
        raise UserError("请填写时间，例如 01:23 或 83。")
    if re.fullmatch(r"\d+(\.\d+)?", text):
        return float(text)
    parts = text.split(":")
    if len(parts) > 3:
        raise UserError(f"时间格式不正确：{value}（示例 01:23 或 1:02:03）")
    try:
        numbers = [float(p) if p else 0.0 for p in parts]
    except ValueError as exc:
        raise UserError(f"时间格式不正确：{value}（示例 01:23 或 1:02:03）") from exc
    if any(n < 0 for n in numbers):
        raise UserError("时间不能为负数。")
    seconds = 0.0
    for n in numbers:
        seconds = seconds * 60.0 + n
    return seconds


def validate_range(start: float, end: float, duration: float) -> tuple[float, float]:
    if end <= start:
        raise UserError("结束时间必须晚于开始时间。")
    if duration <= 0:
        raise UserError("无法读取这个文件的时长。")
    if start < 0:
        raise UserError("开始时间不能小于 0。")
    if start >= duration:
        raise UserError("开始时间超过了音频/视频的总时长。")
    end = min(end, duration)
    if end - start < 0.05:
        raise UserError("选择的片段太短了（至少 0.05 秒）。")
    return start, end


# --- filter builders -------------------------------------------------------


def rubberband_available() -> bool:
    return ffmpeg.has_rubberband()


def pitch_filter(semitones: float) -> str:
    """Pitch shift without changing duration."""
    ratio = 2.0 ** (semitones / 12.0)
    if rubberband_available():
        return f"rubberband=pitch={ratio:.6f}"
    # Fallback: resample (changes speed & pitch) then stretch back without pitch correction.
    tempo = 1.0 / ratio
    return f"asetrate=44100*{ratio:.6f},aresample=44100,atempo={tempo:.6f}"


def tempo_filter(speed: float) -> str:
    """Speed factor without changing pitch (0.5–2.0)."""
    speed = max(0.5, min(2.0, float(speed)))
    if rubberband_available():
        return f"rubberband=tempo={speed:.4f}"
    # atempo only accepts 0.5–2.0 per instance.
    return f"atempo={speed:.4f}"


def volume_filter(gain_db: float) -> str:
    if gain_db == 0:
        return "anull"
    return f"volume={gain_db:+.2f}dB"


def measure_loudness(ctx: Ctx, path: Path) -> dict | None:
    """First pass of loudnorm; returns measured values or ``None`` for silent input."""
    output = ctx.ff(
        ["-i", path, "-vn", "-af", "loudnorm=I=-16:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
        progress=False,
    )
    match = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", output, re.S)
    if not match:
        return None
    try:
        data = json.loads(match.group(0))
    except json.JSONDecodeError:
        return None
    for key in ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset"):
        try:
            value = float(data.get(key))
        except (TypeError, ValueError):
            return None
        if value == float("-inf"):
            return None
    return data


def loudnorm_filter(ctx: Ctx, path: Path, target_i: float = -16.0) -> str:
    """Second-pass linear loudness normalisation; falls back to single pass."""
    data = measure_loudness(ctx, path)
    if data is None:
        return f"loudnorm=I={target_i}:TP=-1.5:LRA=11"
    measured_i = data["input_i"]
    if measured_i < -65.0:
        # Essentially silent; just apply single-pass at a safe level.
        return f"loudnorm=I={target_i}:TP=-1.5:LRA=11"
    return (
        f"loudnorm=I={target_i}:TP=-1.5:LRA=11:measured_I={measured_i:.2f}"
        f":measured_TP={data['input_tp']:.2f}:measured_LRA={data['input_lra']:.2f}"
        f":measured_thresh={data['input_thresh']:.2f}:offset={data['target_offset']:.2f}:linear=true"
    )
