"""Generate animated Advanced SubStation Alpha (.ass) subtitles for FFmpeg / libass."""

from __future__ import annotations

from pathlib import Path

from semente.render.captions import Caption
from semente.core.config import SubtitleStyle
from semente.render.subtitles import BUNDLED_FONT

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
) -> str:
    parts: list[str] = []
    for i, raw in enumerate(words):
        w = _escape_ass(raw.upper() if style.uppercase else raw)
        if i == active_idx:
            tags: list[str] = []
            if style.animate and word_dur_ms >= 80:
                t1 = min(60, max(25, int(word_dur_ms * 0.35)))
                t2 = min(130, max(t1 + 20, int(word_dur_ms * 0.65)))
                tags.append(
                    f"\\fscx118\\fscy118\\t(0,{t1},\\fscx108\\fscy108)\\t({t1},{t2},\\fscx103\\fscy103)"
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
    return " ".join(parts)


def build_ass(
    captions: list[Caption],
    video_size: tuple[int, int],
    style: SubtitleStyle,
) -> tuple[str, list[Path]]:
    """Build complete ``.ass`` script text and return ``(ass_content, fonts_dirs)``."""
    width, height = video_size
    font_name, fonts_dirs = resolve_font_info(style.font)

    # PIL renders glyph em-box slightly differently from libass FontSize; ~1.12x matches closely.
    font_size = max(16, int(round(height * style.size * 1.12)))
    outline = max(1, int(round(font_size * style.stroke * 0.85)))
    shadow = max(2, int(round(font_size * 0.06))) if style.shadow else 0
    margin_h = max(24, int(round(width * 0.07)))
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
            "WrapStyle: 0",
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
                base_border=outline,
                base_shadow=shadow,
                pill_text_color=pill_text,
                word_dur_ms=word_dur_ms,
            )
            prefix = f"{{\\an5\\pos({pos_x},{pos_y})}}"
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
