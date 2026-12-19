"""Command-line entry points used for smoke tests and automation (``--self-check``)."""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

from . import APP_NAME, __version__
from .core import ffmpeg, separate
from .core.operations.dispatch import run_task
from .core.operations.registry import get_op, registry
from .core.tasks import Task


def cmd_version() -> int:
    print(f"{APP_NAME} {__version__}")
    return 0


def cmd_list() -> int:
    for op in registry():
        print(f"{op.id}\t{op.title}\t{op.subtitle}")
    return 0


def _ensure_std_streams() -> None:
    """For windowed Windows builds: attach to the parent console when present.

    Without this, ``print`` inside a GUI-subsystem exe has no stdout and can fail.
    """
    if sys.stdout is not None and sys.stderr is not None:
        return
    import os

    try:
        if os.name == "nt":
            import ctypes

            if ctypes.windll.kernel32.AttachConsole(-1):
                dev = "CONOUT$"
            else:
                dev = "NUL"
            if sys.stdout is None:
                sys.stdout = open(dev, "w", encoding="utf-8", errors="replace", buffering=1)
            if sys.stderr is None:
                sys.stderr = open(dev, "w", encoding="utf-8", errors="replace", buffering=1)
    except Exception:
        pass
    if sys.stdout is None:
        import io

        sys.stdout = io.StringIO()
    if sys.stderr is None:
        import io

        sys.stderr = io.StringIO()


def _write_report(report: dict, path: str | None) -> None:
    if not path:
        return
    import json

    try:
        Path(path).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError as exc:
        print(f"无法写入报告文件：{exc}", file=sys.stderr)


def cmd_self_check(report_path: str | None = None) -> int:
    """Verify that bundled resources are present and usable. Exit code 0 = all good."""
    problems: list[str] = []
    report: dict = {"version": __version__, "python": sys.version.split()[0]}

    try:
        report["ffmpeg"] = ffmpeg.ffmpeg_version()
    except Exception as exc:  # noqa: BLE001
        problems.append(f"ffmpeg 不可用：{exc}")
        report["ffmpeg"] = ""
    for name in ("ffmpeg", "ffprobe"):
        try:
            report[f"{name}_path"] = str(ffmpeg.tool_path(name))
        except Exception as exc:  # noqa: BLE001
            problems.append(f"找不到 {name}：{exc}")
    for flt in ("rubberband", "arnndn", "loudnorm", "afftdn"):
        if not ffmpeg.has_filter(flt):
            problems.append(f"ffmpeg 缺少滤镜：{flt}")
    for enc in ("libx264", "aac", "libmp3lame"):
        if not ffmpeg.has_encoder(enc):
            problems.append(f"ffmpeg 缺少编码器：{enc}")

    try:
        report["separation_model"] = str(separate.model_path())
        import sherpa_onnx  # noqa: F401

        report["sherpa_onnx"] = True
    except Exception as exc:  # noqa: BLE001
        problems.append(f"人声分离组件不可用：{exc}")
        report["sherpa_onnx"] = False

    try:
        from .core.paths import resource_path

        rnnoise = resource_path("models", "cb.rnnn")
        report["rnnoise"] = rnnoise.is_file()
        if not rnnoise.is_file():
            problems.append("缺少降噪模型 cb.rnnn")
    except Exception as exc:  # noqa: BLE001
        problems.append(f"降噪模型不可用：{exc}")

    for module in ("customtkinter", "tkinterdnd2", "PIL", "numpy", "requests", "yt_dlp"):
        try:
            __import__(module)
            report[module] = True
        except Exception as exc:  # noqa: BLE001
            problems.append(f"缺少组件 {module}：{exc}")
            report[module] = False

    # A real ffmpeg run: synthesise 1 second of audio and convert it.
    try:
        with tempfile.TemporaryDirectory(prefix="mt_selfcheck_") as tmp:
            src = Path(tmp) / "tone.wav"
            ffmpeg.run(
                ["-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-c:a", "pcm_s16le", src],
                progress=None, cancel=None,
            )
            out = Path(tmp) / "tone_out.mp3"
            ffmpeg.run(["-i", src, "-c:a", "libmp3lame", "-b:a", "128k", out], progress=None, cancel=None)
            report["convert"] = out.is_file() and out.stat().st_size > 500
            if not report["convert"]:
                problems.append("试转 MP3 失败")
    except Exception as exc:  # noqa: BLE001
        problems.append(f"试转失败：{exc}")
        report["convert"] = False

    report["ok"] = not problems
    report["problems"] = problems
    print(json.dumps(report, ensure_ascii=False, indent=2))
    _write_report(report, report_path)
    return 0 if not problems else 1


def cmd_run(args: argparse.Namespace) -> int:
    op = get_op(args.op)
    files = [Path(p) for p in args.files]
    params = op.default_params()
    if args.params:
        try:
            params.update(json.loads(args.params))
        except json.JSONDecodeError:
            print("--params 需要是 JSON 对象", file=sys.stderr)
            return 2
    task = Task(id=1, op_id=op.id, title=op.title, files=files, params=params,
                extra={"songs": [], "mvs": []})
    try:
        outputs = run_task(task)
    except Exception as exc:  # noqa: BLE001
        print(f"失败：{exc}", file=sys.stderr)
        return 1
    for path in outputs:
        print(path)
    if task.extra.get("summary"):
        print(task.extra["summary"], file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="music-toolbox", description=f"{APP_NAME} 命令行")
    parser.add_argument("--version", action="store_true", help="显示版本")
    parser.add_argument("--self-check", action="store_true", help="检查随程序附带的组件")
    parser.add_argument("--report", help="把自检结果 JSON 写入指定文件")
    parser.add_argument("--list-ops", action="store_true", help="列出全部功能")
    parser.add_argument("--run", dest="op", help="运行一个功能，例如 convert")
    parser.add_argument("--params", help="功能参数，JSON 字符串")
    parser.add_argument("files", nargs="*", help="输入文件")
    args = parser.parse_args(argv)
    _ensure_std_streams()
    if args.version:
        return cmd_version()
    _ensure_std_streams()
    if args.self_check:
        return cmd_self_check(args.report)
    if args.list_ops:
        return cmd_list()
    if args.op:
        return cmd_run(args)
    parser.print_help()
    return 0
