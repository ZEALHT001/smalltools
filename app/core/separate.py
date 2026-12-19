"""Vocal / accompaniment separation backed by sherpa-onnx UVR (MDX-Net)."""

from __future__ import annotations

import hashlib
import os
import shutil
import time
import wave
from pathlib import Path

from .paths import cache_dir, resource_path
from .probe import inspect
from .tasks import UserError

MODEL_NAME = "UVR_MDXNET_9482.onnx"
CACHE_TTL_SECONDS = 3600


def model_path() -> Path:
    path = resource_path("models", MODEL_NAME)
    if not path.is_file():
        raise UserError(
            "找不到人声分离模型。请重新下载完整的音乐工具箱（模型文件应随程序一起打包）。"
        )
    return path


def is_available() -> bool:
    try:
        model_path()
        import sherpa_onnx  # noqa: F401
        return True
    except Exception:
        return False


def _cache_key(source: Path) -> str:
    stat = source.stat()
    raw = f"{source.resolve()}|{stat.st_size}|{int(stat.st_mtime)}|{MODEL_NAME}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()


def _cache_paths(key: str) -> tuple[Path, Path]:
    root = cache_dir() / "separation"
    root.mkdir(parents=True, exist_ok=True)
    return root / f"{key}_vocals.wav", root / f"{key}_accompaniment.wav"


def purge_expired_cache() -> None:
    root = cache_dir() / "separation"
    if not root.is_dir():
        return
    cutoff = time.time() - CACHE_TTL_SECONDS
    for entry in root.glob("*.wav"):
        try:
            if entry.stat().st_mtime < cutoff:
                entry.unlink()
        except OSError:
            pass


def _decode_to_wav(ctx, source: Path, target: Path) -> None:
    ctx.ff(
        [
            "-i", source, "-vn", "-map", "0:a:0",
            "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", target,
        ],
        progress=False,
    )


def _write_wav(target: Path, channels, sample_rate: int) -> None:
    import numpy as np

    data = np.asarray(channels, dtype=np.float32)
    if data.ndim == 1:
        data = data[None, :]
    if data.shape[0] > 2:
        data = data[:2]
    if data.shape[0] == 1:
        data = np.vstack([data, data])
    pcm = np.clip(data.T * 32768.0, -32768, 32767).astype("<i2")
    with wave.open(str(target), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm.tobytes())


def separate_stems(ctx, source: Path) -> tuple[Path, Path]:
    """Return ``(vocals_wav, accompaniment_wav)`` paths (44.1 kHz stereo WAV).

    Results are cached for an hour keyed by file path/size/mtime so that
    extracting vocals and then making a KTV version does not separate twice.
    """
    import numpy as np

    info = inspect(source)
    if not info.has_audio:
        raise UserError(f"“{source.name}”里没有声音，无法分离人声。")

    key = _cache_key(source)
    vocals_cache, inst_cache = _cache_paths(key)
    if vocals_cache.is_file() and inst_cache.is_file():
        try:
            newest = min(vocals_cache.stat().st_mtime, inst_cache.stat().st_mtime)
            if time.time() - newest < CACHE_TTL_SECONDS:
                vocals_cache.touch()
                inst_cache.touch()
                return vocals_cache, inst_cache
        except OSError:
            pass

    import sherpa_onnx

    ctx.progress(None, "正在分离人声，这首歌需要等一会儿…")
    wav_in = ctx.tmp / "separate_in.wav"
    _decode_to_wav(ctx, source, wav_in)

    with wave.open(str(wav_in), "rb") as handle:
        channels = handle.getnchannels()
        sample_rate = handle.getframerate()
        frames = handle.readframes(handle.getnframes())
    data = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    data = data.reshape(-1, channels).T
    if data.shape[0] == 1:
        data = np.vstack([data, data])
    samples = np.ascontiguousarray(data[:2])
    ctx.progress(0.1, "正在分离人声，请稍等…")

    config = sherpa_onnx.OfflineSourceSeparationConfig(
        model=sherpa_onnx.OfflineSourceSeparationModelConfig(
            uvr=sherpa_onnx.OfflineSourceSeparationUvrModelConfig(model=str(model_path())),
            num_threads=min(4, os.cpu_count() or 2),
            debug=False,
            provider="cpu",
        )
    )
    if not config.validate():
        raise UserError("人声分离模型配置无效，请重新下载完整的音乐工具箱。")
    separator = sherpa_onnx.OfflineSourceSeparation(config)
    output = separator.process(sample_rate=sample_rate, samples=samples)

    stems = output.stems
    if len(stems) != 2:
        raise UserError("人声分离模型返回了意外的结果。")
    vocals = np.asarray(stems[0].data)
    accompaniment = np.asarray(stems[1].data)
    ctx.progress(0.85, "正在保存分离结果…")

    tmp_voc = ctx.tmp / "vocals.wav"
    tmp_inst = ctx.tmp / "accompaniment.wav"
    _write_wav(tmp_voc, vocals, output.sample_rate)
    _write_wav(tmp_inst, accompaniment, output.sample_rate)

    try:
        shutil.copyfile(tmp_voc, vocals_cache)
        shutil.copyfile(tmp_inst, inst_cache)
        return vocals_cache, inst_cache
    except OSError:
        # Cache dir may be read-only; fall back to task temp files.
        return tmp_voc, tmp_inst
