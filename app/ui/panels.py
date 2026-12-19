"""Popup panels: parameter editors, assembly lists, downloader, settings, about."""

from __future__ import annotations

import os
import queue
import sys
import threading
import traceback
from pathlib import Path
from typing import Callable

import customtkinter as ctk
from tkinter import filedialog, messagebox

from .. import APP_NAME, RELEASES_URL, __version__
from ..core import ffmpeg, preview
from ..core.operations.registry import Op, registry
from ..core.paths import default_output_dir, log_dir, resource_path
from ..core.probe import classify, inspect
from ..core.settings import settings
from ..core.tasks import Task, UserError
from ..log import get_logger
from . import theme
from .theme import font

log = get_logger("app.ui.panels")


def _center(win, width: int, height: int, parent=None) -> None:
    try:
        win.update_idletasks()
        if parent is not None and parent.winfo_exists():
            px, py = parent.winfo_rootx(), parent.winfo_rooty()
            pw, ph = parent.winfo_width(), parent.winfo_height()
            x = px + max(0, (pw - width) // 2)
            y = py + max(0, (ph - height) // 2)
        else:
            sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
            x = (sw - width) // 2
            y = max(0, (sh - height) // 3)
        win.geometry(f"{width}x{height}+{x}+{y}")
    except Exception:
        pass


class BasePanel(ctk.CTkToplevel):
    def __init__(self, parent, title: str, width: int = 620, height: int = 520):
        super().__init__(parent)
        self.parent = parent
        self.title(title)
        self.configure(fg_color=theme.BG)
        self.minsize(min(480, width), min(360, height))
        self.transient(parent)
        self.resizable(True, True)
        self._closed = False
        try:
            self.attributes("-topmost", False)
        except Exception:
            pass
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda e: self.close())
        self._ui_queue: "queue.Queue[Callable[[], None]]" = queue.Queue()
        # ``ui()`` is called from worker threads, so the queue must only be
        # touched from the Tk thread here.  A 120 ms poll is cheap and keeps
        # idle dialogs from waking the event loop unnecessarily often.
        self.after(120, self._drain_ui_queue)
        _center(self, width, height, parent)

    def _drain_ui_queue(self) -> None:
        if self._closed:
            return
        while True:
            try:
                fn = self._ui_queue.get_nowait()
            except queue.Empty:
                break
            try:
                fn()
            except Exception:
                traceback.print_exc()
        try:
            self.after(120, self._drain_ui_queue)
        except Exception:
            pass

    def ui(self, fn: Callable[[], None]) -> None:
        """Schedule a callback on the Tk main thread from any thread."""
        self._ui_queue.put(fn)

    def show(self) -> None:
        try:
            self.grab_set()
            self.focus_force()
        except Exception:
            pass

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.on_close()
        try:
            self.grab_release()
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass

    def on_close(self) -> None:  # hook
        pass


# --- parameter controls ----------------------------------------------------


class ParamVar:
    """Holds one control and returns the current value as a plain Python value."""

    def __init__(self, frame, param, initial):
        self.param = param
        self._map: dict[str, object] = {}
        self._value = initial
        self.widget = None
        self._build(frame, initial)

    def _build(self, parent, initial) -> None:
        p = self.param
        if p.kind == "choice" and p.options:
            options = list(p.options)
            labels = [str(label) for _, label in options]
            self._map = {str(label): value for value, label in options}
            default_label = next((lb for val, lb in options if val == initial), labels[0])
            self._value = self._map[default_label]
            if len(options) <= 4:
                widget = ctk.CTkSegmentedButton(
                    parent, values=labels, command=self._on_segment,
                    font=font(13), height=36,
                )
                widget.set(default_label)
            else:
                widget = ctk.CTkComboBox(
                    parent, values=labels, command=self._on_combo, state="readonly",
                    font=font(13), height=36, dropdown_font=font(13),
                )
                widget.set(default_label)
            self.widget = widget
            self._getter = self._value_getter
        elif p.kind == "bool":
            var = ctk.BooleanVar(value=bool(initial))
            widget = ctk.CTkSwitch(parent, text=p.label, variable=var, font=font(13))
            self.widget = widget
            self._getter = lambda: bool(var.get())
        elif p.kind in ("int", "float"):
            box = ctk.CTkFrame(parent, fg_color="transparent")
            entry_var = ctk.StringVar(value=str(initial))
            entry = ctk.CTkEntry(box, textvariable=entry_var, width=110, font=font(13))
            entry.pack(side="left")
            slider = None
            if p.minimum is not None and p.maximum is not None:
                slider_var = ctk.DoubleVar(value=float(initial))  # type: ignore[arg-type]
                slider = ctk.CTkSlider(box, from_=p.minimum, to=p.maximum, variable=slider_var, width=220)
                slider.pack(side="left", padx=(10, 0))

                def _sync_from_slider(_=None):
                    val = slider_var.get()
                    if p.kind == "int":
                        entry_var.set(str(int(round(val))))
                    else:
                        entry_var.set(f"{val:g}")

                slider.configure(command=_sync_from_slider)
                slider_var  # noqa: B018 (kept for lifetime)
            if p.unit:
                ctk.CTkLabel(box, text=p.unit, font=font(12), text_color=theme.TEXT_MUTED).pack(side="left", padx=6)
            self.widget = box
            self._entry_var = entry_var

            def _get():
                raw = entry_var.get().strip()
                try:
                    return int(float(raw)) if p.kind == "int" else float(raw)
                except ValueError:
                    return initial

            self._getter = _get
        else:  # time / text
            entry_var = ctk.StringVar(value=str(initial or ""))
            widget = ctk.CTkEntry(parent, textvariable=entry_var, font=font(13), height=36)
            self.widget = widget
            self._getter = lambda: entry_var.get().strip()

    def _on_segment(self, label: str) -> None:
        self._value = self._map.get(label, self._value)

    def _on_combo(self, label: str) -> None:
        self._value = self._map.get(label, self._value)

    def _value_getter(self):
        return self._value

    def get(self):
        try:
            return self._getter()
        except Exception:
            return self.param.default


# --- generic operation panel (params + cut extras) -------------------------


class RunPanel(BasePanel):
    def __init__(self, parent, controller, op: Op, files: list[Path], presets: dict | None = None):
        super().__init__(parent, op.title, width=660, height=560)
        self.controller = controller
        self.op = op
        self.files = list(files)
        remembered = settings.op_params(op.id)
        if presets:
            remembered.update(presets)
        self.vars: dict[str, ParamVar] = {}

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=24, pady=(20, 6))
        ctk.CTkLabel(header, text=f"{op.icon}  {op.title}", font=font(22, "bold"), text_color=theme.TEXT).pack(side="left")
        ctk.CTkLabel(self, text=op.subtitle, font=font(13), text_color=theme.TEXT_MUTED).pack(anchor="w", padx=26)

        files_frame = ctk.CTkFrame(self, fg_color=theme.PANEL_SOFT, corner_radius=12)
        files_frame.pack(fill="x", padx=24, pady=12)
        summary = self._files_summary()
        ctk.CTkLabel(files_frame, text=summary, font=font(13), justify="left", wraplength=580,
                     text_color=theme.TEXT).pack(anchor="w", padx=14, pady=10)

        body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=16, pady=(0, 8))

        params = list(op.params)
        if op.panel == "cut":
            params = [p for p in params] or [
                __import__("app.core.operations.base", fromlist=["Param"]).Param("start", "从几分几秒开始", "time", default="0"),
                __import__("app.core.operations.base", fromlist=["Param"]).Param("end", "到几分几秒结束", "time", default=""),
            ]
        for p in params:
            if p.kind == "bool":
                var = ParamVar(body, p, remembered.get(p.key, p.default))
                var.widget.pack(anchor="w", padx=12, pady=(8, 4))
                self.vars[p.key] = var
                continue
            row = ctk.CTkFrame(body, fg_color="transparent")
            row.pack(fill="x", padx=8, pady=7)
            label = ctk.CTkLabel(row, text=p.label, font=font(14), width=180, anchor="w", text_color=theme.TEXT)
            label.pack(side="left")
            var = ParamVar(row, p, remembered.get(p.key, p.default))
            var.widget.pack(side="left", fill="x", expand=True)
            self.vars[p.key] = var
            if p.help:
                ctk.CTkLabel(row, text=p.help, font=font(11), text_color=theme.TEXT_MUTED).pack(side="left", padx=(8, 0))

        if op.panel == "cut":
            self._build_cut_extras(body)
        if op.panel == "download":
            self._build_download_extras(body)

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=24, pady=(4, 18))
        self._status = ctk.CTkLabel(footer, text="", font=font(12), text_color=theme.WARN)
        self._status.pack(side="left")
        ctk.CTkButton(footer, text="取消", width=96, fg_color=theme.PANEL_SOFT, hover_color=theme.BORDER,
                      text_color=theme.TEXT, command=self.close).pack(side="right", padx=(8, 0))
        self._start_btn = ctk.CTkButton(
            footer, text="开始处理", width=160, height=40, font=font(15, "bold"),
            fg_color=theme.ACCENT, hover_color=theme.ACCENT_HOVER, text_color="#FFFFFF",
            command=self._start,
        )
        self._start_btn.pack(side="right")

        self.after(50, self.show)

    def _files_summary(self) -> str:
        if not self.files:
            return "还没有拖入文件，点下面的按钮选择文件。"
        names = [f.name for f in self.files[:3]]
        more = f" 等 {len(self.files)} 个文件" if len(self.files) > 3 else ""
        return "已选：" + "、".join(names) + more

    def _build_cut_extras(self, body) -> None:
        tools = ctk.CTkFrame(body, fg_color="transparent")
        tools.pack(fill="x", padx=8, pady=(10, 4))
        ctk.CTkLabel(tools, text="先听听原版，边听边记时间：", font=font(12), text_color=theme.TEXT_MUTED).pack(side="left")
        ctk.CTkButton(tools, text="▶ 试听原版", width=110, height=32, font=font(12),
                      fg_color=theme.ACCENT_SOFT, text_color=theme.ACCENT, hover_color=theme.BORDER,
                      command=self._preview_source).pack(side="left", padx=8)
        ctk.CTkButton(tools, text="⏹ 停止", width=80, height=32, font=font(12),
                      fg_color=theme.PANEL_SOFT, text_color=theme.TEXT, hover_color=theme.BORDER,
                      command=preview.stop_preview).pack(side="left")
        ctk.CTkButton(tools, text="自动去掉首尾空白", width=150, height=32, font=font(12),
                      fg_color=theme.ACCENT_SOFT, text_color=theme.ACCENT, hover_color=theme.BORDER,
                      command=self._auto_trim).pack(side="right")

    def _preview_source(self) -> None:
        if self.files:
            preview.play_preview(self.files[0])

    def _auto_trim(self) -> None:
        if not self.files:
            return
        self._status.configure(text="正在分析首尾空白…")

        def work():
            try:
                info = inspect(self.files[0])
                duration = info.duration
                silence = _detect_silence(self.files[0])
                start, end = silence if silence else (0.0, duration)
                self.ui(lambda: self._set_times(start, end))
            except Exception as exc:  # noqa: BLE001
                message = f"分析失败：{exc}"
                self.ui(lambda: self._status.configure(text=message))

        threading.Thread(target=work, daemon=True).start()

    def _set_times(self, start: float, end: float) -> None:
        if "start" in self.vars:
            self.vars["start"]._entry_var.set(_fmt_time(start))
        if "end" in self.vars:
            self.vars["end"]._entry_var.set(_fmt_time(end))
        self._status.configure(text="已自动填好时间，可以再手动微调")

    def _build_download_extras(self, body) -> None:
        if not self.files:
            row = ctk.CTkFrame(body, fg_color="transparent")
            row.pack(fill="x", padx=8, pady=8)
            ctk.CTkButton(row, text="选择音视频文件…", height=36, font=font(13),
                          fg_color=theme.PANEL_SOFT, text_color=theme.TEXT, hover_color=theme.BORDER,
                          command=self._pick_files).pack(side="left")

    def _pick_files(self) -> None:
        paths = filedialog.askopenfilenames(parent=self, title="选择文件")
        if paths:
            self.files = [Path(p) for p in paths]
            self._start_btn.configure(state="normal")

    def on_close(self) -> None:
        preview.stop_preview()

    def _start(self) -> None:
        if self.op.query_only and not self.files:
            self._status.configure(text="请先选择文件。")
            return
        if not self.files and self.op.panel != "download":
            self._status.configure(text="请先选择文件。")
            return
        values = {key: var.get() for key, var in self.vars.items()}
        cutoff = self.op.panel == "cut"
        if cutoff:
            from ..core.operations.audio_utils import parse_time, validate_range

            try:
                start = parse_time(values.get("start", "0"))
                end_raw = values.get("end", "")
                if self.files:
                    info = inspect(self.files[0])
                    end = parse_time(end_raw) if str(end_raw).strip() else info.duration
                    validate_range(start, end, info.duration)
            except Exception as exc:  # noqa: BLE001
                self._status.configure(text=str(exc))
                return
        try:
            settings.remember_op_params(self.op.id, values)
        except Exception:
            pass
        self.controller.submit_task(self.op.id, self.files, values)
        self.close()


def _fmt_time(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    m = int(seconds // 60)
    s = seconds - m * 60
    return f"{m:02d}:{s:05.2f}"


def _detect_silence(path: Path):
    """Return (start, end) of non-silent region using ffmpeg silencedetect."""
    try:
        output = ffmpeg.run(
            ["-i", path, "-vn", "-af", "silencedetect=noise=-45dB:d=0.25", "-f", "null", "-"],
            progress=None, cancel=None,
        )
    except Exception:
        return None
    import re

    info = inspect(path)
    duration = info.duration
    starts = [float(m) for m in re.findall(r"silence_start: (-?[\d.]+)", output)]
    ends = [float(m) for m in re.findall(r"silence_end: ([\d.]+)", output)]
    start, end = 0.0, duration
    for idx, s in enumerate(starts):
        e = ends[idx] if idx < len(ends) else duration
        if idx == 0 and s <= 0.05:
            start = e
        if idx == len(starts) - 1 and e >= duration - 0.05:
            end = s
    if end - start < 0.2:
        return None
    return start, end


# --- assembly panel (concat / photos) --------------------------------------


class AssemblePanel(BasePanel):
    def __init__(self, parent, controller, op: Op, files: list[Path]):
        super().__init__(parent, op.title, width=680, height=600)
        self.controller = controller
        self.op = op
        self.files = list(files)
        self.vars: dict[str, ParamVar] = {}

        header = ctk.CTkFrame(self, fg_color="transparent")
        header.pack(fill="x", padx=24, pady=(20, 4))
        ctk.CTkLabel(header, text=f"{op.icon}  {op.title}", font=font(22, "bold"), text_color=theme.TEXT).pack(side="left")
        ctk.CTkLabel(self, text=op.subtitle, font=font(13), text_color=theme.TEXT_MUTED).pack(anchor="w", padx=26)

        hint = "上下拖动顺序（用 ▲▼ 按钮调整）：" if op.panel == "concat" else "照片会按顺序平均分配时长，音频取第一段："
        ctk.CTkLabel(self, text=hint, font=font(12), text_color=theme.TEXT_MUTED).pack(anchor="w", padx=26, pady=(8, 4))

        self.list_frame = ctk.CTkScrollableFrame(self, fg_color=theme.PANEL, corner_radius=10, height=230)
        self.list_frame.pack(fill="both", expand=True, padx=24, pady=4)

        tools = ctk.CTkFrame(self, fg_color="transparent")
        tools.pack(fill="x", padx=24, pady=(4, 4))
        ctk.CTkButton(tools, text="添加音乐…", height=34, font=font(12), fg_color=theme.PANEL_SOFT,
                      text_color=theme.TEXT, hover_color=theme.BORDER,
                      command=lambda: self._add_dialog("audio")).pack(side="left", padx=(0, 8))
        if op.panel == "photos":
            ctk.CTkButton(tools, text="添加照片…", height=34, font=font(12), fg_color=theme.PANEL_SOFT,
                          text_color=theme.TEXT, hover_color=theme.BORDER,
                          command=lambda: self._add_dialog("image")).pack(side="left")

        body = ctk.CTkFrame(self, fg_color="transparent")
        body.pack(fill="x", padx=24, pady=6)
        for p in op.params:
            row = ctk.CTkFrame(body, fg_color="transparent")
            row.pack(fill="x", pady=4)
            ctk.CTkLabel(row, text=p.label, font=font(13), width=180, anchor="w", text_color=theme.TEXT).pack(side="left")
            var = ParamVar(row, p, settings.op_params(op.id).get(p.key, p.default))
            var.widget.pack(side="left", fill="x", expand=True)
            self.vars[p.key] = var

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=24, pady=(6, 16))
        self._status = ctk.CTkLabel(footer, text="", font=font(12), text_color=theme.WARN)
        self._status.pack(side="left")
        ctk.CTkButton(footer, text="取消", width=96, fg_color=theme.PANEL_SOFT, hover_color=theme.BORDER,
                      text_color=theme.TEXT, command=self.close).pack(side="right", padx=(8, 0))
        ctk.CTkButton(footer, text="开始处理", width=160, height=40, font=font(15, "bold"),
                      fg_color=theme.ACCENT, hover_color=theme.ACCENT_HOVER, text_color="#FFFFFF",
                      command=self._start).pack(side="right")

        self._rows: list[tuple[Path, ctk.CTkFrame]] = []
        self._rebuild()
        self.after(50, self.show)

    def _add_dialog(self, kind: str) -> None:
        if kind == "audio":
            types = [("音频/视频", "*.mp3 *.wav *.flac *.m4a *.aac *.ogg *.mp4 *.mkv *.mov *.flv *.wma"), ("所有文件", "*.*")]
        else:
            types = [("图片", "*.png *.jpg *.jpeg *.bmp *.webp *.tif *.tiff"), ("所有文件", "*.*")]
        paths = filedialog.askopenfilenames(parent=self, title="选择文件", filetypes=types)
        if paths:
            self.files.extend(Path(p) for p in paths)
            self._rebuild()

    def _rebuild(self) -> None:
        for child in self.list_frame.winfo_children():
            child.destroy()
        self._rows = []
        if not self.files:
            ctk.CTkLabel(self.list_frame, text="这里还是空的，点下面按钮添加文件。", font=font(13),
                         text_color=theme.TEXT_MUTED).pack(pady=30)
            return
        for idx, path in enumerate(self.files):
            row = ctk.CTkFrame(self.list_frame, fg_color=theme.PANEL_SOFT, corner_radius=8)
            row.pack(fill="x", pady=3, padx=4)
            try:
                kind = classify(path)
            except Exception:
                kind = "unknown"
            tag = {"audio": "🎵", "video": "🎬", "image": "🖼️"}.get(kind, "📄")
            ctk.CTkLabel(row, text=f"{tag}  {path.name}", font=font(13), anchor="w",
                         text_color=theme.TEXT).pack(side="left", padx=10, pady=6, fill="x", expand=True)
            for symbol, delta in (("▲", -1), ("▼", 1)):
                ctk.CTkButton(row, text=symbol, width=32, height=28, font=font(11),
                              fg_color=theme.PANEL, text_color=theme.TEXT, hover_color=theme.BORDER,
                              command=lambda i=idx, d=delta: self._move(i, d)).pack(side="left", padx=2)
            ctk.CTkButton(row, text="✕", width=32, height=28, font=font(11),
                          fg_color=theme.PANEL, text_color=theme.ERROR, hover_color=theme.BORDER,
                          command=lambda i=idx: self._remove(i)).pack(side="left", padx=2)
            self._rows.append((path, row))

    def _move(self, index: int, delta: int) -> None:
        new = index + delta
        if 0 <= new < len(self.files):
            self.files[index], self.files[new] = self.files[new], self.files[index]
            self._rebuild()

    def _remove(self, index: int) -> None:
        if 0 <= index < len(self.files):
            del self.files[index]
            self._rebuild()

    def _start(self) -> None:
        if self.op.panel == "concat" and len(self.files) < 2:
            self._status.configure(text="拼接至少需要 2 个音频文件。")
            return
        if self.op.panel == "photos":
            audios = [p for p in self.files if classify(p) in ("audio",)]
            images = [p for p in self.files if classify(p) == "image"]
            if not audios or not images:
                self._status.configure(text="需要至少 1 段音频和 1 张照片。")
                return
        values = {key: var.get() for key, var in self.vars.items()}
        try:
            settings.remember_op_params(self.op.id, values)
        except Exception:
            pass
        self.controller.submit_task(self.op.id, self.files, values)
        self.close()


# --- download panel --------------------------------------------------------


class DownloadPanel(BasePanel):
    """酷狗搜索 / MV / 粘贴链接 下载。"""

    def __init__(self, parent, controller, op: Op, files: list[Path] | None = None):
        super().__init__(parent, op.title, width=800, height=660)
        self.controller = controller
        self.op = op
        self.tab = ctk.CTkTabview(self, fg_color=theme.PANEL, segmented_button_font=font(13))
        self.tab.pack(fill="both", expand=True, padx=18, pady=(14, 8))
        if op.panel == "download" and op.id == "kugou":
            self._build_kugou()
        else:
            self._build_links()
        self._search_results: list = []
        self._mv_results: list = []
        self._busy = False
        self.after(50, self.show)

    # ---- Kugou -----------------------------------------------------------
    def _build_kugou(self) -> None:
        music = self.tab.add("酷狗音乐")
        mv_tab = self.tab.add("酷狗 MV")
        self._kugou_results_frame = self._build_search_area(music, "song")
        self._kugou_mv_frame = self._build_search_area(mv_tab, "mv")

    def _build_search_area(self, parent, kind: str):
        top = ctk.CTkFrame(parent, fg_color="transparent")
        top.pack(fill="x", padx=8, pady=10)
        entry = ctk.CTkEntry(top, placeholder_text="输入歌名或歌手，例如：茉莉花", font=font(14), height=40)
        entry.pack(side="left", fill="x", expand=True)
        search_btn = ctk.CTkButton(top, text="🔍 搜索", width=100, height=40, font=font(14, "bold"),
                                   fg_color=theme.ACCENT, hover_color=theme.ACCENT_HOVER, text_color="#FFFFFF")
        search_btn.pack(side="left", padx=(8, 0))

        opts = ctk.CTkFrame(parent, fg_color="transparent")
        opts.pack(fill="x", padx=8, pady=(0, 6))
        quality = ctk.CTkSegmentedButton(opts, values=["标准 128", "高音质 320"], font=font(12), height=32)
        quality.set("标准 128")
        quality.pack(side="left")
        lyrics_var = None
        if kind == "song":
            lyrics_var = ctk.BooleanVar(value=True)
            ctk.CTkSwitch(opts, text="同时保存歌词", variable=lyrics_var, font=font(12)).pack(side="left", padx=14)
        status = ctk.CTkLabel(parent, text="搜索结果会显示在下面。只下载可以免费播放的歌曲；会员/付费歌曲会标出来。",
                              font=font(12), text_color=theme.TEXT_MUTED, anchor="w")
        status.pack(fill="x", padx=10, pady=(0, 4))

        results = ctk.CTkScrollableFrame(parent, fg_color=theme.BG, corner_radius=10, height=300)
        results.pack(fill="both", expand=True, padx=8, pady=(0, 8))

        def do_search(_=None):
            keyword = entry.get().strip()
            if not keyword:
                status.configure(text="请先输入歌名或歌手。")
                return
            if self._busy:
                return
            self._busy = True
            status.configure(text="正在搜索…")

            def work():
                try:
                    if kind == "song":
                        from ..core.download import kugou

                        items = kugou.search_songs(keyword)
                        self._search_results = items
                    else:
                        from ..core.download import kugou

                        items = kugou.search_mvs(keyword)
                        self._mv_results = items
                    self.ui(lambda: self._render_results(results, status, items, kind, quality, lyrics_var))
                except Exception as exc:  # noqa: BLE001
                    message = f"搜索失败：{exc}"
                    self.ui(lambda: status.configure(text=message))
                finally:
                    self._busy = False

            threading.Thread(target=work, daemon=True).start()

        search_btn.configure(command=do_search)
        entry.bind("<Return>", do_search)

        if kind == "song":
            row_actions = ctk.CTkFrame(parent, fg_color="transparent")
            row_actions.pack(fill="x", padx=8, pady=(0, 8))
            ctk.CTkButton(row_actions, text="⬇ 下载选中的歌曲", height=38, font=font(13, "bold"),
                          fg_color=theme.OK, hover_color="#16855A", text_color="#FFFFFF",
                          command=lambda: self._download_selected_song(quality, lyrics_var, status)).pack(side="left")
        else:
            row_actions = ctk.CTkFrame(parent, fg_color="transparent")
            row_actions.pack(fill="x", padx=8, pady=(0, 8))
            ctk.CTkButton(row_actions, text="⬇ 下载选中的 MV", height=38, font=font(13, "bold"),
                          fg_color=theme.OK, hover_color="#16855A", text_color="#FFFFFF",
                          command=lambda: self._download_selected_mv(status)).pack(side="left")
        entry._status_label = status  # type: ignore[attr-defined]
        entry._results_frame = results  # type: ignore[attr-defined]
        return results

    def _render_results(self, frame, status, items, kind, quality, lyrics_var) -> None:
        for child in frame.winfo_children():
            child.destroy()
        if not items:
            ctk.CTkLabel(frame, text="没有找到结果，换个关键词试试。", font=font(13),
                         text_color=theme.TEXT_MUTED).pack(pady=30)
            status.configure(text="没有找到结果。")
            return
        status.configure(text=f"找到 {len(items)} 条结果，点一条选中，再点下面按钮下载。")
        rows: list[ctk.CTkFrame] = []
        for idx, item in enumerate(items):
            row = ctk.CTkFrame(frame, fg_color=theme.PANEL, corner_radius=8)
            row.pack(fill="x", pady=3, padx=2)
            is_free = getattr(item, "is_free", True)
            color = theme.TEXT if is_free else theme.TEXT_MUTED
            label = ctk.CTkLabel(row, text=item.display, font=font(13), anchor="w", text_color=color)
            label.pack(side="left", padx=10, pady=8, fill="x", expand=True)
            rows.append(row)

            def select(i=idx, r=row, k=kind):
                self._select_row(k, r, rows, i)

            for widget in (row, label):
                widget.bind("<Button-1>", lambda e, f=select: f())

        self._selected = getattr(self, "_selected", {})
        if rows:
            # Bind the first row with the loop variables captured explicitly.
            self.after(10, lambda row0=rows[0]: self._select_row(kind, row0, rows, 0))

    def _select_row(self, kind: str, row, rows, index: int) -> None:
        for other in rows:
            try:
                other.configure(fg_color=theme.PANEL)
            except Exception:
                pass
        try:
            row.configure(fg_color=theme.ACCENT_SOFT)
        except Exception:
            pass
        self._selected = getattr(self, "_selected", {})
        self._selected[kind] = index

    def _selected_song(self):
        idx = getattr(self, "_selected", {}).get("song")
        if idx is None or idx >= len(self._search_results):
            return None
        return self._search_results[idx]

    def _selected_mv(self):
        idx = getattr(self, "_selected", {}).get("mv")
        if idx is None or idx >= len(self._mv_results):
            return None
        return self._mv_results[idx]

    def _download_selected_song(self, quality, lyrics_var, status) -> None:
        song = self._selected_song()
        if song is None:
            status.configure(text="请先在下面点一条歌曲选中。")
            return
        if not song.is_free:
            status.configure(text="这首歌是会员/付费歌曲，工具箱不能下载，请换一个免费版本。")
            return
        params = {"quality": "320" if "320" in quality.get() else "128",
                  "lyrics": bool(lyrics_var.get()) if lyrics_var else True}
        self.controller.submit_task("kugou", [], params, extra={"songs": [song]})
        self.close()

    def _download_selected_mv(self, status) -> None:
        mv = self._selected_mv()
        if mv is None:
            status.configure(text="请先在下面点一条 MV 选中。")
            return
        self.controller.submit_task("kugou", [], {"mv": True}, extra={"mvs": [mv]})
        self.close()

    # ---- pasted link -----------------------------------------------------
    def _build_links(self) -> None:
        tab = self.tab.add("粘贴链接")
        ctk.CTkLabel(tab, text="把视频链接粘贴到这里（B 站、抖音、小红书、YouTube 等）：", font=font(13),
                     text_color=theme.TEXT).pack(anchor="w", padx=12, pady=(14, 4))
        self._url_entry = ctk.CTkEntry(tab, placeholder_text="https://…", font=font(13), height=40)
        self._url_entry.pack(fill="x", padx=12, pady=6)

        row = ctk.CTkFrame(tab, fg_color="transparent")
        row.pack(fill="x", padx=12, pady=8)
        ctk.CTkLabel(row, text="下载成什么：", font=font(13), text_color=theme.TEXT).pack(side="left")
        self._link_kind = ctk.CTkSegmentedButton(row, values=["视频（MP4）", "只要音频（MP3）"], font=font(12), height=34)
        self._link_kind.set("视频（MP4）")
        self._link_kind.pack(side="left", padx=8)

        quality_row = ctk.CTkFrame(tab, fg_color="transparent")
        quality_row.pack(fill="x", padx=12, pady=6)
        ctk.CTkLabel(quality_row, text="视频清晰度：", font=font(13), text_color=theme.TEXT).pack(side="left")
        self._link_quality = ctk.CTkSegmentedButton(quality_row, values=["720", "1080", "最高"], font=font(12), height=34)
        self._link_quality.set("1080")
        self._link_quality.pack(side="left", padx=8)

        ctk.CTkLabel(
            tab,
            text="提示：需要登录或私密的内容无法下载；请只下载你有权使用的素材。",
            font=font(12), text_color=theme.TEXT_MUTED, wraplength=680, justify="left",
        ).pack(anchor="w", padx=12, pady=(10, 4))

        footer = ctk.CTkFrame(tab, fg_color="transparent")
        footer.pack(fill="x", padx=12, pady=(10, 6))
        self._link_status = ctk.CTkLabel(footer, text="", font=font(12), text_color=theme.WARN)
        self._link_status.pack(side="left")
        ctk.CTkButton(footer, text="⬇ 开始下载", width=160, height=40, font=font(14, "bold"),
                      fg_color=theme.OK, hover_color="#16855A", text_color="#FFFFFF",
                      command=self._start_link).pack(side="right")

    def _start_link(self) -> None:
        url = self._url_entry.get().strip()
        if not url.startswith(("http://", "https://")):
            self._link_status.configure(text="请粘贴一个以 http 开头的链接。")
            return
        kind = self._link_kind.get()
        quality = self._link_quality.get()
        params = {
            "url": url,
            "audio_only": "音频" in kind,
            "quality": "1080" if quality == "最高" else quality,
        }
        self.controller.submit_task("links", [], params)
        self.close()


# --- settings ---------------------------------------------------------------


class SettingsDialog(BasePanel):
    def __init__(self, parent, controller):
        super().__init__(parent, "设置", width=620, height=480)
        self.controller = controller
        ctk.CTkLabel(self, text="⚙️ 设置", font=font(22, "bold"), text_color=theme.TEXT).pack(anchor="w", padx=24, pady=(20, 10))

        box = ctk.CTkFrame(self, fg_color=theme.PANEL, corner_radius=12)
        box.pack(fill="x", padx=24, pady=6)

        ctk.CTkLabel(box, text="处理后的文件放在哪里？", font=font(14, "bold"), text_color=theme.TEXT).pack(anchor="w", padx=16, pady=(14, 6))
        self._mode = ctk.CTkSegmentedButton(
            box, values=["原文件旁边", "桌面「音乐工具箱输出」", "指定文件夹"], font=font(13), height=36,
            command=lambda v: self._refresh_state(),
        )
        self._mode.pack(anchor="w", padx=16, pady=(0, 8))
        current = "原文件旁边"
        if settings.get("always_desktop"):
            current = "桌面「音乐工具箱输出」"
        elif (settings.get("output_dir") or "").strip():
            current = "指定文件夹"
        self._mode.set(current)

        self._dir_label = ctk.CTkLabel(box, text="", font=font(12), text_color=theme.TEXT_MUTED, anchor="w", wraplength=520)
        self._dir_label.pack(fill="x", padx=16, pady=(0, 6))
        self._pick_btn = ctk.CTkButton(box, text="选择文件夹…", height=34, font=font(12),
                                       fg_color=theme.PANEL_SOFT, text_color=theme.TEXT, hover_color=theme.BORDER,
                                       command=self._pick_dir)
        self._pick_btn.pack(anchor="w", padx=16, pady=(0, 14))

        box2 = ctk.CTkFrame(self, fg_color=theme.PANEL, corner_radius=12)
        box2.pack(fill="x", padx=24, pady=10)
        ctk.CTkButton(box2, text="打开日志文件夹", height=36, font=font(13),
                      fg_color=theme.PANEL_SOFT, text_color=theme.TEXT, hover_color=theme.BORDER,
                      command=lambda: preview.open_folder(log_dir())).pack(side="left", padx=16, pady=14)
        ctk.CTkButton(box2, text="打开输出文件夹", height=36, font=font(13),
                      fg_color=theme.PANEL_SOFT, text_color=theme.TEXT, hover_color=theme.BORDER,
                      command=lambda: preview.open_folder(default_output_dir())).pack(side="left", padx=4, pady=14)
        ctk.CTkButton(box2, text="清理缓存", height=36, font=font(13),
                      fg_color=theme.PANEL_SOFT, text_color=theme.TEXT, hover_color=theme.BORDER,
                      command=self._clear_cache).pack(side="left", padx=4, pady=14)

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=24, pady=(14, 16), side="bottom")
        ctk.CTkButton(footer, text="保存", width=140, height=40, font=font(14, "bold"),
                      fg_color=theme.ACCENT, hover_color=theme.ACCENT_HOVER, text_color="#FFFFFF",
                      command=self._save).pack(side="right")
        ctk.CTkButton(footer, text="取消", width=96, height=40, fg_color=theme.PANEL_SOFT,
                      text_color=theme.TEXT, hover_color=theme.BORDER, command=self.close).pack(side="right", padx=8)
        self._refresh_state()
        self.after(50, self.show)

    def _refresh_state(self) -> None:
        mode = self._mode.get()
        if mode == "指定文件夹":
            d = settings.get("output_dir") or "（还没有选择）"
            self._dir_label.configure(text=f"当前文件夹：{d}")
            self._pick_btn.pack(anchor="w", padx=16, pady=(0, 14))
        elif mode == "桌面「音乐工具箱输出」":
            self._dir_label.configure(text=f"输出文件夹：{default_output_dir()}")
            self._pick_btn.pack_forget()
        else:
            self._dir_label.configure(text="处理好的文件会和原文件放在同一个文件夹里。")
            self._pick_btn.pack_forget()

    def _pick_dir(self) -> None:
        d = filedialog.askdirectory(parent=self, title="选择输出文件夹", initialdir=settings.get("output_dir") or str(Path.home()))
        if d:
            settings.set("output_dir", d)
            self._refresh_state()

    def _save(self) -> None:
        mode = self._mode.get()
        settings.set("always_desktop", mode == "桌面「音乐工具箱输出」")
        if mode == "指定文件夹":
            path = settings.get("output_dir")
            if not path:
                self._refresh_state()
                return
        else:
            settings.set("output_dir", "")
        settings.save()
        if self.controller and hasattr(self.controller, "refresh_settings"):
            self.controller.refresh_settings()
        self.close()

    def _clear_cache(self) -> None:
        from ..core.paths import cache_dir
        import shutil

        try:
            shutil.rmtree(cache_dir(), ignore_errors=True)
            cache_dir().mkdir(parents=True, exist_ok=True)
            self.controller.notify("缓存已清理。")
        except Exception as exc:  # noqa: BLE001
            messagebox.showerror(APP_NAME, f"清理失败：{exc}", parent=self)


# --- about ------------------------------------------------------------------


class AboutDialog(BasePanel):
    def __init__(self, parent, controller):
        super().__init__(parent, "关于", width=620, height=560)
        ctk.CTkLabel(self, text=f"🎵 {APP_NAME}", font=font(24, "bold"), text_color=theme.TEXT).pack(anchor="w", padx=24, pady=(22, 2))
        ctk.CTkLabel(self, text=f"版本 {__version__}  ·  给音乐老师的无脑小工具箱", font=font(13),
                     text_color=theme.TEXT_MUTED).pack(anchor="w", padx=26, pady=(0, 12))

        info_box = ctk.CTkFrame(self, fg_color=theme.PANEL, corner_radius=12)
        info_box.pack(fill="x", padx=24, pady=6)
        ffmpeg_line = ffmpeg.ffmpeg_version() or "（未检测到）"
        lines = [
            ("音视频组件", ffmpeg_line[:80]),
            ("人声分离", "MDX-Net（UVR_MDXNET_9482）"),
            ("降噪模型", "RNNoise (cb.rnnn)"),
            ("版本文件", str(resource_path())),
        ]
        for title, value in lines:
            row = ctk.CTkFrame(info_box, fg_color="transparent")
            row.pack(fill="x", padx=14, pady=5)
            ctk.CTkLabel(row, text=title, font=font(12), width=100, anchor="w",
                         text_color=theme.TEXT_MUTED).pack(side="left")
            ctk.CTkLabel(row, text=value, font=font(12), anchor="w", text_color=theme.TEXT,
                         wraplength=420, justify="left").pack(side="left", fill="x", expand=True)

        ctk.CTkLabel(
            self,
            text=(
                "使用说明\n"
                "· 把音频、视频或歌词文件拖到相应卡片上即可。\n"
                "· 需要选时间或调顺序的功能会弹出面板，选好再点「开始处理」。\n"
                "· 处理结果不会覆盖原文件，默认放在原文件旁边。\n"
                "· 只有下载功能需要联网。\n"
            ),
            font=font(13), justify="left", text_color=theme.TEXT, anchor="w",
        ).pack(fill="x", padx=26, pady=(12, 4))

        ctk.CTkLabel(
            self,
            text=(
                "声明：本软件仅供个人教学与学习使用。下载功能只处理可公开播放的免费内容，"
                "不包含账号登录、付费/会员内容或任何 DRM 绕过；请只处理你有权使用的内容。"
                "内置 FFmpeg 遵循 GPL 许可，人声分离模型来自 sherpa-onnx / UVR 公开模型。"
            ),
            font=font(11), justify="left", text_color=theme.TEXT_MUTED, wraplength=560,
        ).pack(fill="x", padx=26, pady=(4, 8))

        footer = ctk.CTkFrame(self, fg_color="transparent")
        footer.pack(fill="x", padx=24, pady=(6, 16), side="bottom")
        ctk.CTkButton(footer, text="打开日志文件夹", height=36, font=font(12), fg_color=theme.PANEL_SOFT,
                      text_color=theme.TEXT, hover_color=theme.BORDER,
                      command=lambda: preview.open_folder(log_dir())).pack(side="left")
        ctk.CTkButton(footer, text="检查新版", height=36, font=font(12), fg_color=theme.PANEL_SOFT,
                      text_color=theme.ACCENT, hover_color=theme.BORDER,
                      command=lambda: preview.open_url(RELEASES_URL)).pack(side="left", padx=8)
        ctk.CTkButton(footer, text="关闭", width=100, height=38, font=font(13), fg_color=theme.ACCENT,
                      hover_color=theme.ACCENT_HOVER, text_color="#FFFFFF", command=self.close).pack(side="right")
        self.after(50, self.show)


# --- choose operation for dropped files ------------------------------------


class ChooseOpDialog(BasePanel):
    def __init__(self, parent, controller, files: list[Path], kinds: set[str]):
        super().__init__(parent, "选择要做什么", width=720, height=620)
        self.files = files
        parts = sorted({p.name for p in files})[:3]
        more = f" 等 {len(files)} 个" if len(files) > 3 else ""
        ctk.CTkLabel(self, text=f"📁 {len(files)} 个文件：{'、'.join(parts)}{more}", font=font(14, "bold"),
                     text_color=theme.TEXT, wraplength=660, justify="left").pack(anchor="w", padx=24, pady=(18, 2))
        ctk.CTkLabel(self, text="这份文件可以这样处理，点一个就开始：", font=font(12),
                     text_color=theme.TEXT_MUTED).pack(anchor="w", padx=26, pady=(0, 8))
        body = ctk.CTkScrollableFrame(self, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=16, pady=(0, 14))
        for op in registry():
            if op.query_only:
                continue
            if not (op.accepts_kinds() & kinds):
                continue
            if len(files) < op.min_files:
                continue
            row = ctk.CTkFrame(body, fg_color=theme.PANEL, corner_radius=10)
            row.pack(fill="x", pady=4, padx=6)
            ctk.CTkLabel(row, text=f"{op.icon}  {op.title}", font=font(15, "bold"),
                         text_color=theme.TEXT, width=220, anchor="w").pack(side="left", padx=12, pady=8)
            ctk.CTkLabel(row, text=op.subtitle, font=font(12), text_color=theme.TEXT_MUTED,
                         anchor="w").pack(side="left", fill="x", expand=True)
            ctk.CTkButton(row, text="选这个", width=80, height=32, font=font(12),
                          fg_color=theme.ACCENT, hover_color=theme.ACCENT_HOVER, text_color="#FFFFFF",
                          command=lambda o=op: self._choose(o)).pack(side="right", padx=10)
        self.after(50, self.show)

    def _choose(self, op: Op) -> None:
        files = list(self.files)
        self.close()
        self.controller.start_op(op, files)
