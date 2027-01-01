"""Turn transcript segments into short word-level captions ("Shorts style")."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from difflib import SequenceMatcher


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


def retime_words(old: list[Word], new_text: str, start: float, end: float) -> list[Word]:
    """Words of ``new_text`` timed after ``old``.

    Words that didn't change keep their exact timing. Changed, added or removed ones only
    redistribute the time of the stretch they replace, so a fix never shifts its neighbours.
    """
    tokens = (new_text or "").split()
    if not tokens:
        return []
    if not old:
        return approximate_words({"start": start, "end": end, "text": " ".join(tokens)})
    if len(tokens) == len(old):
        return [Word(w.start, w.end, tok) for w, tok in zip(old, tokens, strict=True)]

    def key(text: str) -> str:
        return re.sub(r"\W+", "", text).lower() or text

    old = list(old)
    out: list[Word] = []
    matcher = SequenceMatcher(None, [key(w.text) for w in old], [key(t) for t in tokens], autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        text = " ".join(tokens[j1:j2])
        if tag == "equal":
            out.extend(Word(w.start, w.end, tok) for w, tok in zip(old[i1:i2], tokens[j1:j2], strict=True))
        elif tag == "replace":
            out.extend(approximate_words({"start": old[i1].start, "end": old[i2 - 1].end, "text": text}))
        elif tag == "insert":
            # Use the silence around the insertion point; if there is none, share a neighbour's time.
            lo = old[i1 - 1].end if i1 > 0 else start
            hi = old[i1].start if i1 < len(old) else end
            if hi - lo >= 0.08 * (j2 - j1):
                out.extend(approximate_words({"start": lo, "end": hi, "text": text}))
            elif out:
                prev = out.pop()
                out.extend(
                    approximate_words({"start": prev.start, "end": prev.end, "text": f"{prev.text} {text}"})
                )
            else:
                first = old[0]
                middle = (first.start + first.end) / 2
                out.extend(approximate_words({"start": first.start, "end": middle, "text": text}))
                old[0] = Word(middle, first.end, first.text)
    return out


def apply_segment_text_edit(segment: dict, new_text: str) -> dict:
    """Update a transcript segment's text, keeping the timing of every word that didn't change."""
    words = retime_words(
        segment_words(segment) if segment.get("words") else [],
        new_text,
        float(segment["start"]),
        float(segment["end"]),
    )
    return {
        **segment,
        "text": " ".join((new_text or "").split()),
        "words": [{"word": w.text, "start": w.start, "end": w.end} for w in words],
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
MAX_GAP = 0.3  # seconds of pause inside a caption
MIN_SECONDS = 0.3  # shorter than this nobody reads it
MAX_SECONDS = 1.5  # longer than this, the text on screen runs ahead of the voice


def group_words(
    words: list[Word],
    max_words: int = 3,
    max_gap: float = MAX_GAP,
    max_seconds: float = MAX_SECONDS,
    fits: Callable[[list[str]], bool] | None = None,
) -> list[list[Word]]:
    """Split words into caption-sized groups.

    A new group starts after ``max_words`` words, after a sentence ends, after a pause longer
    than ``max_gap`` seconds, when the group would last more than ``max_seconds`` or when its
    text no longer ``fits`` in one line.
    """
    groups: list[list[Word]] = []
    for w in words:
        last = groups[-1] if groups else None
        if (
            last is None
            or len(last) >= max_words
            or w.start - last[-1].end > max_gap
            or _SENTENCE_END.search(last[-1].text)
            or w.end - last[0].start > max_seconds + 1e-6
            or (fits is not None and not fits([x.text for x in last] + [w.text]))
        ):
            groups.append([w])
        else:
            last.append(w)
    return _join_flashes(groups, max_words, max_gap, max_seconds) if fits is not None else groups


def _join_flashes(groups: list[list[Word]], max_words: int, max_gap: float, max_seconds: float) -> list[list[Word]]:
    """Join the blocks that would only flash on screen, even if the text then takes two lines."""

    def joins(a: list[Word], b: list[Word]) -> bool:
        return (
            len(a) + len(b) <= max_words
            and b[0].start - a[-1].end <= max_gap
            and b[-1].end - a[0].start <= max_seconds + 1e-6
            and not _SENTENCE_END.search(a[-1].text)
        )

    out: list[list[Word]] = []
    i = 0
    while i < len(groups):
        group = groups[i]
        if group[-1].end - group[0].start < MIN_SECONDS - 1e-6:
            if i + 1 < len(groups) and joins(group, groups[i + 1]):
                group = group + groups[i + 1]
                i += 1
            elif out and joins(out[-1], group):
                group = out.pop() + group
        out.append(group)
        i += 1
    return out


def words_between(segments: list[dict], start: float, end: float) -> list[Word]:
    """Words spoken (even partially) inside ``[start, end]``, with their original times."""
    return [
        w
        for seg in segments
        if seg["end"] > start and seg["start"] < end
        for w in segment_words(seg)
        if w.end > start and w.start < end
    ]


def build_captions(
    segments: list[dict],
    clip_start: float,
    clip_end: float,
    max_words: int = 3,
    max_gap: float = 0.6,
) -> list[Caption]:
    """Captions for ``[clip_start, clip_end]``, with times relative to the clip."""
    words = [
        Word(max(0.0, w.start - clip_start), min(clip_end, w.end) - clip_start, w.text)
        for w in words_between(segments, clip_start, clip_end)
    ]
    groups = group_words(words, max_words, max_gap, max_seconds=float("inf"))
    captions = [Caption(g[0].start, g[-1].end, g) for g in groups]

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
