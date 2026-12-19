"""Pinned third-party assets and their SHA-256 digests.

Keep this file as the single source of truth for asset versions; the build
workflow and ``scripts/fetch_assets.py`` both read from it.
"""

from __future__ import annotations

FFMPEG_BUILD = "ffmpeg-N-130314-g0fdbea2f63-win64-gpl-shared"
FFMPEG_URL = (
    "https://github.com/BtbN/FFmpeg-Builds/releases/download/"
    "autobuild-2026-12-19-13-21/ffmpeg-N-130314-g0fdbea2f63-win64-gpl-shared.zip"
)
FFMPEG_SHA256 = "2c19a4e5b52d09e4dab25324e5b9e8aff7b48aa081aeb48a6c2603da43b44531"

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
# The shared build keeps ffmpeg.exe/ffprobe.exe tiny and puts the codecs into
# DLLs; they must all sit next to the executables for ffmpeg to start, and the
# compressed download is ~56 MB smaller than the static build.
FFMPEG_WIN_BINARIES = ["ffmpeg.exe", "ffprobe.exe"]
FFMPEG_WIN_DLLS = [
    "avcodec-63.dll",
    "avfilter-12.dll",
    "avformat-63.dll",
    "avdevice-63.dll",
    "avutil-61.dll",
    "swresample-7.dll",
    "swscale-10.dll",
]
FFMPEG_LICENSE_NAME = "LICENSE.txt"
