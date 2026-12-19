"""Play a short preview and reveal files in the system file manager."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from . import ffmpeg
from .paths import cache_dir

PREVIEW_SECONDS = 20
_playing_lock = threading.Lock()
_current_proc: subprocess.Popen | None = None


def make_preview(source: Path) -> Path | None:
    """Render a short WAV preview of ``source`` (first 20 s of audio)."""
    out_dir = cache_dir() / "preview"
    out_dir.mkdir(parents=True, exist_ok=True)
    key = f"{source.stem}_{abs(hash(str(source.resolve()))) & 0xFFFFFF:06x}"
    target = out_dir / f"{key}_preview.wav"
    try:
        if target.is_file() and target.stat().st_mtime >= source.stat().st_mtime:
            return target
        ffmpeg.run(
            [
                "-t", str(PREVIEW_SECONDS), "-i", source, "-vn", "-map", "0:a:0",
                "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", target,
            ],
            progress=None,
            cancel=None,
        )
        return target if target.is_file() and target.stat().st_size > 0 else None
    except Exception:
        try:
            target.unlink(missing_ok=True)
        except OSError:
            pass
        return None


def stop_preview() -> None:
    global _current_proc
    with _playing_lock:
        proc = _current_proc
        _current_proc = None
    if proc is not None and proc.poll() is None:
        try:
            proc.terminate()
        except Exception:
            pass


def play_preview(source: Path) -> bool:
    """Play up to 20 seconds through the default Windows audio device (non-blocking)."""
    preview = make_preview(source)
    if preview is None:
        return False
    stop_preview()
    if os.name == "nt":
        try:
            import winsound

            winsound.PlaySound(str(preview), winsound.SND_FILENAME | winsound.SND_ASYNC)
            return True
        except Exception:
            pass
    # macOS / Linux fallback for developers.
    player = shutil.which("afplay") if sys.platform == "darwin" else shutil.which("aplay")
    if not player:
        return False
    try:
        global _current_proc
        proc = subprocess.Popen([player, str(preview)], stdin=subprocess.DEVNULL,
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        with _playing_lock:
            _current_proc = proc
        return True
    except Exception:
        return False


def open_url(url: str) -> bool:
    """Open a web URL in the default browser."""
    try:
        if os.name == "nt":
            os.startfile(url)  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", url])
        else:
            subprocess.Popen(["xdg-open", url])
        return True
    except Exception:
        return False


def open_file_with_default(path: Path) -> bool:
    try:
        if os.name == "nt":
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
        return True
    except Exception:
        return False


def reveal_in_folder(path: Path) -> bool:
    """Open the containing folder with the file selected when possible."""
    try:
        if os.name == "nt":
            subprocess.Popen(["explorer", "/select,", str(path)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path.parent)])
        return True
    except Exception:
        try:
            open_file_with_default(path.parent)
            return True
        except Exception:
            return False


def open_folder(path: Path) -> bool:
    try:
        if os.name == "nt":
            os.startfile(str(path))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        else:
            subprocess.Popen(["xdg-open", str(path)])
        return True
    except Exception:
        return False
