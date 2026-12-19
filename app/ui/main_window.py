"""Main window: category sidebar, draggable operation cards, queue drawer."""

from __future__ import annotations

import os
import sys
import threading
import time
import tkinter as tk
import traceback
from pathlib import Path
from typing import Callable

import customtkinter as ctk
from tkinter import filedialog, messagebox

from .. import APP_NAME, __version__
from ..core import preview
from ..core.naming import natural_key
from ..core.operations.registry import Op, ops_by_category, registry
from ..core.paths import default_output_dir
from ..core.probe import IMAGE_EXTENSIONS, MEDIA_EXTENSIONS, classify, inspect
from ..core.settings import settings
from ..core.tasks import STATUS_DONE, STATUS_FAILED, STATUS_LABELS, Task, TaskQueue
from ..log import get_logger
from . import dragdrop, theme
from .panels import (
    AboutDialog,
    AssemblePanel,
    ChooseOpDialog,
    DownloadPanel,
    RunPanel,
    SettingsDialog,
    _fmt_time,
)
from .theme import font

log = get_logger("app.ui.main")

SUPPORTED_DROP_SUFFIXES = {
    ".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".oga", ".opus", ".wma", ".ape",
    ".aiff", ".aif", ".amr", ".m4b", ".mka", ".wv",
    ".mp4", ".mkv", ".mov", ".avi", ".wmv", ".flv", ".webm", ".m4v", ".mpg", ".mpeg",
    ".3gp", ".ts", ".mts", ".m2ts", ".rmvb", ".vob", ".ogv", ".f4v",
    ".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff",
    ".lrc", ".krc", ".txt",
}


class DropCard(ctk.CTkFrame):
    """A large clickable/droppable card representing one operation."""

    def __init__(self, parent, op: Op, app: "MainWindow", color: str):
        super().__init__(parent, fg_color=theme.PANEL, corner_radius=16, border_width=1,
                         border_color=theme.BORDER, height=126)
        self.op = op
        self.app = app
        self.color = color
        self._highlighted = False
        self.grid_propagate(False)
        self.pack_propagate(False)

        top = ctk.CTkFrame(self, fg_color="transparent")
        top.pack(fill="x", padx=14, pady=(12, 0))
        icon_box = ctk.CTkLabel(top, text=op.icon, font=font(26), width=44, height=44,
                                fg_color=theme.PANEL_SOFT, corner_radius=10, text_color=color)
        icon_box.pack(side="left")
        ctk.CTkLabel(top, text=op.title, font=font(16, "bold"), text_color=theme.TEXT,
                     anchor="w").pack(side="left", padx=(10, 0))
        self._badge = ctk.CTkLabel(top, text="", font=font(11), text_color=theme.TEXT_MUTED)
        self._badge.pack(side="right")

        ctk.CTkLabel(self, text=op.subtitle, font=font(12), text_color=theme.TEXT_MUTED,
                     justify="left", wraplength=230, anchor="w").pack(
            fill="x", padx=16, pady=(8, 0))

        self._bind_recursive(self)

    def _bind_recursive(self, widget) -> None:
        try:
            widget.bind("<Button-1>", lambda e, o=self.op: self.app.on_card_click(o), add="+")
            widget.configure(cursor="hand2")
            widget.bind("<Enter>", lambda e: self._set_hover(True), add="+")
            widget.bind("<Leave>", lambda e: self._set_hover(False), add="+")
        except Exception:
            pass
        for child in widget.winfo_children():
            self._bind_recursive(child)

    def _set_hover(self, on: bool) -> None:
        if self._highlighted:
            return
        self.configure(border_color=theme.ACCENT if on else theme.BORDER,
                       fg_color=theme.PANEL if not on else "#FAFBFF")

    def set_highlight(self, on: bool) -> None:
        self._highlighted = on
        self.configure(
            border_color=self.color if on else theme.BORDER,
            border_width=2 if on else 1,
            fg_color=theme.DROP_HIGHLIGHT if on else theme.PANEL,
        )

    def set_badge(self, text: str) -> None:
        self._badge.configure(text=text)


class QueueRow(ctk.CTkFrame):
    def __init__(self, parent, task: Task, app: "MainWindow"):
        super().__init__(parent, fg_color=theme.PANEL, corner_radius=10)
        self.task = task
        self.app = app
        self._closed = False

        left = ctk.CTkFrame(self, fg_color="transparent")
        left.pack(side="left", fill="x", expand=True, padx=12, pady=8)
        try:
            op = registry_for(task.op_id)
            title = f"{op.icon} {op.title}"
        except Exception:
            title = task.title
        self._title = ctk.CTkLabel(left, text=title, font=font(13, "bold"), text_color=theme.TEXT, anchor="w")
        self._title.pack(anchor="w")
        self._sub = ctk.CTkLabel(left, text=self._describe(), font=font(11), text_color=theme.TEXT_MUTED,
                                 anchor="w", wraplength=520, justify="left")
        self._sub.pack(anchor="w")
        self._bar = ctk.CTkProgressBar(left, height=6, progress_color=theme.ACCENT, fg_color=theme.PANEL_SOFT)
        self._bar.set(0)
        self._bar.pack(fill="x", pady=(5, 0))

        right = ctk.CTkFrame(self, fg_color="transparent")
        right.pack(side="right", padx=10, pady=8)
        self._status = ctk.CTkLabel(right, text=STATUS_LABELS.get(task.status, ""), font=font(12),
                                    text_color=theme.TEXT_MUTED, width=64)
        self._status.pack(side="top")
        self._actions = ctk.CTkFrame(right, fg_color="transparent")
        self._actions.pack(side="top", pady=(4, 0))
        self._cancel_btn = ctk.CTkButton(self._actions, text="取消", width=56, height=26, font=font(11),
                                         fg_color=theme.PANEL_SOFT, text_color=theme.TEXT,
                                         hover_color=theme.BORDER, command=self._cancel)
        self._cancel_btn.pack(side="left")
        self._open_btn = ctk.CTkButton(self._actions, text="打开位置", width=72, height=26, font=font(11),
                                       fg_color=theme.ACCENT_SOFT, text_color=theme.ACCENT,
                                       hover_color=theme.BORDER, command=self._open)
        self._open_btn.pack(side="left", padx=(4, 0))
        self._open_btn.pack_forget()
        self._retry_btn = ctk.CTkButton(self._actions, text="重试", width=56, height=26, font=font(11),
                                        fg_color=theme.PANEL_SOFT, text_color=theme.TEXT,
                                        hover_color=theme.BORDER, command=self._retry)
        self._retry_btn.pack_forget()
        self._preview_btn = ctk.CTkButton(right, text="▶ 试听", width=72, height=24, font=font(11),
                                          fg_color=theme.PANEL_SOFT, text_color=theme.ACCENT,
                                          hover_color=theme.BORDER, command=self._preview)
        self._preview_btn.pack(side="top", pady=(4, 0))
        self._preview_btn.pack_forget()
        self.update_view()

    def _describe(self) -> str:
        names = "、".join(p.name for p in self.task.files[:2])
        more = f" 等 {len(self.task.files)} 个文件" if len(self.task.files) > 2 else ""
        return f"{names}{more}" if names else self.task.title

    def _cancel(self) -> None:
        self.task.request_cancel()
        self._status.configure(text="正在取消…")

    def _open(self) -> None:
        if self.task.outputs:
            preview.reveal_in_folder(self.task.outputs[0])
        elif self.task.files:
            preview.open_folder(self.task.files[0].parent)
        else:
            preview.open_folder(default_output_dir())

    def _preview(self) -> None:
        if self.task.outputs:
            target = self.task.outputs[0]
            if classify(target) in ("audio", "video"):
                preview.play_preview(target)
            else:
                preview.open_file_with_default(target)

    def _retry(self) -> None:
        if self.task.status == STATUS_FAILED and hasattr(self.app, "retry_task"):
            self.app.retry_task(self.task)

    def update_view(self) -> None:
        if self._closed:
            return
        task = self.task
        label = STATUS_LABELS.get(task.status, task.status)
        msg = task.error if task.status == STATUS_FAILED else (task.message or "")
        if task.status == STATUS_DONE and not msg:
            msg = self.task.extra.get("summary", "") or ""
        self._status.configure(text=label, text_color={
            STATUS_DONE: theme.OK, STATUS_FAILED: theme.ERROR, "running": theme.ACCENT,
            "cancelled": theme.TEXT_MUTED, "waiting": theme.TEXT_MUTED,
        }.get(task.status, theme.TEXT_MUTED))
        if task.status == "running":
            frac = task.progress if task.progress is not None else 0
            self._bar.set(frac)
            self._cancel_btn.pack(side="left")
        elif task.status == "waiting":
            self._bar.set(0)
            self._cancel_btn.pack(side="left")
        else:
            if task.status == STATUS_DONE:
                self._bar.set(1.0)
                self._bar.configure(progress_color=theme.OK)
            elif task.status == STATUS_FAILED:
                self._bar.configure(progress_color=theme.ERROR)
            self._cancel_btn.pack_forget()
        if task.status == STATUS_DONE and task.outputs:
            self._open_btn.pack(side="left", padx=(4, 0))
            self._preview_btn.pack(side="top", pady=(4, 0))
        else:
            self._open_btn.pack_forget()
            self._preview_btn.pack_forget()
        if task.status == STATUS_FAILED:
            self._retry_btn.pack(side="left", padx=(4, 0))
        else:
            self._retry_btn.pack_forget()
        if msg:
            self._sub.configure(text=msg, text_color=theme.ERROR if task.status == STATUS_FAILED else theme.TEXT_MUTED)
        else:
            self._sub.configure(text=self._describe(), text_color=theme.TEXT_MUTED)


def registry_for(op_id: str):
    from ..core.operations.registry import get_op

    return get_op(op_id)


class MainWindow(ctk.CTk):
    def __init__(self):
        super().__init__()
        theme.apply_theme()
        self.title(f"{APP_NAME} {__version__}")
        self.geometry("1180x780")
        self.minsize(980, 660)
        self.configure(fg_color=theme.BG)
        self._set_icon()

        dragdrop.enable_dnd(self)

        self._op_cards: dict[str, DropCard] = {}
        self._queue_rows: dict[int, QueueRow] = {}
        self._category = "all"
        self._drop_hover: DropCard | None = None
        self._last_dir = str(Path.home())
        self._pending_retry: dict[int, Task] = {}
        self._refresh_job: str | None = None
        self._closed = False

        self._build_layout()
        self._queue = TaskQueue(runner=self._run_task, on_change=self._on_task_change)
        self._build_queue_panel()
        self._select_category("all")
        self._start_drop_listener()
        self._show_welcome()

        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.bind("<Control-o>", lambda e: self._pick_and_route())
        self.after(300, self._post_startup)

    # ------------------------------------------------------------------ UI
    def _set_icon(self) -> None:
        try:
            from ..core.paths import resource_path

            icon = resource_path("icon.ico") if os.name == "nt" else resource_path("icon.png")
            if icon.is_file():
                from PIL import Image

                img = Image.open(icon)
                self._icon = ctk.CTkImage(light_image=img, size=(64, 64)) if hasattr(ctk, "CTkImage") else None
                if os.name == "nt":
                    self.iconbitmap(str(icon))
        except Exception:
            pass

    def _build_layout(self) -> None:
        # Header
        header = ctk.CTkFrame(self, fg_color=theme.PANEL, height=64, corner_radius=0)
        header.pack(fill="x", side="top")
        header.pack_propagate(False)
        ctk.CTkLabel(header, text="🎵", font=font(24)).pack(side="left", padx=(20, 4))
        ctk.CTkLabel(header, text=APP_NAME, font=font(19, "bold"), text_color=theme.TEXT).pack(side="left")
        ctk.CTkLabel(header, text="把文件拖到卡片上，一键搞定", font=font(12),
                     text_color=theme.TEXT_MUTED).pack(side="left", padx=14)

        ctk.CTkButton(header, text="⚙ 设置", width=84, height=34, font=font(12),
                      fg_color=theme.PANEL_SOFT, text_color=theme.TEXT, hover_color=theme.BORDER,
                      command=self._open_settings).pack(side="right", padx=(6, 16), pady=12)
        ctk.CTkButton(header, text="ⓘ 关于", width=84, height=34, font=font(12),
                      fg_color=theme.PANEL_SOFT, text_color=theme.TEXT, hover_color=theme.BORDER,
                      command=self._open_about).pack(side="right", padx=6, pady=12)
        ctk.CTkButton(header, text="📂 选择文件", width=104, height=34, font=font(12),
                      fg_color=theme.ACCENT, text_color="#FFFFFF", hover_color=theme.ACCENT_HOVER,
                      command=self._pick_and_route).pack(side="right", padx=6, pady=12)

        main = ctk.CTkFrame(self, fg_color="transparent")
        main.pack(fill="both", expand=True, side="top")

        # Sidebar
        sidebar = ctk.CTkFrame(main, fg_color=theme.PANEL, width=190, corner_radius=0)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        ctk.CTkLabel(sidebar, text="功 能", font=font(12, "bold"), text_color=theme.TEXT_MUTED).pack(anchor="w", padx=22, pady=(20, 8))

        self._nav_buttons: dict[str, ctk.CTkButton] = {}
        cats = [("all", "🏠 全部功能")] + [(key, f"{icon} {label}") for key, label, icon in _category_items()]
        for key, label in cats:
            btn = ctk.CTkButton(sidebar, text=label, anchor="w", height=40, corner_radius=10,
                                font=font(14), fg_color="transparent", text_color=theme.TEXT,
                                hover_color=theme.PANEL_SOFT,
                                command=lambda k=key: self._select_category(k))
            btn.pack(fill="x", padx=12, pady=3)
            self._nav_buttons[key] = btn

        ctk.CTkFrame(sidebar, fg_color="transparent", height=1).pack(expand=True)
        tip = ctk.CTkLabel(
            sidebar,
            text="小提示\n\n拖不动？\n也可以直接点卡片，\n或点右上角「选择文件」。",
            font=font(11), text_color=theme.TEXT_MUTED, justify="left", anchor="w",
        )
        tip.pack(anchor="w", padx=20, pady=(0, 16))

        # Center: cards + queue
        center = ctk.CTkFrame(main, fg_color="transparent")
        center.pack(side="left", fill="both", expand=True)

        self._cards_area = ctk.CTkScrollableFrame(center, fg_color="transparent")
        self._cards_area.pack(fill="both", expand=True, padx=(16, 8), pady=(14, 0))
        for col in range(3):
            self._cards_area.grid_columnconfigure(col, weight=1, uniform="cards")

        self._queue_area = ctk.CTkFrame(center, fg_color=theme.PANEL, corner_radius=14, height=170)
        self._queue_area.pack(fill="x", padx=(16, 8), pady=(8, 12))
        self._queue_area.pack_propagate(False)

    def _build_queue_panel(self) -> None:
        bar = ctk.CTkFrame(self._queue_area, fg_color="transparent")
        bar.pack(fill="x", padx=14, pady=(10, 4))
        ctk.CTkLabel(bar, text="处理队列", font=font(14, "bold"), text_color=theme.TEXT).pack(side="left")
        self._queue_summary = ctk.CTkLabel(bar, text="还没有任务", font=font(12), text_color=theme.TEXT_MUTED)
        self._queue_summary.pack(side="left", padx=12)
        ctk.CTkButton(bar, text="清空已完成", width=92, height=28, font=font(11),
                      fg_color=theme.PANEL_SOFT, text_color=theme.TEXT, hover_color=theme.BORDER,
                      command=self._clear_finished).pack(side="right", padx=(6, 0))
        ctk.CTkButton(bar, text="打开输出文件夹", width=110, height=28, font=font(11),
                      fg_color=theme.PANEL_SOFT, text_color=theme.ACCENT, hover_color=theme.BORDER,
                      command=lambda: preview.open_folder(default_output_dir())).pack(side="right")

        self._queue_list = ctk.CTkScrollableFrame(self._queue_area, fg_color="transparent")
        self._queue_list.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        self._queue_empty = ctk.CTkLabel(
            self._queue_list, text="把文件拖到上面的卡片上，处理进度会显示在这里。",
            font=font(12), text_color=theme.TEXT_MUTED,
        )
        self._queue_empty.pack(pady=30)

    def _show_welcome(self) -> None:
        # Toast-like guidance at the bottom of the cards area is unnecessary;
        # the window title + sidebar tips are enough. Kept as a hook for future use.
        pass

    def _post_startup(self) -> None:
        # Handle files passed on the command line / "open with".
        args = [a for a in sys.argv[1:] if not a.startswith("-")]
        paths = [Path(a) for a in args if Path(a).exists()]
        if paths:
            self._route_files(paths)
        if not dragdrop.DND_AVAILABLE:
            self._queue_summary.configure(text="当前系统不支持拖拽，请用「选择文件」")

    # ------------------------------------------------------------ category UI
    def _select_category(self, key: str) -> None:
        self._category = key
        color_map = theme.CATEGORY_COLORS
        for k, btn in self._nav_buttons.items():
            if k == key:
                btn.configure(fg_color=theme.ACCENT_SOFT, text_color=theme.ACCENT, font=font(14, "bold"))
            else:
                btn.configure(fg_color="transparent", text_color=theme.TEXT, font=font(14))
        for child in self._cards_area.winfo_children():
            child.destroy()
        self._op_cards.clear()

        ops: list[tuple[Op, str]] = []
        for cat_label, cat_ops in ops_by_category():
            if key != "all" and _category_key(cat_label) != key:
                continue
            for op in cat_ops:
                ops.append((op, color_map.get(_category_key(cat_label), theme.ACCENT)))
        if key == "all":
            ctk.CTkLabel(self._cards_area, text="常用", font=font(15, "bold"), text_color=theme.TEXT).grid(
                row=0, column=0, sticky="w", padx=6, pady=(4, 6), columnspan=3)
            row_start = 1
        else:
            row_start = 0

        col = 0
        row = row_start
        for op, color in ops:
            card = DropCard(self._cards_area, op, self, color)
            card.grid(row=row, column=col, sticky="nsew", padx=6, pady=6)
            self._op_cards[op.id] = card
            col += 1
            if col == 3:
                col = 0
                row += 1
        if not ops:
            ctk.CTkLabel(self._cards_area, text="这个分类下暂时没有功能。", font=font(13),
                         text_color=theme.TEXT_MUTED).grid(row=0, column=0)

    # ------------------------------------------------------------ actions
    def on_card_click(self, op: Op) -> None:
        self.start_op(op, [])

    def start_op(self, op: Op, files: list[Path]) -> None:
        if op.panel == "download":
            panel = DownloadPanel(self, self, op)
            panel.focus()
            return
        if op.panel in ("concat", "photos"):
            if files and not all(classify(f) in op.accepts for f in files):
                # Filter to accepted kinds; audio for concat must be audio-only.
                files = [f for f in files if classify(f) in op.accepts]
            if op.panel == "photos":
                audios = [f for f in files if classify(f) == "audio"]
                images = [f for f in files if classify(f) == "image"]
                files = audios + images
            if not files and not op.query_only:
                files = self._pick_files_for(op)
                if not files:
                    return
            panel = AssemblePanel(self, self, op, files)
            panel.focus()
            return
        if not files:
            files = self._pick_files_for(op)
            if not files:
                return
        if op.mode == "panel" or op.params:
            panel = RunPanel(self, self, op, files)
            panel.focus()
            return
        self.submit_task(op.id, files, {})

    def _pick_files_for(self, op: Op) -> list[Path]:
        if op.accepts == ("lyric",):
            types = [("歌词文件", "*.lrc *.krc *.txt"), ("所有文件", "*.*")]
        elif op.accepts == ("image", "audio"):
            types = [("照片和音频", "*.png *.jpg *.jpeg *.bmp *.webp *.mp3 *.wav *.flac *.m4a *.mp4"), ("所有文件", "*.*")]
        elif op.accepts == ("video",):
            types = [("视频文件", "*.mp4 *.mkv *.mov *.avi *.wmv *.flv *.webm *.m4v *.ts"), ("所有文件", "*.*")]
        else:
            types = [("音频/视频", "*.mp3 *.wav *.flac *.m4a *.aac *.ogg *.mp4 *.mkv *.mov *.flv *.wma"), ("所有文件", "*.*")]
        paths = filedialog.askopenfilenames(parent=self, title="选择文件", initialdir=self._last_dir, filetypes=types)
        result = [Path(p) for p in paths]
        if result:
            self._last_dir = str(result[0].parent)
        return result

    def _pick_and_route(self) -> None:
        paths = filedialog.askopenfilenames(
            parent=self, title="选择音频、视频、照片或歌词文件", initialdir=self._last_dir,
            filetypes=[("支持的文件", "*.mp3 *.wav *.flac *.m4a *.mp4 *.mkv *.mov *.png *.jpg *.lrc *.txt"),
                       ("所有文件", "*.*")],
        )
        if paths:
            files = [Path(p) for p in paths]
            self._last_dir = str(files[0].parent)
            self._route_files(files)

    def _open_settings(self):
        dialog = SettingsDialog(self, self)
        dialog.focus()

    def _open_about(self):
        dialog = AboutDialog(self, self)
        dialog.focus()

    def notify(self, text: str) -> None:
        self._queue_summary.configure(text=text)

    def refresh_settings(self) -> None:
        pass

    # ------------------------------------------------------------ task queue
    def _run_task(self, task: Task) -> list[Path]:
        from ..core.operations.dispatch import run_task

        return run_task(task)

    def submit_task(self, op_id: str, files: list[Path], params: dict, extra: dict | None = None) -> Task:
        from ..core.operations.registry import get_op

        op = get_op(op_id)
        task = self._queue.submit(op_id, op.title, files, params, extra)
        self._add_row(task)
        self.notify(f"已加入队列：{op.title}")
        return task

    def _add_row(self, task: Task) -> None:
        empty = getattr(self, "_queue_empty", None)
        if empty is not None:
            try:
                empty.pack_forget()
            except Exception:
                pass
        row = QueueRow(self._queue_list, task, self)
        row.pack(fill="x", pady=3, padx=4)
        self._queue_rows[task.id] = row

    def _on_task_change(self, task: Task) -> None:
        if self._closed:
            return
        try:
            self.after(0, lambda: self._apply_task_change(task))
        except Exception:
            pass

    def _apply_task_change(self, task: Task) -> None:
        if self._closed:
            return
        row = self._queue_rows.get(task.id)
        if row is None:
            self._add_row(task)
            row = self._queue_rows.get(task.id)
        if row is not None:
            row.update_view()
        active = self._queue.active_count()
        done = sum(1 for t in self._queue.tasks() if t.status == STATUS_DONE)
        failed = sum(1 for t in self._queue.tasks() if t.status == STATUS_FAILED)
        if task.status == STATUS_DONE:
            self._notify_done(task)
        elif task.status == STATUS_FAILED:
            self._queue_summary.configure(text=f"有任务失败：{task.error[:60]}")
        else:
            self._queue_summary.configure(text=f"进行中 {active} 个，已完成 {done} 个" + (f"，失败 {failed} 个" if failed else ""))

    def _notify_done(self, task: Task) -> None:
        try:
            if os.name == "nt":
                self.bell()
        except Exception:
            pass
        summary = task.extra.get("summary") or ""
        if task.op_id == "bpm":
            self._queue_summary.configure(text=summary or "测速完成")
        else:
            first = task.outputs[0].name if task.outputs else ""
            self._queue_summary.configure(text=f"完成：{first}" + (f"（{summary}）" if summary else ""))
        try:
            if self._queue_list.winfo_exists():
                self._queue_list._parent_canvas.yview_moveto(1.0)
        except Exception:
            pass

    def _clear_finished(self) -> None:
        self._queue.clear_finished()
        for task in list(self._queue_rows):
            row = self._queue_rows.get(task)
            t = next((x for x in self._queue.tasks() if x.id == task), None)
            if t is None and row is not None:
                row.destroy()
                del self._queue_rows[task]
        self.notify("已清空已完成的任务")

    def retry_task(self, task: Task) -> None:
        self.submit_task(task.op_id, task.files, task.params, {k: v for k, v in task.extra.items() if k in ("songs", "mvs")})

    # ------------------------------------------------------------ drag & drop
    def _start_drop_listener(self) -> None:
        if not dragdrop.DND_AVAILABLE:
            return

        def bind(widget):
            try:
                widget.drop_target_register("DND_Files")
                widget.dnd_bind("<<DropEnter>>", self._on_drag_enter)
                widget.dnd_bind("<<DropPosition>>", self._on_drag_move)
                widget.dnd_bind("<<DropLeave>>", self._on_drag_leave)
                widget.dnd_bind("<<Drop>>", self._on_drop)
            except Exception:
                pass
            for child in widget.winfo_children():
                bind(child)

        bind(self)
        self.after(2000, lambda: self._bind_new_widgets())

    def _bind_new_widgets(self) -> None:
        if self._closed or not dragdrop.DND_AVAILABLE:
            return

        def bind(widget):
            if getattr(widget, "_dnd_bound", False):
                return
            try:
                widget.drop_target_register("DND_Files")
                widget.dnd_bind("<<DropEnter>>", self._on_drag_enter)
                widget.dnd_bind("<<DropPosition>>", self._on_drag_move)
                widget.dnd_bind("<<DropLeave>>", self._on_drag_leave)
                widget.dnd_bind("<<Drop>>", self._on_drop)
                widget._dnd_bound = True
            except Exception:
                pass
            for child in widget.winfo_children():
                bind(child)

        bind(self)
        if not self._closed:
            self.after(2000, self._bind_new_widgets)

    def _card_under(self, x_root: int, y_root: int) -> DropCard | None:
        try:
            widget = self.winfo_containing(x_root, y_root)
        except Exception:
            widget = None
        while widget is not None:
            if isinstance(widget, DropCard):
                return widget
            widget = getattr(widget, "master", None)
        return None

    def _clear_hover(self) -> None:
        if self._drop_hover is not None:
            self._drop_hover.set_highlight(False)
            self._drop_hover = None

    def _on_drag_enter(self, event):
        try:
            return event.action
        except Exception:
            return "copy"

    def _on_drag_move(self, event):
        try:
            card = self._card_under(int(event.x_root), int(event.y_root))
            if card is not self._drop_hover:
                self._clear_hover()
                if card is not None:
                    card.set_highlight(True)
                    self._drop_hover = card
            return event.action
        except Exception:
            return "copy"

    def _on_drag_leave(self, event):
        self._clear_hover()
        try:
            return event.action
        except Exception:
            return "copy"

    def _on_drop(self, event):
        paths = dragdrop.parse_drop_data(getattr(event, "data", ""))
        try:
            x_root = int(event.x_root)
            y_root = int(event.y_root)
        except Exception:
            x_root = y_root = 0
        self._clear_hover()
        self._route_files(paths, x_root, y_root)
        try:
            return event.action
        except Exception:
            return "copy"

    # ------------------------------------------------------------ routing
    def _expand_folders(self, paths: list[Path]) -> list[Path]:
        result: list[Path] = []
        for p in paths:
            if p.is_dir():
                try:
                    children = [c for c in sorted(p.iterdir(), key=lambda q: natural_key(q.name))
                                if c.is_file() and c.suffix.lower() in SUPPORTED_DROP_SUFFIXES]
                    result.extend(children)
                except OSError:
                    pass
            elif p.is_file():
                result.append(p)
        return result

    def _route_files(self, paths: list[Path], x_root: int = 0, y_root: int = 0) -> None:
        paths = self._expand_folders(paths)
        if not paths:
            self.notify("没有找到支持的文件（音频、视频、图片或歌词）")
            return
        kinds: set[str] = set()
        for p in paths:
            try:
                kinds.add(classify(p))
            except Exception:
                kinds.add("unknown")
        filtered = [p for p in paths if p.suffix.lower() in SUPPORTED_DROP_SUFFIXES or classify(p) != "unknown"]
        ignored = len(paths) - len(filtered)
        if not filtered:
            self.notify("这些文件暂时不支持处理。")
            return
        paths = filtered
        kinds = set()
        for p in paths:
            try:
                kinds.add(classify(p))
            except Exception:
                kinds.add("unknown")

        card = self._card_under(x_root, y_root) if (x_root or y_root) else None
        if card is not None:
            op = card.op
            if op.query_only:
                self.start_op(op, paths)
                return
            if not (op.accepts_kinds() & kinds):
                self._show_choose(paths, kinds)
                return
            if len(paths) < op.min_files:
                self._show_choose(paths, kinds)
                return
            accepted = [p for p in paths if _kind_of(p) in op.accepts]
            if not accepted:
                self._show_choose(paths, kinds)
                return
            self.start_op(op, accepted)
            if ignored:
                self.notify(f"已忽略 {ignored} 个不支持的文件")
            return
        self._show_choose(paths, kinds)

    def _show_choose(self, paths: list[Path], kinds: set[str]) -> None:
        dialog = ChooseOpDialog(self, self, paths, kinds)
        dialog.focus()

    # ------------------------------------------------------------ shutdown
    def _on_close(self) -> None:
        self._closed = True
        preview.stop_preview()
        try:
            self._queue.close(wait=1.5)
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass


def _kind_of(path: Path) -> str:
    try:
        return classify(path)
    except Exception:
        return "unknown"


def _category_key(label: str) -> str:
    for key, name in (("basic", "常用"), ("video", "视频 / 课件"), ("proc", "声音处理"), ("get", "下载 / 歌词")):
        if name == label:
            return key
    return "basic"


def _category_items():
    return [
        ("basic", "常用", "⭐"),
        ("video", "视频 / 课件", "🎬"),
        ("proc", "声音处理", "🎚️"),
        ("get", "下载 / 歌词", "⬇️"),
    ]
