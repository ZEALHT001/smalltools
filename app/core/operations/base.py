"""Shared plumbing for operations: registry models, context helpers, encoding."""

from __future__ import annotations

import shutil
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from ..settings import settings
from ..tasks import Task, UserError
from .. import ffmpeg
from ..naming import clean_tag, output_path_for

AUDIO_KINDS = ("audio",)
AV_KINDS = ("audio", "video")

# --- encoding presets ------------------------------------------------------

FORMAT_CHOICES = [
    ("mp3_192", "通用 MP3（推荐）"),
    ("mp3_96", "小文件 MP3（只是发微信/塞课件）"),
    ("mp3_320", "高音质 MP3"),
    ("m4a", "M4A（苹果手机/平板顺畅）"),
    ("wav", "WAV（无损未压缩，体积大）"),
    ("flac", "FLAC（无损压缩）"),
]


@dataclass(frozen=True)
class OutputFormat:
    ext: str
    args: tuple[str, ...]


def parse_format(value: str) -> OutputFormat:
    """Map a friendly preset key to extension + ffmpeg codec arguments."""
    value = (value or "mp3_192").lower()
    if value in ("mp3", "mp3_192", "192"):
        return OutputFormat(".mp3", ("-c:a", "libmp3lame", "-b:a", "192k", "-id3v2_version", "3"))
    if value in ("mp3_96", "96"):
        return OutputFormat(".mp3", ("-c:a", "libmp3lame", "-b:a", "96k", "-id3v2_version", "3"))
    if value in ("mp3_320", "320"):
        return OutputFormat(".mp3", ("-c:a", "libmp3lame", "-b:a", "320k", "-id3v2_version", "3"))
    if value in ("m4a", "aac"):
        return OutputFormat(".m4a", ("-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart"))
    if value == "wav":
        return OutputFormat(".wav", ("-c:a", "pcm_s16le"))
    if value == "flac":
        return OutputFormat(".flac", ("-c:a", "flac", "-compression_level", "5"))
    if value == "mp3_128":
        return OutputFormat(".mp3", ("-c:a", "libmp3lame", "-b:a", "128k", "-id3v2_version", "3"))
    if value.startswith("."):
        return parse_format(value[1:])
    raise UserError(f"不支持的输出格式：{value}")


LOSSLESS_EXTENSIONS = {".wav", ".flac", ".aiff", ".aif"}
SUPPORTED_WRITE_EXTENSIONS = {".mp3", ".m4a", ".wav", ".flac"}


def preferred_output_ext(source: Path) -> str:
    """Keep lossless sources lossless; otherwise write mp3."""
    suffix = source.suffix.lower()
    if suffix in (".wav", ".flac"):
        return suffix
    if suffix == ".m4a":
        return ".m4a"
    return ".mp3"


def format_for_extension(ext: str) -> OutputFormat:
    ext = ext.lower()
    if ext == ".wav":
        return parse_format("wav")
    if ext == ".flac":
        return parse_format("flac")
    if ext == ".m4a":
        return parse_format("m4a")
    return parse_format("mp3_192")


# --- registry models -------------------------------------------------------


@dataclass
class Param:
    key: str
    label: str
    kind: str = "choice"  # choice | bool | int | float | time | text | note
    options: list[tuple[object, str]] = field(default_factory=list)
    default: object = None
    minimum: float | None = None
    maximum: float | None = None
    step: float | None = None
    unit: str = ""
    help: str = ""

    def defaults(self) -> dict:
        return {self.key: self.default}


@dataclass
class Op:
    id: str
    title: str
    subtitle: str
    icon: str
    category: str
    accepts: tuple[str, ...]
    handler: Callable[[Task], list[Path]]
    mode: str = "instant"  # instant | panel
    min_files: int = 1
    max_files: int = 0  # 0 = unlimited
    params: list[Param] = field(default_factory=list)
    panel: str | None = None  # special panel: cut | concat | photos | download | volume
    query_only: bool = False  # download panel needs no input files
    read_only: bool = False

    def default_params(self) -> dict:
        values: dict = {}
        for p in self.params:
            values[p.key] = p.default
        return values

    def accepts_kinds(self) -> set[str]:
        return set(self.accepts)


# --- per-task context ------------------------------------------------------


class Ctx:
    """Working area + helpers bound to a single task run."""

    def __init__(self, task: Task):
        self.task = task
        self.cancel = task.cancel_event
        self.tmp = Path(tempfile.mkdtemp(prefix=f"mt_{task.id}_"))
        self.kept = False

    def progress(self, fraction: float | None, message: str = "") -> None:
        if fraction is not None:
            self.task.progress = max(0.0, min(1.0, fraction))
        if message:
            self.task.message = message

    def ff(self, args: Iterable[object], duration: float | None = None, progress: bool = True) -> str:
        return ffmpeg.run(
            args,
            progress=self.progress if progress else None,
            cancel=self.cancel,
            duration=duration,
        )

    def cleanup(self) -> None:
        if not settings.get("keep_temp"):
            shutil.rmtree(self.tmp, ignore_errors=True)

    def __enter__(self) -> "Ctx":
        return self

    def __exit__(self, *exc) -> None:
        self.cleanup()


def output_for(task: Task, ctx: Ctx, source: Path, label: str, suffix: str | None = None) -> Path:
    """Create the final output path (beside the source unless configured otherwise)."""
    out_dir = settings.resolve_output_dir(source)
    return output_path_for(source, clean_tag(label), suffix, output_dir=out_dir)


def encode_audio(
    ctx: Ctx,
    source: Path,
    target: Path,
    *,
    audio_filter: str | None = None,
    fmt: OutputFormat | None = None,
    duration: float | None = None,
    extra_input: list[object] | None = None,
    extra_output: list[object] | None = None,
    map_audio: str | None = "0:a:0",
) -> Path:
    """Transcode a file's first audio stream with an optional filter chain."""
    fmt = fmt or format_for_extension(target.suffix)
    args: list[object] = [*extra_input] if extra_input else []
    args += ["-i", source]
    if map_audio:
        args += ["-map", map_audio]
    args += ["-vn", "-sn", "-dn", "-map_metadata", "-1"]
    if audio_filter:
        args += ["-af", audio_filter]
    args += list(fmt.args)
    if extra_output:
        args += list(extra_output)
    args += [target]
    ctx.ff(args, duration=duration)
    return target


def guard_audio(ctx: Ctx, path: Path) -> None:
    from ..probe import inspect

    info = inspect(path)
    if not info.has_audio:
        raise UserError(f"“{path.name}”里没有声音，无法处理。")
    if path.stat().st_size == 0:
        raise UserError(f"“{path.name}”是空文件。")


def batch(task: Task, ctx: Ctx, action: Callable[[Path, int, int], list[Path]]) -> list[Path]:
    """Apply ``action`` to each input, collect outputs, and report partial failures."""
    files = list(task.files)
    if not files:
        raise UserError("还没有拖入文件。")
    outputs: list[Path] = []
    errors: list[str] = []
    total = len(files)
    for i, src in enumerate(files):
        if ctx.cancel.is_set():
            from ..ffmpeg import Cancelled

            raise Cancelled()
        ctx.progress(i / total, f"正在处理第 {i + 1}/{total} 个：{src.name}")
        try:
            produced = action(src, i, total)
            for p in produced:
                task.add_output(p)
                outputs.append(p)
        except Exception as exc:  # noqa: BLE001
            from ..ffmpeg import Cancelled

            if isinstance(exc, Cancelled) or ctx.cancel.is_set():
                raise
            msg = getattr(exc, "user_message", None) or str(exc) or exc.__class__.__name__
            errors.append(f"{src.name}：{msg}")
    if errors:
        raise UserError("；".join(errors[:3]) + ("…" if len(errors) > 3 else ""))
    ctx.progress(1.0, "")
    return outputs


def transient_output(target: Path) -> Path:
    """Temporary sibling path so a failed run never leaves a half-written final file."""
    return target.with_name(f".{target.name}.part{target.suffix}")


def commit(transient: Path, target: Path) -> Path:
    transient.replace(target)
    return target


def run_to_target(
    ctx: Ctx,
    target: Path,
    builder: Callable[[Path], list[object]],
    duration: float | None = None,
) -> Path:
    """Run ffmpeg writing to a temp sibling, then atomically rename to ``target``."""
    part = transient_output(target)
    try:
        ctx.ff(builder(part), duration=duration)
        return commit(part, target)
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def now_ts() -> float:
    return time.time()
