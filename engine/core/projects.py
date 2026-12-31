"""Projects on disk: transcript, proposals and edit plans of each analyzed video.

Layout: ``<data dir>/projects/<id>/project.json`` + ``transcript.json``. Writes are atomic, so a
crash never leaves half a file.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Any

from engine.core.config import data_dir

_SAFE_ID = re.compile(r"^[\w-]{1,120}$")


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def project_id(source_id: str, start: float | None, end: float | None) -> str:
    safe = re.sub(r"[^\w-]", "_", source_id)[:90]
    if start is None and end is None:
        return safe
    return f"{safe}-{hashlib.sha1(f'{start}|{end}'.encode()).hexdigest()[:6]}"


class ProjectStore:
    def __init__(self, root: Path | None = None):
        self.root = root or data_dir() / "projects"
        self._lock = threading.RLock()

    def _dir(self, pid: str) -> Path:
        if not _SAFE_ID.match(pid):
            raise ValueError(f"Projeto inválido: {pid!r}")
        return self.root / pid

    def save(self, project: dict[str, Any], transcript: dict[str, Any] | None = None) -> None:
        with self._lock:
            folder = self._dir(project["id"])
            project["updated"] = time.time()
            project.setdefault("created", project["updated"])
            if transcript is not None:
                write_json(folder / "transcript.json", transcript)
            write_json(folder / "project.json", project)

    def load(self, pid: str) -> tuple[dict[str, Any], dict[str, Any]]:
        with self._lock:
            folder = self._dir(pid)
            try:
                project = json.loads((folder / "project.json").read_text(encoding="utf-8"))
                transcript = json.loads((folder / "transcript.json").read_text(encoding="utf-8"))
            except FileNotFoundError:
                raise ValueError("Projeto não encontrado.") from None
            except ValueError as exc:
                raise ValueError(f"O projeto está corrompido e não pôde ser aberto: {exc}") from exc
            return project, transcript

    def exists(self, pid: str) -> bool:
        return (self._dir(pid) / "project.json").is_file()

    def dub_dir(self, pid: str) -> Path:
        return self._dir(pid) / "dub"

    def delete(self, pid: str) -> None:
        with self._lock:
            folder = self._dir(pid)
            if (folder / "project.json").is_file():
                shutil.rmtree(folder)

    def _all(self) -> list[dict[str, Any]]:
        projects = []
        for file in self.root.glob("*/project.json"):
            try:
                projects.append(json.loads(file.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
        return projects

    def list(self) -> list[dict[str, Any]]:
        """Summaries for the start screen, most recent first."""
        out = []
        for p in self._all():
            source = p.get("source") or {}
            path = Path(source.get("path") or "")
            available = path.is_file()
            clips = p.get("clips") or []
            out.append(
                {
                    "id": p.get("id"),
                    "title": source.get("title") or p.get("id"),
                    "original": source.get("original") or "",
                    "duration": p.get("duration") or 0,
                    "updated": p.get("updated") or 0,
                    "clips": len(clips),
                    "rendered": sum(1 for c in clips if c.get("rendered")),
                    "available": available,
                    "size": path.stat().st_size if available else 0,
                }
            )
        return sorted(out, key=lambda p: -p["updated"])

    def video_stems(self) -> set[str]:
        """Names of cached videos still used by a project: the cache must not expire them."""
        return {Path((p.get("source") or {}).get("path") or "").stem for p in self._all()} - {""}


def merge_clips(
    old: list[dict[str, Any]], plans: dict[str, Any], new: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Clips after analyzing the same video again: manual work always survives.

    Untouched proposals are replaced by the new ones; edited, rendered or hand-made clips stay.
    """

    def touched(c: dict[str, Any]) -> bool:
        return bool(c.get("edited") or c.get("rendered") or (plans.get(c.get("id")) or {}).get("edited"))

    kept = [c for c in old if touched(c)]

    def repeated(c: dict[str, Any]) -> bool:
        return any(abs(k["start"] - c["start"]) < 0.5 and abs(k["end"] - c["end"]) < 0.5 for k in kept)

    return kept + [c for c in new if not repeated(c)]
