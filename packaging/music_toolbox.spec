# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: portable folder build (no per-launch self-extraction).

A one-file build has to unpack ~200 MB into a temp directory on every start,
which was the main cause of the sluggish Windows startup.  The onedir layout
keeps the Python runtime and the bundled ffmpeg/models in plain files next to
the executable, so launching is instant.
"""

import os
import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
RESOURCES = ROOT / "app" / "resources"


def resource_tree(src: Path) -> list[tuple[str, str]]:
    """Collect all files under app/resources into ``resources/`` inside the bundle."""
    items: list[tuple[str, str]] = []
    if not src.is_dir():
        return items
    for path in src.rglob("*"):
        if path.is_file():
            rel = path.relative_to(src).parent
            dest = str(Path("resources") / rel)
            items.append((str(path), dest))
    return items


datas = resource_tree(RESOURCES)
# sherpa-onnx and yt-dlp need their pure-data/sidecar files.
datas += collect_data_files("sherpa_onnx", include_py_files=False)
datas += collect_data_files("yt_dlp")
datas += collect_data_files("customtkinter")
datas += collect_data_files("tkinterdnd2")

# Only bundle the TkDND platform directory that matches the target platform.
if sys.platform.startswith("win"):
    _tkdnd_keep = ("win-x64", "win-x64-tcl9", "win-arm64", "win-arm64-tcl9", "win-x86")
elif sys.platform == "darwin":
    _tkdnd_keep = ("osx-arm64", "osx-arm64-tcl9", "osx-x64")
else:
    _tkdnd_keep = ("linux-x64", "linux-x64-tcl9", "linux-arm64", "linux-arm64-tcl9")
def _keep_tkdnd(item):
    src = item[0].replace("\\", "/")
    if "/tkdnd/" not in src:
        return True
    return any(f"/tkdnd/{name}/" in src for name in _tkdnd_keep)
datas = [item for item in datas if _keep_tkdnd(item)]

binaries = []
binaries += collect_dynamic_libs("sherpa_onnx")

hiddenimports = collect_submodules("yt_dlp.extractor")
hiddenimports += [
    "yt_dlp.extractor.generic",
    "sherpa_onnx",
    "numpy",
    "PIL",
    "PIL.Image",
    "customtkinter",
    "tkinterdnd2",
    "tkinterdnd2.TkinterDnD",
]

excludes = [
    "matplotlib", "scipy", "pandas", "IPython", "notebook", "pytest",
    "tkinter.test", "test", "distutils", "setuptools", "pkg_resources",
]

a = Analysis(
    [str(ROOT / "packaging" / "entry.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(ROOT / "packaging" / "runtime_hook.py")],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)

# PyInstaller's dependency scan sees the PE imports of the bundled
# resources/bin/ffmpeg.exe and ffprobe.exe and copies their DLLs a second time
# to the bundle root, even though ffmpeg loads them from its own directory.
# Drop those root-level duplicates (they were ~210 MB in the Windows build).
_bin_dlls = {p.name.lower() for p in (RESOURCES / "bin").glob("*.dll")}

def _is_duplicate_ffmpeg_dll(entry):
    dest, _src, code = entry
    name = dest.replace("\\", "/")
    if code not in ("BINARY", "EXTENSION"):
        return False
    if "/" in name:
        return False
    return name.lower() in _bin_dlls

_before = len(a.binaries)
a.binaries = [entry for entry in a.binaries if not _is_duplicate_ffmpeg_dll(entry)]
if len(a.binaries) != _before:
    print(f"[spec] dropped {_before - len(a.binaries)} duplicate ffmpeg DLL copies")

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="MusicToolbox",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(RESOURCES / "icon.ico") if (RESOURCES / "icon.ico").is_file() else None,
    version=str(ROOT / "packaging" / "version_info.txt"),
    manifest=str(ROOT / "packaging" / "app.manifest"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="MusicToolbox",
)
