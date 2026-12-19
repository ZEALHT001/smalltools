#!/usr/bin/env python3
"""Download pinned binary assets (ffmpeg, separation model, rnnoise model).

Usage:
    python scripts/fetch_assets.py [--check] [--force] [--ffmpeg-only]

Every download is verified against the SHA-256 recorded in
``scripts/assets_manifest.py``. Existing files are reused when valid, which makes
the script safe to call repeatedly and cache-friendly in CI.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import platform
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RESOURCES = ROOT / "app" / "resources"
MODELS = RESOURCES / "models"
BIN = RESOURCES / "bin"

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assets_manifest as manifest  # noqa: E402


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(url: str, target: Path, expected_sha: str, *, force: bool = False) -> bool:
    """Download ``url`` to ``target`` verifying the digest. Returns True when downloaded."""
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.is_file() and not force:
        actual = sha256_file(target)
        if actual == expected_sha:
            print(f"[ok]    {target.relative_to(ROOT)} (cached)")
            return False
        print(f"[stale] {target.relative_to(ROOT)} checksum mismatch, re-downloading")
    import urllib.request

    tmp = target.with_suffix(target.suffix + ".part")
    print(f"[fetch] {url}")
    with urllib.request.urlopen(url, timeout=120) as resp, open(tmp, "wb") as handle:
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            handle.write(chunk)
    actual = sha256_file(tmp)
    if actual != expected_sha:
        tmp.unlink(missing_ok=True)
        raise SystemExit(
            f"checksum mismatch for {url}\n  expected {expected_sha}\n  actual   {actual}"
        )
    tmp.replace(target)
    print(f"[ok]    {target.relative_to(ROOT)}")
    return True


def fetch_ffmpeg(force: bool) -> None:
    marker = BIN / "ffmpeg.exe"
    if (
        not force
        and marker.is_file()
        and all((BIN / name).is_file() for name in manifest.FFMPEG_WIN_BINARIES)
        and all((BIN / name).is_file() for name in manifest.FFMPEG_WIN_DLLS)
        and (RESOURCES / "ffmpeg-LICENSE.txt").is_file()
    ):
        print("[ok]    bundled ffmpeg binaries present")
        return
    cache_dir = ROOT / "build" / "assets"
    cache_dir.mkdir(parents=True, exist_ok=True)
    archive = cache_dir / "ffmpeg.zip"
    download(manifest.FFMPEG_URL, archive, manifest.FFMPEG_SHA256, force=force)
    BIN.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive) as zf:
        names = zf.namelist()
        wanted_names = list(manifest.FFMPEG_WIN_BINARIES) + list(manifest.FFMPEG_WIN_DLLS)
        for wanted in wanted_names:
            member = next((n for n in names if n.endswith(f"/bin/{wanted}")), None)
            if member is None:
                raise SystemExit(f"{wanted} not found inside {archive}")
            with zf.open(member) as src, open(BIN / wanted, "wb") as dst:
                dst.write(src.read())
            print(f"[ok]    bin/{wanted}")
        license_member = next(
            (n for n in names if n.endswith(f"/{manifest.FFMPEG_LICENSE_NAME}")), None
        )
        if license_member:
            with zf.open(license_member) as src, open(RESOURCES / "ffmpeg-LICENSE.txt", "wb") as dst:
                dst.write(src.read())


def fetch_models(force: bool) -> None:
    download(
        manifest.SEPARATION_MODEL_URL,
        MODELS / manifest.SEPARATION_MODEL_NAME,
        manifest.SEPARATION_MODEL_SHA256,
        force=force,
    )
    download(
        manifest.RNNOISE_MODEL_URL,
        MODELS / manifest.RNNOISE_MODEL_NAME,
        manifest.RNNOISE_MODEL_SHA256,
        force=force,
    )


def check(ffmpeg_only: bool) -> int:
    problems: list[str] = []
    if os.name == "nt":
        for name in list(manifest.FFMPEG_WIN_BINARIES) + list(manifest.FFMPEG_WIN_DLLS):
            if not (BIN / name).is_file():
                problems.append(f"missing bin/{name}")
    if not ffmpeg_only:
        for name, sha in (
            (manifest.SEPARATION_MODEL_NAME, manifest.SEPARATION_MODEL_SHA256),
            (manifest.RNNOISE_MODEL_NAME, manifest.RNNOISE_MODEL_SHA256),
        ):
            path = MODELS / name
            if not path.is_file():
                problems.append(f"missing models/{name}")
            elif sha256_file(path) != sha:
                problems.append(f"checksum mismatch: models/{name}")
    if problems:
        print("\n".join(f"[FAIL] {p}" for p in problems))
        return 1
    print("[ok]    all assets present and verified")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="only verify assets")
    parser.add_argument("--force", action="store_true", help="re-download even when cached")
    parser.add_argument("--ffmpeg-only", action="store_true")
    args = parser.parse_args()
    if os.name != "nt":
        if args.check:
            return check(args.ffmpeg_only)
        print("[skip] 非 Windows 平台不下载 ffmpeg.exe；模型照常检查。")
        fetch_models(args.force)
        return check(True)
    if args.check:
        return check(args.ffmpeg_only)
    fetch_ffmpeg(args.force)
    if not args.ffmpeg_only:
        fetch_models(args.force)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
