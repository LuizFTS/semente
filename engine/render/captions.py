"""Turn transcript segments into short word-level captions ("Shorts style")."""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class Word:
    start: float
    end: float
    text: str


@dataclass
class Caption:
    start: float
    end: float
    words: list[Word]


def approximate_words(segment: dict) -> list[Word]:
    """Spread a segment's words over its duration, proportionally to their length.

    Used when the transcriber gives no word timestamps (e.g. whisper-server SRT).
    """
    tokens = segment.get("text", "").split()
    if not tokens:
        return []
    start, end = float(segment["start"]), float(segment["end"])
    total = sum(len(t) + 1 for t in tokens)
    words, t = [], start
    for token in tokens:
        share = (end - start) * (len(token) + 1) / total
        words.append(Word(t, t + share, token))
        t += share
    words[-1].end = end
    return words


def apply_segment_text_edit(segment: dict, new_text: str) -> dict:
    """Update a segment's text while keeping original word timings whenever possible.

    - Same word count: replaces only each ``word`` string (zero timing drift).
    - Different word count: spreads timestamps proportionally across ``[start, end]``.
    """
    cleaned = " ".join((new_text or "").split())
    new_tokens = cleaned.split()
    old_words = segment.get("words") or []
    if not new_tokens:
        return {**segment, "text": "", "words": []}
    if len(new_tokens) == len(old_words) and old_words:
        updated_words = [{**w, "word": tok} for w, tok in zip(old_words, new_tokens, strict=True)]
        return {**segment, "text": cleaned, "words": updated_words}
    spread = approximate_words(
        {"start": float(segment["start"]), "end": float(segment["end"]), "text": cleaned}
    )
    return {
        **segment,
        "text": cleaned,
        "words": [{"word": w.text, "start": w.start, "end": w.end} for w in spread],
    }


def segment_words(segment: dict) -> list[Word]:
    """Word timestamps of a segment, or an approximation if it has none."""
    raw = segment.get("words") or []
    words = []
    for w in raw:
        text = str(w.get("word", w.get("text", ""))).strip()
        if text and w.get("start") is not None and w.get("end") is not None:
            words.append(Word(float(w["start"]), float(w["end"]), text))
    return words or approximate_words(segment)


_SENTENCE_END = re.compile(r"[.!?…:;]$")


def build_captions(
    segments: list[dict],
    clip_start: float,
    clip_end: float,
    max_words: int = 3,
    max_gap: float = 0.6,
) -> list[Caption]:
    """Group the words inside ``[clip_start, clip_end]`` into captions of up to ``max_words``.

    Times are relative to the clip. A new caption starts after ``max_words`` words, after a
    sentence ends or after a pause longer than ``max_gap`` seconds.
    """
    words: list[Word] = []
    for seg in segments:
        if seg["end"] <= clip_start or seg["start"] >= clip_end:
            continue
        for w in segment_words(seg):
            if w.end <= clip_start or w.start >= clip_end:
                continue
            words.append(
                Word(
                    max(0.0, w.start - clip_start),
                    min(clip_end, w.end) - clip_start,
                    w.text,
                )
            )

    captions: list[Caption] = []
    current: list[Word] = []
    for w in words:
        if current and (
            len(current) >= max_words
            or w.start - current[-1].end > max_gap
            or _SENTENCE_END.search(current[-1].text)
        ):
            captions.append(Caption(current[0].start, current[-1].end, current))
            current = []
        current.append(w)
    if current:
        captions.append(Caption(current[0].start, current[-1].end, current))

    # Close small gaps so captions don't flicker between words.
    for a, b in zip(captions, captions[1:], strict=False):
        if 0 < b.start - a.end <= 0.3:
            a.end = b.start
    return [c for c in captions if c.end > c.start]


_STRONG_END = re.compile(r"[.!?…]+[\"'”’)]*$")


def refine_clip_bounds(
    start: float,
    end: float,
    segments: list[dict],
    duration: float | None = None,
    pad_start: float = 0.15,
    pad_end: float = 0.45,
    max_snap: float = 2.5,
) -> tuple[float, float]:
    """Snap ``(start, end)`` to clean word/sentence boundaries and add gentle breathing room.

    Never cuts inside a spoken word, prefers completing a sentence at the end, and avoids
    pulling in the beginning of the next word during ``pad_end``.
    """
    words: list[Word] = []
    window_lo, window_hi = start - max_snap, end + max_snap
    for seg in segments:
        if seg["end"] < window_lo or seg["start"] > window_hi:
            continue
        words.extend(segment_words(seg))
    words.sort(key=lambda w: (w.start, w.end))

    new_start, new_end = float(start), float(end)
    if words:
        # --- Start edge ---
        # If start lands inside a word, pull back to the start of that word.
        inside_start = next((w for w in words if w.start < start < w.end), None)
        if inside_start is not None:
            new_start = inside_start.start
        else:
            # Otherwise snap to the closest word starting near ``start`` (preferring shortly after).
            after = [w for w in words if start <= w.start <= start + 0.8]
            before = [w for w in words if start - 0.5 <= w.start < start]
            if after:
                new_start = after[0].start
            elif before:
                new_start = before[-1].start

        # --- End edge ---
        # If end lands inside a word, extend through the end of that word.
        inside_end = next((w for w in words if w.start < end < w.end), None)
        base_end = inside_end.end if inside_end is not None else end

        # Prefer finishing at sentence-ending punctuation within a small window after ``end``.
        sent_after = [
            w
            for w in words
            if base_end - 0.3 <= w.end <= end + max_snap and _STRONG_END.search(w.text)
        ]
        if sent_after:
            new_end = sent_after[0].end
        elif inside_end is not None:
            new_end = inside_end.end
        else:
            before_end = [w for w in words if new_start < w.end <= end + 0.4]
            if before_end:
                new_end = before_end[-1].end

        # Apply padding without pulling in adjacent spoken words.
        prev_words = [w for w in words if w.end <= new_start]
        min_start = prev_words[-1].end + 0.03 if prev_words else 0.0
        padded_start = max(0.0, new_start - max(0.0, pad_start))
        if prev_words and padded_start < min_start:
            padded_start = max(0.0, min(new_start, min_start))

        next_words = [w for w in words if w.start >= new_end]
        max_end_pad = new_end + max(0.0, pad_end)
        if next_words:
            gap_cap = next_words[0].start - 0.04
            if gap_cap > new_end:
                padded_end = min(max_end_pad, gap_cap)
            else:
                padded_end = new_end + min(0.12, max(0.0, pad_end))
        else:
            padded_end = max_end_pad

        new_start, new_end = padded_start, padded_end
    else:
        new_start = max(0.0, new_start - max(0.0, pad_start))
        new_end = new_end + max(0.0, pad_end)

    if duration is not None:
        new_start = max(0.0, min(new_start, duration))
        new_end = max(0.0, min(new_end, duration))

    if new_end <= new_start + 0.2:
        fallback_start = max(0.0, float(start))
        fallback_end = min(float(end), duration) if duration is not None else float(end)
        return fallback_start, max(fallback_start + 0.2, fallback_end)
    return new_start, new_end
