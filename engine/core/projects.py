"""Projects on disk: everything about one analyzed video, from the moment the analysis starts.

Layout: ``<data dir>/projects/<id>/`` with ``project.json`` (suggestions and edits),
``transcript.json``, the video itself and the dubbed voices. Nothing here expires. Writes are
atomic, so a crash never leaves half a file.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from engine.core.config import data_dir

_SAFE_ID = re.compile(r"^[\w-]{1,120}$")
_YOUTUBE = re.compile(
    r"^https?://(?:[\w-]+\.)*(?:youtube(?:-nocookie)?\.com/(?:.*[?&]v=|shorts/|live/|embed/)|youtu\.be/)([\w-]{11})(?![\w-])",
    re.IGNORECASE,
)
_COPY_BLOCK = 8 * 1024 * 1024
READY = "ready"  # other stages: "download", "transcribe" and "clips", the step that was running

Progress = Callable[[float, str], None]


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


def project_title(project: dict[str, Any]) -> str:
    """The name given by the user, or the title of the video."""
    return str(project.get("name") or (project.get("source") or {}).get("title") or project.get("id") or "")


def source_key(url: str) -> str:
    """Id of an online video known before downloading it; the same for all its YouTube addresses."""
    url = url.strip()
    if found := _YOUTUBE.match(url):
        return f"youtube-{found[1]}"
    return "url-" + hashlib.sha1(url.encode()).hexdigest()[:16]


def copy_stream(src, dst, total: int, progress: Progress | None, detail: str) -> None:
    """Copy big files in pieces. ``progress`` may raise to cancel."""
    done = 0
    while block := src.read(_COPY_BLOCK):
        if progress is not None:
            progress(done / max(1, total) * 100, detail)
        dst.write(block)
        done += len(block)


def copy_file(src: Path, dst: Path, progress: Progress | None = None, detail: str = "") -> None:
    """Copy that only takes the final name when complete."""
    part = dst.with_name(dst.name + ".part")
    try:
        with src.open("rb") as a, part.open("wb") as b:
            copy_stream(a, b, src.stat().st_size, progress, detail)
        shutil.copystat(src, part)
        os.replace(part, dst)
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def move_file(src: Path, dst: Path, progress: Progress | None = None, detail: str = "") -> bool:
    """Move ``src``; across drives, or while it is in use, copy it first. False = the original stayed."""
    try:
        os.replace(src, dst)
        return True
    except OSError:
        copy_file(src, dst, progress, detail)
    try:
        src.unlink()
        return True
    except OSError:
        return False


def free_name(path: Path) -> Path:
    candidate, n = path, 2
    while candidate.exists():
        candidate = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    return candidate


class ProjectStore:
    def __init__(self, root: Path | None = None):
        self.root = root or data_dir() / "projects"
        self._lock = threading.RLock()

    def folder(self, pid: str) -> Path:
        if not isinstance(pid, str) or not _SAFE_ID.match(pid):
            raise ValueError(f"Projeto inválido: {pid!r}")
        return self.root / pid

    def save(self, project: dict[str, Any], transcript: dict[str, Any] | None = None) -> None:
        with self._lock:
            folder = self.folder(project["id"])
            project["updated"] = time.time()
            project.setdefault("created", project["updated"])
            if transcript is not None:
                write_json(folder / "transcript.json", transcript)
            write_json(folder / "project.json", project)

    def load(self, pid: str) -> tuple[dict[str, Any], dict[str, Any]]:
        """The project and its transcript (empty while the analysis didn't get there)."""
        with self._lock:
            folder = self.folder(pid)
            try:
                project = json.loads((folder / "project.json").read_text(encoding="utf-8"))
                file = folder / "transcript.json"
                if file.is_file() or project.get("stage", READY) == READY:
                    transcript = json.loads(file.read_text(encoding="utf-8"))
                else:
                    transcript = {}
            except FileNotFoundError:
                raise ValueError("Projeto não encontrado.") from None
            except ValueError as exc:
                raise ValueError(f"O projeto está corrompido e não pôde ser aberto: {exc}") from exc
            return self._located(project, folder), transcript

    @staticmethod
    def _located(project: dict[str, Any], folder: Path) -> dict[str, Any]:
        """The video is found by its name inside the project, wherever the folder is now."""
        source = project.get("source")
        if isinstance(source, dict) and source.get("file"):
            source["path"] = str(folder / Path(source["file"]).name)
        return project

    def exists(self, pid: str) -> bool:
        return (self.folder(pid) / "project.json").is_file()

    def dub_dir(self, pid: str) -> Path:
        return self.folder(pid) / "dub"

    # --- Video ----------------------------------------------------------------------------------

    def has_video(self, project: dict[str, Any]) -> bool:
        """Whether the video is already inside the project."""
        source = project["source"]
        return bool(source.get("file")) and (self.folder(project["id"]) / source["file"]).is_file()

    def put_video(
        self, project: dict[str, Any], path: Path, progress: Progress | None = None, log=lambda *_, **__: None
    ) -> None:
        """Move ``path`` into the project and save it.

        A video another project still points to is shared instead: on the same drive the two names
        are the same file, without using more space.
        """
        folder = self.folder(project["id"])
        folder.mkdir(parents=True, exist_ok=True)
        source = project["source"]
        target = folder / f"video{path.suffix.lower()}"
        original = str(source.get("original") or "")
        local = bool(original) and not re.match(r"^https?://", original, re.IGNORECASE)
        detail = "Guardando o vídeo no projeto..."
        if self._needed_elsewhere(path, project["id"]):
            try:
                target.unlink(missing_ok=True)
                os.link(path, target)
            except OSError:
                copy_file(path, target, progress, detail)
        else:
            if local:
                # Written first: whatever happens next, the way back is known.
                source.update(file=target.name, moved_from=str(path))
                self.save(project)
            if not move_file(path, target, progress, detail):
                source.pop("moved_from", None)
                log(f"O arquivo original está em uso ou protegido e ficou em {path}. O projeto usa uma cópia.", level="warn")
        source.update(file=target.name, path=str(target))
        self.save(project)

    def _needed_elsewhere(self, path: Path, pid: str) -> bool:
        return any(p.get("id") != pid and (p.get("source") or {}).get("path") == str(path) for p in self._all())

    def find(self, original: str, start: float | None, end: float | None) -> str | None:
        """Project of this exact address or path and period."""
        for p in self._matching(original):
            if "period" in p:
                same = p["period"] == [start, end]
            else:
                same = p["id"] == project_id(str(p["source"].get("id") or ""), start, end)
            if same:
                return p["id"]
        return None

    def source_id(self, original: str) -> str | None:
        """Id of a video known by the path it had before being moved."""
        return next((p["source"]["id"] for p in self._matching(original) if p["source"].get("id")), None)

    def _matching(self, original: str) -> list[dict[str, Any]]:
        found = [p for p in self._all() if str((p.get("source") or {}).get("original") or "").strip() == original.strip()]
        return sorted(found, key=lambda p: -(p.get("updated") or 0))

    def video_of(self, source_id: str) -> dict[str, Any] | None:
        """Source of any project that still has this video."""
        for p in self._all():
            source = p.get("source") or {}
            if source.get("id") == source_id and source.get("path") and Path(source["path"]).is_file():
                return source
        return None

    def delete(self, pid: str) -> str:
        """Delete a project, putting a video moved into it back. Returns where it went, if it did."""
        with self._lock:
            folder = self.folder(pid)
            if not (folder / "project.json").is_file():
                return ""
            restored = ""
            try:
                source = self.load(pid)[0].get("source") or {}
            except ValueError:
                source = {}
            video = folder / str(source.get("file") or "")
            if source.get("moved_from") and source.get("file") and video.is_file():
                target = free_name(Path(source["moved_from"]))
                try:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    move_file(video, target)
                except OSError as exc:
                    raise RuntimeError(
                        f"O projeto não foi apagado: não deu para devolver o vídeo para {target.parent} ({exc})."
                    ) from exc
                restored = str(target)
            shutil.rmtree(folder)
            return restored

    # --- Listing --------------------------------------------------------------------------------

    def _all(self) -> list[dict[str, Any]]:
        projects = []
        for file in self.root.glob("*/project.json"):
            try:
                project = json.loads(file.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(project, dict):
                projects.append(self._located(project, file.parent))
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
                    "title": project_title(p),
                    "original": source.get("original") or "",
                    "duration": p.get("duration") or 0,
                    "updated": p.get("updated") or 0,
                    "clips": len(clips),
                    "rendered": sum(1 for c in clips if c.get("rendered")),
                    "available": available,
                    "size": path.stat().st_size if available else 0,
                    "stage": p.get("stage") or READY,
                    "request": p.get("request"),
                    "returns_to": source.get("moved_from") or "",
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
