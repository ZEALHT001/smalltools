"""Kugou Music adapter: search songs / MVs, fetch playable URLs, lyrics and downloads."""

from __future__ import annotations

import hashlib
import html
import json
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import quote

from ..tasks import UserError

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Referer": "https://www.kugou.com/",
}
_TIMEOUT = 12


@dataclass
class SongResult:
    name: str
    singer: str
    duration: int
    hash: str
    album_id: str
    mv_hash: str = ""
    pay_type: int = 0
    privilege: int = 0
    filesize: int = 0
    extra: dict | None = None

    @property
    def is_free(self) -> bool:
        return self.pay_type == 0 and self.privilege == 0

    @property
    def display(self) -> str:
        minutes, seconds = divmod(int(self.duration or 0), 60)
        suffix = "" if self.is_free else "（付费/会员专享）"
        return f"{self.name} - {self.singer}  [{minutes}:{seconds:02d}]{suffix}"


@dataclass
class MvResult:
    name: str
    singer: str
    duration: int
    hash: str
    video_id: str = ""
    image: str = ""
    is_free: bool = True

    @property
    def display(self) -> str:
        minutes, seconds = divmod(int(self.duration or 0), 60)
        suffix = "" if self.is_free else "（付费/会员专享）"
        return f"{self.name} - {self.singer}  [{minutes}:{seconds:02d}]{suffix}"


def _session():
    import requests

    s = requests.Session()
    s.headers.update(HEADERS)
    return s


_http = None


def _shared_session():
    global _http
    if _http is None:
        _http = _session()
    return _http


def _get_json(url: str, params: dict | None = None, timeout: float = _TIMEOUT) -> dict | None:
    try:
        resp = _shared_session().get(url, params=params, timeout=timeout)
        resp.raise_for_status()
        text = resp.text.strip()
        if not text:
            return None
        return json.loads(text)
    except Exception:
        return None


def warm_up() -> None:
    """Open and close a throw-away session (keeps adapters symmetrical)."""
    try:
        _session().close()
    except Exception:
        pass


def _clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", text or "")
    return html.unescape(text).strip()


def search_songs(keyword: str, page: int = 1, pagesize: int = 20) -> list[SongResult]:
    keyword = (keyword or "").strip()
    if not keyword:
        raise UserError("请输入歌名或歌手。")
    data = _get_json(
        "https://mobiles.kugou.com/api/v3/search/song",
        {
            "format": "json", "keyword": keyword, "page": page, "pagesize": pagesize,
            "showtype": 1,
        },
    )
    if not data or data.get("status") != 1:
        raise UserError("暂时连不上酷狗搜索，请检查网络，或者稍后再试。")
    results: list[SongResult] = []
    for item in (data.get("data") or {}).get("info") or []:
        if not item.get("hash"):
            continue
        results.append(
            SongResult(
                name=_clean(item.get("songname") or ""),
                singer=_clean(item.get("singername") or ""),
                duration=int(item.get("duration") or 0),
                hash=item["hash"],
                album_id=str(item.get("album_id") or ""),
                mv_hash=item.get("mvhash") or "",
                pay_type=int(item.get("pay_type") or 0),
                privilege=int(item.get("privilege") or 0),
                filesize=int(item.get("filesize") or 0),
                extra=item,
            )
        )
    return results


def song_url(song: SongResult, quality: str = "128") -> str:
    """Resolve a temporary play/download URL for a song hash."""
    hash_ = song.hash
    key = hashlib.md5(f"{hash_}kgcloud".encode()).hexdigest()
    url = "https://trackercdn.kugou.com/i/"
    params = {"cmd": 4, "key": key, "hash": hash_, "pid": 1, "behavior": "play", "album_id": song.album_id}
    data = _get_json(url, params)
    if not data or data.get("status") != 1 or not data.get("url"):
        raise UserError("这首歌暂时无法下载（可能是会员/付费歌曲，或版权受限）。可以换个版本试试。")
    return data["url"]


def search_mvs(keyword: str, page: int = 1, pagesize: int = 10) -> list[MvResult]:
    keyword = (keyword or "").strip()
    if not keyword:
        raise UserError("请输入歌名或歌手。")
    data = _get_json(
        "https://mobiles.kugou.com/api/v3/search/mv",
        {"format": "json", "keyword": keyword, "page": page, "pagesize": pagesize},
    )
    if not data or data.get("status") != 1:
        raise UserError("暂时连不上酷狗 MV 搜索，请检查网络，或者稍后再试。")
    results: list[MvResult] = []
    for item in (data.get("data") or {}).get("info") or []:
        if not item.get("hash"):
            continue
        results.append(
            MvResult(
                name=_clean(item.get("filename") or ""),
                singer=_clean(item.get("singername") or ""),
                duration=int(item.get("duration") or 0),
                hash=item["hash"],
                image=item.get("imgurl") or "",
                is_free=not item.get("is_ugc") or True,
            )
        )
    return results


def mv_url(mv: MvResult, quality: str = "sd") -> str:
    """Resolve an MV download URL via the tracker MV API."""
    upper = mv.hash.upper()
    key = hashlib.md5(f"{upper}kugoumvcloud".encode()).hexdigest()
    data = _get_json(
        "https://trackermv.kugou.com/interface/index",
        {"cmd": 100, "hash": upper, "key": key, "pid": 6, "ext": "mp4", "ismp3": 0},
    )
    if not data:
        raise UserError("暂时无法获取这个 MV 的地址，可能是会员/付费内容。")
    mvdata = data.get("mvdata") or {}
    for q in (quality, "hd", "sd", "rq", "sq"):
        entry = mvdata.get(q)
        if entry and entry.get("downurl"):
            return entry["downurl"]
    raise UserError("这个 MV 暂时无法下载（可能是会员/付费内容或已下架）。")


def fetch_lyrics(song: SongResult) -> str | None:
    """Search and download LRC lyrics for a song. Returns LRC text or ``None``."""
    candidates = _get_json(
        "https://krcs.kugou.com/search",
        {
            "ver": 1, "man": "yes", "client": "mobi",
            "keyword": f"{song.singer} - {song.name}".strip(),
            "duration": song.duration, "hash": song.hash,
        },
    )
    if not candidates or candidates.get("status") != 200:
        return None
    for cand in candidates.get("candidates") or []:
        if not cand.get("id") or not cand.get("accesskey"):
            continue
        for fmt in ("lrc", "krc"):
            data = _get_json(
                "https://krcs.kugou.com/download",
                {
                    "ver": 1, "client": "pc", "id": cand["id"],
                    "accesskey": cand["accesskey"], "fmt": fmt, "charset": "utf8",
                },
            )
            if data and data.get("status") == 200 and data.get("content"):
                import base64

                raw = data["content"]
                try:
                    text = base64.b64decode(raw).decode("utf-8", errors="replace")
                except Exception:
                    text = raw
                if "[00:" in text or "[" in text:
                    return text
    return None


def download_file(
    url: str,
    target: Path,
    *,
    progress: Callable[[float | None, str], None] | None = None,
    cancel: threading.Event | None = None,
) -> Path:
    """Stream a URL to a temp sibling then move into place."""
    import requests

    part = target.with_name(f".{target.name}.part")
    try:
        headers = dict(HEADERS)
        headers["Accept-Encoding"] = "identity"
        with _shared_session().get(url, stream=True, timeout=(10, 20), headers=headers) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("Content-Length") or 0)
            done = 0
            with open(part, "wb") as handle:
                for chunk in resp.iter_content(chunk_size=65536):
                    if cancel is not None and cancel.is_set():
                        raise _Cancelled()
                    if not chunk:
                        continue
                    handle.write(chunk)
                    done += len(chunk)
                    if progress:
                        frac = done / total if total else None
                        progress(frac, f"正在下载… {done / 1_048_576:.1f} MB")
        part.replace(target)
        return target
    except _Cancelled:
        part.unlink(missing_ok=True)
        raise
    except requests.RequestException as exc:
        part.unlink(missing_ok=True)
        raise UserError(f"下载失败：{exc.__class__.__name__}，请检查网络后重试。") from exc


class _Cancelled(Exception):
    pass
