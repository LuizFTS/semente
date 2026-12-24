"""Cut, reframe to 9:16, upscale/downscale to the target size and burn in subtitles."""

from __future__ import annotations

import os
from pathlib import Path

from semente.media import smartcrop
from semente.render.captions import build_captions, refine_clip_bounds
from semente.ai.clips import Clip
from semente.core.config import Settings
from semente.render.subtitles import caption_clips
from semente.core.timeparse import format_time


def crop_box(src_w: int, src_h: int, target_w: int, target_h: int) -> tuple[int, int]:
    """Size of the largest region of the source with the target aspect ratio."""
    target_ratio = target_w / target_h
    if src_w / src_h > target_ratio:
        return int(round(src_h * target_ratio)), src_h
    return src_w, int(round(src_w / target_ratio))


def _rgb(color: str) -> tuple[int, int, int]:
    from PIL import ImageColor

    try:
        return ImageColor.getrgb(color)[:3]
    except ValueError:
        return (255, 212, 0)


def _reframe(clip, settings: Settings, log):
    import numpy as np
    from PIL import Image

    src_w, src_h = clip.size
    crop_w, crop_h = crop_box(src_w, src_h, settings.width, settings.height)
    base_y0 = (src_h - crop_h) // 2
    duration = max(float(clip.duration or 0.0), 0.1)
    bar_rgb = np.array(_rgb(settings.subtitles.highlight), dtype=np.uint8) if settings.progress_bar else None
    bar_h = max(4, int(round(settings.height * 0.005)))

    x_center = None
    mode = settings.crop
    if mode == "smart" or (mode == "auto" and smartcrop.available()):
        if not smartcrop.available():
            log("AVISO: --crop smart requer OpenCV 4: pip install 'semente[smartcrop]'. Usando o centro.")
        elif crop_w < src_w:
            x_center = smartcrop.face_track(clip, log=log)
            if x_center is None:
                log("Nenhum rosto detectado: recorte centralizado")

    def frame_at(get_frame, t):
        frame = get_frame(t)
        cx = x_center(t) if x_center else src_w / 2
        if settings.dynamic_zoom:
            # Subtle cinematic zoom-in (1.0 -> 1.06) to keep static shots engaging without distraction.
            progress = min(1.0, max(0.0, t / duration))
            zoom = 1.0 + 0.06 * progress
            zw = max(2, int(round(crop_w / zoom)))
            zh = max(2, int(round(crop_h / zoom)))
            y0 = int(min(max(base_y0 + (crop_h - zh) * 0.4, 0), src_h - zh))
            x0 = int(min(max(cx - zw / 2, 0), src_w - zw))
            region = frame[y0 : y0 + zh, x0 : x0 + zw]
        else:
            x0 = int(min(max(cx - crop_w / 2, 0), src_w - crop_w))
            region = frame[base_y0 : base_y0 + crop_h, x0 : x0 + crop_w]
        if region.shape[1] != settings.width or region.shape[0] != settings.height:
            region = np.asarray(
                Image.fromarray(region).resize((settings.width, settings.height), Image.LANCZOS)
            )
        if bar_rgb is not None:
            region = region.copy()
            bar_w = int(round(settings.width * min(1.0, max(0.0, t / duration))))
            if bar_w > 0:
                region[-bar_h:, :bar_w] = bar_rgb
        return region

    return clip.transform(frame_at, apply_to=[])


def render_clip(
    video,
    clip: Clip,
    segments: list[dict],
    output: Path,
    settings: Settings,
    log=print,
    logger="bar",
) -> Path:
    from moviepy import CompositeVideoClip, afx, vfx

    eff_start, eff_end = clip.start, clip.end
    if settings.snap_words and segments:
        eff_start, eff_end = refine_clip_bounds(
            clip.start,
            clip.end,
            segments,
            duration=float(video.duration) if video.duration is not None else None,
            pad_start=settings.pad_start,
            pad_end=settings.pad_end,
        )
        if abs(eff_start - clip.start) >= 0.05 or abs(eff_end - clip.end) >= 0.05:
            log(
                f"Ajuste fino do corte: {format_time(clip.start)}→{format_time(clip.end)} "
                f"⇒ {format_time(eff_start)}→{format_time(eff_end)}"
            )

    # `sub` and `vertical` share the source's file reader: closing them would close `video`,
    # which the caller reuses for the next clip and closes at the end.
    sub = video.subclipped(eff_start, eff_end)
    final = None
    try:
        vertical = _reframe(sub, settings, log)
        captions = build_captions(segments, eff_start, eff_end, max_words=settings.subtitles.max_words)
        layers = caption_clips(captions, (settings.width, settings.height), settings.subtitles)
        final = CompositeVideoClip([vertical, *layers], size=(settings.width, settings.height))
        final = final.with_duration(sub.duration)

        max_fade = max(0.0, float(sub.duration) / 3.0)
        if settings.video_fade_out > 0 and max_fade > 0.02:
            final = final.with_effects([vfx.FadeOut(min(settings.video_fade_out, max_fade))])

        if sub.audio is not None:
            audio = sub.audio
            audio_effects = []
            if settings.audio_fade_in > 0 and max_fade > 0.02:
                audio_effects.append(afx.AudioFadeIn(min(settings.audio_fade_in, max_fade)))
            if settings.audio_fade_out > 0 and max_fade > 0.02:
                audio_effects.append(afx.AudioFadeOut(min(settings.audio_fade_out, max_fade)))
            if audio_effects:
                audio = audio.with_effects(audio_effects)
            final = final.with_audio(audio)

        output.parent.mkdir(parents=True, exist_ok=True)
        final.write_videofile(
            str(output),
            codec="libx264",
            audio_codec="aac",
            fps=video.fps or 30,
            threads=os.cpu_count() or 4,
            preset="medium",
            ffmpeg_params=["-pix_fmt", "yuv420p", "-movflags", "+faststart"],
            logger=logger,
        )
    finally:
        if final is not None:
            final.close()
    return output
