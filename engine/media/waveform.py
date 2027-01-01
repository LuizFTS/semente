"""Loudness of the audio: peaks for drawing the editor timeline and silences to cut."""

from __future__ import annotations

import subprocess
from pathlib import Path

RATE = 8000
SILENCE_STEP = 0.02
SILENCE_DROP_DB = 25.0  # this much below the loud part of the speech nobody is talking
GAP_DROP_DB = 12.0  # enough where the transcript has no words either


def _samples(video_path: Path, start: float, end: float):
    import numpy as np

    raw = subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", "-ss", f"{max(0.0, start):.3f}", "-t", f"{max(0.1, end - start):.3f}"]
        + ["-i", str(video_path), "-vn", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
    ).stdout
    return np.frombuffer(raw[: len(raw) // 2 * 2], dtype=np.int16).astype(np.float32)


def audio_peaks(
    video_path: Path, start: float, end: float, buckets: int, top: float | None = None
) -> tuple[list[float], float]:
    """``buckets`` values from 0 to 1 with the loudness of ``[start, end]``, and what 1 stands for.

    Relative to the maximum of the stretch, or to ``top``, so a close-up keeps the scale of the whole.
    """
    import numpy as np

    buckets = max(1, min(8000, int(buckets)))
    samples = np.abs(_samples(video_path, start, end))
    if not len(samples):
        return [0.0] * buckets, top or 1.0
    edges = np.linspace(0, len(samples), buckets + 1).astype(int)
    peaks = np.array([samples[a:b].max() if b > a else 0.0 for a, b in zip(edges[:-1], edges[1:], strict=True)])
    top = top or float(np.percentile(peaks, 99)) or 1.0
    return [round(float(v), 3) for v in np.clip(peaks / top, 0, 1)], top


def silences(
    video_path: Path, start: float, end: float, spoken: list[tuple[float, float]], min_length: float = 0.6
) -> list[tuple[float, float]]:
    """Stretches of ``[start, end]`` without speech, in source time.

    Listens to the audio instead of trusting the transcript: Whisper stretches words over the
    pauses, so gaps between ``spoken`` words miss most of them.
    """
    import numpy as np

    samples = _samples(video_path, start, end)
    size = int(RATE * SILENCE_STEP)
    count = len(samples) // size
    if not count:
        return []
    rms = np.sqrt((samples[: count * size].reshape(count, size) ** 2).mean(axis=1))
    level = 20 * np.log10(rms + 1e-3)
    loud = float(np.percentile(level, 90))
    times = start + np.arange(count) * SILENCE_STEP
    in_word = np.zeros(count, dtype=bool)
    for a, b in spoken:
        in_word |= (times >= a) & (times < b)
    quiet = level < np.where(in_word, loud - SILENCE_DROP_DB, loud - GAP_DROP_DB)

    edges = np.flatnonzero(np.diff(np.concatenate(([False], quiet, [False])).astype(int)))
    found = [(start + a * SILENCE_STEP, start + b * SILENCE_STEP) for a, b in zip(edges[::2], edges[1::2], strict=True)]
    return [(round(float(a), 3), round(float(b), 3)) for a, b in found if b - a >= min_length]
