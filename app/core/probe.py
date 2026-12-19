"""ffprobe wrapper producing a compact MediaInfo object."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .ffmpeg import FFmpegError, probe_json

AUDIO_EXTENSIONS = {
    ".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".wma",
    ".ape", ".alac", ".aiff", ".aif", ".amr", ".mid", ".midi", ".wv", ".mka",
}
VIDEO_EXTENSIONS = {
    ".mp4", ".mkv", ".mov", ".avi", ".wmv", ".flv", ".webm", ".m4v", ".mpg",
    ".mpeg", ".3gp", ".ts", ".mts", ".m2ts", ".rmvb", ".vob", ".ogv", ".f4v",
}
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}
LYRIC_EXTENSIONS = {".lrc", ".txt", ".krc"}
TEXT_EXTENSIONS = {".lrc", ".txt"}
MEDIA_EXTENSIONS = AUDIO_EXTENSIONS | VIDEO_EXTENSIONS


@dataclass
class MediaInfo:
    path: Path
    duration: float = 0.0
    format_name: str = ""
    size: int = 0
    has_audio: bool = False
    has_video: bool = False
    audio_codec: str = ""
    video_codec: str = ""
    sample_rate: int = 0
    channels: int = 0
    width: int = 0
    height: int = 0
    bit_rate: int = 0
    title: str = ""
    raw: dict = field(default_factory=dict, repr=False)

    @property
    def is_audio_only(self) -> bool:
        return self.has_audio and not self.has_video

    @property
    def is_video(self) -> bool:
        return self.has_video

    @property
    def resolution(self) -> str:
        if self.width and self.height:
            return f"{self.width}×{self.height}"
        return ""


def _to_float(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def inspect(path: str | Path) -> MediaInfo:
    p = Path(path)
    data = probe_json(
        [
            "-show_format", "-show_streams", "-show_entries",
            "format=duration,format_name,size,bit_rate:stream=index,codec_type,codec_name,duration,"
            "sample_rate,channels,width,height,bit_rate:format_tags=title:stream_tags=title",
            p,
        ]
    )
    fmt = data.get("format") or {}
    info = MediaInfo(path=p)
    info.duration = _to_float(fmt.get("duration"))
    info.format_name = fmt.get("format_name") or ""
    info.size = int(_to_float(fmt.get("size")))
    info.bit_rate = int(_to_float(fmt.get("bit_rate")))
    info.title = (fmt.get("tags") or {}).get("title") or ""

    for stream in data.get("streams") or []:
        kind = stream.get("codec_type")
        if kind == "audio" and not info.has_audio:
            info.has_audio = True
            info.audio_codec = stream.get("codec_name") or ""
            info.sample_rate = int(_to_float(stream.get("sample_rate")))
            info.channels = int(_to_float(stream.get("channels")))
            if not info.duration:
                info.duration = _to_float(stream.get("duration"))
        elif kind == "video":
            # Ignore cover art (attached picture) in audio files.
            if stream.get("disposition", {}).get("attached_pic"):
                continue
            if not info.has_video:
                info.has_video = True
                info.video_codec = stream.get("codec_name") or ""
                info.width = int(_to_float(stream.get("width")))
                info.height = int(_to_float(stream.get("height")))
                if not info.duration:
                    info.duration = _to_float(stream.get("duration"))
    return info


def classify(path: str | Path) -> str:
    """Return one of: audio, video, image, lyric, text, dropbox, unknown."""
    p = Path(path)
    suffix = p.suffix.lower()
    if suffix in AUDIO_EXTENSIONS:
        return "audio"
    if suffix in VIDEO_EXTENSIONS:
        return "video"
    if suffix in IMAGE_EXTENSIONS:
        return "image"
    if suffix in (".lrc", ".krc"):
        return "lyric"
    if suffix == ".txt":
        return "text"
    try:
        info = inspect(p)
    except FFmpegError:
        return "unknown"
    if info.has_video:
        return "video"
    if info.has_audio:
        return "audio"
    return "unknown"
