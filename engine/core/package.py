"""Export a project to a single ``.semente`` file and bring it back, here or on another computer.

The file is a zip with the video, the transcript, the suggestions, the edits and the dubbed
voices. It carries no API keys and no folders of the computer it came from. What arrives may come
from anyone, so an import only takes the members it knows and checks each of them.
"""

from __future__ import annotations

import json
import re
import shutil
import tempfile
import zipfile
from pathlib import Path, PureWindowsPath
from typing import Any

from engine import __version__
from engine.core.projects import READY, Progress, ProjectStore, copy_stream, write_json
from engine.edit.plan import EditPlan

FORMAT = 1
_VIDEO = re.compile(r"^video\.\w{2,5}$")
_VOICE = re.compile(r"^dub/[\w-][\w.-]*$")
_MAX_JSON = 200 * 1024 * 1024
_NOT_A_PROJECT = "Este arquivo não é um projeto do Semente ou está danificado."


def _without_paths(project: dict[str, Any], look: dict[str, Any], video: str) -> dict[str, Any]:
    source = project["source"]
    original = str(source.get("original") or "")
    if not re.match(r"^https?://", original, re.IGNORECASE):
        original = PureWindowsPath(original).name
    request = {**(project.get("request") or {}), "source": original}
    plans = {}
    for cid, raw in (project.get("plans") or {}).items():
        plan = dict(raw)
        # The style of the whole app lives in the settings of this computer: it goes along.
        for key, value in (("style", look.get("subtitles")), ("grade", look.get("grade"))):
            if not plan.get(key) and value:
                plan[key] = value
        framing = dict(plan.get("framing") or {})
        if framing.get("dynamic_zoom") is None and "dynamic_zoom" in look:
            plan["framing"] = {**framing, "dynamic_zoom": bool(look["dynamic_zoom"])}
        plans[cid] = plan
    return {
        **project,
        "source": {"id": source.get("id"), "title": source.get("title"), "original": original, "file": video},
        "request": request,
        "transcript_file": "",
        "clips": [_not_rendered(c) for c in project.get("clips") or []],
        "plans": plans,
    }


def _not_rendered(clip: dict[str, Any]) -> dict[str, Any]:
    # "edited" keeps a clip that was good enough to render safe from a new analysis.
    return {**clip, "rendered": "", "edited": True} if clip.get("rendered") else clip


def export_project(
    store: ProjectStore, pid: str, target: Path, look: dict[str, Any], progress: Progress | None = None
) -> None:
    project, transcript = store.load(pid)
    if project.get("stage", READY) != READY:
        raise ValueError("A análise deste projeto não terminou. Use “Continuar” antes de exportar.")
    video = Path(project["source"].get("path") or "")
    if not video.is_file():
        raise ValueError("O vídeo deste projeto não está mais no computador.")
    name = f"video{video.suffix.lower()}"
    part = target.with_name(target.name + ".part")
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("semente.json", json.dumps({"format": FORMAT, "version": __version__}))
            z.writestr("project.json", json.dumps(_without_paths(project, look, name), ensure_ascii=False))
            z.writestr("transcript.json", json.dumps(transcript, ensure_ascii=False))
            voices = store.dub_dir(pid)
            for voice in sorted(voices.iterdir()) if voices.is_dir() else []:
                if voice.is_file() and _VOICE.match(f"dub/{voice.name}"):
                    z.write(voice, f"dub/{voice.name}")
            # Video doesn't get smaller when zipped.
            info = zipfile.ZipInfo.from_file(video, name)
            info.compress_type = zipfile.ZIP_STORED
            with video.open("rb") as src, z.open(info, "w", force_zip64=True) as dst:
                copy_stream(src, dst, info.file_size, progress, "Exportando o vídeo...")
        part.replace(target)
    except BaseException:
        part.unlink(missing_ok=True)
        raise


def _read_json(z: zipfile.ZipFile, name: str) -> Any:
    if z.getinfo(name).file_size > _MAX_JSON:
        raise ValueError(_NOT_A_PROJECT)
    return json.loads(z.read(name).decode("utf-8"))


def _local_font(style: dict[str, Any] | None) -> dict[str, Any] | None:
    """A font on the network would make this computer contact someone else's."""
    if style and str(style.get("font") or "").replace("/", "\\").startswith("\\\\"):
        return {**style, "font": None}
    return style


def _checked(raw: Any) -> dict[str, Any]:
    """Only what a project has, with the right types and no path chosen by the file."""
    if not isinstance(raw, dict) or not isinstance(raw.get("source"), dict):
        raise ValueError(_NOT_A_PROJECT)
    source, clips, plans = raw["source"], raw.get("clips"), raw.get("plans")
    others = raw.get("others") or []
    if not isinstance(clips, list) or not isinstance(others, list) or not isinstance(plans, dict):
        raise ValueError(_NOT_A_PROJECT)
    if not _VIDEO.match(str(source.get("file") or "")):
        raise ValueError(_NOT_A_PROJECT)
    for clip in [*clips, *others]:
        if not isinstance(clip, dict) or not clip.get("id") or float(clip["end"]) <= float(clip["start"]):
            raise ValueError(_NOT_A_PROJECT)
    clean = {}
    for cid, item in plans.items():
        plan = EditPlan.from_dict({**item, "style": _local_font(item.get("style"))})
        for sentence in plan.translation.sentences if plan.translation else []:
            if sentence.audio and not _VOICE.match(f"dub/{sentence.audio}"):
                sentence.audio = ""
        clean[str(cid)] = plan.to_dict()
    text = {k: str(source.get(k) or "") for k in ("id", "title", "original", "file")}
    request = raw.get("request") if isinstance(raw.get("request"), dict) else {}
    out = {
        "id": raw.get("id"),
        "name": str(raw.get("name") or "")[:200],
        "source": text,
        "duration": float(raw.get("duration") or 0),
        "transcript_file": "",
        "clips": [{**c, "rendered": ""} for c in clips],
        "others": others,
        "plans": clean,
        "request": {"source": text["original"], "manual": request.get("manual"), "range": request.get("range")},
        "stage": READY,
    }
    if isinstance(raw.get("period"), list):
        out["period"] = raw["period"]
    return out


def import_project(store: ProjectStore, path: Path, progress: Progress | None = None) -> str:
    """Add the project in ``path`` and return its id. An existing project is never replaced."""
    store.root.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix="importando-", dir=store.root.parent))
    try:
        try:
            with zipfile.ZipFile(path) as z:
                if int(_read_json(z, "semente.json").get("format", 0)) > FORMAT:
                    raise RuntimeError("Este projeto foi exportado por uma versão mais nova do Semente. Atualize o aplicativo.")
                project = _checked(_read_json(z, "project.json"))
                transcript = _read_json(z, "transcript.json")
                if not isinstance(transcript, dict) or not isinstance(transcript.get("segments"), list):
                    raise ValueError(_NOT_A_PROJECT)
                store.folder(project["id"])  # refuses an unsafe id
                for name in [project["source"]["file"], *(n for n in z.namelist() if _VOICE.match(n))]:
                    info = z.getinfo(name)
                    out = temp / name
                    out.parent.mkdir(exist_ok=True)
                    with z.open(info) as src, out.open("wb") as dst:
                        copy_stream(src, dst, info.file_size, progress, "Importando o vídeo...")
        except (zipfile.BadZipFile, KeyError, TypeError, AttributeError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(_NOT_A_PROJECT) from exc
        base, n = project["id"], 2
        while store.folder(project["id"]).exists():
            project["id"] = f"{base[:110]}-{n}"
            n += 1
        final = store.folder(project["id"])
        project["source"]["path"] = str(final / project["source"]["file"])
        write_json(temp / "transcript.json", transcript)
        write_json(temp / "project.json", project)
        temp.replace(final)
        store.save(project)
        return project["id"]
    finally:
        shutil.rmtree(temp, ignore_errors=True)
