"""Draw "Shorts style" captions with Pillow: a few words at a time, current word highlighted."""

from __future__ import annotations

import platform
from functools import lru_cache
from pathlib import Path

from engine.core.config import SubtitleStyle
from engine.render.captions import Caption

BUNDLED_FONT = Path(__file__).resolve().parent.parent / "assets" / "fonts" / "Anton-Regular.ttf"

_SYSTEM_FONTS = {
    "Darwin": [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/Library/Fonts/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
    ],
    "Windows": ["C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/segoeuib.ttf"],
    "Linux": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    ],
}


@lru_cache(maxsize=16)
def load_font(name: str | None, size: int):
    """Font by path or name, then the bundled Anton, then common system fonts, then Pillow's."""
    from PIL import ImageFont

    candidates = [name] if name else []
    candidates += [str(BUNDLED_FONT)] + _SYSTEM_FONTS.get(platform.system(), [])
    for candidate in candidates:
        try:
            return ImageFont.truetype(candidate, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def _wrap(words: list[str], font, max_width: float, space: float) -> list[list[int]]:
    lines: list[list[int]] = [[]]
    width = 0.0
    for i, word in enumerate(words):
        w = font.getlength(word)
        if lines[-1] and width + space + w > max_width:
            lines.append([])
            width = 0.0
        width += (space if lines[-1] else 0) + w
        lines[-1].append(i)
    return lines


def _contrast_text_color(bg_color: str) -> str:
    """Return dark or light text color for best contrast over a pill background."""
    from PIL import ImageColor

    try:
        r, g, b = ImageColor.getrgb(bg_color)[:3]
    except ValueError:
        return "#111111"
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    return "#111111" if luminance > 145 else "#FFFFFF"


def render_caption(
    words: list[str],
    active: int | None,
    width: int,
    height: int,
    style: SubtitleStyle,
    scale: float = 1.0,
    offset_y: float = 0.0,
):
    """RGBA numpy image of one caption, ``width`` wide, with word ``active`` highlighted.

    ``scale`` and ``offset_y`` animate the active word (e.g. pop/bounce) without clipping.
    """
    import numpy as np
    from PIL import Image, ImageDraw, ImageFilter

    base_size = max(12, int(height * style.size))
    font = load_font(style.font, base_size)
    stroke = max(1, int(base_size * style.stroke))
    active_scale = max(0.8, float(scale))
    active_size = max(12, int(round(base_size * active_scale)))
    active_font = font if active_size == base_size else load_font(style.font, active_size)
    active_stroke = max(1, int(active_size * style.stroke))

    text = [w.upper() if style.uppercase else w for w in words]
    space = font.getlength(" ")
    lines = _wrap(text, font, width * 0.86, space)

    ascent, descent = font.getmetrics()
    line_h = int((ascent + descent) * 1.08)
    # Extra vertical margin so popped words, pills and drop shadows never clip.
    pad = max(0.35, style.pop_scale - 1.0) if style.animate else 0.35
    pad_top = int(base_size * pad) + stroke
    pad_bottom = int(base_size * pad) + stroke + (max(2, int(base_size * 0.12)) if style.shadow else 0)
    img_h = line_h * len(lines) + pad_top + pad_bottom

    fg = Image.new("RGBA", (width, img_h), (0, 0, 0, 0))
    fg_draw = ImageDraw.Draw(fg)
    pill_layer = Image.new("RGBA", (width, img_h), (0, 0, 0, 0)) if style.pill else None
    pill_draw = ImageDraw.Draw(pill_layer) if pill_layer is not None else None
    shadow_layer = Image.new("RGBA", (width, img_h), (0, 0, 0, 0)) if style.shadow else None
    shadow_draw = ImageDraw.Draw(shadow_layer) if shadow_layer is not None else None
    sh_off = max(2, int(base_size * 0.08))

    y = pad_top
    for line in lines:
        line_w = sum(font.getlength(text[i]) for i in line) + space * (len(line) - 1)
        x = (width - line_w) / 2
        for i in line:
            word = text[i]
            base_w = font.getlength(word)
            is_active = i == active

            if is_active:
                w_scaled = active_font.getlength(word)
                dx = (base_w - w_scaled) / 2
                act_ascent, act_descent = active_font.getmetrics()
                dy = (ascent - act_ascent) / 2 + offset_y
                wx, wy = x + dx, y + dy

                if pill_draw is not None:
                    px = max(6, int(active_size * 0.16))
                    py = max(4, int(active_size * 0.08))
                    radius = max(8, int(active_size * 0.22))
                    bbox = (wx - px, wy - py, wx + w_scaled + px, wy + act_ascent + act_descent + py)
                    pill_draw.rounded_rectangle(bbox, radius=radius, fill=style.highlight)
                    fill_color = _contrast_text_color(style.highlight)
                    stroke_w = max(0, active_stroke // 3) if fill_color == "#FFFFFF" else 0
                else:
                    fill_color = style.highlight
                    stroke_w = active_stroke

                if shadow_draw is not None:
                    shadow_draw.text(
                        (wx + sh_off, wy + sh_off),
                        word,
                        font=active_font,
                        fill=(0, 0, 0, 200),
                        stroke_width=stroke_w,
                        stroke_fill=(0, 0, 0, 200),
                    )
                fg_draw.text(
                    (wx, wy),
                    word,
                    font=active_font,
                    fill=fill_color,
                    stroke_width=stroke_w,
                    stroke_fill=style.stroke_color,
                )
            else:
                if shadow_draw is not None:
                    shadow_draw.text(
                        (x + sh_off, y + sh_off),
                        word,
                        font=font,
                        fill=(0, 0, 0, 190),
                        stroke_width=stroke,
                        stroke_fill=(0, 0, 0, 190),
                    )
                fg_draw.text(
                    (x, y),
                    word,
                    font=font,
                    fill=style.color,
                    stroke_width=stroke,
                    stroke_fill=style.stroke_color,
                )
            x += base_w + space
        y += line_h

    out = Image.new("RGBA", (width, img_h), (0, 0, 0, 0))
    if shadow_layer is not None:
        blur_r = max(2, int(base_size * 0.06))
        out = Image.alpha_composite(out, shadow_layer.filter(ImageFilter.GaussianBlur(blur_r)))
    if pill_layer is not None:
        out = Image.alpha_composite(out, pill_layer)
    out = Image.alpha_composite(out, fg)
    return np.array(out)


def _word_keyframes(dur: float, style: SubtitleStyle) -> list[tuple[float, float, float, float]]:
    """Return ``[(offset_s, seg_dur, scale, offset_y), ...]`` for one spoken word."""
    if not style.animate or dur < 0.08:
        return [(0.0, dur, 1.0, 0.0)]
    pop = style.pop_scale - 1.0
    t2 = min(style.pop_ms / 1000, dur * 0.9)
    t1 = t2 * 0.46
    frames = [(0.0, t1, 1.0 + pop * 1.5, -50.0 * pop)]
    if t2 > t1:
        frames.append((t1, t2 - t1, 1.0 + pop * 0.67, -17.0 * pop))
    if dur > t2:
        frames.append((t2, dur - t2, 1.0 + pop * 0.25, 0.0))
    return frames


def caption_clips(captions: list[Caption], video_size: tuple[int, int], style: SubtitleStyle):
    """MoviePy ``ImageClip`` layers for the captions: one or more keyframes per word."""
    from moviepy import ImageClip

    width, height = video_size
    layers = []
    for cap in captions:
        words = [w.text for w in cap.words]
        for i, word in enumerate(cap.words):
            start = cap.start if i == 0 else word.start
            end = cap.words[i + 1].start if i + 1 < len(cap.words) else cap.end
            dur = end - start
            if dur <= 0:
                continue
            for rel_t, kf_dur, scale, offset_y in _word_keyframes(dur, style):
                if kf_dur <= 0:
                    continue
                frame = render_caption(
                    words,
                    i,
                    width,
                    height,
                    style,
                    scale=scale,
                    offset_y=offset_y,
                )
                y = int(height * style.position - frame.shape[0] / 2)
                layers.append(
                    ImageClip(frame, transparent=True)
                    .with_start(start + rel_t)
                    .with_duration(kf_dur)
                    .with_position((0, y))
                )
    return layers
