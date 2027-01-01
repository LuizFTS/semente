"""Generate animated Advanced SubStation Alpha (.ass) subtitles for FFmpeg / libass."""

from __future__ import annotations

from collections.abc import Callable
from functools import lru_cache
from pathlib import Path

from engine.core.config import SubtitleStyle
from engine.render.captions import Caption
from engine.render.subtitles import BUNDLED_FONT

BUNDLED_FONTS_DIR = BUNDLED_FONT.parent


def _ass_color(color: str, alpha: int = 0) -> str:
    """Convert a CSS/PIL color string to ASS ``&HAABBGGRR`` format."""
    from PIL import ImageColor

    try:
        r, g, b = ImageColor.getrgb(color)[:3]
    except ValueError:
        r, g, b = (255, 255, 255)
    a = max(0, min(255, int(alpha)))
    return f"&H{a:02X}{b:02X}{g:02X}{r:02X}"


def _contrast_ass_color(bg_color: str) -> str:
    from PIL import ImageColor

    try:
        r, g, b = ImageColor.getrgb(bg_color)[:3]
    except ValueError:
        return "&H00111111"
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    return "&H00111111" if lum > 145 else "&H00FFFFFF"


def _ass_time(seconds: float) -> str:
    """Format seconds as ASS timestamp ``H:MM:SS.cc``."""
    cs_total = max(0, int(round(seconds * 100)))
    h, rem = divmod(cs_total, 360000)
    m, rem = divmod(rem, 6000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _escape_ass(text: str) -> str:
    """Escape characters that libass interprets as override tags or newlines."""
    return (
        text.replace("\\", r"\\")
        .replace("{", "(")
        .replace("}", ")")
        .replace("\r", " ")
        .replace("\n", " ")
    )


def resolve_font_info(font_setting: str | None) -> tuple[str, list[Path]]:
    """Return ``(font_family_name, extra_fonts_dirs)`` for libass."""
    dirs: list[Path] = [BUNDLED_FONTS_DIR]
    if not font_setting:
        return "Anton", dirs

    candidate = Path(font_setting).expanduser()
    if candidate.is_file():
        if candidate.parent not in dirs:
            dirs.append(candidate.parent)
        try:
            from PIL import ImageFont

            family = ImageFont.truetype(str(candidate), 24).getname()[0]
            if family:
                return family, dirs
        except Exception:
            pass
        return candidate.stem, dirs
    return font_setting.strip(), dirs


@lru_cache(maxsize=32)
def _measure_font(font_setting: str | None, font_size: int):
    """Load a Pillow font approximating libass metrics for width measurement."""
    from PIL import ImageFont

    if font_setting:
        candidate = Path(font_setting).expanduser()
        if candidate.is_file():
            try:
                return ImageFont.truetype(str(candidate), font_size)
            except Exception:
                pass
    try:
        return ImageFont.truetype(str(BUNDLED_FONT), font_size)
    except Exception:
        return None


def _text_width(font, text: str, outline: int) -> float:
    if not text:
        return 0.0
    if font is None:
        return len(text) * 28.0 + outline * 2
    bbox = font.getbbox(text)
    return float(bbox[2] - bbox[0]) + outline * 2


def _layout_caption(
    words: list[str],
    style: SubtitleStyle,
    font_size: int,
    outline: int,
    max_width: float,
    pop_scale: float = 1.12,
) -> tuple[int, int | None]:
    """Compute a single stable ``(effective_font_size, break_after_index)`` for a caption.

    Prevents libass from re-wrapping mid-animation when the active word pops larger.
    """
    if not words:
        return font_size, None

    display = [w.upper() if style.uppercase else w for w in words]
    full_text = " ".join(display)
    font = _measure_font(style.font, font_size)
    # Reserve horizontal room for the active word's peak pop scale so width never jumps lines.
    max_word_extra = max((_text_width(font, w, 0) for w in display), default=0.0) * (pop_scale - 1.0)
    needed_1line = _text_width(font, full_text, outline) + max_word_extra

    if needed_1line <= max_width:
        return font_size, None

    # First try slightly shrinking font size (down to 82%) to keep a clean single line.
    fit_ratio = max_width / max(1.0, needed_1line)
    if fit_ratio >= 0.82:
        return max(16, int(font_size * fit_ratio)), None

    # Too wide even at 82%: pick the most balanced explicit 2-line split (`\N`) once for the whole caption.
    if len(display) >= 2:
        best_idx = 0
        best_max = float("inf")
        for split_idx in range(len(display) - 1):
            l1 = " ".join(display[: split_idx + 1])
            l2 = " ".join(display[split_idx + 1 :])
            w1 = _text_width(font, l1, outline) + (
                max((_text_width(font, w, 0) for w in display[: split_idx + 1]), default=0.0) * (pop_scale - 1.0)
            )
            w2 = _text_width(font, l2, outline) + (
                max((_text_width(font, w, 0) for w in display[split_idx + 1 :]), default=0.0) * (pop_scale - 1.0)
            )
            worst = max(w1, w2)
            if worst < best_max:
                best_max = worst
                best_idx = split_idx
        if best_max <= max_width:
            return font_size, best_idx
        shrink = max(0.65, max_width / max(1.0, best_max))
        return max(16, int(font_size * shrink)), best_idx

    # Single very long word: shrink to fit safely inside the margins.
    shrink = max(0.60, fit_ratio)
    return max(16, int(font_size * shrink)), None


def _base_sizes(style: SubtitleStyle, video_size: tuple[int, int]) -> tuple[int, int, float]:
    """``(font_size, outline, max_text_width)`` in pixels."""
    width, height = video_size
    # PIL renders glyph em-box slightly differently from libass FontSize; ~1.12x matches closely.
    font_size = max(16, int(round(height * style.size * 1.12)))
    outline = max(1, int(round(font_size * style.stroke * 0.85)))
    margin_h = max(24, int(round(width * 0.07)))
    return font_size, outline, max(100.0, float(width - 2 * margin_h))


def line_fits(style: SubtitleStyle, video_size: tuple[int, int]) -> Callable[[list[str]], bool]:
    """Tell whether some words fit in a single line, as ``build_ass`` lays them out."""
    font_size, outline, max_width = _base_sizes(style, video_size)
    pop_scale = style.pop_scale if style.animate else 1.0
    return lambda words: _layout_caption(words, style, font_size, outline, max_width, pop_scale)[1] is None


def _format_dialogue_words(
    words: list[str],
    active_idx: int,
    style: SubtitleStyle,
    base_primary: str,
    highlight_primary: str,
    base_outline: str,
    base_border: int,
    base_shadow: int,
    pill_text_color: str,
    word_dur_ms: int,
    break_after_idx: int | None = None,
) -> str:
    parts: list[str] = []
    for i, raw in enumerate(words):
        w = _escape_ass(raw.upper() if style.uppercase else raw)
        if i == active_idx:
            tags: list[str] = []
            if style.animate and word_dur_ms >= 80:
                # The word shrinks from its peak to 100%, always settling before the next word.
                t2 = min(style.pop_ms, int(word_dur_ms * 0.9))
                t1 = int(t2 * 0.46)
                peak = round(style.pop_scale * 100)
                mid = round(100 + (peak - 100) / 2)
                tags.append(
                    f"\\fscx{peak}\\fscy{peak}\\t(0,{t1},\\fscx{mid}\\fscy{mid})"
                    f"\\t({t1},{t2},\\fscx100\\fscy100)"
                )
            if style.pill:
                # Strong highlight border creates a solid badge behind the active word.
                pill_pad = max(6, int(round(base_border * 1.4)))
                tags.append(
                    f"\\1c{pill_text_color}&\\3c{highlight_primary}&\\bord{pill_pad}\\shad0"
                )
            else:
                tags.append(f"\\1c{highlight_primary}&")
            reset = (
                f"{{\\1c{base_primary}&\\3c{base_outline}&\\bord{base_border}"
                f"\\shad{base_shadow}\\fscx100\\fscy100}}"
            )
            parts.append(f"{{{''.join(tags)}}}{w}{reset}")
        else:
            parts.append(w)

    if break_after_idx is not None and 0 <= break_after_idx < len(parts) - 1:
        line1 = " ".join(parts[: break_after_idx + 1])
        line2 = " ".join(parts[break_after_idx + 1 :])
        return f"{line1}\\N{line2}"
    return " ".join(parts)


def build_ass(
    captions: list[Caption],
    video_size: tuple[int, int],
    style: SubtitleStyle,
) -> tuple[str, list[Path]]:
    """Build complete ``.ass`` script text and return ``(ass_content, fonts_dirs)``."""
    width, height = video_size
    font_name, fonts_dirs = resolve_font_info(style.font)

    font_size, outline, max_text_width = _base_sizes(style, video_size)
    shadow = max(2, int(round(font_size * 0.06))) if style.shadow else 0
    margin_h = max(24, int(round(width * 0.07)))
    pop_scale = style.pop_scale if style.animate else 1.0
    # Alignment 5 = middle-center anchored at exact (width/2, height * style.position).
    pos_x = width // 2
    pos_y = int(round(height * style.position))

    primary = _ass_color(style.color)
    highlight = _ass_color(style.highlight)
    outline_col = _ass_color(style.stroke_color)
    back_col = _ass_color("#000000", alpha=130)  # ~50% opaque shadow
    pill_text = _contrast_ass_color(style.highlight)

    header = "\n".join(
        [
            "[Script Info]",
            "ScriptType: v4.00+",
            # WrapStyle: 2 prevents libass from dynamically re-wrapping lines mid-animation.
            "WrapStyle: 2",
            "ScaledBorderAndShadow: yes",
            f"PlayResX: {width}",
            f"PlayResY: {height}",
            "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
            "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
            "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
            f"Style: Default,{font_name},{font_size},{primary},{highlight},{outline_col},{back_col},"
            f"-1,0,0,0,100,100,0,0,1,{outline},{shadow},5,{margin_h},{margin_h},0,1",
            "",
            "[Events]",
            "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
        ]
    )

    events: list[str] = []
    for cap in captions:
        words = [w.text for w in cap.words]
        eff_font_size, break_after_idx = _layout_caption(
            words,
            style,
            font_size=font_size,
            outline=outline,
            max_width=max_text_width,
            pop_scale=pop_scale,
        )
        eff_outline = (
            max(1, int(round(eff_font_size * style.stroke * 0.85)))
            if eff_font_size != font_size
            else outline
        )
        eff_shadow = (
            (max(2, int(round(eff_font_size * 0.06))) if style.shadow else 0)
            if eff_font_size != font_size
            else shadow
        )
        fs_tag = f"\\fs{eff_font_size}\\bord{eff_outline}\\shad{eff_shadow}" if eff_font_size != font_size else ""
        for i, word in enumerate(cap.words):
            start = cap.start if i == 0 else word.start
            end = cap.words[i + 1].start if i + 1 < len(cap.words) else cap.end
            dur = end - start
            if dur <= 0.01:
                continue
            word_dur_ms = int(round(dur * 1000))
            body = _format_dialogue_words(
                words,
                i,
                style,
                base_primary=primary,
                highlight_primary=highlight,
                base_outline=outline_col,
                base_border=eff_outline,
                base_shadow=eff_shadow,
                pill_text_color=pill_text,
                word_dur_ms=word_dur_ms,
                break_after_idx=break_after_idx,
            )
            prefix = f"{{\\an5\\pos({pos_x},{pos_y}){fs_tag}}}"
            events.append(
                f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Default,,0,0,0,,{prefix}{body}"
            )

    return header + "\n" + "\n".join(events) + "\n", fonts_dirs


def write_ass(
    path: Path,
    captions: list[Caption],
    video_size: tuple[int, int],
    style: SubtitleStyle,
) -> list[Path]:
    """Write ``.ass`` subtitle file and return the font directories needed by libass."""
    content, fonts_dirs = build_ass(captions, video_size, style)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8-sig")
    return fonts_dirs
