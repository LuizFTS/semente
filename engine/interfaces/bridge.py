"""NDJSON (JSON Lines) bridge over stdin/stdout for desktop UIs (e.g. Wails / Go + Angular).

Run with::

    python -m semente.interfaces.bridge

Every line written to stdout is a single JSON object (UTF-8). Any accidental third-party
prints are redirected to stderr so the protocol stream stays strictly parseable.
"""

from __future__ import annotations

import atexit
import json
import shutil
import sys
import threading
from dataclasses import asdict
from pathlib import Path
from typing import Any

from semente import __version__
from semente.render.captions import apply_segment_text_edit
from semente.interfaces.cli import output_paths, write_metadata
from semente.ai.clips import Clip, validate_clip
from semente.core.config import Settings, SubtitleStyle, VideoGrade
from semente.media.download import Source
from semente.render.ffmpeg_render import detect_video_encoder, ffmpeg_available, probe_video, render_clip_ffmpeg
from semente.core.timeparse import format_time, parse_time


def settings_to_dict(s: Settings) -> dict[str, Any]:
    data = asdict(s)
    data["cache_dir"] = str(s.cache_dir)
    return data


def settings_from_dict(raw: dict[str, Any] | None) -> Settings:
    base = Settings.from_env()
    if not raw:
        return base

    sub_raw = raw.get("subtitles") or {}
    sub = SubtitleStyle(
        font=(sub_raw.get("font") or None),
        size=float(sub_raw.get("size", base.subtitles.size)),
        color=str(sub_raw.get("color", base.subtitles.color) or "white"),
        highlight=str(sub_raw.get("highlight", base.subtitles.highlight) or "#FFD400"),
        stroke_color=str(sub_raw.get("stroke_color", base.subtitles.stroke_color) or "black"),
        stroke=float(sub_raw.get("stroke", base.subtitles.stroke)),
        position=float(sub_raw.get("position", base.subtitles.position)),
        max_words=max(1, int(sub_raw.get("max_words", base.subtitles.max_words))),
        uppercase=bool(sub_raw.get("uppercase", base.subtitles.uppercase)),
        animate=bool(sub_raw.get("animate", base.subtitles.animate)),
        shadow=bool(sub_raw.get("shadow", base.subtitles.shadow)),
        pill=bool(sub_raw.get("pill", base.subtitles.pill)),
    )

    grade_raw = raw.get("grade") or {}
    grade = VideoGrade(
        preset=str(grade_raw.get("preset", base.grade.preset)).strip().lower() or "clean",
        brightness=float(grade_raw.get("brightness", base.grade.brightness)),
        contrast=float(grade_raw.get("contrast", base.grade.contrast)),
        saturation=float(grade_raw.get("saturation", base.grade.saturation)),
        gamma=float(grade_raw.get("gamma", base.grade.gamma)),
        sharpness=float(grade_raw.get("sharpness", base.grade.sharpness)),
        warmth=float(grade_raw.get("warmth", base.grade.warmth)),
        denoise=bool(grade_raw.get("denoise", base.grade.denoise)),
        protect_highlights=bool(grade_raw.get("protect_highlights", base.grade.protect_highlights)),
    )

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
        count=max(1, int(raw.get("count", base.count))),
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
        render_engine=str(raw.get("render_engine", base.render_engine)).strip().lower() or "ffmpeg",
        video_encoder=str(raw.get("video_encoder", base.video_encoder)).strip().lower() or "auto",
        grade=grade,
    )


def _clip_from_payload(d: dict[str, Any]) -> Clip:
    start = parse_time(d["start"]) if isinstance(d["start"], str) else float(d["start"])
    end = parse_time(d["end"]) if isinstance(d["end"], str) else float(d["end"])
    tags = d.get("hashtags") or []
    if isinstance(tags, str):
        tags = tags.split()
    return Clip(
        start=start,
        end=end,
        title=str(d.get("title") or "").strip(),
        reason=str(d.get("reason") or "").strip(),
        score=float(d.get("score") or 0.0),
        description=str(d.get("description") or "").strip(),
        hashtags=[t if str(t).startswith("#") else f"#{t}" for t in tags if str(t).strip()],
    )


class BridgeServer:
    def __init__(self, out_stream) -> None:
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
        atexit.register(self._cleanup_source)

    def emit(self, event: dict[str, Any]) -> None:
        line = json.dumps(event, ensure_ascii=False)
        with self._write_lock:
            self._out.write(line + "\n")
            self._out.flush()

    def log(self, *args, level: str = "info", **_kwargs) -> None:
        self.emit({"type": "log", "level": level, "message": " ".join(str(a) for a in args)})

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

    # ------------------------------------------------------------------
    # Handlers
    # ------------------------------------------------------------------

    def _handle_analyze(self, req_id: str, req: dict[str, Any]) -> None:
        source_str = str(req.get("source") or "").strip()
        output_str = str(req.get("output") or "short_con_subs.mp4").strip()
        if not source_str:
            raise ValueError("Informe uma URL do YouTube ou um arquivo de vídeo local.")
        settings = settings_from_dict(req.get("settings"))
        if settings.min_seconds <= 0 or settings.max_seconds <= 0 or settings.min_seconds > settings.max_seconds:
            raise ValueError("Verifique as durações mínima e máxima.")
        manual = req.get("manual")
        manual_range: tuple[str, str] | None = None
        if manual and manual.get("start") and manual.get("end"):
            manual_range = (str(manual["start"]), str(manual["end"]))
            parse_time(manual_range[0])
            parse_time(manual_range[1])

        range_req = req.get("range") or {}
        range_start_raw = str(range_req.get("start") or "").strip()
        range_end_raw = str(range_req.get("end") or "").strip()
        range_start = parse_time(range_start_raw) if range_start_raw else None
        range_end = parse_time(range_end_raw) if range_end_raw else None
        if range_start is not None and range_end is not None and range_end <= range_start:
            raise ValueError("O fim do período da mensagem deve ser maior que o início.")

        from semente.media.download import get_source
        from semente.ai.llm import find_clips, format_transcript
        from semente.media.transcribe import cache_path, engine_label, transcribe

        self._cleanup_source()
        output = Path(output_str)

        self.status("Obtendo vídeo...")
        self.progress("download", 0.0, "")
        source = get_source(
            source_str,
            log=self.log,
            progress=lambda pct, det: self.progress("download", pct, det),
            cache_dir=settings.cache_dir,
            cache_ttl_days=settings.cache_ttl_days,
            use_cache=settings.use_cache,
        )
        self._source = source
        self._source_input = source_str

        if self._cancel_event.is_set():
            raise RuntimeError("Operação cancelada pelo usuário.")

        if ffmpeg_available():
            duration = probe_video(source.path).duration
        else:
            from moviepy import VideoFileClip

            v = VideoFileClip(str(source.path))
            try:
                duration = float(v.duration)
            finally:
                v.close()
        self._duration = duration

        if range_start is not None and range_start >= duration:
            raise ValueError(
                f"Início do período ({format_time(range_start)}) ultrapassa a duração do vídeo ({format_time(duration)})."
            )
        if range_end is not None and range_end > duration:
            range_end = duration
        if range_start is not None or range_end is not None:
            r_s = format_time(range_start or 0.0)
            r_e = format_time(range_end if range_end is not None else duration)
            self.log(f"Processando apenas o período selecionado: {r_s} → {r_e}")

        self.status(f"Transcrevendo com {engine_label(settings)}...")
        if settings.whisper_engine == "faster-whisper" and not settings.use_whisper_api:
            self.progress("transcribe", 0.0, "Preparando áudio / modelo...")
        else:
            self.progress("transcribe", None, "Aguarde a transcrição...", indeterminate=True)

        transcript = transcribe(
            source.path,
            source.id,
            settings,
            log=self.log,
            progress=lambda pct, det: self.progress("transcribe", pct, det),
            start=range_start,
            end=range_end,
            cancel_event=self._cancel_event,
        )
        self._transcript = transcript
        self._transcript_cache_file = (
            cache_path(source.id, settings, start=range_start, end=range_end)
            if settings.use_cache
            else None
        )

        transcript_file = output.parent / "transcripcion_completa.txt"
        transcript_file.parent.mkdir(parents=True, exist_ok=True)
        transcript_file.write_text(f"URL: {source_str}\n{transcript['text']}\n", encoding="utf-8")
        self._transcript_file = transcript_file
        self.log(f"Transcrição salva em: {transcript_file}")

        if self._cancel_event.is_set():
            raise RuntimeError("Operação cancelada pelo usuário.")

        if manual_range is not None:
            clip = Clip(parse_time(manual_range[0]), parse_time(manual_range[1]), title="Trecho manual")
            problems = validate_clip(clip, duration, 0, float("inf"))
            if problems:
                raise ValueError("; ".join(problems))
            proposals = [clip]
            self.log(f"Trecho manual validado: {format_time(clip.start)} → {format_time(clip.end)}")
        else:
            self.status(f"Consultando IA ({settings.llm_model})...")
            self.progress("llm", None, "Analisando pregação...", indeterminate=True)
            proposals = find_clips(transcript["segments"], settings, duration=duration, log=self.log)
            if proposals:
                self.log(f"{len(proposals)} proposta(s) encontrada(s).")
            else:
                self.log("A IA não propôs nenhum trecho válido. Adicione manualmente.", level="warn")

        self.progress("llm", 100.0, f"Vídeo: {format_time(duration)}")
        self.status("Análise concluída")
        self.emit(
            {
                "type": "analyzed",
                "id": req_id,
                "data": {
                    "source": {
                        "path": str(source.path),
                        "id": source.id,
                        "title": source.title,
                        "original": source.original,
                    },
                    "duration": duration,
                    "transcript_file": str(transcript_file),
                    "formatted_transcript": format_transcript(transcript["segments"]),
                    "segments": [
                        {
                            "start": float(seg["start"]),
                            "end": float(seg["end"]),
                            "text": str(seg["text"]),
                        }
                        for seg in transcript["segments"]
                    ],
                    "language": transcript.get("language"),
                    "proposals": [c.to_dict() for c in proposals],
                },
            }
        )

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
                    f"URL: {self._source_input}\n{self._transcript['text']}\n",
                    encoding="utf-8",
                )
            except OSError:
                pass

        self.log(f"Transcrição atualizada ({updated} trecho(s) ajustado(s)) e salva no cache.")
        self.emit({"type": "transcript_updated", "id": req_id, "data": {"count": updated}})

    def _handle_render(self, req_id: str, req: dict[str, Any]) -> None:
        if self._source is None or self._transcript is None:
            raise RuntimeError("Execute 'analyze' antes de renderizar.")
        raw_clips = req.get("clips") or []
        if not raw_clips:
            raise ValueError("Selecione pelo menos um trecho para renderizar.")

        clips = [_clip_from_payload(c) for c in raw_clips]
        output = Path(str(req.get("output") or "short_con_subs.mp4"))
        settings = settings_from_dict(req.get("settings"))
        segments = self._transcript["segments"]
        paths = output_paths(output, len(clips))
        rendered: list[str] = []

        use_ffmpeg = settings.render_engine == "ffmpeg" and ffmpeg_available()
        video = None
        try:
            if not use_ffmpeg:
                from moviepy import VideoFileClip

                from semente.render.moviepy_render import render_clip

                video = VideoFileClip(str(self._source.path))

            total = len(clips)
            for i, (clip, path) in enumerate(zip(clips, paths, strict=True), 1):
                if self._cancel_event.is_set():
                    raise RuntimeError("Renderização cancelada pelo usuário.")
                self.status(f"Renderizando Short {i}/{total}...")
                self.progress("render", 0.0, f"[{i}/{total}] {format_time(clip.start)} → {format_time(clip.end)}")
                self.log(
                    f"Renderizando Short {i}/{total}: {format_time(clip.start)} → {format_time(clip.end)} em {path}"
                )
                if use_ffmpeg:
                    render_clip_ffmpeg(
                        self._source.path,
                        clip,
                        segments,
                        path,
                        settings,
                        log=self.log,
                        progress=lambda pct, det, idx=i: self.progress("render", pct, f"[{idx}/{total}] {det}"),
                        cancel_event=self._cancel_event,
                    )
                else:
                    render_clip(video, clip, segments, path, settings, log=self.log, logger=None)
                    self.progress("render", 100.0, f"[{i}/{total}] concluído")
                write_metadata(path.with_suffix(".json"), clip, self._source)
                rendered.append(str(path))
                self.log(f"Vídeo pronto: {path}")
        finally:
            if video is not None:
                video.close()

        self.progress("render", 100.0, f"{len(rendered)} vídeo(s) salvo(s)")
        self.status("Renderização concluída!")
        self.emit({"type": "rendered", "id": req_id, "data": {"paths": rendered}})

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
        elif cmd == "get_settings":
            self.emit({"type": "settings", "id": req_id, "data": settings_to_dict(Settings.from_env())})
        elif cmd == "probe":
            try:
                info = probe_video(Path(str(req.get("path") or "")))
                self.emit({"type": "probe", "id": req_id, "data": asdict(info)})
            except Exception as exc:
                self.emit({"type": "error", "id": req_id, "message": str(exc)})
        elif cmd == "analyze":
            self._run_job(req_id, cmd, lambda: self._handle_analyze(req_id, req))
        elif cmd == "update_transcript":
            try:
                self._handle_update_transcript(req_id, req)
            except Exception as exc:
                self.emit({"type": "error", "id": req_id, "message": str(exc)})
        elif cmd == "render":
            self._run_job(req_id, cmd, lambda: self._handle_render(req_id, req))
        elif cmd == "cancel":
            self._cancel_event.set()
            self.log("Cancelamento solicitado...", level="warn")
            self.emit({"type": "done", "id": req_id, "cmd": cmd})
        elif cmd == "quit":
            self._cancel_event.set()
            self._cleanup_source()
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
        }
    )

    try:
        for line in sys.stdin:
            if not server.handle_command(line):
                break
    except KeyboardInterrupt:
        pass
    finally:
        server._cleanup_source()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
