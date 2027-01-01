"""Analyses waiting their turn: one video is fetched while another one is transcribed."""

from __future__ import annotations

import queue
import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from engine.core.config import Settings
from engine.core.projects import project_title

CANCELLED = "Operação cancelada pelo usuário."


@dataclass
class Analysis:
    """One request, with everything it needs to run later, whatever changes in the app meanwhile."""

    project: dict[str, Any]
    settings: Settings
    output_dir: Path
    source: str
    manual: tuple[str, str] | None = None
    period: tuple[float | None, float | None] = (None, None)
    request: dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    state: str = "waiting"  # then "fetching", "fetched", "analyzing"; "error" stays until dismissed
    status: str = ""
    stage: str = ""
    percent: float = 0.0
    detail: str = ""
    indeterminate: bool = False
    message: str = ""
    cancel: threading.Event = field(default_factory=threading.Event)

    @property
    def title(self) -> str:
        return project_title(self.project)

    def check_cancel(self) -> None:
        if self.cancel.is_set():
            raise RuntimeError(CANCELLED)

    def to_dict(self) -> dict[str, Any]:
        keys = ("id", "state", "status", "stage", "percent", "detail", "indeterminate", "message")
        return {**{k: getattr(self, k) for k in keys}, "project": self.project["id"], "title": self.title}


class AnalysisQueue:
    """Two workers: ``fetch`` brings the videos, ``analyze`` transcribes and picks the clips.

    Each one takes a single item at a time, in order. ``changed`` runs after every change.
    """

    def __init__(
        self,
        fetch: Callable[[Analysis], None],
        analyze: Callable[[Analysis], None],
        changed: Callable[[], None],
        failed: Callable[[Analysis], None],
    ) -> None:
        self._steps = {"fetching": fetch, "analyzing": analyze}
        self._changed, self._failed = changed, failed
        self._items: list[Analysis] = []
        self._lock = threading.RLock()
        self._pending: dict[str, queue.Queue[Analysis]] = {"fetching": queue.Queue(), "analyzing": queue.Queue()}
        self._started = False

    def add(self, item: Analysis) -> None:
        with self._lock:
            if self.holds(item.project["id"]):
                raise ValueError("Este vídeo já está na fila.")
            self._items = [i for i in self._items if i.project["id"] != item.project["id"]]  # it had failed
            self._items.append(item)
            self._start()
        self._pending["fetching"].put(item)
        self._changed()

    def retry(self, item_id: str) -> None:
        with self._lock:
            item = self._find(item_id)
            if item is None or item.state != "error":
                return
            self._items.remove(item)
            self._items.append(item)
            item.cancel = threading.Event()
            item.state, item.message = "waiting", ""
            self.report(item, notify=False)
        self._pending["fetching"].put(item)
        self._changed()

    def remove(self, item_id: str) -> None:
        """Cancel an analysis, or dismiss one that failed. A running one leaves when it really stops."""
        with self._lock:
            item = self._find(item_id)
            if item is None:
                return
            item.cancel.set()
            if item.state in ("fetching", "analyzing"):
                item.status = "Cancelando..."
            else:
                self._items.remove(item)
        self._changed()

    def forget(self, pid: str) -> None:
        """The project is gone: so is its failure."""
        with self._lock:
            before = len(self._items)
            self._items = [i for i in self._items if i.project["id"] != pid or i.state != "error"]
            changed = len(self._items) != before
        if changed:
            self._changed()

    def rename(self, pid: str, name: str) -> None:
        with self._lock:
            found = [i for i in self._items if i.project["id"] == pid]
            for item in found:
                item.project["name"] = name
        if found:
            self._changed()

    def holds(self, pid: str) -> bool:
        with self._lock:
            return any(i.project["id"] == pid and i.state != "error" for i in self._items)

    def to_list(self) -> list[dict[str, Any]]:
        with self._lock:
            return [i.to_dict() for i in self._items]

    def report(
        self,
        item: Analysis,
        stage: str = "",
        percent: float | None = 0.0,
        detail: str = "",
        indeterminate: bool = False,
        status: str | None = None,
        notify: bool = True,
    ) -> None:
        with self._lock:
            item.stage, item.detail, item.indeterminate = stage, detail, indeterminate
            item.percent = round(max(0.0, min(100.0, percent or 0.0)), 2)
            if status is not None and not item.cancel.is_set():
                item.status = status
        if notify:
            self._changed()

    def close(self) -> None:
        with self._lock:
            for item in self._items:
                item.cancel.set()

    def _find(self, item_id: str) -> Analysis | None:
        return next((i for i in self._items if i.id == item_id), None)

    def _start(self) -> None:
        if not self._started:
            self._started = True
            for state in self._steps:
                # Daemons: closing the app never waits for a transcription.
                threading.Thread(target=self._work, args=(state,), name=state, daemon=True).start()

    def _work(self, state: str) -> None:
        while True:
            item = self._pending[state].get()
            with self._lock:
                if item.cancel.is_set():
                    continue
                item.state = state
            self._changed()
            try:
                self._steps[state](item)
                item.check_cancel()
            except Exception as exc:
                with self._lock:
                    cancelled = item.cancel.is_set()
                    if cancelled:
                        self._items.remove(item)
                    else:
                        item.state, item.message = "error", str(exc) or type(exc).__name__
                        item.indeterminate = False
                if not cancelled:
                    self._failed(item)
            else:
                with self._lock:
                    if state == "fetching":
                        item.state = "fetched"
                        self.report(item, status="", notify=False)
                    else:
                        self._items.remove(item)
                if state == "fetching":
                    self._pending["analyzing"].put(item)
            self._changed()
