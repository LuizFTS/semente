"""Video facts via ffprobe, shared by analysis, preview and rendering."""

from __future__ import annotations

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

MAX_INLINE_GRAPH = 16000  # beyond this it may not fit in a Windows command line; a file needs FFmpeg 7+


@dataclass
class VideoInfo:
    width: int
    height: int
    duration: float
    fps: float
    has_audio: bool


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def _parse_fps(rate_str: str | None) -> float:
    if not rate_str or rate_str in ("0/0", "0"):
        return 30.0
    if "/" in rate_str:
        num, den = rate_str.split("/", 1)
        try:
            d = float(den)
            return float(num) / d if d > 0 else 30.0
        except ValueError:
            return 30.0
    try:
        return float(rate_str)
    except ValueError:
        return 30.0


def probe_video(video_path: Path) -> VideoInfo:
    """Read video dimensions, duration, fps and audio presence quickly via ffprobe."""
    out = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(video_path),
        ],
        check=True,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    ).stdout
    data = json.loads(out)
    streams = data.get("streams") or []
    vstream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if vstream is None:
        raise RuntimeError(f"Nenhuma faixa de vídeo encontrada em: {video_path}")
    has_audio = any(s.get("codec_type") == "audio" for s in streams)

    width = int(vstream.get("width") or 0)
    height = int(vstream.get("height") or 0)
    # Honor rotation metadata (phone videos shot vertically).
    for sd in vstream.get("side_data_list") or []:
        rot = sd.get("rotation")
        if rot is not None and abs(int(round(float(rot)))) % 180 == 90:
            width, height = height, width
            break

    dur_raw = (data.get("format") or {}).get("duration") or vstream.get("duration") or 0
    duration = float(dur_raw)
    fps = _parse_fps(vstream.get("r_frame_rate") or vstream.get("avg_frame_rate"))
    if not (1.0 <= fps <= 120.0):
        fps = 30.0
    return VideoInfo(width=width, height=height, duration=duration, fps=fps, has_audio=has_audio)


def crop_box(src_w: int, src_h: int, target_w: int, target_h: int) -> tuple[int, int]:
    """Size of the largest region of the source with the target aspect ratio."""
    target_ratio = target_w / target_h
    if src_w / src_h > target_ratio:
        return int(round(src_h * target_ratio)), src_h
    return src_w, int(round(src_w / target_ratio))
