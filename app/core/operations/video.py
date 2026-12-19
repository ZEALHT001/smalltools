"""Video and slideshow operations."""

from __future__ import annotations

from pathlib import Path

from ..probe import classify, inspect
from ..tasks import Task, UserError
from .audio_utils import parse_time, validate_range
from .base import Ctx, Op, Param, batch, guard_audio, output_for, run_to_target, transient_output

VIDEO_OUTPUT_ARGS = [
    "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
    "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k",
    "-movflags", "+faststart",
]


def _even(value: float) -> int:
    return max(2, int(round(value / 2.0)) * 2)


def _scale_expr(max_height: int, max_width: int | None = None) -> str:
    expr = f"scale=-2:min({max_height}\\,ih)"
    if max_width:
        expr = f"scale=min({max_width}\\,iw):-2"
    return expr


def video_to_audio(task: Task) -> list[Path]:
    from .audio import video_to_audio_op

    return video_to_audio_op(task)


def video_cut_op(task: Task) -> list[Path]:
    start = parse_time(task.params.get("start", "0"))
    end_raw = task.params.get("end", "")
    with Ctx(task) as ctx:
        def work(src: Path, i: int, total: int) -> list[Path]:
            info = inspect(src)
            if not info.has_video:
                raise UserError(f"“{src.name}”不是视频文件。")
            end = parse_time(end_raw) if str(end_raw).strip() else info.duration
            s, e = validate_range(start, end, info.duration)
            target = output_for(task, ctx, src, "剪切", ".mp4")

            def build(part: Path) -> list[object]:
                return [
                    "-ss", f"{s:.3f}", "-t", f"{e - s:.3f}", "-i", src,
                    "-map", "0:v:0", "-map", "0:a?", "-sn", "-dn", "-map_metadata", "-1",
                    *VIDEO_OUTPUT_ARGS, str(part),
                ]

            run_to_target(ctx, target, build, duration=e - s)
            return [target]

        return batch(task, ctx, work)


def ppt_slim_op(task: Task) -> list[Path]:
    with Ctx(task) as ctx:
        def work(src: Path, i: int, total: int) -> list[Path]:
            kind = classify(src)
            info = inspect(src)
            if kind == "video" or info.has_video:
                target = output_for(task, ctx, src, "PPT版", ".mp4")

                def build(part: Path) -> list[object]:
                    return [
                        "-i", src, "-map", "0:v:0", "-map", "0:a?",
                        "-vf", "scale=-2:'min(720,ih)',fps=30,format=yuv420p",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
                        "-c:a", "aac", "-b:a", "128k", "-ac", "2",
                        "-movflags", "+faststart", str(part),
                    ]

                run_to_target(ctx, target, build, duration=info.duration or None)
                return [target]
            guard_audio(ctx, src)
            ext = ".wav" if src.suffix.lower() == ".wav" else ".mp3"
            target = output_for(task, ctx, src, "PPT版", ext)
            fmt = "wav" if ext == ".wav" else "mp3_128"

            def build_audio(part: Path) -> list[object]:
                from .base import parse_format

                return [
                    "-i", src, "-map", "0:a:0", "-vn", "-sn", "-dn", "-map_metadata", "-1",
                    *parse_format(fmt).args, str(part),
                ]

            run_to_target(ctx, target, build_audio, duration=info.duration or None)
            return [target]

        outs = batch(task, ctx, work)
        task.extra["summary"] = f"已生成 {len(outs)} 个 PPT 兼容文件"
        return outs


def photos_video_op(task: Task) -> list[Path]:
    audio_files = [p for p in task.files if classify(p) == "audio"]
    images = [p for p in task.files if classify(p) == "image"]
    if not audio_files:
        raise UserError("请至少拖入 1 段音频（比如学生录的歌）。")
    if not images:
        raise UserError("请至少拖入 1 张图片（比如演出照片）。")
    audio = audio_files[0]
    resolution = str(task.params.get("resolution", "1080p"))
    width, height = (1920, 1080) if resolution == "1080p" else (1280, 720)
    fps = 25

    with Ctx(task) as ctx:
        guard_audio(ctx, audio)
        info = inspect(audio)
        duration = info.duration
        if duration <= 0:
            raise UserError("无法读取音频时长。")
        target = output_for(task, ctx, audio, "配图视频", ".mp4")
        n = len(images)
        per = duration / n
        total = duration

        inputs: list[object] = []
        for img in images:
            inputs += ["-loop", "1", "-framerate", str(fps), "-t", f"{per + 0.2:.3f}", "-i", img]
        audio_index = n
        inputs += ["-i", audio]

        chains: list[str] = []
        for idx in range(n):
            chains.append(
                f"[{idx}:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},boxblur=25:1[bg{idx}]"
            )
            chains.append(
                f"[{idx}:v]scale={width}:{height}:force_original_aspect_ratio=decrease[fg{idx}]"
            )
            chains.append(
                f"[bg{idx}][fg{idx}]overlay=(W-w)/2:(H-h)/2,setsar=1,"
                f"fps={fps},format=yuv420p,trim=duration={per:.3f},setpts=PTS-STARTPTS[v{idx}]"
            )
        labels = "".join(f"[v{idx}]" for idx in range(n))
        chains.append(f"{labels}concat=n={n}:v=1:a=0[v]")

        def build(part: Path) -> list[object]:
            return [
                *inputs,
                "-filter_complex", ";".join(chains),
                "-map", "[v]", "-map", f"{audio_index}:a:0",
                "-t", f"{duration:.3f}",
                "-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
                str(part),
            ]

        run_to_target(ctx, target, build, duration=total)
        task.extra["summary"] = f"已用 {len(images)} 张照片和 1 段音频做成视频"
        ctx.progress(1.0, "")
        return [target]
