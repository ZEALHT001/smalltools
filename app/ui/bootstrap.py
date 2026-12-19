"""Application bootstrap: DPI, theme, single main window."""

from __future__ import annotations

import os
import sys
import threading
import traceback

from .. import APP_NAME, __version__
from ..core.paths import resource_path
from ..core.separate import is_available as separation_available, purge_expired_cache
from ..core.settings import settings
from ..log import get_logger

log = get_logger("app.ui")


def _enable_dpi_awareness() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _set_windows_app_id() -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("MusicToolbox.App")
    except Exception:
        pass


def _purge_cache_in_background() -> None:
    """Disk housekeeping that must not delay the first window."""
    def work() -> None:
        try:
            purge_expired_cache()
        except Exception:
            pass

    threading.Thread(target=work, name="music-toolbox-cache-purge", daemon=True).start()


def main() -> int:
    _enable_dpi_awareness()
    _set_windows_app_id()
    _purge_cache_in_background()
    try:
        from .main_window import MainWindow

        app = MainWindow()
        app.mainloop()
        return 0
    except Exception:
        log.exception("界面启动失败")
        traceback.print_exc()
        try:
            from tkinter import messagebox

            messagebox.showerror(APP_NAME, "程序启动失败，请查看日志文件，或重新下载完整的音乐工具箱。")
        except Exception:
            pass
        return 1


def run() -> None:
    sys.exit(main())
