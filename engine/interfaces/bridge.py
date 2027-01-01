"""NDJSON (JSON Lines) bridge over stdin/stdout for desktop UIs (e.g. Wails / Go + Angular).

Run with::

    python -m engine.interfaces.bridge

Every line written to stdout is a single JSON object (UTF-8). Any accidental third-party
prints are redirected to stderr so the protocol stream stays strictly parseable.
"""

from __future__ import annotations

import atexit
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from functools import partial
from pathlib import Path
from typing import Any

from engine import __version__
from engine.ai.clips import Clip, parse_hashtags, validate_clip
from engine.core import user_settings
from engine.core.cache import prune_expired
from engine.core.config import Settings, grade_from_dict, installed, subtitles_from_dict
from engine.core.package import export_project, import_project
from engine.core.projects import (
    READY,
    ProjectStore,
    merge_clips,
    project_id,
    project_title,
    source_key,
    write_json,
)
from engine.core.timeparse import format_time, parse_time
from engine.edit.dubbing import place
from engine.edit.localize import Job, complete
from engine.edit.plan import CaptionBlock, CaptionWord, EditPlan, TimeMap, new_id, regroup, remove_pauses
from engine.edit.planner import (
    build_blocks,
    caption_fit,
    fits_for,
    plan_clip,
    plan_framing,
    preview_ass,
    regroup_if_needed,
)
from engine.edit.sentences import state, sync_sentences
from engine.interfaces.analysis_queue import Analysis, AnalysisQueue
from engine.interfaces.cli import slugify, unique_path, write_metadata
from engine.media.download import Source
from engine.media.dub import dub_track
from engine.media.probe import VideoInfo
from engine.publish.publisher import Publisher
from engine.render.captions import Word, apply_segment_text_edit, retime_words, words_between
from engine.render.ffmpeg_render import (
    detect_video_encoder,
    ffmpeg_available,
    probe_video,
    render_frame,
    render_plan,
)


def settings_to_dict(s: Settings) -> dict[str, Any]:
    data = asdict(s)
    data["cache_dir"] = str(s.cache_dir)
    return data


def settings_from_dict(raw: dict[str, Any] | None) -> Settings:
    base = Settings.from_env()
    if not raw:
        return base

    sub = subtitles_from_dict(raw.get("subtitles"), base.subtitles)
    grade = grade_from_dict(raw.get("grade"), base.grade)

    chunk = raw.get("chunk_chars")
    cache_dir = raw.get("cache_dir")
    width = int(raw.get("width", base.width))
    height = int(raw.get("height", base.height))
    width, height = max(2, width - width % 2), max(2, height - height % 2)

    return Settings(
        backend=str(raw.get("backend", base.backend)).strip().lower(),
        gemini_api_key=(raw.get("gemini_api_key") if "gemini_api_key" in raw else base.gemini_api_key) or None,
        gemini_model=str(raw.get("gemini_model", base.gemini_model)).strip() or base.gemini_model,
        openai_base_url=str(raw.get("openai_base_url", base.openai_base_url)).strip() or base.openai_base_url,
        openai_model=str(raw.get("openai_model", base.openai_model)).strip() or base.openai_model,
        openai_api_key=str(raw.get("openai_api_key", base.openai_api_key)).strip() or "none",
        openai_cloud_api_key=str(raw.get("openai_cloud_api_key", base.openai_cloud_api_key) or "").strip() or None,
        openai_cloud_model=str(raw.get("openai_cloud_model", base.openai_cloud_model)).strip() or base.openai_cloud_model,
        anthropic_api_key=str(raw.get("anthropic_api_key", base.anthropic_api_key) or "").strip() or None,
        anthropic_model=str(raw.get("anthropic_model", base.anthropic_model)).strip() or base.anthropic_model,
        chunk_chars=int(chunk) if chunk not in (None, "", 0) else None,
        temperature=float(raw.get("temperature", base.temperature)),
        use_whisper_api=bool(raw.get("use_whisper_api", base.use_whisper_api)),
        whisper_api_url=str(raw.get("whisper_api_url", base.whisper_api_url)).strip() or base.whisper_api_url,
        whisper_engine=str(raw.get("whisper_engine", base.whisper_engine)).strip().lower(),
        whisper_model=str(raw.get("whisper_model", base.whisper_model)).strip() or base.whisper_model,
        language=(raw.get("language") or None) if "language" in raw else base.language,
        cache_dir=Path(cache_dir).expanduser() if cache_dir else base.cache_dir,
        use_cache=bool(raw.get("use_cache", base.use_cache)),
        cache_ttl_days=max(0.0, float(raw.get("cache_ttl_days", base.cache_ttl_days))),
        min_score=min(10.0, max(0.0, float(raw.get("min_score", base.min_score)))),
        min_seconds=float(raw.get("min_seconds", base.min_seconds)),
        max_seconds=float(raw.get("max_seconds", base.max_seconds)),
        width=width,
        height=height,
        crop=str(raw.get("crop", base.crop)).strip().lower() or "auto",
        subtitles=sub,
        snap_words=bool(raw.get("snap_words", base.snap_words)),
        pad_start=max(0.0, float(raw.get("pad_start", base.pad_start))),
        pad_end=max(0.0, float(raw.get("pad_end", base.pad_end))),
        audio_fade_in=max(0.0, float(raw.get("audio_fade_in", base.audio_fade_in))),
        audio_fade_out=max(0.0, float(raw.get("audio_fade_out", base.audio_fade_out))),
        video_fade_out=max(0.0, float(raw.get("video_fade_out", base.video_fade_out))),
        dynamic_zoom=bool(raw.get("dynamic_zoom", base.dynamic_zoom)),
        progress_bar=bool(raw.get("progress_bar", base.progress_bar)),
        pause_min=min(10.0, max(0.1, float(raw.get("pause_min", base.pause_min)))),
        pause_keep=min(5.0, max(0.0, float(raw.get("pause_keep", base.pause_keep)))),
        render_engine=str(raw.get("render_engine", base.render_engine)).strip().lower() or "ffmpeg",
        video_encoder=str(raw.get("video_encoder", base.video_encoder)).strip().lower() or "auto",
        grade=grade,
        target_language=str(raw.get("target_language", base.target_language)).strip() or base.target_language,
        tts_backend=str(raw.get("tts_backend", base.tts_backend)).strip().lower() or base.tts_backend,
        tts_base_url=str(raw.get("tts_base_url", base.tts_base_url)).strip() or base.tts_base_url,
        tts_model=str(raw.get("tts_model", base.tts_model)).strip(),
        tts_api_key=str(raw.get("tts_api_key", base.tts_api_key)).strip() or "none",
        tts_voice=str(raw.get("tts_voice", base.tts_voice)).strip(),
        gemini_tts_model=str(raw.get("gemini_tts_model", base.gemini_tts_model)).strip() or base.gemini_tts_model,
        gemini_tts_voice=str(raw.get("gemini_tts_voice", base.gemini_tts_voice)).strip() or base.gemini_tts_voice,
    )


def app_settings() -> dict[str, Any]:
    """Settings for the desktop app: .env plus whatever was changed in the interface."""
    return user_settings.overlay(settings_to_dict(Settings.from_env()), user_settings.load())


_SAMPLE_TEXT = {
    "pt-BR": "Esta é a voz dos seus vídeos.",
    "es": "Esta es la voz de tus vídeos.",
    "en": "This is the voice of your videos.",
    "fr": "Voici la voix de vos vidéos.",
    "it": "Questa è la voce dei tuoi video.",
    "de": "Das ist die Stimme deiner Videos.",
}
_FOREVER = 36_500.0  # days: what is kept inside a project never expires
_MOVIEPY_TRANSLATION_ERROR = "O motor MoviePy não faz tradução nem dublagem. Use o FFmpeg em Configurações."


def _clip_from_payload(d: dict[str, Any]) -> Clip:
    start = parse_time(d["start"]) if isinstance(d["start"], str) else float(d["start"])
    end = parse_time(d["end"]) if isinstance(d["end"], str) else float(d["end"])
    return Clip(
        start=start,
        end=end,
        title=str(d.get("title") or "").strip(),
        reason=str(d.get("reason") or "").strip(),
        score=float(d.get("score") or 0.0),
        description=str(d.get("description") or "").strip(),
        hashtags=parse_hashtags(d.get("hashtags")),
    )


class BridgeServer:
    """The queue of analyses, one job of the editor at a time (render, translate, export) and quick
    requests that wait for neither."""

    def __init__(self, out_stream, store: ProjectStore | None = None) -> None:
        self._out = out_stream
        self._write_lock = threading.Lock()
        self._cancel_event = threading.Event()
        self._active_thread: threading.Thread | None = None
        self._source: Source | None = None
        self._source_input: str = ""
        self._transcript: dict[str, Any] | None = None
        self._transcript_cache_file: Path | None = None
        self._transcript_file: Path | None = None
        self._duration: float = 0.0
        self._info: VideoInfo | None = None
        self._store = store or ProjectStore()
        self._project: dict[str, Any] | None = None
        self._job_project = ""  # project the running job works on, which may not be the open one
        self._enqueuing = threading.Lock()
        self._queue_order = threading.Lock()
        self._queue = AnalysisQueue(self._fetch, self._analyze, self._emit_queue, self._analysis_failed)
        self._publisher = Publisher(lambda state: self.emit({"type": "publish", "data": state}))
        self._state = threading.RLock()
        self._closing = threading.Event()
        self._quick = ThreadPoolExecutor(max_workers=3, thread_name_prefix="quick")
        self._planner = ThreadPoolExecutor(max_workers=1, thread_name_prefix="plan")
        custom = os.getenv("SEMENTE_PREVIEW_DIR")
        self._preview_dir = Path(custom) if custom else Path(tempfile.mkdtemp(prefix="semente-preview-"))
        self._own_preview_dir = not custom
        self._requests: dict[str, tuple[ThreadPoolExecutor, Callable[[dict[str, Any]], Any]]] = {
            "get_settings": (self._quick, lambda _: app_settings()),
            "save_settings": (self._quick, self._save_settings),
            "reset_settings": (self._quick, self._reset_settings),
            "test_ai": (self._quick, self._test_ai),
            "list_projects": (self._quick, lambda _: {"projects": self._store.list()}),
            "open_project": (self._quick, self._open_project),
            "delete_project": (self._quick, self._delete_project),
            "rename_project": (self._quick, self._rename_project),
            "save_work": (self._quick, self._save_work),
            "enqueue": (self._quick, self._enqueue),
            "queue": (self._quick, lambda _: {"items": self._queue.to_list()}),
            "queue_retry": (self._quick, lambda r: self._queue.retry(str(r.get("item") or "")) or {}),
            "queue_remove": (self._quick, lambda r: self._queue.remove(str(r.get("item") or "")) or {}),
            "publish": (self._quick, lambda _: self._publisher.open()),
            "publish_scan": (self._quick, lambda r: {"found": self._publisher.scan(Path(str(r["folder"])))}),
            "publish_update": (self._quick, lambda r: self._publisher.update(r.get("posts") or {}) or {}),
            "publish_remove": (self._quick, lambda r: self._publisher.remove(r.get("ids") or []) or {}),
            "publish_send": (self._quick, lambda r: self._publisher.send(r.get("ids") or []) or {}),
            "publish_unqueue": (self._quick, lambda r: self._publisher.unqueue(r.get("ids") or []) or {}),
            "publish_pause": (self._quick, lambda _: self._publisher.pause() or {}),
            "publish_resume": (self._quick, lambda _: self._publisher.resume() or {}),
            "publish_folder": (self._quick, lambda r: self._publisher.set_archive_root(str(r.get("folder") or "")) or {}),
            "channel_connect": (self._quick, self._connect_channel),
            "channel_cancel": (self._quick, lambda _: self._publisher.cancel_connect() or {}),
            "channel_remove": (self._quick, lambda r: self._publisher.disconnect(str(r.get("channel") or "")) or {}),
            "plan_clip": (self._planner, self._plan_clip),
            "plan_framing": (self._planner, self._plan_framing),
            "plan_captions": (self._quick, self._plan_captions),
            "plan_regroup": (self._quick, self._plan_regroup),
            "plan_pauses": (self._quick, self._plan_pauses),
            "plan_ass": (self._quick, self._plan_ass),
            "plan_frame": (self._quick, self._plan_frame),
            "plan_proof": (self._planner, self._plan_proof),
            "plan_dub": (self._quick, self._plan_dub),
            "list_voices": (self._quick, self._list_voices),
            "test_voice": (self._quick, self._test_voice),
            "retime_block": (self._quick, self._retime_block),
            "waveform": (self._quick, self._waveform),
        }
        atexit.register(self._cleanup_source)

    def emit(self, event: dict[str, Any]) -> None:
        line = json.dumps(event, ensure_ascii=False)
        with self._write_lock:
            self._out.write(line + "\n")
            self._out.flush()

    def log(self, *args, level: str = "info", **_kwargs) -> None:
        self.emit({"type": "log", "level": level, "message": " ".join(str(a) for a in args)})

    def _emit_queue(self) -> None:
        with self._queue_order:  # two workers report at the same time: the last event must be the newest
            self.emit({"type": "queue", "items": self._queue.to_list()})

    def status(self, message: str) -> None:
        self.emit({"type": "status", "message": message})

    def progress(
        self,
        stage: str,
        percent: float | None,
        detail: str = "",
        indeterminate: bool = False,
    ) -> None:
        self.emit(
            {
                "type": "progress",
                "stage": stage,
                "percent": 0.0 if percent is None else round(max(0.0, min(100.0, percent)), 2),
                "detail": detail,
                "indeterminate": indeterminate,
            }
        )

    def _cleanup_source(self) -> None:
        if self._source is not None and self._source.temp_dir is not None:
            shutil.rmtree(self._source.temp_dir, ignore_errors=True)
        self._source = None

    def close(self) -> None:
        self._closing.set()
        self._cancel_event.set()
        self._queue.close()
        self._publisher.close()
        self._quick.shutdown(wait=False, cancel_futures=True)
        self._planner.shutdown(wait=False, cancel_futures=True)
        self._cleanup_source()
        if self._own_preview_dir:
            shutil.rmtree(self._preview_dir, ignore_errors=True)

    def _is_busy(self) -> bool:
        return self._active_thread is not None and self._active_thread.is_alive()

    def _run_job(self, req_id: str, cmd: str, fn) -> None:
        if self._is_busy():
            self.emit({"type": "error", "id": req_id, "message": "Já existe uma tarefa em andamento."})
            return
        self._cancel_event.clear()

        def _wrapper() -> None:
            try:
                fn()
            except Exception as exc:
                self.emit({"type": "error", "id": req_id, "message": str(exc)})
            finally:
                self.emit({"type": "done", "id": req_id, "cmd": cmd})

        self._active_thread = threading.Thread(target=_wrapper, daemon=True)
        self._active_thread.start()

    def _check_cancel(self) -> None:
        if self._cancel_event.is_set():
            raise RuntimeError("Operação cancelada pelo usuário.")

    def _cancellable(self, fn: Callable[[], Any], check: Callable[[], None]) -> Any:
        """Run a blocking call that can't be interrupted (AI request), but stop waiting when ``check`` raises."""
        box: dict[str, Any] = {}

        def _target() -> None:
            try:
                box["value"] = fn()
            except BaseException as exc:  # re-raised below, in the job thread
                box["error"] = exc

        thread = threading.Thread(target=_target, daemon=True)
        thread.start()
        while thread.is_alive():
            thread.join(0.2)
            check()
        if "error" in box:
            raise box["error"]
        return box["value"]

    def _run_request(self, req_id: str, cmd: str, req: dict[str, Any]) -> None:
        """Answer a quick request with a single ``result`` event carrying ``data`` or ``error``."""
        pool, fn = self._requests[cmd]

        def _wrapper() -> None:
            try:
                self.emit({"type": "result", "id": req_id, "data": fn(req)})
            except Exception as exc:
                self.emit({"type": "result", "id": req_id, "error": str(exc) or type(exc).__name__})

        pool.submit(_wrapper)

    # ------------------------------------------------------------------
    # Quick requests: settings and projects
    # ------------------------------------------------------------------

    def _save_settings(self, req: dict[str, Any]) -> dict[str, Any]:
        current = settings_to_dict(settings_from_dict(req.get("settings")))
        user_settings.save(current, settings_to_dict(Settings.from_env()))
        return {}

    def _reset_settings(self, _req: dict[str, Any]) -> dict[str, Any]:
        user_settings.reset()
        return app_settings()

    def _connect_channel(self, req: dict[str, Any]) -> dict[str, Any]:
        return {"url": self._publisher.connect(str(req.get("file") or ""), str(req.get("channel") or ""))}

    def _test_ai(self, req: dict[str, Any]) -> dict[str, Any]:
        from engine.ai.llm import check_backend

        return check_backend(settings_from_dict(req.get("settings")))

    def _open_project(self, req: dict[str, Any]) -> dict[str, Any]:
        if self._is_busy():
            raise RuntimeError("Aguarde a tarefa atual terminar para abrir outro projeto.")
        project, transcript = self._store.load(str(req.get("project") or ""))
        if project.get("stage", READY) != READY:
            raise RuntimeError("A análise deste projeto não terminou. Use “Continuar”.")
        self._upgrade_project(project, transcript)
        path = Path(project["source"]["path"])
        if not path.is_file():
            raise RuntimeError(
                "O vídeo deste projeto não está mais no computador. Analise a mesma origem de novo: "
                "seus cortes editados serão mantidos."
            )
        self._load_project(project, transcript, probe_video(path))
        self._clean_dub_dir(project)
        self._emit_analyzed("", opened=True)
        return {}

    def _upgrade_project(self, project: dict[str, Any], transcript: dict[str, Any]) -> None:
        """Bring a project from an older version up to date: its video and the timing of its captions."""
        from engine.media.align import ensure_aligned

        settings = settings_from_dict(app_settings())
        path = Path(project["source"]["path"])
        if not self._store.has_video(project) and path.is_file() and path.parent == settings.cache_dir / "videos":
            self._store.put_video(project, path, log=self.log)
            path = Path(project["source"]["path"])
        if not path.is_file():
            return
        if not transcript.get("aligned"):
            self.status("Ajustando a legenda à voz. Isso só acontece na primeira vez...")
            self.progress("open", None, "Ouvindo o áudio...", indeterminate=True)
        aligned = ensure_aligned(transcript, path)
        changed = aligned
        plans = project.get("plans") or {}
        for clip_id, raw in plans.items():
            try:
                plan = EditPlan.from_dict(raw)
            except ValueError:
                continue
            # Captions arranged by hand stay, and the times of a translation follow the original words.
            if aligned and not plan.captions_edited and plan.translation is None:
                plan.captions_max_words = (plan.style or settings.subtitles).max_words
                plan.captions = build_blocks(
                    transcript["segments"], plan.start, plan.end, plan.captions_max_words, fits_for(plan, settings)
                )
                plan.captions_fit = caption_fit(plan, settings)
            elif not regroup_if_needed(plan, settings):
                continue
            plans[clip_id] = plan.to_dict()
            changed = True
        if changed:
            self._store.save(project, transcript)
        self.progress("", 0.0)
        self.status("Pronto")

    def _clean_dub_dir(self, project: dict[str, Any]) -> None:
        """Delete audio files directly inside the project's dub folder that no stored plan references."""
        dub_dir = self._store.dub_dir(project["id"])
        if not dub_dir.is_dir():
            return
        used = {
            s.get("audio")
            for raw in (project.get("plans") or {}).values()
            for s in ((raw.get("translation") or {}).get("sentences") or [])
            if isinstance(s, dict) and s.get("audio")
        }
        for path in dub_dir.iterdir():
            if path.is_file() and path.name not in used:
                try:
                    path.unlink()
                except OSError:
                    # A file still open on Windows must not block opening the project.
                    pass

    def _delete_project(self, req: dict[str, Any]) -> dict[str, Any]:
        pid = str(req.get("project") or "")
        with self._state:
            if self._project is not None and self._project["id"] == pid:
                raise RuntimeError("Este projeto está aberto. Abra outro antes de apagá-lo.")
            if self._queue.holds(pid):
                raise RuntimeError("Este projeto está na fila. Cancele a análise antes de apagá-lo.")
            if self._is_busy() and self._job_project == pid:
                raise RuntimeError("Este projeto está em uso pela tarefa em andamento.")
            restored = self._store.delete(pid)
        self._queue.forget(pid)
        return {"projects": self._store.list(), "restored": restored}

    def _rename_project(self, req: dict[str, Any]) -> dict[str, Any]:
        """Give the project a name. An empty one brings the title of the video back."""
        pid = str(req.get("project") or "")
        name = " ".join(str(req.get("name") or "").split())[:200]
        with self._state:
            self._queue.rename(pid, name)
            self._update_project(pid, lambda p: p.update(name=name))
        return {"projects": self._store.list()}

    def _save_work(self, req: dict[str, Any]) -> dict[str, Any]:
        """Autosave of proposals and plans. Ignored if another project was opened meanwhile."""
        with self._state:
            if self._project is None or self._project["id"] != req.get("project"):
                return {"saved": False}
            clips = req.get("clips")
            if clips is not None:
                self._project["clips"] = clips
            if req.get("others") is not None:
                self._project["others"] = req["others"]
            plans = self._project.setdefault("plans", {})
            plans.update(req.get("plans") or {})
            alive = {c.get("id") for c in self._project["clips"]}
            # A null plan was discarded by the user: the clip will be planned again.
            self._project["plans"] = {k: v for k, v in plans.items() if v and k in alive}
            self._store.save(self._project)
        return {"saved": True}

    # ------------------------------------------------------------------
    # Quick requests: edit plans
    # ------------------------------------------------------------------

    def _loaded(self) -> tuple[Source, VideoInfo, list[dict]]:
        with self._state:
            if self._source is None or self._transcript is None or self._info is None:
                raise RuntimeError("Analise um vídeo ou abra um projeto primeiro.")
            return self._source, self._info, self._transcript["segments"]

    def _store_plan(self, plan: EditPlan) -> None:
        with self._state:
            if self._project is not None and plan.clip_id:
                self._project.setdefault("plans", {})[plan.clip_id] = plan.to_dict()
                self._store.save(self._project)

    def _make_plan(self, item: dict[str, Any], settings: Settings, **kwargs) -> EditPlan:
        source, info, segments = self._loaded()
        plan = plan_clip(
            source.path,
            _clip_from_payload(item),
            segments,
            settings,
            clip_id=str(item.get("id") or ""),
            exact=bool(item.get("exact")),
            info=info,
            log=self.log,
            **kwargs,
        )
        with self._state:
            # The user may have opened another project while the video was being analyzed.
            if self._source is source:
                self._store_plan(plan)
        return plan

    def _plan_clip(self, req: dict[str, Any]) -> dict[str, Any]:
        plan = self._make_plan(req["clip"], settings_from_dict(req.get("settings")), cancel_event=self._closing)
        return {"plan": plan.to_dict()}

    def _plan_framing(self, req: dict[str, Any]) -> dict[str, Any]:
        """Redo only the automatic framing, for the current edges of the plan."""
        source, info, _ = self._loaded()
        plan = EditPlan.from_dict(req["plan"])
        framing, warnings = plan_framing(
            source.path,
            plan.start,
            plan.end,
            settings_from_dict(req.get("settings")),
            info,
            log=self.log,
            cancel_event=self._closing,
        )
        return {"framing": asdict(framing), "warnings": [asdict(w) for w in warnings]}

    def _plan_captions(self, req: dict[str, Any]) -> dict[str, Any]:
        """Redo the captions of a plan from the transcript, dropping manual caption edits."""
        _, _, segments = self._loaded()
        plan = EditPlan.from_dict(req["plan"])
        settings = settings_from_dict(req.get("settings"))
        fits = fits_for(plan, settings)
        blocks = build_blocks(segments, plan.start, plan.end, plan.captions_max_words, fits)
        return {"captions": [asdict(b) for b in blocks], "captions_fit": caption_fit(plan, settings)}

    def _plan_regroup(self, req: dict[str, Any]) -> dict[str, Any]:
        plan = EditPlan.from_dict(req["plan"])
        settings = settings_from_dict(req.get("settings"))
        regroup(plan, max(1, int(req.get("max_words") or 3)), fits_for(plan, settings))
        return {
            "captions": [asdict(b) for b in plan.captions],
            "captions_max_words": plan.captions_max_words,
            "captions_fit": caption_fit(plan, settings),
        }

    def _plan_pauses(self, req: dict[str, Any]) -> dict[str, Any]:
        from engine.media.waveform import silences

        source, info, segments = self._loaded()
        plan = EditPlan.from_dict(req["plan"])
        spoken = [(w.start, w.end) for w in words_between(segments, plan.start, plan.end)]
        settings = settings_from_dict(req.get("settings"))
        quiet = silences(source.path, plan.start, plan.end, spoken, settings.pause_min) if info.has_audio else []
        removed = remove_pauses(plan, quiet, keep=settings.pause_keep)
        return {"cuts": [asdict(c) for c in plan.cuts], "removed": removed}

    def _plan_ass(self, req: dict[str, Any]) -> dict[str, Any]:
        """Captions script for the live preview plus the font file it needs."""
        from engine.render.ass import BUNDLED_FONT, resolve_font_info

        settings = settings_from_dict(req.get("settings"))
        plan = EditPlan.from_dict(req["plan"])
        style = plan.style or settings.subtitles
        family, _ = resolve_font_info(style.font)
        custom = Path(style.font).expanduser() if style.font else BUNDLED_FONT
        exact = custom.is_file() or family == "Anton"
        file = custom if custom.is_file() else BUNDLED_FONT
        name = f"font-{hashlib.sha1(str(file.resolve()).encode()).hexdigest()[:10]}{file.suffix.lower()}"
        target = self._preview_dir / name
        if not target.is_file():
            self._preview_dir.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, target)
        return {
            "ass": preview_ass(plan, settings),
            "font": name,
            "font_exact": exact,
            "width": settings.width,
            "height": settings.height,
        }

    def _preview_file(self, suffix: str) -> Path:
        """New file for the media server, keeping only the most recent ones."""
        self._preview_dir.mkdir(parents=True, exist_ok=True)
        old = sorted(self._preview_dir.glob(f"view-*{suffix}"), key=lambda p: p.stat().st_mtime)
        for path in old[:-4]:
            path.unlink(missing_ok=True)
        return self._preview_dir / f"view-{new_id()}{suffix}"

    def _plan_frame(self, req: dict[str, Any]) -> dict[str, Any]:
        source, info, _ = self._loaded()
        out = render_frame(
            source.path,
            EditPlan.from_dict(req["plan"]),
            float(req["t"]),
            self._preview_file(".png"),
            settings_from_dict(req.get("settings")),
            info,
        )
        return {"file": out.name}

    def _dub_folder(self) -> Path | None:
        with self._state:
            pid = self._project["id"] if self._project is not None else None
        return self._store.dub_dir(pid) if pid else None

    def _update_project(self, pid: str, update: Callable[[dict[str, Any]], None]) -> None:
        """Apply ``update`` to the project captured at job start, never recreating a deleted one."""
        with self._state:
            if self._project is not None and self._project["id"] == pid:
                update(self._project)
                self._store.save(self._project)
                return
            if not self._store.exists(pid):
                return
            project, _ = self._store.load(pid)
            update(project)
            self._store.save(project)

    def _save_translation(self, pid: str, plan: EditPlan) -> None:
        """Persist only the translation of an already stored plan so concurrent edit changes survive."""
        if not plan.clip_id or plan.translation is None:
            return
        tr_dict = plan.to_dict()["translation"]

        def _apply(project: dict[str, Any]) -> None:
            plans = project.setdefault("plans", {})
            if plan.clip_id in plans:
                plans[plan.clip_id]["translation"] = tr_dict
            else:
                plans[plan.clip_id] = plan.to_dict()

        self._update_project(pid, _apply)

    def _plan_proof(self, req: dict[str, Any]) -> dict[str, Any]:
        source, info, _ = self._loaded()
        out = render_plan(
            source.path,
            EditPlan.from_dict(req["plan"]),
            self._preview_file(".mp4"),
            settings_from_dict(req.get("settings")),
            info=info,
            proof=True,
            dub_folder=self._dub_folder(),
            log=lambda *_: None,
            progress=lambda *_: None,
            cancel_event=self._closing,
        )
        return {"file": out.name}

    def _prune_dub_previews(self, keep: Path, limit: int = 4) -> None:
        """Keep only the few most recent dub preview WAVs without deleting the one being returned."""
        others = sorted(
            (p for p in self._preview_dir.glob("dub-*.wav") if p != keep),
            key=lambda p: p.stat().st_mtime,
        )
        for path in others[:-limit]:
            try:
                path.unlink(missing_ok=True)
            except OSError:
                pass

    def _plan_dub(self, req: dict[str, Any]) -> dict[str, Any]:
        """Derive sentence states and mix a preview dub track without calling AI or TTS."""
        plan = EditPlan.from_dict(req["plan"])
        if plan.translation is None:
            return {"sentences": [], "states": {}, "file": ""}
        sentences = sync_sentences(plan)
        dub_folder = self._dub_folder()
        for s in sentences:
            if s.audio and (dub_folder is None or not (dub_folder / s.audio).is_file()):
                s.audio = ""
                s.duration = 0.0
                s.words = []
        tmap = TimeMap(plan.cuts)
        placements = {p.id: p for p in place(sentences, tmap)}
        states = {
            s.id: {
                "state": state(s),
                "speed": round(placements[s.id].speed, 4) if s.id in placements else 1.0,
                "flag": placements[s.id].flag if s.id in placements else "",
            }
            for s in sentences
        }
        file_name = ""
        if plan.translation.audio and dub_folder is not None and placements:
            clean_plan = replace(plan, translation=replace(plan.translation, sentences=sentences))
            track = dub_track(clean_plan, tmap, dub_folder, self._preview_dir)
            if track is not None:
                file_name = track.name
                os.utime(track)  # a reused track is in use again: the clean-up goes by date
                self._prune_dub_previews(keep=track)
        return {
            "sentences": [asdict(s) for s in sentences],
            "states": states,
            "file": file_name,
        }

    def _list_voices(self, req: dict[str, Any]) -> dict[str, Any]:
        from engine.media.tts import list_voices

        settings = settings_from_dict(req.get("settings"))
        language = str(req.get("language") or settings.target_language)
        engine = str(req.get("engine") or "")
        return {"voices": list_voices(settings, language, engine)}

    def _test_voice(self, req: dict[str, Any]) -> dict[str, Any]:
        from engine.media.tts import default_voice, make_speaker

        settings = settings_from_dict(req.get("settings"))
        language = str(req.get("language") or settings.target_language)
        engine = str(req.get("engine") or "")
        voice = str(req.get("voice") or "").strip()
        try:
            if not voice:
                voice = default_voice(settings, language, engine)
            speaker = make_speaker(settings, engine)
            text = _SAMPLE_TEXT.get(language, _SAMPLE_TEXT["pt-BR"])
            audio = speaker.speak(text, voice, language)
            if not audio:
                return {"ok": False, "message": "O motor de voz devolveu um áudio vazio.", "file": ""}
            out = self._preview_file(".wav")
            out.write_bytes(audio)
            return {"ok": True, "message": "Voz testada com sucesso.", "file": out.name}
        except Exception as exc:
            return {"ok": False, "message": str(exc) or "Não foi possível testar a voz.", "file": ""}

    def _retime_block(self, req: dict[str, Any]) -> dict[str, Any]:
        """New text for a caption block; words that didn't change keep their exact timing."""
        old = [Word(float(w["t0"]), float(w["t1"]), str(w["text"])) for w in req["words"]]
        words = retime_words(old, str(req.get("text") or ""), old[0].start, old[-1].end)
        block = CaptionBlock([CaptionWord(round(w.start, 3), round(w.end, 3), w.text) for w in words])
        return {"words": asdict(block)["words"]}

    def _waveform(self, req: dict[str, Any]) -> dict[str, Any]:
        from engine.media.waveform import audio_peaks

        source, info, _ = self._loaded()
        start, end = float(req["start"]), float(req["end"])
        buckets = int(req.get("buckets") or 1000)
        if not info.has_audio:
            return {"peaks": [0.0] * buckets, "top": 1.0}
        peaks, top = audio_peaks(source.path, start, end, buckets, float(req.get("top") or 0) or None)
        return {"peaks": peaks, "top": top}

    # ------------------------------------------------------------------
    # Handlers
    # ------------------------------------------------------------------

    def _start_project(
        self, value: str, start: float | None, end: float | None, request: dict[str, Any], settings: Settings
    ) -> dict[str, Any]:
        """The project of this video and period, created right away if there is none."""
        from engine.media.download import is_url, local_id

        value = value.strip()
        path = Path(value).expanduser()
        if not is_url(value) and path.is_file():
            source_id, title = local_id(path), path.stem
            pid = project_id(source_id, start, end)
            if ffmpeg_available() and not self._store.exists(pid):
                try:
                    duration = probe_video(path).duration
                except Exception as exc:
                    raise ValueError(f"Este arquivo não é um vídeo que dê para abrir: {path.name}") from exc
                if duration <= 0:
                    raise ValueError(f"Este arquivo não é um vídeo que dê para abrir: {path.name}")
        else:
            # A local file that was already moved into a project is known by the path it had.
            known = source_key(value) if is_url(value) else self._store.source_id(value)
            if known is None:
                raise FileNotFoundError(f"O arquivo não existe nem é uma URL: {value}")
            source_id, title = known, value if is_url(value) else path.stem
            pid = self._store.find(value, start, end) or project_id(source_id, start, end)
        for name in ("videos", "transcripts", "clips"):  # left by older versions and by the command line
            prune_expired(settings.cache_dir / name, settings.cache_ttl_days, self._store.video_stems())
        if self._store.exists(pid):
            try:
                return self._store.load(pid)[0]
            except ValueError as exc:
                self.log(str(exc), level="warn")
        project = {
            "id": pid,
            "source": {"path": "", "id": source_id, "title": title, "original": value},
            "period": [start, end],
            "request": request,
            "stage": "download",
            "duration": 0.0,
            "clips": [],
            "others": [],
            "plans": {},
        }
        self._store.save(project)
        return project

    def _bring_video(
        self, project: dict[str, Any], on_progress: Callable[[float, str], None], log: Callable[..., None]
    ) -> None:
        """Get the video of ``project`` into its folder, from wherever it is."""
        from engine.media.download import get_source, is_url

        store, info = self._store, project["source"]
        value = str(info.get("original") or "")
        if not store.has_video(project):
            path = Path(info["path"]) if info.get("path") else None  # where an older version left it
            if path is None or not path.is_file():
                other = store.video_of(info["id"])
                path = Path(other["path"]) if other else None
            if path is None and not is_url(value):
                path = Path(value).expanduser()
            if path is None:
                found = get_source(value, log=log, progress=on_progress, target_dir=store.folder(project["id"]))
                info.update(title=found.title, path=str(found.path), file=found.path.name)
                store.save(project)
            else:
                if not path.is_file():
                    raise FileNotFoundError(f"O arquivo não existe nem é uma URL: {value}")
                log(f"Guardando no projeto: {path}")
                store.put_video(project, path, progress=on_progress, log=log)
            with self._state:
                # An autosave of the open project must not bring the old place back.
                if self._project is not None and self._project["id"] == project["id"]:
                    self._project["source"] = dict(info)

    def _set_stage(self, project: dict[str, Any], stage: str, transcript: dict[str, Any] | None = None) -> None:
        """Remember how far an unfinished analysis got. A finished project stays as it is."""
        if project.get("stage", READY) != READY:
            project["stage"] = stage
            self._store.save(project, transcript)

    def _enqueue(self, req: dict[str, Any]) -> dict[str, Any]:
        """Put an analysis in the queue. Its project exists from this moment on."""
        source = str(req.get("source") or "").strip()
        if not source:
            raise ValueError("Informe uma URL do YouTube ou um arquivo de vídeo local.")
        settings = settings_from_dict(req.get("settings"))
        if settings.min_seconds <= 0 or settings.max_seconds <= 0 or settings.min_seconds > settings.max_seconds:
            raise ValueError("Verifique as durações mínima e máxima.")
        manual = req.get("manual") or None
        manual_range: tuple[str, str] | None = None
        if manual and manual.get("start") and manual.get("end"):
            manual_range = (str(manual["start"]), str(manual["end"]))
            parse_time(manual_range[0])
            parse_time(manual_range[1])

        period = req.get("range") or {}
        start_raw, end_raw = (str(period.get(k) or "").strip() for k in ("start", "end"))
        start = parse_time(start_raw) if start_raw else None
        end = parse_time(end_raw) if end_raw else None
        if start is not None and end is not None and end <= start:
            raise ValueError("O fim do período da mensagem deve ser maior que o início.")
        if not ffmpeg_available():
            raise RuntimeError("FFmpeg não encontrado. Instale o FFmpeg completo e reabra o aplicativo.")

        request = {"source": source, "manual": manual, "range": period or None}
        with self._enqueuing:
            project = self._start_project(source, start, end, request, settings)
            item = Analysis(
                project=project,
                settings=settings,
                output_dir=Path(str(req.get("output_dir") or "output").strip()),
                source=source,
                manual=manual_range,
                period=(start, end),
                request=request,
            )
            self._queue.add(item)
        return {"id": item.id, "project": project["id"]}

    def _item_log(self, item: Analysis) -> Callable[..., None]:
        """Log that says which video it is about when there is more than one in the queue."""

        def log(*args, level: str = "info", **_kwargs) -> None:
            name = [f"[{item.title[:40]}]"] if len(self._queue.to_list()) > 1 else []
            self.log(*name, *args, level=level)

        return log

    def _fetch(self, item: Analysis) -> None:
        """First step of an analysis: the video inside the project."""

        def on_progress(pct: float, detail: str) -> None:
            item.check_cancel()
            self._queue.report(item, "download", pct, detail)

        self._queue.report(item, "download", status="Obtendo vídeo...")
        self._bring_video(item.project, on_progress, self._item_log(item))
        self._set_stage(item.project, "transcribe")

    def _analyze(self, item: Analysis) -> None:
        """Second step: transcript and suggested clips, saved in the project."""
        from engine.ai.llm import grade_clips
        from engine.media.align import ensure_aligned
        from engine.media.transcribe import cache_path, engine_label, transcribe

        log, report = self._item_log(item), partial(self._queue.report, item)
        project, pid = item.project, item.project["id"]
        path = Path(project["source"]["path"])
        source = Source(
            path=path, id=project["source"]["id"], title=project["source"].get("title") or "", original=item.source
        )
        # What is asked of Whisper and of the AI is kept with the project, for as long as it exists.
        settings = replace(item.settings, cache_dir=self._store.folder(pid), cache_ttl_days=_FOREVER)
        info = probe_video(path)
        duration = info.duration
        range_start, range_end = item.period

        if range_start is not None and range_start >= duration:
            raise ValueError(
                f"Início do período ({format_time(range_start)}) ultrapassa a duração do vídeo ({format_time(duration)})."
            )
        if range_end is not None and range_end > duration:
            range_end = duration
        if range_start is not None or range_end is not None:
            r_s = format_time(range_start or 0.0)
            r_e = format_time(range_end if range_end is not None else duration)
            log(f"Processando apenas o período selecionado: {r_s} → {r_e}")

        local = settings.whisper_engine == "faster-whisper" and not settings.use_whisper_api
        report(
            "transcribe",
            detail="Preparando áudio / modelo..." if local else "Aguarde a transcrição...",
            indeterminate=not local,
            status=f"Transcrevendo com {engine_label(settings)}...",
        )
        cached = cache_path(source.id, settings, start=range_start, end=range_end)
        if project.get("stage", READY) == READY and settings.use_cache and not cached.parent.is_dir():
            write_json(cached, self._store.load(pid)[1])  # from a version that kept it elsewhere
        transcript = transcribe(
            path,
            source.id,
            settings,
            log=log,
            progress=lambda pct, det: report("transcribe", pct, det),
            start=range_start,
            end=range_end,
            cancel_event=item.cancel,
        )
        report("transcribe", detail="Ouvindo o áudio...", indeterminate=True, status="Ajustando a legenda à voz...")
        if ensure_aligned(transcript, path) and settings.use_cache:
            write_json(cached, transcript)
        self._set_stage(project, "clips", transcript)
        transcript_file = item.output_dir / f"{slugify(source.title, 'video')}-transcricao.txt"
        transcript_file.parent.mkdir(parents=True, exist_ok=True)
        transcript_file.write_text(f"Origem: {item.source}\n{transcript['text']}\n", encoding="utf-8")
        log(f"Transcrição salva em: {transcript_file}")
        item.check_cancel()

        others: list[Clip] = []
        if item.manual is not None:
            clip = Clip(parse_time(item.manual[0]), parse_time(item.manual[1]), title="Trecho manual")
            problems = validate_clip(clip, duration, 0, float("inf"))
            if problems:
                raise ValueError("; ".join(problems))
            proposals = [clip]
            log(f"Trecho manual validado: {format_time(clip.start)} → {format_time(clip.end)}")
        else:
            no_ai = settings.backend == "none"
            report(
                "llm",
                detail="Analisando a transcrição...",
                indeterminate=True,
                status="Escolhendo trechos..." if no_ai else f"Consultando IA ({settings.llm_model})...",
            )
            try:
                proposals, others = self._cancellable(
                    lambda: grade_clips(
                        transcript["segments"],
                        settings,
                        duration=duration,
                        log=log,
                        progress=lambda pct, detail: report("llm", pct, detail),
                        cancel_event=item.cancel,
                    ),
                    item.check_cancel,
                )
            except Exception as exc:
                item.check_cancel()
                # Transcribing may have taken an hour: never throw it away because the AI is down.
                message = f"A IA falhou, então os trechos foram escolhidos sem IA. Motivo: {str(exc)[:200]}"
                log(message, level="warn")
                self.emit({"type": "notice", "level": "warn", "message": f"“{item.title}”: {message}"})
                proposals, others = grade_clips(
                    transcript["segments"], replace(settings, backend="none"), duration=duration, log=log
                )
            total = len(proposals) + len(others)
            if proposals:
                log(f"{len(proposals)} de {total} trecho(s) com nota {settings.min_score:g} ou mais.")
            elif others:
                log(
                    f"Nenhum dos {total} trechos chegou à nota {settings.min_score:g}. "
                    f"A maior foi {max(c.score for c in others):g}. Veja todos em Propostas.",
                    level="warn",
                )
            else:
                log("Nenhum trecho válido encontrado. Adicione manualmente.", level="warn")
        item.check_cancel()

        clips = [{**c.to_dict(), "id": new_id(), "selected": True, "exact": False} for c in proposals]
        rejected = [{**c.to_dict(), "id": new_id(), "selected": True, "exact": False} for c in others]
        with self._state:
            # The user may have been editing this same project all along: start from how it is now.
            is_open = self._project is not None and self._project["id"] == pid
            plans: dict[str, Any] = {}
            current = project
            if project.get("stage", READY) == READY:
                try:
                    current = self._project if is_open else self._store.load(pid)[0]
                    plans = current.get("plans") or {}
                    clips = merge_clips(current.get("clips") or [], plans, clips)
                    plans = {c["id"]: plans[c["id"]] for c in clips if c["id"] in plans}
                except ValueError as exc:
                    log(str(exc), level="warn")
            finished = {
                **current,
                "source": project["source"],
                "request": item.request,
                "period": [range_start, range_end],
                "stage": READY,
                "duration": duration,
                "transcript_file": str(transcript_file),
                "transcript_cache": cached.relative_to(settings.cache_dir).as_posix() if settings.use_cache else "",
                "clips": clips,
                "others": rejected,
                "plans": plans,
            }
            self._store.save(finished, transcript)
            if is_open:
                self._load_project(finished, transcript, info)
                self._emit_analyzed("")
        self.emit(
            {
                "type": "project_ready",
                "id": item.id,
                "data": {
                    "project": pid,
                    "title": item.title,
                    "clips": len(clips),
                    "others": len(rejected),
                    "open": is_open,
                },
            }
        )

    def _analysis_failed(self, item: Analysis) -> None:
        self.log(f"Falha ao analisar “{item.title}”: {item.message}", level="error")
        self.emit({"type": "notice", "level": "error", "message": f"“{item.title}”: {item.message}"})

    def _load_project(self, project: dict[str, Any], transcript: dict[str, Any], info: VideoInfo) -> None:
        """Make ``project`` the open one."""
        source = project["source"]
        path = Path(source["path"])
        with self._state:
            if self._source is not None and self._source.path != path:
                self._cleanup_source()
            self._source = Source(
                path=path, id=source["id"], title=source.get("title") or "", original=source.get("original") or ""
            )
            self._source_input = source.get("original") or ""
            self._info, self._duration = info, info.duration
            self._project, self._transcript = project, transcript
            # Corrections go there too: a new analysis starts from the corrected text.
            cached = str(project.get("transcript_cache") or "")
            file = self._store.folder(project["id"]) / cached
            self._transcript_cache_file = file if cached and file.is_file() else None
            text = project.get("transcript_file")
            self._transcript_file = Path(text) if text else None

    def _emit_analyzed(self, req_id: str, opened: bool = False) -> None:
        """Send the whole project to the interface, after an analysis or when reopening it."""
        with self._state:
            project, info = self._project, self._info
            self.emit(
                {
                    "type": "analyzed",
                    "id": req_id,
                    "data": {
                        "project": project["id"],
                        "title": project_title(project),
                        "opened": opened,
                        "source": project["source"],
                        "duration": project["duration"],
                        "video": asdict(info),
                        "transcript_file": project.get("transcript_file") or "",
                        "segments": [
                            {"start": float(seg["start"]), "end": float(seg["end"]), "text": str(seg["text"])}
                            for seg in self._transcript["segments"]
                        ],
                        "proposals": project["clips"],
                        "others": project.get("others") or [],
                        "plans": project.get("plans") or {},
                    },
                }
            )

    def _file_progress(self, pct: float, detail: str) -> None:
        self._check_cancel()
        self.progress("project", pct, detail)

    def _handle_export(self, req_id: str, req: dict[str, Any]) -> None:
        path = Path(str(req.get("path") or ""))
        if not path.name:
            raise ValueError("Escolha onde salvar o projeto.")
        pid = str(req.get("project") or "")
        self._job_project = pid
        self.status("Exportando o projeto...")
        export_project(self._store, pid, path, app_settings(), progress=self._file_progress)
        self.progress("project", 100.0, path.name)
        self.status("Projeto exportado")
        self.emit({"type": "exported", "id": req_id, "data": {"path": str(path)}})

    def _handle_import(self, req_id: str, req: dict[str, Any]) -> None:
        self.status("Importando o projeto...")
        pid = import_project(self._store, Path(str(req.get("path") or "")), progress=self._file_progress)
        self.progress("project", 100.0)
        self.status("Projeto importado")
        self.emit({"type": "imported", "id": req_id, "data": {"project": pid}})

    def _handle_update_transcript(self, req_id: str, req: dict[str, Any]) -> None:
        if self._transcript is None:
            raise RuntimeError("Nenhuma transcrição carregada para editar.")
        edits = req.get("edits") or []
        segments = self._transcript.get("segments") or []
        updated = 0
        for item in edits:
            try:
                idx = int(item["index"])
                new_text = str(item.get("text") or "")
            except (KeyError, TypeError, ValueError):
                continue
            if 0 <= idx < len(segments):
                segments[idx] = apply_segment_text_edit(segments[idx], new_text)
                updated += 1
        if updated == 0:
            self.emit({"type": "transcript_updated", "id": req_id, "data": {"count": 0}})
            return

        self._transcript["segments"] = segments
        self._transcript["text"] = " ".join(s["text"] for s in segments if s.get("text"))

        if self._transcript_cache_file is not None:
            try:
                self._transcript_cache_file.parent.mkdir(parents=True, exist_ok=True)
                self._transcript_cache_file.write_text(
                    json.dumps(self._transcript, ensure_ascii=False),
                    encoding="utf-8",
                )
            except OSError:
                pass
        if self._transcript_file is not None:
            try:
                self._transcript_file.write_text(
                    f"Origem: {self._source_input}\n{self._transcript['text']}\n",
                    encoding="utf-8",
                )
            except OSError:
                pass

        # Clips whose captions weren't touched by hand follow the corrected transcript.
        plans: dict[str, Any] = {}
        settings = settings_from_dict(app_settings())
        with self._state:
            if self._project is not None:
                for clip_id, raw in (self._project.get("plans") or {}).items():
                    if raw.get("captions_edited"):
                        continue
                    plan = EditPlan.from_dict(raw)
                    plan.captions = build_blocks(
                        segments, plan.start, plan.end, plan.captions_max_words, fits_for(plan, settings)
                    )
                    plan.captions_fit = caption_fit(plan, settings)
                    plans[clip_id] = plan.to_dict()
                self._project.setdefault("plans", {}).update(plans)
                self._store.save(self._project, self._transcript)

        self.log(f"Transcrição atualizada ({updated} trecho(s) ajustado(s)).")
        self.emit({"type": "transcript_updated", "id": req_id, "data": {"count": updated, "plans": plans}})

    def _complete_translations(
        self, req_id: str, jobs: list[Job], settings: Settings, pid: str, spoken: str
    ) -> None:
        """Fill in what the clips are missing, saving and reporting every step."""

        def save_job(job: Job) -> None:
            self._save_translation(pid, job.plan)
            data = {"clip_id": job.plan.clip_id, "translation": job.plan.to_dict()["translation"]}
            self.emit({"type": "translated", "id": req_id, "data": data})

        complete(
            jobs,
            settings,
            self._store.dub_dir(pid),
            spoken=spoken,
            log=self.log,
            progress=lambda pct, detail: self.progress("translate", pct, detail),
            cancel_event=self._cancel_event,
            save=save_job,
        )

    def _handle_translate(self, req_id: str, req: dict[str, Any]) -> None:
        """Translate and dub selected clips, emitting ``translated`` on each saved step."""
        self._loaded()
        items = req.get("items") or []
        if not items:
            raise ValueError("Selecione pelo menos um trecho para traduzir.")
        settings = settings_from_dict(req.get("settings"))
        with self._state:
            pid = self._project["id"]
            spoken = str(self._transcript.get("language") or "")

        jobs: list[Job] = []
        for item in items:
            raw = item["clip"]
            clip = _clip_from_payload(raw)
            plan = EditPlan.from_dict(item["plan"])
            if not plan.clip_id:
                plan.clip_id = str(raw.get("id") or "")
            jobs.append(Job(plan=plan, title=clip.title, description=clip.description, hashtags=list(clip.hashtags)))

        self._complete_translations(req_id, jobs, settings, pid, spoken)
        for job in jobs:
            if job.error:  # everything done so far is saved; the editor shows which sentence to fix
                self.emit({"type": "notice", "level": "warn", "message": f"“{job.title}”: {job.error}"})
        self.status("Tradução concluída")

    def _handle_render(self, req_id: str, req: dict[str, Any]) -> None:
        """Render clips. Each item is ``{"clip": {...}, "plan": {...} | null}``; no plan = automatic."""
        source, info, segments = self._loaded()
        items = req.get("items") or []
        if not items:
            raise ValueError("Selecione pelo menos um trecho para renderizar.")
        settings = settings_from_dict(req.get("settings"))
        folder = Path(str(req.get("output_dir") or "output"))
        rendered: list[dict[str, str]] = []
        failures: list[tuple[str, str]] = []
        total = len(items)
        legacy = settings.render_engine == "moviepy"
        with self._state:
            pid = self._project["id"]
            spoken = str(self._transcript.get("language") or "")

        if legacy:
            for item in items:
                raw_plan = item.get("plan")
                if not raw_plan:
                    continue
                tr = EditPlan.from_dict(raw_plan).translation
                if tr is not None and tr.active:
                    raise RuntimeError(_MOVIEPY_TRANSLATION_ERROR)
            self.log("O motor MoviePy não aplica os ajustes da aba Edição.", level="warn")

        prepared: list[tuple[Clip, str, EditPlan | None, Job | None]] = []
        if legacy:
            for item in items:
                raw = item["clip"]
                prepared.append((_clip_from_payload(raw), str(raw.get("id") or ""), None, None))
        else:
            jobs_to_complete: list[Job] = []
            for i, item in enumerate(items, 1):
                self._check_cancel()
                raw = item["clip"]
                clip = _clip_from_payload(raw)
                clip_id = str(raw.get("id") or "")

                def report_plan(pct: float, detail: str, idx: int = i) -> None:
                    self.progress("render", pct, f"[{idx}/{total}] {detail}")

                if item.get("plan"):
                    plan = EditPlan.from_dict(item["plan"])
                else:
                    plan = self._make_plan(raw, settings, progress=report_plan, cancel_event=self._cancel_event)
                if not plan.clip_id:
                    plan.clip_id = clip_id
                job = Job(plan=plan, title=clip.title, description=clip.description, hashtags=list(clip.hashtags))
                prepared.append((clip, clip_id, plan, job))
                if plan.translation is not None and plan.translation.active:
                    jobs_to_complete.append(job)

            if jobs_to_complete:
                self._complete_translations(req_id, jobs_to_complete, settings, pid, spoken)

        for i, (clip, clip_id, plan, job) in enumerate(prepared, 1):
            self._check_cancel()
            if job is not None and job.error:
                failures.append((clip.title, job.error))
                self.log(f"Falha ao renderizar '{clip.title}': {job.error}", level="error")
                continue

            if plan is not None and plan.translation is not None and plan.translation.active:
                if plan.translation.title.strip():
                    clip.title = plan.translation.title.strip()
                    clip.description = plan.translation.description
                    clip.hashtags = list(plan.translation.hashtags)

            def report(pct: float, detail: str, idx: int = i) -> None:
                self.progress("render", pct, f"[{idx}/{total}] {detail}")

            self.status(f"Renderizando corte {i}/{total}...")
            report(0.0, clip.title)
            path = unique_path(folder, slugify(clip.title))
            try:
                if legacy:
                    from moviepy import VideoFileClip

                    from engine.render.moviepy_render import render_clip

                    video = VideoFileClip(str(source.path))
                    try:
                        render_clip(video, clip, segments, path, settings, log=self.log, logger=None)
                    finally:
                        video.close()
                else:
                    assert plan is not None
                    regroup_if_needed(plan, settings)
                    clip.start, clip.end = plan.start, plan.end
                    render_plan(
                        source.path,
                        plan,
                        path,
                        settings,
                        info=info,
                        dub_folder=self._store.dub_dir(pid),
                        log=self.log,
                        progress=report,
                        cancel_event=self._cancel_event,
                    )
                translation = plan.translation if plan is not None else None
                dubbed = translation is not None and translation.audio
                write_metadata(path.with_suffix(".json"), clip, source, dubbed)
            except Exception as exc:
                self._check_cancel()
                failures.append((clip.title, str(exc)))
                self.log(f"Falha ao renderizar '{clip.title}': {exc}", level="error")
                continue

            rendered.append({"id": clip_id, "path": str(path)})
            self.log(f"Vídeo pronto: {path}")
            self.emit({"type": "clip_rendered", "id": req_id, "data": rendered[-1]})
            language = translation.language if translation is not None and translation.active else ""
            try:
                self._publisher.add(path, clip.to_dict(), dubbed, f"{pid}/{clip_id}/{language}" if clip_id else "")
            except OSError as exc:  # the video is ready all the same
                self.log(f"O vídeo não entrou na aba Publicar: {exc}", level="warn")

            def _mark_rendered(project: dict[str, Any], cid: str = clip_id, out_path: str = str(path)) -> None:
                for c in project["clips"]:
                    if c.get("id") == cid:
                        c["rendered"] = out_path

            self._update_project(pid, _mark_rendered)

        if rendered:
            self.emit({"type": "rendered", "id": req_id, "data": {"paths": [r["path"] for r in rendered]}})
        if failures:
            details = "\n".join(f"- {title}: {reason}" for title, reason in failures)
            raise RuntimeError(f"Alguns cortes não puderam ser renderizados:\n{details}")
        self.progress("render", 100.0, f"{len(rendered)} vídeo(s) salvo(s)")
        self.status("Renderização concluída!")

    def handle_command(self, line: str) -> bool:
        """Process one JSON command line. Returns False when the loop should exit."""
        line = line.strip()
        if not line:
            return True
        try:
            req = json.loads(line)
        except ValueError as exc:
            self.emit({"type": "error", "id": "", "message": f"JSON inválido: {exc}"})
            return True

        req_id = str(req.get("id") or "")
        cmd = str(req.get("cmd") or "").strip().lower()

        if cmd == "ping":
            self.emit({"type": "pong", "id": req_id, "version": __version__})
        elif cmd in self._requests:
            self._run_request(req_id, cmd, req)
        elif cmd == "probe":
            try:
                info = probe_video(Path(str(req.get("path") or "")))
                self.emit({"type": "probe", "id": req_id, "data": asdict(info)})
            except Exception as exc:
                self.emit({"type": "error", "id": req_id, "message": str(exc)})
        elif cmd == "update_transcript":
            try:
                self._handle_update_transcript(req_id, req)
            except Exception as exc:
                self.emit({"type": "error", "id": req_id, "message": str(exc)})
        elif cmd == "translate":
            self._run_job(req_id, cmd, lambda: self._handle_translate(req_id, req))
        elif cmd == "export_project":
            self._run_job(req_id, cmd, lambda: self._handle_export(req_id, req))
        elif cmd == "import_project":
            self._run_job(req_id, cmd, lambda: self._handle_import(req_id, req))
        elif cmd == "render":
            self._run_job(req_id, cmd, lambda: self._handle_render(req_id, req))
        elif cmd == "cancel":
            if self._is_busy():
                # The running job emits "done" when it really stops; until then the UI stays busy.
                self._cancel_event.set()
                self.status("Cancelando...")
            else:
                self.emit({"type": "done", "id": req_id, "cmd": cmd})
        elif cmd == "quit":
            self.close()
            self.emit({"type": "done", "id": req_id, "cmd": cmd})
            return False
        else:
            self.emit({"type": "error", "id": req_id, "message": f"Comando desconhecido: {cmd!r}"})
        return True


def _preload_native_modules() -> None:
    """Import C-extension libs on the main thread before reading stdin pipes.

    On Windows, first-time imports of numpy/ctranslate2/faster_whisper inside a
    background thread while the main thread holds the stdin read lock can deadlock
    inside DLL initialization (``numpy._core.multiarray``).
    """
    for mod in (
        "numpy",
        "PIL.Image",
        "PIL.ImageColor",
        "ctranslate2",
        "faster_whisper",
        "cv2",
        "httpx",
        "google.genai",
        "google.genai.types",
    ):
        try:
            __import__(mod)
        except Exception:
            pass


def main() -> int:
    # Ensure strict UTF-8 on Windows pipes and keep stdout reserved for NDJSON events.
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    protocol_out = sys.stdout
    if hasattr(protocol_out, "reconfigure"):
        protocol_out.reconfigure(encoding="utf-8")
    sys.stdout = sys.stderr

    _preload_native_modules()

    server = BridgeServer(protocol_out)
    has_ff = ffmpeg_available()
    server.emit(
        {
            "type": "ready",
            "version": __version__,
            "ffmpeg": has_ff,
            "encoder": detect_video_encoder("auto") if has_ff else "moviepy",
            # Optional engines that the installer leaves out: the interface only offers what exists.
            "optional": {"openai-whisper": installed("whisper"), "moviepy": installed("moviepy")},
        }
    )

    try:
        for line in sys.stdin:
            if not server.handle_command(line):
                break
    except KeyboardInterrupt:
        pass
    finally:
        server.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
