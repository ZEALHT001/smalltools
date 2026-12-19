"""Download task handlers: Kugou song/MV, pasted links via yt-dlp, and lyrics."""

from __future__ import annotations

import threading
import time
from pathlib import Path

from ..naming import sanitize_filename, sanitize_stem, unique_path
from ..paths import default_output_dir
from ..settings import settings
from ..tasks import Task, UserError
from ..operations.base import Ctx
from . import kugou
from ..operations.lyrics import parse_lrc


def _out_dir(task: Task) -> Path:
    custom = settings.resolve_output_dir(task.files[0] if task.files else Path.cwd())
    return custom or default_output_dir()


def _safe_unique(directory: Path, title: str, ext: str) -> Path:
    title = sanitize_filename(title).strip(" .") or "music"
    stem = sanitize_stem(title)
    directory.mkdir(parents=True, exist_ok=True)
    return unique_path(directory, stem, ext)


def _save_lyrics_for(song: kugou.SongResult, target: Path, task: Task) -> Path | None:
    try:
        lrc = kugou.fetch_lyrics(song)
    except Exception:
        lrc = None
    if not lrc:
        return None
    lrc_path = unique_path(target.parent, target.stem, ".lrc")
    try:
        lrc_path.write_text(lrc, encoding="utf-8")
    except OSError:
        return None
    task.add_output(lrc_path)
    plain = parse_lrc(lrc)
    if plain.strip():
        txt_path = unique_path(target.parent, f"{target.stem}_歌词", ".txt")
        try:
            txt_path.write_text(plain, encoding="utf-8-sig")
            task.add_output(txt_path)
        except OSError:
            pass
    return lrc_path


def kugou_song_op(task: Task) -> list[Path]:
    songs: list[kugou.SongResult] = list(task.extra.get("songs") or [])
    if not songs:
        raise UserError("没有选择要下载的歌曲。")
    quality = str(task.params.get("quality", "128"))
    want_lyrics = bool(task.params.get("lyrics", True))
    out_dir = _out_dir(task)
    outputs: list[Path] = []
    errors: list[str] = []
    for idx, song in enumerate(songs):
        if task.cancel_event.is_set():
            from ..ffmpeg import Cancelled

            raise Cancelled()
        task.message = f"正在下载 {idx + 1}/{len(songs)}：{song.name}"
        try:
            if not song.is_free:
                raise UserError("会员/付费歌曲，无法下载")
            url = kugou.song_url(song, quality)
            ext = ".flac" if url.lower().endswith(".flac") else (".m4a" if ".m4a" in url.lower() else ".mp3")
            target = _safe_unique(out_dir, f"{song.singer} - {song.name}", ext)
            kugou.download_file(
                url, target,
                progress=lambda frac, msg, i=idx: task and _set_progress(task, i, len(songs), frac, msg),
                cancel=task.cancel_event,
            )
            task.add_output(target)
            outputs.append(target)
            if want_lyrics:
                _save_lyrics_for(song, target, task)
        except Exception as exc:  # noqa: BLE001
            if task.cancel_event.is_set():
                from ..ffmpeg import Cancelled

                raise Cancelled()
            errors.append(f"{song.name}：{exc}")
    if errors:
        raise UserError("；".join(errors[:3]) + ("…" if len(errors) > 3 else ""))
    task.extra["summary"] = f"已下载 {len(outputs)} 首到 {out_dir.name}"
    return outputs


def _set_progress(task: Task, idx: int, total: int, frac: float | None, msg: str) -> None:
    if frac is not None:
        task.progress = (idx + frac) / max(1, total)
    task.message = msg


def kugou_mv_op(task: Task) -> list[Path]:
    mvs: list[kugou.MvResult] = list(task.extra.get("mvs") or [])
    if not mvs:
        raise UserError("没有选择要下载的 MV。")
    out_dir = _out_dir(task)
    outputs: list[Path] = []
    errors: list[str] = []
    for idx, mv in enumerate(mvs):
        if task.cancel_event.is_set():
            from ..ffmpeg import Cancelled

            raise Cancelled()
        task.message = f"正在下载 MV {idx + 1}/{len(mvs)}：{mv.name}"
        try:
            url = kugou.mv_url(mv)
            target = _safe_unique(out_dir, f"{mv.singer} - {mv.name}", ".mp4")
            kugou.download_file(
                url, target,
                progress=lambda frac, msg, i=idx: _set_progress(task, i, len(mvs), frac, msg),
                cancel=task.cancel_event,
            )
            task.add_output(target)
            outputs.append(target)
        except Exception as exc:  # noqa: BLE001
            if task.cancel_event.is_set():
                from ..ffmpeg import Cancelled

                raise Cancelled()
            errors.append(f"{mv.name}：{exc}")
    if errors:
        raise UserError("；".join(errors[:3]) + ("…" if len(errors) > 3 else ""))
    task.extra["summary"] = f"已下载 {len(outputs)} 个 MV 到 {out_dir.name}"
    return outputs


def link_download_op(task: Task) -> list[Path]:
    url = str(task.params.get("url", "")).strip()
    if not url:
        raise UserError("请先粘贴视频/音频链接。")
    audio_only = bool(task.params.get("audio_only", False))
    quality = str(task.params.get("quality", "1080"))
    out_dir = _out_dir(task)
    out_dir.mkdir(parents=True, exist_ok=True)

    try:
        import yt_dlp
    except ImportError as exc:
        raise UserError("缺少下载组件，请重新下载完整的音乐工具箱。") from exc

    fmt = (
        "bestaudio/best" if audio_only else
        f"bestvideo[height<={quality}][ext=mp4]+bestaudio[ext=m4a]/best[height<={quality}][ext=mp4]/best[height<={quality}]/best"
    )
    opts = {
        "outtmpl": str(out_dir / "%(title).120s.%(ext)s"),
        "format": fmt,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "restrictfilenames": False,
        "windowsfilenames": True,
        "concurrent_fragment_downloads": 4,
        "retries": 3,
        "postprocessors": [],
    }
    if audio_only:
        opts["postprocessors"].append(
            {"key": "FFmpegExtractAudio", "preferredcodec": "mp3", "preferredquality": "192"}
        )
    else:
        opts["merge_output_format"] = "mp4"

    from ..ffmpeg import tool_path

    try:
        opts["ffmpeg_location"] = str(tool_path("ffmpeg").parent)
    except Exception:
        pass

    progress_hook = _YtDlpProgress(task)

    def hook(status: dict) -> None:
        if task.cancel_event.is_set():
            raise yt_dlp.utils.DownloadCancelled()
        progress_hook(status)

    opts["progress_hooks"] = [hook]

    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
            if info is None:
                raise UserError("没有解析到可下载的内容。")
            entry = info
            if info.get("entries"):
                entries = [e for e in info["entries"] if e]
                if not entries:
                    raise UserError("没有解析到可下载的内容。")
                entry = entries[0]
            path = _find_downloaded(entry, out_dir, audio_only)
    except Exception as exc:  # noqa: BLE001
        if task.cancel_event.is_set():
            from ..ffmpeg import Cancelled

            raise Cancelled()
        raise UserError(_friendly_ytdlp(exc)) from exc

    if path is None:
        raise UserError("下载完成但找不到输出文件，请打开输出文件夹查看。")
    task.add_output(path)
    task.extra["summary"] = f"已保存：{path.name}"
    task.progress = 1.0
    return [path]


class _YtDlpProgress:
    def __init__(self, task: Task):
        self.task = task
        self._last = 0.0

    def __call__(self, status: dict) -> None:
        if status.get("status") == "downloading":
            total = status.get("total_bytes") or status.get("total_bytes_estimate") or 0
            done = status.get("downloaded_bytes") or 0
            if total:
                self.task.progress = max(0.0, min(0.95, done / total))
            self.task.message = "正在下载…"
        elif status.get("status") == "finished":
            self.task.progress = 0.97
            self.task.message = "正在保存…"


def _find_downloaded(entry: dict, out_dir: Path, audio_only: bool) -> Path | None:
    candidates: list[Path] = []
    for key in ("filepath", "_filename", "requested_downloads"):
        value = entry.get(key)
        if isinstance(value, str):
            candidates.append(Path(value))
        elif isinstance(value, list):
            for item in value:
                if isinstance(item, dict) and item.get("filepath"):
                    candidates.append(Path(item["filepath"]))
    title = entry.get("title") or entry.get("id") or ""
    if title:
        for ext in (["mp3", "m4a", "opus", "wav"] if audio_only else ["mp4", "mkv", "webm", "mov"]):
            candidates.append(out_dir / f"{sanitize_stem(sanitize_filename(title))}.{ext}")
    for cand in candidates:
        try:
            if cand.is_file() and cand.stat().st_size > 0:
                return cand
            if not cand.is_absolute():
                alt = out_dir / cand
                if alt.is_file() and alt.stat().st_size > 0:
                    return alt
        except OSError:
            continue
    # Fall back to the most recently modified matching file in out_dir.
    try:
        files = [p for p in out_dir.iterdir() if p.is_file() and not p.name.startswith(".")]
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        if files and time.time() - files[0].stat().st_mtime < 600:
            return files[0]
    except OSError:
        pass
    return None


def _friendly_ytdlp(exc: Exception) -> str:
    text = str(exc)
    lower = text.lower()
    if "unsupported url" in lower:
        return "这个链接暂时不支持，请换一个链接试试。"
    if "private" in lower or "login" in lower or "cookies" in lower:
        return "这个内容需要登录或属于私密内容，无法直接下载。"
    if "not available" in lower or "unavailable" in lower or "404" in lower:
        return "这个内容已下架或当前地区无法访问。"
    if "timed out" in lower or "timeout" in lower or "connection" in lower or "network" in lower or "resolve" in lower:
        return "网络连接失败，请检查网络后重试。"
    if "ffmpeg" in lower:
        return "缺少音视频处理组件，请重新下载完整的音乐工具箱。"
    message = text.replace("ERROR:", "").strip().splitlines()[0] if text.strip() else "下载失败"
    return f"下载失败：{message[:160]}"
