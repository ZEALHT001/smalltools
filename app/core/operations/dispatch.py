"""Dispatch a Task to its registered handler and clean up temporary files."""

from __future__ import annotations

from pathlib import Path

from ..tasks import Task, UserError
from .base import Ctx
from .registry import get_op


def run_task(task: Task) -> list[Path]:
    op = get_op(task.op_id)
    handler = op.handler
    if task.extra.get("_handler") is not None:
        handler = task.extra["_handler"]
    if handler is None:
        raise UserError(f"功能“{op.title}”在命令行模式下不可用。")
    return handler(task)


def available() -> list[str]:
    return [op.id for op in __import__("app.core.operations.registry", fromlist=["registry"]).registry()]
