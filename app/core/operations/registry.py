"""Operation registry: declares all cards, parameters and handlers."""

from __future__ import annotations

from typing import Callable

from ..tasks import Task, UserError
from . import audio, lyrics, stems, video
from .base import Op, Param


def _kugou_handler(task):
    from ..download import adapters

    if task.extra.get("mvs"):
        return adapters.kugou_mv_op(task)
    return adapters.kugou_song_op(task)


def _links_handler(task):
    from ..download import adapters

    return adapters.link_download_op(task)

CATEGORIES = [
    ("basic", "常用"),
    ("video", "视频 / 课件"),
    ("proc", "声音处理"),
    ("get", "下载 / 歌词"),
]

_GAIN = [Param("gain", "调大还是调小", "choice", [
    (6, "调大一点（+6）"), (3, "稍微大一点（+3）"), (10, "大很多（+10）"),
    (-3, "稍微小一点（-3）"), (-6, "小一点（-6）"), (-10, "小很多（-10）"),
], default=6)]

_PITCH = [Param("semitones", "变高还是变低", "choice", [
    (-6, "降 3 个全音"), (-5, "降 5 个半音"), (-4, "降 2 个全音"), (-3, "降 1.5 个全音"),
    (-2, "降 1 个全音（推荐）"), (-1, "降半音"), (0, "不升不降"), (1, "升半音"),
    (2, "升 1 个全音"), (3, "升 1.5 个全音"), (4, "升 2 个全音"), (5, "升 5 个半音"), (6, "升 3 个全音"),
], default=-2)]

_TEMPO = [Param("speed", "速度", "choice", [
    (0.6, "极慢（0.6 倍）"), (0.75, "慢练（0.75 倍）"), (0.85, "跟唱（0.85 倍）"),
    (1.0, "原速"), (1.15, "稍快（1.15 倍）"), (1.25, "快一点（1.25 倍）"),
], default=0.75)]

_FORMAT_OP = [Param("format", "输出成什么格式", "choice", [
    ("mp3_192", "通用 MP3（推荐）"), ("mp3_96", "小文件 MP3"), ("mp3_320", "高音质 MP3"),
    ("m4a", "M4A"), ("wav", "WAV（无损，体积大）"), ("flac", "FLAC（无损压缩）"),
], default="mp3_192")]

_FORMAT_STEM = [Param("format", "输出成什么格式", "choice", [
    ("mp3_192", "通用 MP3（推荐）"), ("mp3_320", "高音质 MP3"), ("wav", "WAV（无损，体积大）"),
    ("flac", "FLAC（无损压缩）"), ("m4a", "M4A"),
], default="mp3_192")]

_CUT_PANEL = "cut"


def _cut_params() -> list[Param]:
    return [
        Param("start", "从几分几秒开始", "time", default="0", help="例如 01:23"),
        Param("end", "到几分几秒结束", "time", default="", help="不填表示到结尾"),
    ]


def _registry() -> list[Op]:
    ops: list[Op] = [
        # ---------------- 常用 ----------------
        Op("convert", "格式转换", "任何音频转成通用格式", "🔄", "basic",
           ("audio", "video"), audio.convert_op, params=_FORMAT_OP),
        Op("video_to_audio", "视频转音频", "把视频里的声音单独拿出来", "🎬", "basic",
           ("video",), audio.video_to_audio_op, params=_FORMAT_OP),
        Op("volume", "调音量", "让声音变大或变小，自动防爆音", "🔊", "basic",
           ("audio", "video"), audio.volume_op, params=_GAIN),
        Op("normalize", "统一音量", "多首歌拉平到差不多响（防止一首大一首小）", "📊", "basic",
           ("audio", "video"), audio.normalize_op, params=[
               Param("target", "统一到多响", "choice", [
                   (-18, "轻一点（适合伴唱）"), (-16, "标准（推荐）"), (-13, "响一点"),
               ], default=-16),
           ]),
        Op("pitch", "升降调", "把歌变高或变低，时长不变", "🎵", "basic",
           ("audio", "video"), audio.pitch_op, params=_PITCH),
        Op("tempo", "变速练唱", "放慢或加快，不跑调", "⏩", "basic",
           ("audio", "video"), audio.tempo_op, params=_TEMPO),
        Op("precount", "加预备拍", "歌曲开头自动加“哒哒哒”倒计时", "🥁", "basic",
           ("audio",), audio.precount_op, params=[
               Param("beats", "预备几拍", "choice", [(1, "1 拍"), (2, "2 拍"), (4, "4 拍（推荐）"), (8, "8 拍")], default=4),
               Param("bpm", "节拍速度", "choice", [
                   ("auto", "自动测速"), ("60", "60（很慢）"), ("80", "80"), ("90", "90"),
                   ("100", "100"), ("120", "120"), ("140", "140"),
               ], default="auto"),
           ]),
        Op("bpm", "测速", "看看这首歌每分钟多少拍（不生成文件）", "📏", "basic",
           ("audio",), audio.bpm_op, read_only=True),
        Op("cut", "音频剪切", "截取其中一段，弹出来选时间", "✂️", "basic",
           ("audio",), audio.cut_op, mode="panel", panel="cut"),
        Op("fade", "首尾淡入淡出", "开头轻轻进入、结尾慢慢消失", "🌅", "basic",
           ("audio",), audio.fade_op, params=[
               Param("fade_in", "开头淡入（秒）", "choice", [(0, "不加"), (0.5, "0.5 秒"), (1, "1 秒（推荐）"), (2, "2 秒"), (3, "3 秒")], default=1),
               Param("fade_out", "结尾淡出（秒）", "choice", [(0, "不加"), (1, "1 秒"), (2, "2 秒（推荐）"), (3, "3 秒"), (5, "5 秒")], default=2),
           ]),
        Op("loop", "循环 N 遍", "把一首歌重复几遍合成一首", "🔁", "basic",
           ("audio",), audio.loop_op, params=[
               Param("times", "重复几遍", "choice", [(2, "2 遍"), (3, "3 遍（推荐）"), (5, "5 遍"), (10, "10 遍"), (15, "15 遍")], default=3),
           ]),
        Op("concat", "多首拼接", "几首歌合成一首串烧，可排序", "🔗", "basic",
           ("audio",), audio.concat_op, mode="panel", panel="concat", min_files=2),
        Op("sequence", "U 盘排号", "自动重命名 01_、02_… 并生成曲目单", "💾", "basic",
           ("audio",), audio.sequence_op, params=[
               Param("convert_mp3", "全部转成通用 MP3（老音响也能放）", "bool", default=False),
               Param("make_list", "同时生成曲目单", "bool", default=True),
               Param("start", "从几号开始", "choice", [(1, "从 01 开始"), (0, "从 00 开始")], default=1),
           ]),
        Op("vocals", "提取人声", "只留下唱歌的声音", "🎤", "proc",
           ("audio", "video"), stems.vocals_op, params=_FORMAT_STEM),
        Op("accompaniment", "提取伴奏", "去掉人声留下乐器伴奏", "🎹", "proc",
           ("audio", "video"), stems.accompaniment_op, params=_FORMAT_STEM),
        Op("guide", "导唱版", "伴奏全留，原唱只留一点点当引导", "🎙️", "proc",
           ("audio", "video"), stems.guide_op, params=[
               Param("vocal_ratio", "原唱保留多少", "choice", [
                   (0.10, "10%（几乎听不见）"), (0.25, "25%（推荐）"), (0.40, "40%（比较明显）"),
               ], default=0.25),
               Param("format", "输出成什么格式", "choice", [
                   ("mp3_192", "通用 MP3（推荐）"), ("wav", "WAV（无损）"), ("flac", "FLAC"), ("m4a", "M4A"),
               ], default="mp3_192"),
           ]),
        # ---------------- 视频 / 课件 ----------------
        Op("ktv", "MV 变 KTV", "留着 MV 画面，把原唱换成伴奏", "📺", "video",
           ("video",), stems.ktv_op, params=[
               Param("vocal_ratio", "原唱保留多少", "choice", [
                   (0.0, "完全去掉原唱（纯 KTV）"), (0.25, "保留 25% 原唱（导唱版 MV）"),
               ], default=0.0),
           ]),
        Op("video_cut", "视频剪切", "截取视频中的一段", "🎞️", "video",
           ("video",), video.video_cut_op, mode="panel", panel="cut"),
        Op("ppt", "PPT 瘦身", "把视频压小、转成 PPT 最兼容的格式", "📉", "video",
           ("audio", "video"), video.ppt_slim_op),
        Op("photo_video", "照片 + 音频成片", "几张照片加一段录音合成视频", "🖼️", "video",
           ("image", "audio"), video.photos_video_op, mode="panel", panel="photos", min_files=2),
        # ---------------- 下载 / 歌词 ----------------
        Op("kugou", "酷狗下载音乐 / MV", "搜索歌名，一键下载音频、MV 和歌词", "⬇️", "get",
           (), _kugou_handler, mode="panel", panel="download", query_only=True),
        Op("links", "粘贴链接下载", "把 B 站/抖音等链接粘进来下载", "🌐", "get",
           (), _links_handler, mode="panel", panel="download", query_only=True),
        Op("denoise", "录音降噪美化", "去掉教室杂音，让人声更清楚", "🧹", "proc",
           ("audio",), stems.denoise_op, params=[
               Param("level", "降噪力度", "choice", [
                   ("light", "轻度"), ("standard", "标准（推荐）"), ("strong", "强力（杂音很大时用）"),
               ], default="standard"),
           ]),
        Op("lyrics", "导出歌词", "把 LRC 歌词变成纯文字，方便贴进 PPT", "📝", "get",
           ("lyric", "text"), lyrics.lyrics_op),
    ]
    return ops


_OPS: list[Op] | None = None
_BY_ID: dict[str, Op] | None = None


def registry() -> list[Op]:
    global _OPS
    if _OPS is None:
        _OPS = _registry()
    return _OPS


def get_op(op_id: str) -> Op:
    global _BY_ID
    if _BY_ID is None:
        _BY_ID = {op.id: op for op in registry()}
    if op_id not in _BY_ID:
        raise KeyError(f"未知功能：{op_id}")
    return _BY_ID[op_id]


def ops_by_category() -> list[tuple[str, list[Op]]]:
    result: list[tuple[str, list[Op]]] = []
    for key, label in CATEGORIES:
        result.append((label, [op for op in registry() if op.category == key]))
    return result
