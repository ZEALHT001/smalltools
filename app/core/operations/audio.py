"""Audio-focused operations: convert, volume, pitch, tempo, cut, concat..."""

from __future__ import annotations

import math
import shutil
import textwrap
import wave
from pathlib import Path

from ..bpm import decode_mono, estimate_bpm
from ..naming import natural_key, unique_path
from ..probe import inspect
from ..tasks import Task, UserError
from .audio_utils import (
    loudnorm_filter,
    parse_time,
    pitch_filter,
    tempo_filter,
    validate_range,
)
from .base import (
    AV_KINDS,
    AUDIO_KINDS,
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


def _encode_builder(fmt: OutputFormat, audio_filter: str | None, target: Path, source: Path):
    args: list[object] = ["-i", source, "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1"]
    if audio_filter:
        args += ["-af", audio_filter]
    args += list(fmt.args)
    args += [target]
    return args


def _transcode(ctx: Ctx, src: Path, target: Path, audio_filter: str | None, fmt: OutputFormat) -> Path:
    def build(part: Path) -> list[object]:
        return _encode_builder(fmt, audio_filter, part, src)

    info = inspect(src)
    return run_to_target(ctx, target, build, duration=info.duration or None)


# --- format conversion -----------------------------------------------------


def convert_op(task: Task) -> list[Path]:
    fmt_key = task.params.get("format", "mp3_192")

    with Ctx(task) as ctx:
        def work(src: Path, i: int, total: int) -> list[Path]:
            guard_audio(ctx, src)
            fmt = _fmt_from_key(fmt_key, src)
            target = output_for(task, ctx, src, "转换", fmt.ext)
            return [_transcode(ctx, src, target, None, fmt)]

        outs = batch(task, ctx, work)
        task.extra["summary"] = f"已转换 {len(outs)} 个文件"
        return outs


def _fmt_from_key(key: str, src: Path) -> OutputFormat:
    from .base import parse_format

    if key in ("same", "", None):
        return format_for_extension(preferred_output_ext(src))
    return parse_format(key)


def video_to_audio_op(task: Task) -> list[Path]:
    fmt_key = task.params.get("format", "mp3_192")
    with Ctx(task) as ctx:
        def work(src: Path, i: int, total: int) -> list[Path]:
            guard_audio(ctx, src)
            fmt = _fmt_from_key(fmt_key, src)
            target = output_for(task, ctx, src, "音频", fmt.ext)
            return [_transcode(ctx, src, target, None, fmt)]

        outs = batch(task, ctx, work)
        task.extra["summary"] = f"已提取 {len(outs)} 个音频"
        return outs


# --- volume ----------------------------------------------------------------


_GAIN_LABELS = {
    3: ("调大3dB", 3.0),
    6: ("调大6dB", 6.0),
    10: ("调大10dB", 10.0),
    -3: ("调小3dB", -3.0),
    -6: ("调小6dB", -6.0),
    -10: ("调小10dB", -10.0),
}
_LOUDNESS_TARGETS = {-18: -18.0, -16: -16.0, -13: -13.0}


def volume_op(task: Task) -> list[Path]:
    gain_int = int(task.params.get("gain", 6))
    label, gain = _GAIN_LABELS.get(gain_int, _GAIN_LABELS[6])
    with Ctx(task) as ctx:
        def work(src: Path, i: int, total: int) -> list[Path]:
            guard_audio(ctx, src)
            ext = preferred_output_ext(src)
            target = output_for(task, ctx, src, label, ext)
            if gain > 0:
                af = f"volume={gain:+.2f}dB,alimiter=limit=0.95:level=0:latency=1"
            else:
                af = f"volume={gain:+.2f}dB"
            return [_transcode(ctx, src, target, af, format_for_extension(ext))]

        outs = batch(task, ctx, work)
        task.extra["summary"] = f"音量已{('调大' if gain > 0 else '调小')} {abs(gain):.0f}（已防止爆音）"
        return outs


def normalize_op(task: Task) -> list[Path]:
    target_i = _LOUDNESS_TARGETS.get(int(task.params.get("target", -16)), -16.0)
    with Ctx(task) as ctx:
        def work(src: Path, i: int, total: int) -> list[Path]:
            guard_audio(ctx, src)
            ext = preferred_output_ext(src)
            target = output_for(task, ctx, src, "音量统一", ext)
            af = loudnorm_filter(ctx, src, target_i) + ",alimiter=limit=0.97:level=0:latency=1"
            return [_transcode(ctx, src, target, af, format_for_extension(ext))]

        total = len(task.files)
        outs: list[Path] = []
        errors: list[str] = []
        for idx, src in enumerate(task.files):
            if ctx.cancel.is_set():
                from ..ffmpeg import Cancelled

                raise Cancelled()
            ctx.progress(idx / max(1, total), f"正在统一音量 {idx + 1}/{total}：{src.name}")
            try:
                outs += work(src, idx, total)
            except Exception as exc:  # noqa: BLE001
                if ctx.cancel.is_set():
                    raise
                errors.append(f"{src.name}：{exc}")
        if errors:
            raise UserError("；".join(errors[:3]))
        ctx.progress(1.0, "")
        task.extra["summary"] = f"已统一 {len(outs)} 个文件的音量"
        return outs


# --- pitch / tempo ---------------------------------------------------------


def pitch_op(task: Task) -> list[Path]:
    semitones = int(task.params.get("semitones", -2))
    semitones = max(-12, min(12, semitones))
    if semitones == 0:
        label = "原调"
    elif semitones > 0:
        label = f"升{semitones}"
    else:
        label = f"降{abs(semitones)}"
    af = pitch_filter(semitones) if semitones else None
    with Ctx(task) as ctx:
        def work(src: Path, i: int, total: int) -> list[Path]:
            guard_audio(ctx, src)
            ext = preferred_output_ext(src)
            target = output_for(task, ctx, src, label, ext)
            return [_transcode(ctx, src, target, af, format_for_extension(ext))]

        outs = batch(task, ctx, work)
        task.extra["summary"] = f"已{('升' if semitones > 0 else '降')} {abs(semitones)} 个半音（时长不变）" if semitones else "保持原调（无变化）"
        return outs


def tempo_op(task: Task) -> list[Path]:
    speed = float(task.params.get("speed", 0.75))
    speed = max(0.5, min(2.0, speed))
    af = tempo_filter(speed)
    label = f"{'慢练' if speed < 1 else '快练'}{speed:g}x" if speed != 1.0 else "原速"
    with Ctx(task) as ctx:
        def work(src: Path, i: int, total: int) -> list[Path]:
            guard_audio(ctx, src)
            ext = preferred_output_ext(src)
            target = output_for(task, ctx, src, label, ext)
            return [_transcode(ctx, src, target, af, format_for_extension(ext))]

        outs = batch(task, ctx, work)
        task.extra["summary"] = f"速度 {speed:g} 倍（音高不变）"
        return outs


# --- BPM -------------------------------------------------------------------


def bpm_op(task: Task) -> list[Path]:
    with Ctx(task) as ctx:
        results: list[str] = []
        total = len(task.files)
        for idx, src in enumerate(task.files):
            if ctx.cancel.is_set():
                from ..ffmpeg import Cancelled

                raise Cancelled()
            ctx.progress(idx / max(1, total), f"正在测速：{src.name}")
            guard_audio(ctx, src)
            signal, sr = decode_mono(ctx, src)
            bpm = estimate_bpm(signal, sr)
            if bpm is None:
                results.append(f"{src.name}：测不出来（可能太短或太安静）")
            else:
                results.append(f"{src.name}：约 {bpm} BPM（每分钟 {bpm} 拍）")
        task.extra["summary"] = "；".join(results)
        task.extra["info"] = results
        ctx.progress(1.0, "")
        return []


# --- precount --------------------------------------------------------------


def _write_clicks(path: Path, beats: int, bpm: float) -> float:
    import numpy as np

    sr = 44100
    period = 60.0 / bpm
    total = beats * period + 0.08
    signal = np.zeros(int(sr * total), dtype=np.float32)
    click_len = int(sr * 0.05)
    t = np.arange(click_len) / sr
    for i in range(beats):
        freq = 1568.0 if i % 4 == 0 else 1046.0
        start = int(i * period * sr)
        end = min(signal.size, start + click_len)
        n = end - start
        env = np.exp(-t[:n] * 90.0) * 0.7
        signal[start:end] += (np.sin(2 * np.pi * freq * t[:n]) * env).astype(np.float32)
    pcm = np.clip(signal * 32767, -32768, 32767).astype("<i2")
    stereo = np.repeat(pcm[:, None], 2, axis=1)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(2)
        handle.setsampwidth(2)
        handle.setframerate(sr)
        handle.writeframes(stereo.tobytes())
    return beats * period


def precount_op(task: Task) -> list[Path]:
    beats = int(task.params.get("beats", 4))
    beats = max(1, min(16, beats))
    bpm_choice = task.params.get("bpm", "auto")
    with Ctx(task) as ctx:
        click_path = ctx.tmp / "precount_click.wav"

        def work(src: Path, i: int, total: int) -> list[Path]:
            guard_audio(ctx, src)
            info = inspect(src)
            bpm = _resolve_bpm(ctx, src, bpm_choice)
            _write_clicks(click_path, beats, bpm)
            lead = beats * 60.0 / bpm
            ext = preferred_output_ext(src)
            target = output_for(task, ctx, src, "预备拍", ext)
            fmt = format_for_extension(ext)

            def build(part: Path) -> list[object]:
                return [
                    "-i", click_path, "-i", src,
                    "-filter_complex",
                    f"[0:a]aresample=44100,aformat=channel_layouts=stereo[c];"
                    f"[1:a]aresample=44100,aformat=channel_layouts=stereo[a];"
                    f"[c][a]concat=n=2:v=0:a=1[out]",
                    "-map", "[out]", "-vn", "-sn", "-dn", "-map_metadata", "-1",
                    *fmt.args, str(part),
                ]

            run_to_target(ctx, target, build, duration=lead + info.duration)
            task.extra["summary"] = f"开头加了 {beats} 拍预备拍（约 {bpm} BPM）"
            return [target]

        return batch(task, ctx, work)


def _resolve_bpm(ctx: Ctx, src: Path, choice) -> float:
    if str(choice) not in ("auto", "", "None"):
        try:
            return float(choice)
        except (TypeError, ValueError):
            pass
    signal, sr = decode_mono(ctx, src)
    bpm = estimate_bpm(signal, sr)
    return float(bpm or 90)


# --- cut / fade / loop -----------------------------------------------------


def cut_op(task: Task) -> list[Path]:
    start = parse_time(task.params.get("start", "0"))
    end_raw = task.params.get("end", "")
    with Ctx(task) as ctx:
        def work(src: Path, i: int, total: int) -> list[Path]:
            guard_audio(ctx, src)
            info = inspect(src)
            end = parse_time(end_raw) if str(end_raw).strip() else info.duration
            s, e = validate_range(start, end, info.duration)
            ext = preferred_output_ext(src)
            target = output_for(task, ctx, src, "剪切", ext)
            fmt = format_for_extension(ext)

            def build(part: Path) -> list[object]:
                return [
                    "-ss", f"{s:.3f}", "-t", f"{e - s:.3f}", "-i", src,
                    "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1",
                    *fmt.args, str(part),
                ]

            run_to_target(ctx, target, build, duration=e - s)
            return [target]

        return batch(task, ctx, work)


def fade_op(task: Task) -> list[Path]:
    fade_in = float(task.params.get("fade_in", 1.0))
    fade_out = float(task.params.get("fade_out", 2.0))
    fade_in = max(0.0, min(30.0, fade_in))
    fade_out = max(0.0, min(30.0, fade_out))
    with Ctx(task) as ctx:
        def work(src: Path, i: int, total: int) -> list[Path]:
            guard_audio(ctx, src)
            info = inspect(src)
            duration = info.duration
            pieces: list[str] = []
            fin = min(fade_in, duration / 2) if fade_in > 0 else 0.0
            fout = min(fade_out, duration / 2) if fade_out > 0 else 0.0
            if fin > 0:
                pieces.append(f"afade=t=in:st=0:d={fin:.3f}")
            if fout > 0:
                pieces.append(f"afade=t=out:st={max(0.0, duration - fout):.3f}:d={fout:.3f}")
            af = ",".join(pieces) or "anull"
            ext = preferred_output_ext(src)
            target = output_for(task, ctx, src, "淡入淡出", ext)
            return [_transcode(ctx, src, target, af, format_for_extension(ext))]

        outs = batch(task, ctx, work)
        task.extra["summary"] = f"已添加淡入 {fade_in:g} 秒 / 淡出 {fade_out:g} 秒"
        return outs


def loop_op(task: Task) -> list[Path]:
    times = int(task.params.get("times", 3))
    times = max(2, min(50, times))
    with Ctx(task) as ctx:
        def work(src: Path, i: int, total: int) -> list[Path]:
            guard_audio(ctx, src)
            info = inspect(src)
            ext = preferred_output_ext(src)
            target = output_for(task, ctx, src, f"循环{times}遍", ext)
            fmt = format_for_extension(ext)

            def build(part: Path) -> list[object]:
                return [
                    "-stream_loop", str(times - 1), "-i", src,
                    "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1",
                    *fmt.args, str(part),
                ]

            run_to_target(ctx, target, build, duration=info.duration * times)
            return [target]

        return batch(task, ctx, work)


# --- concat ----------------------------------------------------------------


def concat_op(task: Task) -> list[Path]:
    if len(task.files) < 2:
        raise UserError("拼接至少需要 2 个音频文件。")
    crossfade = 0.5 if task.params.get("crossfade", True) else 0.0
    with Ctx(task) as ctx:
        infos = []
        for src in task.files:
            guard_audio(ctx, src)
            infos.append(inspect(src))
        total = sum(i.duration for i in infos) - crossfade * (len(infos) - 1)
        first = task.files[0]
        ext = preferred_output_ext(first)
        target = output_for(task, ctx, first, "合并", ext)
        fmt = format_for_extension(ext)

        inputs: list[object] = []
        for src in task.files:
            inputs += ["-i", src]
        chains: list[str] = []
        for idx in range(len(task.files)):
            chains.append(
                f"[{idx}:a]aresample=44100,aformat=sample_fmts=fltp:channel_layouts=stereo,"
                f"asetpts=PTS-STARTPTS[a{idx}]"
            )
        if crossfade > 0:
            current = "a0"
            for idx in range(1, len(task.files)):
                out_label = f"x{idx}"
                chains.append(f"[{current}][a{idx}]acrossfade=d={crossfade}:c1=tri:c2=tri[{out_label}]")
                current = out_label
            final = current
        else:
            labels = "".join(f"[a{idx}]" for idx in range(len(task.files)))
            chains.append(f"{labels}concat=n={len(task.files)}:v=0:a=1[mix]")
            final = "mix"

        def build(part: Path) -> list[object]:
            return [
                *inputs,
                "-filter_complex", ";".join(chains),
                "-map", f"[{final}]", "-vn", "-sn", "-dn", "-map_metadata", "-1",
                *fmt.args, str(part),
            ]

        run_to_target(ctx, target, build, duration=total)
        task.extra["summary"] = f"已把 {len(task.files)} 首拼成一首"
        ctx.progress(1.0, "")
        return [target]


# --- sequence (USB) --------------------------------------------------------


def sequence_op(task: Task) -> list[Path]:
    files = sorted(task.files, key=lambda p: natural_key(p.stem))
    if not files:
        raise UserError("还没有拖入音频文件。")
    convert_mp3 = bool(task.params.get("convert_mp3", False))
    start = int(task.params.get("start", 1))
    width = max(2, len(str(start + len(files) - 1)))
    with Ctx(task) as ctx:
        from ..settings import settings
        from ..paths import default_output_dir

        out_dir = settings.resolve_output_dir(files[0]) or default_output_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        outputs: list[Path] = []
        listing: list[str] = []
        for idx, src in enumerate(files):
            if ctx.cancel.is_set():
                from ..ffmpeg import Cancelled

                raise Cancelled()
            ctx.progress(idx / len(files), f"正在排号 {idx + 1}/{len(files)}：{src.name}")
            number = f"{start + idx:0{width}d}"
            stem = f"{number}_{src.stem}"
            if convert_mp3:
                target = unique_path(out_dir, stem, ".mp3")
                _transcode(ctx, src, target, None, format_for_extension(".mp3"))
            else:
                target = unique_path(out_dir, stem, src.suffix)
                shutil.copy2(src, target)
            outputs.append(target)
            task.add_output(target)
            listing.append(f"{number}  {src.stem}")
        ctx.progress(1.0, "")
        if task.params.get("make_list", True):
            list_path = unique_path(out_dir, "曲目单", ".txt")
            list_path.write_text("\r\n".join(listing) + "\r\n", encoding="utf-8-sig")
            outputs.append(list_path)
            task.add_output(list_path)
        task.extra["summary"] = f"已排好 {len(outputs)} 个文件，放在 {out_dir.name}"
        return outputs


# --- fade in/out handled above; extraction ops live in separate.py ----------
