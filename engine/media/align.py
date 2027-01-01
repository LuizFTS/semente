"""Align the words of a transcript with the sound.

Whisper often stretches a word over the pause next to it, so its caption shows up before the voice
or stays after it. Words only ever shrink here: their order and their text never change.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any

from engine.media.waveform import RATE, SILENCE_DROP_DB, SILENCE_STEP
from engine.render.captions import Word

MIN_QUIET = 0.2
MIN_WORD = 0.08  # what has to be left of a word
LEAK = 0.12  # sound this short beside the pause belongs to the neighbour word
WINDOW = 15.0  # loudness is compared with the surroundings: a sermon gets louder and softer


def align_words(words: list[Word], quiet: list[tuple[float, float]]) -> list[Word]:
    """Shrink the words that begin or end inside a ``quiet`` stretch. Both lists are in time order."""
    out: list[Word] = []
    first = 0
    for w in words:
        while first < len(quiet) and quiet[first][1] <= w.start:
            first += 1
        start, end = w.start, w.end
        for a, b in quiet[first:]:
            if a >= w.end:
                break
            if a <= start + LEAK and b < end and end - b >= MIN_WORD:
                start = max(start, b - 0.02)
            elif a > start and b >= end - LEAK and a - start >= MIN_WORD:
                end = min(end, a + 0.05)
                break
        out.append(Word(round(start, 3), round(end, 3), w.text) if (start, end) != (w.start, w.end) else w)
    return out


def quiet_stretches(media: Path) -> list[tuple[float, float]]:
    """Where nobody is talking, for the whole file."""
    import numpy as np

    raw = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-i", str(media), "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
    ).stdout
    samples = np.frombuffer(raw[: len(raw) // 2 * 2], dtype=np.int16)
    size = int(RATE * SILENCE_STEP)
    count = len(samples) // size
    if not count:
        return []
    rows = samples[: count * size].reshape(count, size)
    level = np.empty(count)
    for i in range(0, count, 10_000):  # in parts: two hours of audio as floats would not be small
        level[i : i + 10_000] = 20 * np.log10(np.sqrt((rows[i : i + 10_000].astype(np.float32) ** 2).mean(axis=1)) + 1e-3)
    reach, step = int(WINDOW / SILENCE_STEP), int(5 / SILENCE_STEP)
    quiet = np.zeros(count, dtype=bool)
    for i in range(0, count, step):
        loud = np.percentile(level[max(0, i - reach) : i + step + reach], 90)
        quiet[i : i + step] = level[i : i + step] < loud - SILENCE_DROP_DB
    edges = np.flatnonzero(np.diff(np.concatenate(([False], quiet, [False])).astype(int)))
    found = ((float(a) * SILENCE_STEP, float(b) * SILENCE_STEP) for a, b in zip(edges[::2], edges[1::2], strict=True))
    return [(a, b) for a, b in found if b - a >= MIN_QUIET]


def ensure_aligned(transcript: dict[str, Any], media: Path) -> bool:
    """Align ``transcript`` in place, only once. Returns whether it changed."""
    if transcript.get("aligned"):
        return False
    try:
        quiet = quiet_stretches(media)
    except (OSError, MemoryError):
        return False
    if not quiet and not Path(media).is_file():
        return False
    for seg in transcript.get("segments") or []:
        raw = [w for w in seg.get("words") or [] if w.get("start") is not None and w.get("end") is not None]
        fixed = align_words([Word(float(w["start"]), float(w["end"]), "") for w in raw], quiet)
        for w, new in zip(raw, fixed, strict=True):
            w["start"], w["end"] = new.start, new.end
    transcript["aligned"] = True
    return True
