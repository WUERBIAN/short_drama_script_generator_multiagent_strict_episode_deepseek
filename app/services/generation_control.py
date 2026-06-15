"""Shared cancellation primitives for long-running generation tasks."""
from __future__ import annotations

import threading
from typing import Optional


class GenerationCancelled(RuntimeError):
    """Raised when the user stops a generation or revision task."""


def raise_if_cancelled(cancel_event: Optional[threading.Event]) -> None:
    if cancel_event and cancel_event.is_set():
        raise GenerationCancelled("任务已由用户结束。")
