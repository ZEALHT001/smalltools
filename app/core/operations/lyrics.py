"""Export plain-text lyrics from .lrc files (or text files)."""

from __future__ import annotations

import re
from pathlib import Path

from ..tasks import Task, UserError
from .base import Ctx, batch, output_for

_TIME_TAG = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
_MULTI_TAG_LINE = re.compile(r"^(?:\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\])+")
_META_TAG = re.compile(r"^\[(ti|ar|al|by|offset|hash|sign|qq|total|id|re|ve|length|au|kana|language|tool):([^\]]*)\]$", re.I)


def parse_lrc(text: str) -> str:
    """Return plain lyric lines without timestamps and metadata.

    Handles multi-timestamp lines (``[00:10.00][01:20.00]歌词``) by keeping the
    lyric once, strips common metadata tags and trailing/leading blank lines.
    """
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if text.startswith("\ufeff"):
        text = text[1:]
    lines: list[str] = []
    seen_blank = True
    for raw in text.split("\n"):
        line = raw.strip()
        if not line:
            if lines and not seen_blank:
                lines.append("")
                seen_blank = True
            continue
        if _META_TAG.match(line):
            continue
        stripped = line
        # Remove one or more leading timestamps.
        while True:
            match = _TIME_TAG.match(stripped)
            if not match:
                break
            stripped = stripped[match.end():]
        stripped = stripped.strip()
        if not stripped:
            continue
        if lines and lines[-1] == "":
            lines.pop()
        lines.append(stripped)
        seen_blank = False
    while lines and not lines[-1]:
        lines.pop()
    while lines and not lines[0]:
        lines.pop(0)
    return "\n".join(lines) + ("\n" if lines else "")


def _read_text(path: Path) -> str:
    for enc in ("utf-8-sig", "utf-16", "gb18030"):
        try:
            return path.read_text(encoding=enc)
        except UnicodeDecodeError:
            continue
    return path.read_bytes().decode("utf-8", errors="replace")


def lyrics_op(task: Task) -> list[Path]:
    with Ctx(task) as ctx:
        def work(src: Path, i: int, total: int) -> list[Path]:
            suffix = src.suffix.lower()
            raw = _read_text(src)
            if suffix in (".lrc", ".krc"):
                plain = parse_lrc(raw)
            else:
                plain = raw
            if not plain.strip():
                raise UserError("这个文件里没有可导出的歌词。")
            target = output_for(task, ctx, src, "歌词", ".txt")
            target.write_text(plain, encoding="utf-8-sig")
            return [target]

        outs = batch(task, ctx, work)
        task.extra["summary"] = f"已导出 {len(outs)} 份纯歌词 TXT"
        return outs
