"""Stem-related operations: vocals, accompaniment, guide track, KTV MV, denoise."""

from __future__ import annotations

from pathlib import Path

from .. import separate
from ..naming import output_path_for, sanitize_filename
from ..probe import inspect
from ..tasks import Task, UserError
from .audio_utils import loudnorm_filter
from .base import (
    Ctx,
    Op,
    OutputFormat,
    Param,
    batch,
    encode_audio,
    format_for_extension,
    guard_audio,
    output_for,
    preferred_output_ext,
    run_to_target,
)

STEM_FORMAT = OutputFormat(".mp3", ("-c:a", "libmp3lame", "-b:a", "192k", "-id3v2_version", "3"))


def _stem_ext(task: Task) -> OutputFormat:
    key = task.params.get("format", "mp3_192")
    from .base import parse_format

    if key in (None, "", "same"):
        return STEM_FORMAT
    return parse_format(key)


def _encode_stem(ctx: Ctx, source: Path, target: Path, fmt: OutputFormat, duration: float | None) -> Path:
    def build(part: Path) -> list[object]:
        return [
            "-i", source, "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1",
            *fmt.args, str(part),
        ]

    return run_to_target(ctx, target, build, duration=duration)


def _separate_work(task: Task, label: str, want_vocals: bool) -> list[Path]:
    fmt = _stem_ext(task)
    with Ctx(task) as ctx:
        def work(src: Path, i: int, total: int) -> list[Path]:
            guard_audio(ctx, src)
            vocals, accompaniment = separate.separate_stems(ctx, src)
            chosen = vocals if want_vocals else accompaniment
            target = output_for(task, ctx, src, label, fmt.ext)
            info = inspect(src)
            _encode_stem(ctx, chosen, target, fmt, info.duration or None)
            task.extra.setdefault("stems", {})[str(src)] = {
                "vocals": str(vocals),
                "accompaniment": str(accompaniment),
            }
            return [target]

        outs = batch(task, ctx, work)
        task.extra["summary"] = f"已提取 {len(outs)} 首{'人声' if want_vocals else '伴奏'}"
        return outs


def vocals_op(task: Task) -> list[Path]:
    return _separate_work(task, "人声", want_vocals=True)


def accompaniment_op(task: Task) -> list[Path]:
    return _separate_work(task, "伴奏", want_vocals=False)


def guide_op(task: Task) -> list[Path]:
    """Full accompaniment + original vocal mixed at a low level."""
    ratio = float(task.params.get("vocal_ratio", 0.25))
    ratio = max(0.0, min(0.6, ratio))
    pct = int(round(ratio * 100))
    fmt = _stem_ext(task)
    with Ctx(task) as ctx:
        def work(src: Path, i: int, total: int) -> list[Path]:
            guard_audio(ctx, src)
            vocals, accompaniment = separate.separate_stems(ctx, src)
            info = inspect(src)
            target = output_for(task, ctx, src, f"导唱{pct}", fmt.ext)

            def build(part: Path) -> list[object]:
                return [
                    "-i", accompaniment, "-i", vocals,
                    "-filter_complex",
                    f"[0:a]aresample=44100,volume=1.0[inst];"
                    f"[1:a]aresample=44100,volume={ratio:.3f}[v];"
                    f"[inst][v]amix=inputs=2:duration=first:normalize=0[out]",
                    "-map", "[out]", "-vn", "-sn", "-dn",
                    *fmt.args, str(part),
                ]

            run_to_target(ctx, target, build, duration=info.duration or None)
            return [target]

        outs = batch(task, ctx, work)
        task.extra["summary"] = f"已生成导唱版：伴奏完整保留，原唱压低到 {pct}%"
        return outs


def ktv_op(task: Task) -> list[Path]:
    """Keep the original MV picture but swap the audio for the separated accompaniment."""
    keep_ratio = float(task.params.get("vocal_ratio", 0.0))
    keep_ratio = max(0.0, min(0.6, keep_ratio))
    label = "导唱MV" if keep_ratio > 0 else "KTV"
    with Ctx(task) as ctx:
        def work(src: Path, i: int, total: int) -> list[Path]:
            info = inspect(src)
            if not info.has_video:
                raise UserError(f"“{src.name}”不是视频文件，做 KTV 需要拖入 MV。")
            vocals, accompaniment = separate.separate_stems(ctx, src)
            target = output_for(task, ctx, src, label, ".mp4")

            def build(part: Path) -> list[object]:
                if keep_ratio > 0:
                    chains = (
                        f"[1:a]aresample=44100,volume=1.0[inst];"
                        f"[2:a]aresample=44100,volume={keep_ratio:.3f}[v];"
                        f"[inst][v]amix=inputs=2:duration=first:normalize=0[a]"
                    )
                    args = ["-i", src, "-i", accompaniment, "-i", vocals]
                    audio_label = "[a]"
                else:
                    chains = None
                    args = ["-i", src, "-i", accompaniment]
                    audio_label = "1:a:0"
                out = [
                    *args,
                ]
                if chains:
                    out += ["-filter_complex", chains, "-map", "[a]"]
                else:
                    out += ["-map", audio_label]
                out += [
                    "-map", "0:v:0", "-c:v", "copy", "-sn", "-dn", "-map_metadata", "-1",
                    "-c:a", "aac", "-b:a", "192k", "-ac", "2",
                    "-shortest", "-movflags", "+faststart", str(part),
                ]
                return out

            run_to_target(ctx, target, build, duration=info.duration or None)
            return [target]

        outs = batch(task, ctx, work)
        task.extra["summary"] = "已生成 KTV 视频：保留原画面，声音换成伴奏"
        return outs


def denoise_op(task: Task) -> list[Path]:
    level = str(task.params.get("level", "standard"))
    presets = {
        "light": (6.0, 0.55, 35),
        "standard": (12.0, 0.8, 45),
        "strong": (20.0, 0.95, 55),
    }
    nr, mix, noise_floor = presets.get(level, presets["standard"])
    rnnoise = None
    try:
        from ..paths import resource_path

        candidate = resource_path("models", "cb.rnnn")
        if candidate.is_file():
            rnnoise = candidate
    except Exception:
        rnnoise = None
    with Ctx(task) as ctx:
        def work(src: Path, i: int, total: int) -> list[Path]:
            guard_audio(ctx, src)
            info = inspect(src)
            ext = preferred_output_ext(src)
            if ext not in (".mp3", ".wav", ".flac", ".m4a"):
                ext = ".mp3"
            fmt = format_for_extension(ext)
            target = output_for(task, ctx, src, "清晰版", ext)
            chains = ["highpass=f=60", f"afftdn=nr={nr}:nf=-{int(noise_floor)}"]
            if rnnoise is not None:
                # ffmpeg filter option parsing treats ':' as an option separator,
                # so the Windows drive letter (C:/...) must be escaped.
                model_arg = rnnoise.as_posix().replace(":", r"\:")
                chains.append(f"arnndn=m='{model_arg}':mix={mix}")
            chains.append("acompressor=threshold=-20dB:ratio=2.5:attack=10:release=200")
            chains.append(loudnorm_filter(ctx, src, -16.0))
            chains.append("aresample=44100")
            af = ",".join(chains)

            def build(part: Path) -> list[object]:
                return [
                    "-i", src, "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1",
                    "-af", af, *fmt.args, str(part),
                ]

            run_to_target(ctx, target, build, duration=info.duration or None)
            return [target]

        outs = batch(task, ctx, work)
        task.extra["summary"] = f"已完成降噪美化（{ {'light': '轻度', 'standard': '标准', 'strong': '强力'}.get(level, '标准') }）"
        return outs
