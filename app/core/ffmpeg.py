"""Locate and run the bundled ffmpeg / ffprobe binaries."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, Iterable, Sequence

from .paths import resource_path

_EXE = ".exe" if os.name == "nt" else ""
_CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


class FFmpegError(RuntimeError):
    """Raised when ffmpeg exits with a failure."""

    def __init__(self, message: str, detail: str = ""):
        super().__init__(message)
        self.detail = detail


class Cancelled(Exception):
    """Raised when a running ffmpeg process is cancelled."""


_located: dict[str, Path] = {}


def tool_path(name: str) -> Path:
    """Return ffmpeg/ffprobe path: env override, bundled resource, then PATH."""
    if name in _located:
        return _located[name]

    env = os.environ.get(f"MUSICTOOLBOX_{name.upper()}")
    candidates: list[Path] = []
    if env:
        candidates.append(Path(env))
    candidates.append(resource_path("bin", f"{name}{_EXE}"))
    bundled = resource_path("bin", name, f"{name}{_EXE}")
    candidates.append(bundled)
    found_on_path = shutil.which(name)
    if found_on_path:
        candidates.append(Path(found_on_path))

    for c in candidates:
        if c.is_file():
            _located[name] = c
            return c
    raise FileNotFoundError(
        f"找不到 {name}。请重新下载完整的音乐工具箱，或设置环境变量 MUSICTOOLBOX_{name.upper()}。"
    )


def _popen(cmd: Sequence[str], **kwargs) -> subprocess.Popen:
    kwargs.setdefault("stdin", subprocess.DEVNULL)
    kwargs.setdefault("stdout", subprocess.PIPE)
    kwargs.setdefault("stderr", subprocess.PIPE)
    if os.name == "nt":
        kwargs.setdefault("creationflags", _CREATE_NO_WINDOW)
    return subprocess.Popen(list(cmd), **kwargs)


def _decode(data: bytes) -> str:
    for enc in ("utf-8", "gbk", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _kill(proc: subprocess.Popen) -> None:
    try:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
    except Exception:
        pass


def run(
    args: Iterable[object],
    *,
    progress: Callable[[float | None, str], None] | None = None,
    cancel: threading.Event | None = None,
    duration: float | None = None,
    check: bool = True,
) -> str:
    """Run ffmpeg with ``-progress`` parsing and cancellation support."""
    ffmpeg = tool_path("ffmpeg")
    cmd = [
        str(ffmpeg),
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-progress",
        "pipe:1",
        "-nostats",
    ] + [str(a) for a in args]

    # stderr goes to a temporary file so a full pipe can never deadlock the process.
    import tempfile

    err_file = tempfile.TemporaryFile()
    proc = _popen(cmd, stdout=subprocess.PIPE, stderr=err_file)
    out_time = 0.0
    speed = ""
    try:
        assert proc.stdout is not None
        for raw in iter(proc.stdout.readline, b""):
            if cancel is not None and cancel.is_set():
                _kill(proc)
                raise Cancelled()
            line = raw.decode("utf-8", errors="replace").strip()
            if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                try:
                    out_time = int(line.split("=", 1)[1]) / 1_000_000
                except ValueError:
                    pass
            elif line.startswith("speed="):
                speed = line.split("=", 1)[1].strip()
            elif line.startswith("progress="):
                if progress:
                    frac = None
                    if duration and duration > 0:
                        frac = max(0.0, min(1.0, out_time / duration))
                    progress(frac, speed)
        proc.wait()
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        err_file.seek(0)
        detail = _decode(err_file.read()).strip()
        if proc.returncode != 0 and check:
            raise FFmpegError(friendly_error(detail), detail)
        return detail
    except BaseException:
        if proc.poll() is None:
            _kill(proc)
        raise
    finally:
        err_file.close()


_PROGRESS_RE = re.compile(r"^(frame|size|time|bitrate|out_time|total_size|progress|speed|dup_frames|drop_frames)=")


def run_quiet(args: Iterable[object], **kwargs) -> str:
    """Like :func:`run` but without the progress pipe (used by ffprobe)."""
    return run(args, **kwargs)


def probe_json(args: Iterable[object], timeout: float = 30) -> dict:
    ffprobe = tool_path("ffprobe")
    cmd = [str(ffprobe), "-v", "error", "-print_format", "json"] + [str(a) for a in args]
    try:
        cp = _popen(cmd)
        out, err = cp.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(cp)
        raise FFmpegError("读取文件信息超时。")
    if cp.returncode != 0:
        detail = _decode(err).strip()
        raise FFmpegError(friendly_error(detail), detail)
    try:
        return json.loads(_decode(out) or "{}")
    except json.JSONDecodeError as exc:
        raise FFmpegError("无法读取这个文件的媒体信息。", str(exc))


_ERROR_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"Invalid data found|moov atom not found", re.I), "文件已损坏，或者不是支持的音视频格式。"),
    (re.compile(r"No such file or directory", re.I), "找不到文件，可能已被移动或删除。"),
    (re.compile(r"Permission denied|Access is denied", re.I), "没有权限读写这个文件。请检查是否被其他程序占用。"),
    (re.compile(r"No space left on device", re.I), "磁盘空间不足。"),
    (re.compile(r"does not contain any stream|Output file .* does not contain", re.I), "这个文件里没有可用的音轨或画面。"),
    (re.compile(r"matches no streams|Stream map .* matches no streams", re.I), "找不到需要的音轨或视频轨。"),
    (re.compile(r"Error opening output|Could not open file", re.I), "无法写入输出文件。请检查输出文件夹是否可写、磁盘是否已满。"),
    (re.compile(r"not divisible by 2|width not divisible", re.I), "这个视频的尺寸很特殊，无法直接处理。"),
    (re.compile(r"Invalid duration|Error while filtering", re.I), "所选时间范围无效，请重新选择。"),
    (re.compile(r"Unknown encoder|Encoder .* not found", re.I), "当前组件不支持所需的编码格式，请重新下载完整版本。"),
]


def friendly_error(detail: str) -> str:
    """Translate a raw ffmpeg error tail into a human readable Chinese sentence."""
    for pattern, message in _ERROR_RULES:
        if pattern.search(detail):
            return message
    tail = [ln.strip() for ln in detail.splitlines() if ln.strip()]
    if tail:
        last = tail[-1]
        return f"处理失败：{last[:160]}"
    return "处理失败，请稍后重试。"


def ffmpeg_version() -> str:
    try:
        ffmpeg = tool_path("ffmpeg")
        cp = _popen([str(ffmpeg), "-version"])
        out, _ = cp.communicate(timeout=15)
        first = _decode(out).splitlines()[0] if out else ""
        return first.strip()
    except Exception:
        return ""


def has_filter(name: str) -> bool:
    try:
        ffmpeg = tool_path("ffmpeg")
        cp = _popen([str(ffmpeg), "-hide_banner", "-filters"])
        out, _ = cp.communicate(timeout=20)
        text = _decode(out)
        return re.search(rf"\s{re.escape(name)}\s", text) is not None
    except Exception:
        return False


def has_encoder(name: str) -> bool:
    try:
        ffmpeg = tool_path("ffmpeg")
        cp = _popen([str(ffmpeg), "-hide_banner", "-encoders"])
        out, _ = cp.communicate(timeout=20)
        return re.search(rf"\s{re.escape(name)}\s", _decode(out)) is not None
    except Exception:
        return False


def has_rubberband() -> bool:
    return has_filter("rubberband")
