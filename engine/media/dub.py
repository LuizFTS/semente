"""Dubbed audio files, word-level alignment and the mixed dub track."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
import wave
from dataclasses import replace
from difflib import SequenceMatcher
from pathlib import Path

from engine.core.config import Settings
from engine.edit.dubbing import place
from engine.edit.plan import CaptionWord, EditPlan, Sentence, TimeMap
from engine.edit.sentences import sync_sentences
from engine.media.transcribe import transcribe
from engine.media.tts import Speaker
from engine.render.captions import Word, approximate_words, retime_words, segment_words
from engine.render.ffmpeg_render import MAX_INLINE_GRAPH

SAMPLE_RATE = 48000
TRIM_DB = -50
TRIM_PAD = 0.05  # keeps soft word attacks and endings intact
JOIN_GAP = 0.5  # silence inserted between sentences when aligning word times
_MATCH_MARGIN = 0.05


def _silent(*_args, **_kwargs) -> None:
    pass


def _temp_tag() -> str:
    return f"{os.getpid()}.{threading.get_ident()}"


def _word_key(text: str) -> str:
    return re.sub(r"\W+", "", text).lower() or text


def _wav_duration(path: Path) -> float:
    with wave.open(str(path), "rb") as f:
        rate = f.getframerate()
        return f.getnframes() / rate if rate > 0 else 0.0


def _read_pcm16_mono(path: Path) -> bytes:
    """Return 48 kHz mono 16-bit PCM frames for ``path``, converting via FFmpeg if needed."""
    with wave.open(str(path), "rb") as f:
        if f.getframerate() == SAMPLE_RATE and f.getnchannels() == 1 and f.getsampwidth() == 2:
            return f.readframes(f.getnframes())
    res = subprocess.run(
        [
            "ffmpeg",
            "-nostdin",
            "-v",
            "error",
            "-i",
            str(path),
            "-ar",
            str(SAMPLE_RATE),
            "-ac",
            "1",
            "-f",
            "s16le",
            "-",
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
    )
    if res.returncode != 0:
        detail = res.stderr.decode("utf-8", errors="replace").strip() or "erro desconhecido"
        raise RuntimeError(f"Não foi possível ler o áudio '{path.name}': {detail}")
    return res.stdout


def _fit_words(words: list[Word], duration: float) -> list[CaptionWord]:
    """Word times inside ``0..duration``, in order. Spread by length if clamping would erase a word."""
    out: list[CaptionWord] = []
    previous = 0.0
    for w in words:
        t0, t1 = max(previous, min(w.start, duration)), min(w.end, duration)
        if t1 - t0 < 0.001:
            text = " ".join(x.text for x in words)
            words = approximate_words({"start": 0.0, "end": duration, "text": text})
            return [CaptionWord(x.start, x.end, x.text) for x in words]
        out.append(CaptionWord(round(t0, 4), round(t1, 4), w.text))
        previous = t0
    return out


def audio_name(text: str, voice: str, speaker: Speaker, language: str) -> str:
    """Deterministic ``<16 hex>.wav`` filename for one spoken sentence."""
    payload = json.dumps(
        [text, voice, speaker.engine, speaker.model, language],
        ensure_ascii=False,
    ).encode("utf-8")
    return f"{hashlib.sha256(payload).hexdigest()[:16]}.wav"


def voice_sentence(s: Sentence, voice: str, speaker: Speaker, language: str, folder: Path) -> None:
    """Ensure ``s`` has a normalized WAV file in ``folder``; sets ``audio``, ``duration`` and clears ``words``."""
    name = audio_name(s.text, voice, speaker, language)
    target = folder / name
    if target.is_file():
        s.audio = name
        s.duration = _wav_duration(target)
        s.words = []
        return

    raw = speaker.speak(s.text, voice, language)
    if not raw:
        raise RuntimeError("O motor de voz devolveu um áudio vazio.")

    folder.mkdir(parents=True, exist_ok=True)
    tag = _temp_tag()
    tmp_in = folder / f".{name}.{tag}.in"
    tmp_out = folder / f".{name}.{tag}.tmp.wav"
    trim = (
        f"silenceremove=start_periods=1:start_threshold={TRIM_DB}dB:start_silence={TRIM_PAD},"
        "areverse,"
        f"silenceremove=start_periods=1:start_threshold={TRIM_DB}dB:start_silence={TRIM_PAD},"
        "areverse"
    )
    try:
        tmp_in.write_bytes(raw)
        res = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-y",
                "-v",
                "error",
                "-i",
                str(tmp_in),
                "-af",
                trim,
                "-ar",
                str(SAMPLE_RATE),
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                str(tmp_out),
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if res.returncode != 0:
            raise RuntimeError(f"Não foi possível converter o áudio gerado: {res.stderr.strip() or 'erro desconhecido'}")
        duration = _wav_duration(tmp_out)
        if duration <= 0.0:
            raise RuntimeError("O áudio devolvido está em silêncio.")
        tmp_out.replace(target)
    finally:
        tmp_in.unlink(missing_ok=True)
        tmp_out.unlink(missing_ok=True)

    s.audio = name
    s.duration = duration
    s.words = []


def time_words(sentences: list[Sentence], language: str, folder: Path, settings: Settings) -> None:
    """Populate ``s.words`` (relative to each sentence's own audio) by transcribing the joined files once."""
    audible = [s for s in sentences if s.audio]
    if not audible:
        return

    gap_bytes = b"\x00\x00" * int(round(JOIN_GAP * SAMPLE_RATE))
    spans: list[tuple[Sentence, float, float]] = []
    with tempfile.TemporaryDirectory(prefix="semente-dub-") as tmp_dir:
        joined = Path(tmp_dir) / "joined.wav"
        offset = 0.0
        with wave.open(str(joined), "wb") as out:
            out.setnchannels(1)
            out.setsampwidth(2)
            out.setframerate(SAMPLE_RATE)
            for i, s in enumerate(audible):
                path = folder / s.audio
                if not path.is_file():
                    raise RuntimeError(f"Áudio da frase '{s.id}' não encontrado: {path.name}")
                frames = _read_pcm16_mono(path)
                dur = len(frames) / (SAMPLE_RATE * 2)
                if i > 0:
                    out.writeframes(gap_bytes)
                    offset += JOIN_GAP
                spans.append((s, offset, dur))
                out.writeframes(frames)
                offset += dur

        try:
            result = transcribe(
                joined,
                "dub",
                replace(settings, use_cache=False, language=language[:2]),
                log=_silent,
                progress=_silent,  # without it, the transcriber prints its progress
            )
            recognized = [w for seg in result.get("segments") or [] for w in segment_words(seg)]
        except Exception:
            recognized = []

    for s, start, dur in spans:
        tokens = s.text.split()
        if not tokens or dur <= 0.0:
            s.words = []
            continue
        end = start + dur
        local = [
            Word(w.start - start, w.end - start, w.text)
            for w in recognized
            if start - _MATCH_MARGIN <= (w.start + w.end) / 2 <= end + _MATCH_MARGIN
        ]
        matcher = SequenceMatcher(
            None,
            [_word_key(w.text) for w in local],
            [_word_key(t) for t in tokens],
            autojunk=False,
        )
        matched = sum(size for _, _, size in matcher.get_matching_blocks())
        if local and matched >= len(tokens) / 2:
            words = retime_words(local, s.text, 0.0, dur)
        else:
            words = approximate_words({"start": 0.0, "end": dur, "text": s.text})
        s.words = _fit_words(words, dur)


def dub_track(plan: EditPlan, tmap: TimeMap, folder: Path, out_dir: Path) -> Path | None:
    """Mix all placed dubbed sentences into one 48 kHz mono WAV matching ``tmap.duration``."""
    if not plan.translation:
        return None
    sentences = sync_sentences(plan)
    placements = place(sentences, tmap)
    if not placements:
        return None

    by_id = {s.id: s for s in sentences}
    items: list[tuple[Path, float, float, float]] = []
    for p in placements:
        audio = by_id[p.id].audio
        path = folder / audio
        if not path.is_file():
            raise RuntimeError(f"Áudio da frase '{p.id}' não encontrado: {path.name}")
        items.append((path, p.start, p.speed, p.length))

    total = tmap.duration
    key_payload = json.dumps(
        {
            "total": round(total, 4),
            "items": [(p.name, round(start, 4), round(speed, 4), round(length, 4)) for p, start, speed, length in items],
        },
        sort_keys=True,
    ).encode("utf-8")
    name = f"dub-{hashlib.sha256(key_payload).hexdigest()[:16]}.wav"
    target = out_dir / name
    if target.is_file():
        return target

    out_dir.mkdir(parents=True, exist_ok=True)
    tag = _temp_tag()
    tmp_out = out_dir / f".{name}.{tag}.tmp.wav"
    graph_file: Path | None = None

    inputs: list[str] = []
    chains: list[str] = []
    labels: list[str] = []
    for i, (path, start, speed, _length) in enumerate(items):
        inputs += ["-i", str(path)]
        filters: list[str] = []
        if abs(speed - 1.0) > 1e-4:
            filters.append(f"atempo={speed:.6f}")
        delay_ms = round(start * 1000)
        if delay_ms > 0:
            filters.append(f"adelay={delay_ms}:all=1")
        chains.append(f"[{i}:a]{','.join(filters or ['anull'])}[d{i}]")
        labels.append(f"[d{i}]")

    tail = f"apad=whole_dur={total:.6f},atrim=0:{total:.6f},aresample={SAMPLE_RATE}[out]"
    if len(labels) == 1:
        chains.append(f"{labels[0]}{tail}")
    else:
        chains.append(f"{''.join(labels)}amix=inputs={len(labels)}:normalize=0:dropout_transition=0,{tail}")

    graph = ";\n".join(chains)
    try:
        if len(graph) > MAX_INLINE_GRAPH:
            graph_file = out_dir / f".{name}.{tag}.graph.txt"
            graph_file.write_text(graph, encoding="utf-8")
            graph_args = ["-/filter_complex", str(graph_file)]
        else:
            graph_args = ["-filter_complex", graph]

        res = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                *inputs,
                *graph_args,
                "-map",
                "[out]",
                "-ar",
                str(SAMPLE_RATE),
                "-ac",
                "1",
                "-c:a",
                "pcm_s16le",
                str(tmp_out),
            ],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        if res.returncode != 0:
            raise RuntimeError(f"Não foi possível montar a faixa dublada: {res.stderr.strip() or 'erro desconhecido'}")
        tmp_out.replace(target)
        return target
    finally:
        tmp_out.unlink(missing_ok=True)
        if graph_file is not None:
            graph_file.unlink(missing_ok=True)
