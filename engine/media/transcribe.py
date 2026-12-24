"""Transcription with local Whisper, faster-whisper or a whisper.cpp server, with a disk cache.

Every engine returns a Whisper-style dict: ``{"text", "language", "segments"}`` where each
segment has ``start``, ``end``, ``text`` and, when available, ``words`` (``word``, ``start``, ``end``).
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path

from semente.core.cache import is_fresh, prune_expired
from semente.core.config import Settings
from semente.media.srt import parse_srt


def _audio_slice_args(start: float | None, end: float | None) -> list[str]:
    args: list[str] = []
    if start is not None and start > 0:
        args.extend(["-ss", f"{start:.3f}"])
    if end is not None and end > 0:
        dur = end - (start or 0.0)
        if dur > 0:
            args.extend(["-t", f"{dur:.3f}"])
    return args


def _extract_audio(
    video_path: Path,
    start: float | None = None,
    end: float | None = None,
) -> Path:
    """16 kHz mono WAV, the format whisper.cpp expects."""
    fd, wav = tempfile.mkstemp(suffix=".wav", prefix="semente-")
    os.close(fd)
    subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-y",
            "-loglevel",
            "error",
            *_audio_slice_args(start, end),
            "-i",
            str(video_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            wav,
        ],
        stdin=subprocess.DEVNULL,
        check=True,
    )
    return Path(wav)


def _load_audio(
    video_path: Path,
    start: float | None = None,
    end: float | None = None,
):
    """Decode the audio to 16 kHz mono float32 with FFmpeg (no PyAV needed)."""
    import numpy as np

    out = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-loglevel",
            "error",
            *_audio_slice_args(start, end),
            "-i",
            str(video_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-f",
            "f32le",
            "-",
        ],
        stdin=subprocess.DEVNULL,
        check=True,
        capture_output=True,
    ).stdout
    return np.frombuffer(out, dtype=np.float32)


def _shift_segments(segments: list[dict], offset: float) -> list[dict]:
    if offset <= 0:
        return segments
    shifted: list[dict] = []
    for seg in segments:
        new_seg = {
            **seg,
            "start": float(seg["start"]) + offset,
            "end": float(seg["end"]) + offset,
        }
        if seg.get("words"):
            new_seg["words"] = [
                {
                    **w,
                    "start": float(w["start"]) + offset,
                    "end": float(w["end"]) + offset,
                }
                for w in seg["words"]
            ]
        shifted.append(new_seg)
    return shifted


def _whisper_server(
    video_path: Path,
    settings: Settings,
    start: float | None = None,
    end: float | None = None,
) -> dict:
    import requests

    wav = _extract_audio(video_path, start=start, end=end)
    data = {"response_format": "srt"}
    if settings.language:
        data["language"] = settings.language
    try:
        with open(wav, "rb") as f:
            response = requests.post(
                settings.whisper_api_url,
                files={"file": ("audio.wav", f, "audio/wav")},
                data=data,
                timeout=3600,
            )
        response.raise_for_status()
    finally:
        wav.unlink(missing_ok=True)
    segments = parse_srt(response.text)
    if not segments:
        raise RuntimeError(
            f"whisper-server em {settings.whisper_api_url} não retornou segmentos SRT. "
            f"Resposta: {response.text[:200]!r}"
        )
    return {
        "text": " ".join(s["text"] for s in segments),
        "language": settings.language,
        "segments": segments,
    }


def _openai_whisper(
    video_path: Path,
    settings: Settings,
    start: float | None = None,
    end: float | None = None,
) -> dict:
    import whisper

    model = whisper.load_model(settings.whisper_model)
    audio_input = (
        _load_audio(video_path, start=start, end=end)
        if (start is not None or end is not None)
        else str(video_path)
    )
    result = model.transcribe(audio_input, word_timestamps=True, language=settings.language)
    return {
        "text": result["text"].strip(),
        "language": result.get("language"),
        "segments": [
            {
                "start": float(s["start"]),
                "end": float(s["end"]),
                "text": s["text"].strip(),
                "words": [
                    {"word": w["word"].strip(), "start": float(w["start"]), "end": float(w["end"])}
                    for w in s.get("words", [])
                ],
            }
            for s in result["segments"]
        ],
    }


def _faster_whisper(
    video_path: Path,
    settings: Settings,
    log=print,
    progress: Callable[[float, str], None] | None = None,
    start: float | None = None,
    end: float | None = None,
    cancel_event: threading.Event | None = None,
) -> dict:
    try:
        import ctranslate2
        from faster_whisper import WhisperModel
    except ImportError as exc:
        raise RuntimeError(
            "WHISPER_ENGINE=faster-whisper requer o extra: pip install 'semente[faster]'"
        ) from exc

    def _check_cancel() -> None:
        if cancel_event is not None and cancel_event.is_set():
            raise RuntimeError("Transcrição cancelada pelo usuário.")

    has_cuda = ctranslate2.get_cuda_device_count() > 0
    device = "cuda" if has_cuda else "cpu"
    cpu_threads = max(1, min(12, os.cpu_count() or 4))
    dev_label = "CUDA" if has_cuda else f"CPU {cpu_threads} threads"

    t0 = time.monotonic()
    log(f"Carregando modelo faster-whisper ({settings.whisper_model}, {dev_label})...")
    if progress is not None:
        progress(0.0, f"Carregando modelo {settings.whisper_model}...")
    model = WhisperModel(
        settings.whisper_model,
        device=device,
        compute_type="int8",
        cpu_threads=cpu_threads if not has_cuda else 0,
    )
    _check_cancel()
    log(f"   Modelo pronto ({time.monotonic() - t0:.1f}s)")

    t1 = time.monotonic()
    log("Extraindo áudio do período selecionado..." if (start or end) else "Extraindo áudio...")
    if progress is not None:
        progress(0.0, "Extraindo áudio...")
    # Pass decoded samples: faster-whisper's own decoder (PyAV) breaks with some av versions.
    audio = _load_audio(video_path, start=start, end=end)
    _check_cancel()
    audio_dur = len(audio) / 16000.0
    log(f"   Áudio pronto: {audio_dur:.0f}s ({audio.nbytes / 1e6:.1f} MB) em {time.monotonic() - t1:.1f}s")

    t2 = time.monotonic()
    log("Detectando trechos de fala (VAD)...")
    if progress is not None:
        progress(0.0, "Detectando fala (VAD)...")
    # On CPU, beam_size=1 + condition_on_previous_text=False avoids music/hallucination stalls
    # and is ~3-5x faster with near-identical accuracy for Portuguese preaching.
    raw_segments, info = model.transcribe(
        audio,
        word_timestamps=True,
        language=settings.language,
        vad_filter=True,
        beam_size=5 if has_cuda else 1,
        condition_on_previous_text=False,
    )
    _check_cancel()

    total = float(getattr(info, "duration", 0.0) or audio_dur or 0.0)
    vad_dur = float(getattr(info, "duration_after_vad", 0.0) or 0.0)
    lang = getattr(info, "language", None) or settings.language or "auto"
    if vad_dur > 0:
        log(
            f"Transcrevendo ({vad_dur / 60:.1f}m de fala em {total / 60:.1f}m de áudio, idioma: {lang}, "
            f"VAD: {time.monotonic() - t2:.1f}s)..."
        )
    else:
        log(f"Transcrevendo ({total / 60:.1f}m de áudio, idioma: {lang})...")
    if progress is not None:
        progress(0.0, "Decodificando primeiro trecho...")

    segments = []
    last_log_pct = -10.0
    for s in raw_segments:
        _check_cancel()
        text = s.text.strip()
        segments.append(
            {
                "start": float(s.start),
                "end": float(s.end),
                "text": text,
                "words": [
                    {"word": w.word.strip(), "start": float(w.start), "end": float(w.end)}
                    for w in (s.words or [])
                ],
            }
        )
        if total > 0:
            pct = min(100.0, (float(s.end) / total) * 100.0)
            snippet = (text[:36] + "…") if len(text) > 36 else text
            detail = f"{s.end:.0f}s / {total:.0f}s" + (f" • {snippet}" if snippet else "")
            if progress is not None:
                progress(pct, detail)
            else:
                print(
                    f"\rTranscrevendo... {pct:5.1f}% ({s.end:.1f}s / {total:.1f}s)",
                    end="",
                    flush=True,
                )
            if progress is not None and pct - last_log_pct >= 10.0:
                last_log_pct = pct
                log(f"   Progresso: {pct:5.1f}% ({s.end:.0f}s / {total:.0f}s)")
    if total > 0:
        detail = f"{total:.1f}s / {total:.1f}s"
        if progress is not None:
            progress(100.0, detail)
        else:
            print(f"\rTranscrevendo... 100.0% ({detail})")
    return {
        "text": " ".join(s["text"] for s in segments),
        "language": info.language,
        "segments": segments,
    }


def engine_label(settings: Settings) -> str:
    if settings.use_whisper_api:
        return f"whisper-server ({settings.whisper_api_url})"
    return f"{settings.whisper_engine} ({settings.whisper_model})"


def cache_path(
    source_id: str,
    settings: Settings,
    start: float | None = None,
    end: float | None = None,
) -> Path:
    parts = [engine_label(settings), settings.language or "auto"]
    if start is not None or end is not None:
        parts.append(f"range:{round(start or 0.0, 1)}-{round(end, 1) if end is not None else 'end'}")
    key = json.dumps(parts, sort_keys=True).encode()
    digest = hashlib.sha1(key).hexdigest()[:10]
    safe_id = "".join(c if c.isalnum() or c in "-_" else "_" for c in source_id)
    return settings.cache_dir / "transcripts" / f"{safe_id}-{digest}.json"


def transcribe(
    video_path: Path,
    source_id: str,
    settings: Settings,
    log=print,
    progress: Callable[[float, str], None] | None = None,
    start: float | None = None,
    end: float | None = None,
    cancel_event: threading.Event | None = None,
) -> dict:
    offset = float(start) if start is not None and start > 0 else 0.0
    if start is not None and end is not None and end <= start:
        raise ValueError("O fim do período da mensagem deve ser maior que o início.")

    cached = cache_path(source_id, settings, start=start, end=end)
    if settings.use_cache and is_fresh(cached, settings.cache_ttl_days):
        log(f"Transcrição em cache ({engine_label(settings)})")
        if progress is not None:
            progress(100.0, "cache")
        return json.loads(cached.read_text(encoding="utf-8"))

    log(f"Transcrevendo com {engine_label(settings)}...")
    if settings.use_whisper_api:
        result = _whisper_server(video_path, settings, start=start, end=end)
    elif settings.whisper_engine == "faster-whisper":
        result = _faster_whisper(
            video_path,
            settings,
            log=log,
            progress=progress,
            start=start,
            end=end,
            cancel_event=cancel_event,
        )
    elif settings.whisper_engine == "openai-whisper":
        result = _openai_whisper(video_path, settings, start=start, end=end)
    else:
        raise ValueError(
            f"WHISPER_ENGINE não suportado: {settings.whisper_engine!r} "
            "(use 'openai-whisper' ou 'faster-whisper')"
        )
    if not result["segments"]:
        raise RuntimeError("A transcrição está vazia: o vídeo tem voz nesse período?")

    if offset > 0:
        result["segments"] = _shift_segments(result["segments"], offset)

    if settings.use_cache and settings.cache_ttl_days > 0:
        cached.parent.mkdir(parents=True, exist_ok=True)
        prune_expired(cached.parent, settings.cache_ttl_days)
        cached.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    return result
