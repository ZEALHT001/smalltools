"""Pinned third-party assets and their SHA-256 digests.

Keep this file as the single source of truth for asset versions; the build
workflow and ``scripts/fetch_assets.py`` both read from it.
"""

from __future__ import annotations

FFMPEG_BUILD = "ffmpeg-N-130314-g0fdbea2f63-win64-gpl"
FFMPEG_URL = (
    "https://github.com/BtbN/FFmpeg-Builds/releases/download/"
    "autobuild-2026-12-19-13-21/ffmpeg-N-130314-g0fdbea2f63-win64-gpl.zip"
)
FFMPEG_SHA256 = "562a11def89f9e429c40f1e146dde1ecceaaeb78713900029dc8df4984a55cd0"

SEPARATION_MODEL_NAME = "UVR_MDXNET_9482.onnx"
SEPARATION_MODEL_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "source-separation-models/UVR_MDXNET_9482.onnx"
)
SEPARATION_MODEL_SHA256 = "9d78f8566fa8198065214ab628be1de966a500c57786695aa4b13e2b27a7727d"

RNNOISE_MODEL_NAME = "cb.rnnn"
RNNOISE_MODEL_URL = (
    "https://raw.githubusercontent.com/GregorR/rnnoise-models/master/"
    "conjoined-burgers-2018-08-28/cb.rnnn"
)
RNNOISE_MODEL_SHA256 = "f1357c4e5be9dee8467bead486dfced2d75b640c26ad0b594fa7f102322371d9"

# ffmpeg binaries copied into app/resources/bin during asset fetching (Windows only).
FFMPEG_WIN_BINARIES = ["ffmpeg.exe", "ffprobe.exe"]
FFMPEG_LICENSE_NAME = "LICENSE.txt"
