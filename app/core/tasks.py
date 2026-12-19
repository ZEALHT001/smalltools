"""Task model and sequential background worker queue."""

from __future__ import annotations

import itertools
import threading
import time
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

STATUS_WAITING = "waiting"
STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_FAILED = "failed"
STATUS_CANCELLED = "cancelled"

STATUS_LABELS = {
    STATUS_WAITING: "等待中",
    STATUS_RUNNING: "处理中",
    STATUS_DONE: "完成",
    STATUS_FAILED: "失败",
    STATUS_CANCELLED: "已取消",
}


class UserError(Exception):
    """An error with a friendly message meant for the user."""


@dataclass
class Task:
    id: int
    op_id: str
    title: str
    files: list[Path]
    params: dict = field(default_factory=dict)
    status: str = STATUS_WAITING
    progress: float | None = None
    message: str = ""
    error: str = ""
    detail: str = ""
    outputs: list[Path] = field(default_factory=list)
    created: float = field(default_factory=time.time)
    finished: float | None = None
    cancel_event: threading.Event = field(default_factory=threading.Event)
    extra: dict = field(default_factory=dict)

    def request_cancel(self) -> None:
        self.cancel_event.set()

    def add_output(self, path: Path) -> None:
        if path not in self.outputs:
            self.outputs.append(path)

    @property
    def is_active(self) -> bool:
        return self.status in (STATUS_WAITING, STATUS_RUNNING)


class TaskQueue:
    """Runs tasks one at a time on a single daemon worker thread.

    The ``on_change`` callback can be called from the worker thread; the UI
    marshals it to the main thread itself.
    """

    def __init__(self, runner: Callable[[Task], list[Path]], on_change: Callable[[Task], None] | None = None):
        self._runner = runner
        self._on_change = on_change
        self._tasks: list[Task] = []
        self._ids = itertools.count(1)
        self._cond = threading.Condition()
        self._closed = False
        self._worker = threading.Thread(target=self._loop, name="music-toolbox-worker", daemon=True)
        self._worker.start()

    # -- public API --------------------------------------------------------
    def submit(self, op_id: str, title: str, files: list[Path], params: dict | None = None, extra: dict | None = None) -> Task:
        task = Task(
            id=next(self._ids),
            op_id=op_id,
            title=title,
            files=[Path(f) for f in files],
            params=dict(params or {}),
            extra=dict(extra or {}),
        )
        with self._cond:
            self._tasks.append(task)
            self._cond.notify_all()
        self._notify(task)
        return task

    def tasks(self) -> list[Task]:
        with self._cond:
            return list(self._tasks)

    def active_count(self) -> int:
        with self._cond:
            return sum(1 for t in self._tasks if t.is_active)

    def pending_for(self, op_id: str) -> int:
        with self._cond:
            return sum(1 for t in self._tasks if t.op_id == op_id and t.status in (STATUS_WAITING, STATUS_RUNNING))

    def clear_finished(self) -> None:
        with self._cond:
            self._tasks = [t for t in self._tasks if t.is_active]

    def cancel_all(self) -> None:
        for task in self.tasks():
            if task.is_active:
                task.request_cancel()

    def close(self, wait: float = 2.0) -> None:
        with self._cond:
            self._closed = True
            self._cond.notify_all()
        self.cancel_all()
        self._worker.join(timeout=wait)

    # -- internals ---------------------------------------------------------
    def _notify(self, task: Task) -> None:
        if self._on_change:
            try:
                self._on_change(task)
            except Exception:
                traceback.print_exc()

    def _loop(self) -> None:
        while True:
            with self._cond:
                while True:
                    if self._closed and not any(t.is_active for t in self._tasks):
                        return
                    pending = [t for t in self._tasks if t.status == STATUS_WAITING]
                    if pending:
                        task = pending[0]
                        break
                    if self._closed:
                        return
                    self._cond.wait(timeout=0.3)
            self._run(task)

    def _run(self, task: Task) -> None:
        if task.cancel_event.is_set():
            task.status = STATUS_CANCELLED
            task.message = "已取消"
            task.finished = time.time()
            self._notify(task)
            return
        task.status = STATUS_RUNNING
        task.progress = None
        task.message = "正在处理…"
        self._notify(task)
        try:
            outputs = self._runner(task)
            if task.cancel_event.is_set():
                raise _CancelledSignal()
            task.outputs = list(outputs or [])
            task.status = STATUS_DONE
            task.progress = 1.0
            task.message = str(task.extra.get("summary") or "")
        except (_CancelledSignal, Exception) as exc:  # noqa: BLE001
            from .ffmpeg import Cancelled

            if isinstance(exc, Cancelled) or task.cancel_event.is_set():
                task.status = STATUS_CANCELLED
                task.message = "已取消"
                _cleanup_outputs(task)
            else:
                task.status = STATUS_FAILED
                task.error = getattr(exc, "user_message", None) or _friendly(exc)
                task.detail = getattr(exc, "detail", "") or traceback.format_exc()
                task.message = ""
        finally:
            task.finished = time.time()
            task.progress = None if task.status != STATUS_DONE else 1.0
            self._notify(task)


class _CancelledSignal(Exception):
    pass


def _friendly(exc: BaseException) -> str:
    from .ffmpeg import FFmpegError

    if isinstance(exc, UserError):
        return str(exc)
    if isinstance(exc, FFmpegError):
        return str(exc)
    if isinstance(exc, FileNotFoundError):
        return str(exc)
    text = str(exc).strip() or exc.__class__.__name__
    if len(text) > 200:
        text = text[:200] + "…"
    return f"处理失败：{text}"


def _cleanup_outputs(task: Task) -> None:
    for path in task.outputs:
        try:
            if path.is_file():
                path.unlink()
        except OSError:
            pass
    task.outputs = []
