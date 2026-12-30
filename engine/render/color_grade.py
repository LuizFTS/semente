"""Cinema-grade FFmpeg color, lighting, highlight roll-off and sharpness filters."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from engine.core.config import VideoGrade

# Curated presets tuned for church/stage sermons, webcams and livestream captures.
GRADE_PRESETS: dict[str, dict] = {
    "none": {
        "brightness": 0.0,
        "contrast": 1.0,
        "saturation": 1.0,
        "gamma": 1.0,
        "sharpness": 0.0,
        "warmth": 0.0,
        "denoise": False,
        "protect_highlights": False,
    },
    "clean": {
        "brightness": 0.0,
        "contrast": 1.05,
        "saturation": 0.96,
        "gamma": 1.04,
        "sharpness": 0.45,
        "warmth": 0.0,
        "denoise": True,
        "protect_highlights": True,
    },
    "warm": {
        "brightness": 0.0,
        "contrast": 1.07,
        "saturation": 1.02,
        "gamma": 1.03,
        "sharpness": 0.50,
        "warmth": 0.04,
        "denoise": False,
        "protect_highlights": True,
    },
    "crisp": {
        "brightness": 0.0,
        "contrast": 1.09,
        "saturation": 0.98,
        "gamma": 1.03,
        "sharpness": 0.75,
        "warmth": 0.0,
        "denoise": True,
        "protect_highlights": True,
    },
    "soft_light": {
        "brightness": -0.02,
        "contrast": 1.03,
        "saturation": 0.92,
        "gamma": 1.10,
        "sharpness": 0.40,
        "warmth": 0.01,
        "denoise": True,
        "protect_highlights": True,
    },
}


def resolve_grade_values(grade: VideoGrade) -> dict:
    """Resolve effective grading values from a preset or custom fields."""
    preset = (grade.preset or "none").strip().lower()
    if preset in GRADE_PRESETS:
        return dict(GRADE_PRESETS[preset])
    return {
        "brightness": float(grade.brightness),
        "contrast": float(grade.contrast),
        "saturation": float(grade.saturation),
        "gamma": float(grade.gamma),
        "sharpness": float(grade.sharpness),
        "warmth": float(grade.warmth),
        "denoise": bool(grade.denoise),
        "protect_highlights": bool(grade.protect_highlights),
    }


def build_color_filters(grade: VideoGrade) -> list[str]:
    """Build ordered FFmpeg video filters to apply BEFORE burning in subtitles.

    Applying grading prior to ``ass=...`` preserves pure subtitle colors and crispness.
    """
    vals = resolve_grade_values(grade)
    filters: list[str] = []

    # 1. Light temporal/spatial denoise first so sharpness doesn't amplify stream noise.
    if vals["denoise"]:
        filters.append("hqdn3d=1.2:1.2:3.0:3.0")

    # 2. Gentle highlight roll-off curve keeps white walls and stage LEDs from clipping.
    if vals["protect_highlights"]:
        filters.append("curves=all='0/0 0.25/0.26 0.55/0.56 0.80/0.78 1/0.95'")

    # 3. Core exposure/contrast/saturation/gamma balance.
    br = max(-0.4, min(0.4, float(vals["brightness"])))
    ct = max(0.5, min(1.8, float(vals["contrast"])))
    sat = max(0.0, min(2.0, float(vals["saturation"])))
    gm = max(0.5, min(1.8, float(vals["gamma"])))
    if abs(br) > 1e-3 or abs(ct - 1.0) > 1e-3 or abs(gm - 1.0) > 1e-3:
        filters.append(f"eq=brightness={br:.3f}:contrast={ct:.3f}:gamma={gm:.3f}")
    if abs(sat - 1.0) > 1e-3:
        # Not eq's own saturation: it truncates chroma to 8 bits, which tints the whole image green.
        filters.append(f"hue=s={sat:.3f}")

    # 4. Subtle warm/cool color balance (red/blue shift on shadows & midtones).
    warmth = max(-0.15, min(0.15, float(vals["warmth"])))
    if abs(warmth) > 1e-3:
        rs = warmth
        bs = -warmth
        rm = warmth * 0.5
        bm = -warmth * 0.5
        filters.append(f"colorbalance=rs={rs:.3f}:bs={bs:.3f}:rm={rm:.3f}:bm={bm:.3f}")

    # 5. Controlled luma sharpening (0.0 disables).
    sharp = max(0.0, min(1.5, float(vals["sharpness"])))
    if sharp > 0.02:
        filters.append(f"unsharp=5:5:{sharp:.2f}:5:5:0.0")

    return filters
