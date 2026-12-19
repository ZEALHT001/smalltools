"""Integration tests that need a real ffmpeg. Skipped when ffmpeg is unavailable."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def _ffmpeg_available() -> bool:
    try:
        from app.core import ffmpeg

        ffmpeg.tool_path("ffmpeg")
        ffmpeg.tool_path("ffprobe")
        return True
    except Exception:
        return False


pytestmark = pytest.mark.skipif(not _ffmpeg_available(), reason="ffmpeg 不可用")


@pytest.fixture(scope="session")
def media(tmp_path_factory):
    """Synthesise small audio / video / image inputs once for the whole session."""
    from app.core import ffmpeg

    root = tmp_path_factory.mktemp("media")
    wav = root / "茉莉花 测试.wav"
    ffmpeg.run(
        ["-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-ac", "2", "-ar", "44100",
         "-c:a", "pcm_s16le", wav],
        progress=None, cancel=None,
    )
    wav2 = root / "第二首.wav"
    ffmpeg.run(
        ["-f", "lavfi", "-i", "sine=frequency=660:duration=2", "-ac", "2", "-ar", "44100",
         "-c:a", "pcm_s16le", wav2],
        progress=None, cancel=None,
    )
    mp4 = root / "演出.mp4"
    ffmpeg.run(
        ["-f", "lavfi", "-i", "testsrc=size=320x240:rate=25:duration=2",
         "-f", "lavfi", "-i", "sine=frequency=330:duration=2", "-shortest",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", mp4],
        progress=None, cancel=None,
    )
    png = root / "照片.png"
    ffmpeg.run(
        ["-f", "lavfi", "-i", "color=c=0x3355aa:s=640x480", "-frames:v", "1", png],
        progress=None, cancel=None,
    )
    return {"wav": wav, "wav2": wav2, "mp4": mp4, "png": png, "root": root}


def _run(op_id, files, params=None, extra=None):
    from app.core.operations.dispatch import run_task
    from app.core.tasks import Task

    task = Task(id=1, op_id=op_id, title=op_id, files=[Path(f) for f in files],
                params=params or {}, extra=extra or {})
    return task, run_task(task)


def test_convert_mp3(media):
    task, outs = _run("convert", [media["wav"]], {"format": "mp3_192"})
    assert len(outs) == 1
    out = outs[0]
    assert out.suffix == ".mp3" and out.exists() and out.stat().st_size > 1000
    assert out.name.startswith("茉莉花 测试_")

    from app.core.probe import inspect

    info = inspect(out)
    assert info.has_audio and abs(info.duration - 3.0) < 0.3


def test_convert_formats(media):
    for fmt, suffix in (("wav", ".wav"), ("flac", ".flac"), ("m4a", ".m4a"), ("mp3_96", ".mp3")):
        task, outs = _run("convert", [media["wav"]], {"format": fmt})
        assert outs[0].suffix == suffix, fmt


def test_volume_and_normalize(media):
    _, outs = _run("volume", [media["wav"]], {"gain": 6})
    assert outs and outs[0].exists()
    _, outs2 = _run("normalize", [media["wav"]], {"target": -16})
    assert outs2 and outs2[0].exists()


def test_pitch_and_tempo_keep_duration(media):
    from app.core.probe import inspect

    _, outs = _run("pitch", [media["wav"]], {"semitones": -2})
    assert abs(inspect(outs[0]).duration - 3.0) < 0.4
    _, outs = _run("tempo", [media["wav"]], {"speed": 0.75})
    assert abs(inspect(outs[0]).duration - 4.0) < 0.5


def test_fade_and_loop(media):
    from app.core.probe import inspect

    _, outs = _run("fade", [media["wav"]], {"fade_in": 0.5, "fade_out": 1.0})
    assert outs[0].exists()
    _, outs = _run("loop", [media["wav"]], {"times": 2})
    assert abs(inspect(outs[0]).duration - 6.0) < 0.3


def test_cut_and_precount(media):
    from app.core.probe import inspect

    _, outs = _run("cut", [media["wav"]], {"start": "00:01", "end": "00:02"})
    assert abs(inspect(outs[0]).duration - 1.0) < 0.25
    task, outs = _run("precount", [media["wav"]], {"beats": 4, "bpm": "120"})
    assert inspect(outs[0]).duration > 4.5
    assert "预备拍" in outs[0].name


def test_concat_two_files(media):
    from app.core.probe import inspect

    _, outs = _run("concat", [media["wav"], media["wav2"]], {"crossfade": True})
    duration = inspect(outs[0]).duration
    assert 4.0 < duration < 5.5


def test_sequence_numbering(media):

    from app.core.settings import settings

    outdir = media["root"] / "usb"
    outdir.mkdir(exist_ok=True)
    settings.set("output_dir", str(outdir))
    try:
        files = [media["wav"], media["wav2"]]
        _, outs = _run("sequence", files, {"convert_mp3": True, "make_list": True, "start": 1})
        names = [p.name for p in outs]
        assert "01_第二首.mp3" in names
        assert "02_茉莉花 测试.mp3" in names
        assert "曲目单.txt" in names
        for p in outs:
            assert p.parent == outdir
    finally:
        settings.set("output_dir", "")


def test_video_operations(media):
    from app.core.probe import inspect

    _, outs = _run("video_cut", [media["mp4"]], {"start": "0:00.5", "end": "0:01.5"})
    assert outs[0].suffix == ".mp4"
    _, outs = _run("ppt", [media["mp4"]])
    assert outs[0].suffix == ".mp4"
    _, outs = _run("convert", [media["mp4"]], {"format": "mp3_192"})
    assert inspect(outs[0]).has_audio


def test_photos_video(media):
    _, outs = _run("photo_video", [media["wav"], media["png"]], {"resolution": "720p"})
    from app.core.probe import inspect

    info = inspect(outs[0])
    assert info.has_video and info.has_audio and info.height == 720


@pytest.mark.slow
def test_vocals_and_guide(media):
    pytest.importorskip("sherpa_onnx")
    from app.core.separate import is_available

    if not is_available():
        pytest.skip("人声分离模型未随仓库提供")
    _, outs = _run("vocals", [media["wav"]])
    assert outs[0].exists()
    _, outs = _run("guide", [media["wav"]], {"vocal_ratio": 0.25})
    assert outs[0].exists()


def test_denoise(media):
    _, outs = _run("denoise", [media["wav"]], {"level": "light"})
    assert outs[0].exists()


def test_lyrics_export(tmp_path):
    lrc = tmp_path / "歌.lrc"
    lrc.write_text("[ti:x]\n[00:01.00]第一句\n[00:02.00][00:03.00]第二句\n", encoding="utf-8")
    _, outs = _run("lyrics", [lrc])
    text = outs[0].read_text(encoding="utf-8-sig")
    assert "第一句" in text and "[00:01" not in text and "ti:" not in text
