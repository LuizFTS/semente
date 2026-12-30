"""Turn a proposed clip into an edit plan: every automatic decision happens here, before rendering."""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

from engine.ai.clips import Clip
from engine.core.config import Settings
from engine.core.timeparse import format_time
from engine.edit.plan import (
    Cut,
    EditPlan,
    Framing,
    Keyframe,
    PlanWarning,
    TimeMap,
    blocks_from_words,
    normalize_cuts,
    plan_captions,
)
from engine.media import smartcrop
from engine.media.framing import analyze_framing
from engine.media.probe import VideoInfo, crop_box, probe_video
from engine.render.captions import refine_clip_bounds, words_between

CAPTION_MARGIN = 30.0  # captions kept ready around the clip, so extending it needs no new analysis
FRAMING_MARGIN = 3.0


def build_blocks(segments: list[dict], start: float, end: float, max_words: int):
    """Caption blocks for the clip plus a margin on both sides.

    Grouping restarts at the clip start, so the first caption shown is always a full block.
    """
    inside = words_between(segments, start, end)
    if not inside:
        return blocks_from_words(words_between(segments, start - CAPTION_MARGIN, end + CAPTION_MARGIN), max_words)
    first, last = inside[0].start, inside[-1].end
    before = [w for w in words_between(segments, start - CAPTION_MARGIN, first) if w.end <= first + 1e-6]
    after = [w for w in words_between(segments, last, end + CAPTION_MARGIN) if w.start >= last - 1e-6]
    return [b for group in (before, inside, after) for b in blocks_from_words(group, max_words)]


def plan_framing(
    video_path: Path,
    start: float,
    end: float,
    settings: Settings,
    info: VideoInfo,
    log=print,
    progress: Callable[[float, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> tuple[Framing, list[PlanWarning]]:
    centered = Framing(mode="fixed")
    crop_w, _ = crop_box(info.width, info.height, settings.width, settings.height)
    if settings.crop == "center" or crop_w >= info.width:
        return centered, []
    if not smartcrop.available():
        if settings.crop == "smart":
            log("AVISO: o enquadramento inteligente requer OpenCV 4: pip install 'semente[smartcrop]'.")
        return centered, []

    lo = max(0.0, start - FRAMING_MARGIN)
    hi = min(info.duration, end + FRAMING_MARGIN) if info.duration > 0 else end + FRAMING_MARGIN
    result = analyze_framing(
        video_path, lo, hi, info, crop_w, log=log, progress=progress, cancel_event=cancel_event
    )
    if not result.points:
        return centered, []
    warnings = [
        PlanWarning("fora_do_quadro", a, b, "O pregador parece estar fora do quadro.") for a, b in result.empty
    ]
    keyframes = [Keyframe(round(t, 3), round(x, 4)) for t, x in result.points]
    return Framing(mode="follow", x=keyframes[0].x, keyframes=keyframes), warnings


def plan_clip(
    video_path: Path,
    clip: Clip,
    segments: list[dict],
    settings: Settings,
    clip_id: str = "",
    exact: bool = False,
    info: VideoInfo | None = None,
    log=print,
    progress: Callable[[float, str], None] | None = None,
    cancel_event: threading.Event | None = None,
) -> EditPlan:
    """Decide edges, framing and captions for ``clip``.

    ``exact`` keeps the given times untouched: use it when the user chose them on purpose.
    """
    info = info or probe_video(video_path)
    duration = info.duration if info.duration > 0 else None
    start, end = clip.start, clip.end
    if settings.snap_words and segments and not exact:
        start, end = refine_clip_bounds(
            clip.start, clip.end, segments, duration=duration, pad_start=settings.pad_start, pad_end=settings.pad_end
        )
        if abs(start - clip.start) >= 0.05 or abs(end - clip.end) >= 0.05:
            log(
                f"Ajuste fino do corte: {format_time(clip.start)}→{format_time(clip.end)} "
                f"⇒ {format_time(start)}→{format_time(end)}"
            )
    cuts = normalize_cuts([Cut(round(start, 3), round(end, 3))], duration)
    if not cuts:
        raise ValueError(f"Trecho inválido: {format_time(clip.start)} → {format_time(clip.end)}")
    start, end = cuts[0].start, cuts[-1].end

    framing, warnings = plan_framing(video_path, start, end, settings, info, log, progress, cancel_event)
    max_words = settings.subtitles.max_words
    return EditPlan(
        cuts=cuts,
        clip_id=clip_id,
        framing=framing,
        captions=build_blocks(segments, start, end, max_words),
        captions_max_words=max_words,
        warnings=warnings,
        auto_start=start,
        auto_end=end,
    )


def preview_ass(plan: EditPlan, settings: Settings) -> str:
    """The ``.ass`` script for the live preview: same generator as the render, in source time."""
    from engine.render.ass import build_ass

    captions = plan_captions(plan, TimeMap(plan.cuts), source_time=True)
    return build_ass(captions, (settings.width, settings.height), plan.style or settings.subtitles)[0]
