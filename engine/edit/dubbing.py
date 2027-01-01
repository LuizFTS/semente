"""Pure timing logic for dubbed sentences and their translated captions."""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

from engine.edit.plan import EditPlan, Fits, Sentence, TimeMap
from engine.edit.sentences import state, sync_sentences
from engine.render.captions import Caption, Word, approximate_words, group_words

GAP = 0.05
SHORTEN_ABOVE = 1.15
MAX_SPEED = 1.3
MAX_SHORTENED = 2
CHARS_PER_SECOND = 15


@dataclass
class Placement:
    id: str
    start: float  # output time
    speed: float
    length: float  # output time
    flag: str  # "" | "fast" | "late" | "overflow"


def _output_start(s: Sentence, tmap: TimeMap) -> float | None:
    """Output time of a sentence's first surviving moment, or None if removed.

    Handles both sentences spanning a removed gap and cuts that start a few
    milliseconds after the sentence does.
    """
    for seg in tmap.segments:
        if seg.end <= s.start:
            continue
        if seg.start >= s.end:
            return None
        return seg.out + max(0.0, s.start - seg.start)
    return None


def _surviving_duration(s: Sentence, tmap: TimeMap) -> float:
    return sum(
        max(0.0, min(s.end, seg.end) - max(s.start, seg.start))
        for seg in tmap.segments
    )


def _positioned(sentences: list[Sentence], tmap: TimeMap) -> list[tuple[Sentence, float]]:
    items: list[tuple[Sentence, float]] = []
    for s in sentences:
        start = _output_start(s, tmap)
        if start is not None:
            items.append((s, start))
    items.sort(key=lambda item: item[1])
    return items


def slots(sentences: list[Sentence], tmap: TimeMap) -> dict[str, tuple[float, float]]:
    """Map each surviving sentence id to its ``(start, seconds)`` slot in output time."""
    positioned = _positioned(sentences, tmap)
    out: dict[str, tuple[float, float]] = {}
    for i, (s, start) in enumerate(positioned):
        end = positioned[i + 1][1] if i + 1 < len(positioned) else tmap.duration
        out[s.id] = (start, max(0.0, end - start))
    return out


def place(sentences: list[Sentence], tmap: TimeMap) -> list[Placement]:
    """Place every surviving sentence that has audio into output time without overlap."""
    audible = [(s, start) for s, start in _positioned(sentences, tmap) if s.audio and s.duration > 0]
    placements: list[Placement] = []
    prev_end = -math.inf
    for i, (s, own) in enumerate(audible):
        start = max(own, prev_end + GAP)
        next_own = audible[i + 1][1] if i + 1 < len(audible) else None
        room = (next_own - GAP if next_own is not None else tmap.duration) - start
        speed = MAX_SPEED if room <= 0 else min(MAX_SPEED, max(1.0, s.duration / room))
        length = s.duration / speed
        end = start + length
        if end > tmap.duration + 0.02:
            flag = "overflow"
        elif next_own is not None and end > next_own:
            flag = "late"
        elif speed > 1.01:
            flag = "fast"
        else:
            flag = ""
        placements.append(Placement(s.id, start, speed, length, flag))
        prev_end = end
    return placements


def check_ready(plan: EditPlan, tmap: TimeMap, folder: Path | None) -> None:
    """Refuse to render a translated clip whose text, audio, or timing is incomplete."""
    if not plan.translation or not plan.translation.active:
        return
    sentences = sync_sentences(plan)
    if not sentences:
        if plan.translation.audio:
            raise RuntimeError("Este corte não tem fala para dublar.")
        return
    for s in sentences:
        st = state(s)
        if st == "pending" or (st == "outdated" and not s.edited):
            raise RuntimeError("A tradução deste corte está incompleta. Use “Traduzir” na aba Idioma.")
    if not plan.translation.audio:
        return
    for s in sentences:
        if folder is None or not s.audio or s.duration <= 0 or not (folder / s.audio).is_file():
            raise RuntimeError("A dublagem deste corte está incompleta. Use “Traduzir e dublar” na aba Idioma.")
    by_id = {s.id: s for s in sentences}
    for p in place(sentences, tmap):
        if p.flag == "overflow":
            s = by_id[p.id]
            raise RuntimeError(f"A frase “{s.text[:40]}…” não cabe no corte. Encurte o texto ou estenda o fim do corte.")


def needs_shortening(s: Sentence, seconds: float) -> bool:
    """Whether the dubbed voice exceeds SHORTEN_ABOVE and may still be shortened."""
    if s.edited or s.shortened >= MAX_SHORTENED or seconds <= 0 or s.duration <= 0:
        return False
    return s.duration / seconds > SHORTEN_ABOVE


def max_chars(s: Sentence, seconds: float) -> int:
    """Target character budget to fit ``s`` comfortably within ``seconds``."""
    if seconds <= 0:
        return 0
    if s.duration > 0 and s.text:
        return max(1, int(len(s.text) * seconds * 1.1 / s.duration))
    return max(1, int(seconds * CHARS_PER_SECOND))


def _to_source_captions(words: list[Word], tmap: TimeMap, max_words: int, fits: Fits | None = None) -> list[Caption]:
    """Map output-timed words into kept source segments, splitting captions at joins."""
    by_segment: list[tuple[int, Word]] = []
    for w in words:
        best: tuple[float, int, Word] | None = None
        for idx, seg in enumerate(tmap.segments):
            lo = max(w.start, seg.out)
            hi = min(w.end, seg.out + seg.duration)
            overlap = hi - lo
            if overlap <= 0:
                continue
            if best is None or overlap > best[0]:
                t0 = seg.start + (lo - seg.out)
                t1 = seg.start + (hi - seg.out)
                if t1 > t0:
                    best = (overlap, idx, Word(t0, t1, w.text))
        if best is not None:
            by_segment.append((best[1], best[2]))

    captions: list[Caption] = []
    chunk: list[Word] = []
    chunk_seg = -1
    for seg_idx, word in by_segment:
        if chunk and seg_idx != chunk_seg:
            captions.extend(Caption(g[0].start, g[-1].end, g) for g in group_words(chunk, max_words, fits=fits))
            chunk = []
        chunk_seg = seg_idx
        chunk.append(word)
    if chunk:
        captions.extend(Caption(g[0].start, g[-1].end, g) for g in group_words(chunk, max_words, fits=fits))
    return captions


def translated_captions(
    plan: EditPlan, tmap: TimeMap, source_time: bool = False, fits: Fits | None = None
) -> list[Caption]:
    """Captions for the translated track, in output time (or source time for the live preview)."""
    if not plan.translation:
        return []
    sentences = sync_sentences(plan)
    max_words = plan.captions_max_words
    captions: list[Caption] = []

    if plan.translation.audio:
        placements = {p.id: p for p in place(sentences, tmap)}
        for s in sentences:
            if not s.text.strip():
                continue
            p = placements.get(s.id)
            if p is None:
                continue
            if s.words:
                words = [Word(p.start + w.t0 / p.speed, p.start + w.t1 / p.speed, w.text) for w in s.words]
            else:
                words = approximate_words({"start": p.start, "end": p.start + p.length, "text": s.text})
            if source_time:
                captions.extend(_to_source_captions(words, tmap, max_words, fits))
            else:
                captions.extend(Caption(g[0].start, g[-1].end, g) for g in group_words(words, max_words, fits=fits))
    else:
        for s in sentences:
            if not s.text.strip():
                continue
            start = _output_start(s, tmap)
            if start is None:
                continue
            duration = _surviving_duration(s, tmap)
            if duration <= 0:
                continue
            words = approximate_words({"start": start, "end": start + duration, "text": s.text})
            if source_time:
                captions.extend(_to_source_captions(words, tmap, max_words, fits))
            else:
                captions.extend(Caption(g[0].start, g[-1].end, g) for g in group_words(words, max_words, fits=fits))

    return captions
