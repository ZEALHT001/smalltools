# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec: single-file Windows executable with bundled audio stack."""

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

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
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
