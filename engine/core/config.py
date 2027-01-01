"""Settings from environment variables (and an optional ``.env``), overridable from the CLI."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from importlib.util import find_spec
from pathlib import Path
from typing import Any


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(Path.cwd() / ".env", override=False)


def _env(name: str, default: str | None = None) -> str | None:
    value = os.getenv(name)
    return value if value not in (None, "") else default


def _env_bool(name: str, default: bool) -> bool:
    value = _env(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on", "si", "sí")


def _env_float(name: str, default: float) -> float:
    value = _env(name)
    return float(value) if value is not None else default


def _env_int(name: str, default: int) -> int:
    value = _env(name)
    return int(value) if value is not None else default


def installed(module: str) -> bool:
    return find_spec(module) is not None


@dataclass
class SubtitleStyle:
    font: str | None = None  # path or font name; None = bundled Anton, then system fonts
    size: float = 0.06  # fraction of the video height
    color: str = "white"
    highlight: str = "#FFD400"
    stroke_color: str = "black"
    stroke: float = 0.12  # fraction of the font size
    position: float = 0.68  # vertical centre of the caption, fraction of the height
    max_words: int = 3
    uppercase: bool = True
    animate: bool = True  # pop/scale animation when each word is spoken
    pop_scale: float = 1.12  # size the spoken word starts at, 1.0 .. 1.5
    pop_ms: int = 130  # time the word takes to settle back to its normal size, 40 .. 600
    shadow: bool = True  # soft drop shadow behind text
    pill: bool = False  # rounded highlight box behind the active word

    def __post_init__(self) -> None:
        self.pop_scale = min(1.5, max(1.0, self.pop_scale))
        self.pop_ms = min(600, max(40, self.pop_ms))


@dataclass
class VideoGrade:
    preset: str = "clean"  # none | clean | warm | crisp | soft_light | custom
    brightness: float = 0.0  # -0.3 .. 0.3
    contrast: float = 1.05  # 0.7 .. 1.4
    saturation: float = 0.96  # 0.5 .. 1.5
    gamma: float = 1.04  # 0.75 .. 1.35 (lifts dark faces without clipping whites)
    sharpness: float = 0.45  # 0.0 .. 1.5
    warmth: float = 0.0  # -0.1 .. 0.1
    denoise: bool = True
    protect_highlights: bool = True


def subtitles_from_dict(raw: dict[str, Any] | None, base: SubtitleStyle | None = None) -> SubtitleStyle:
    """Subtitle style from UI/JSON data; anything missing comes from ``base``."""
    raw, base = raw or {}, base or SubtitleStyle()
    return SubtitleStyle(
        font=(raw.get("font") or None) if "font" in raw else base.font,
        size=float(raw.get("size", base.size)),
        color=str(raw.get("color", base.color) or "white"),
        highlight=str(raw.get("highlight", base.highlight) or "#FFD400"),
        stroke_color=str(raw.get("stroke_color", base.stroke_color) or "black"),
        stroke=float(raw.get("stroke", base.stroke)),
        position=float(raw.get("position", base.position)),
        max_words=max(1, int(raw.get("max_words", base.max_words))),
        uppercase=bool(raw.get("uppercase", base.uppercase)),
        animate=bool(raw.get("animate", base.animate)),
        pop_scale=float(raw.get("pop_scale", base.pop_scale)),
        pop_ms=int(raw.get("pop_ms", base.pop_ms)),
        shadow=bool(raw.get("shadow", base.shadow)),
        pill=bool(raw.get("pill", base.pill)),
    )


def grade_from_dict(raw: dict[str, Any] | None, base: VideoGrade | None = None) -> VideoGrade:
    """Color grade from UI/JSON data; anything missing comes from ``base``."""
    raw, base = raw or {}, base or VideoGrade()
    return VideoGrade(
        preset=str(raw.get("preset", base.preset)).strip().lower() or "clean",
        brightness=float(raw.get("brightness", base.brightness)),
        contrast=float(raw.get("contrast", base.contrast)),
        saturation=float(raw.get("saturation", base.saturation)),
        gamma=float(raw.get("gamma", base.gamma)),
        sharpness=float(raw.get("sharpness", base.sharpness)),
        warmth=float(raw.get("warmth", base.warmth)),
        denoise=bool(raw.get("denoise", base.denoise)),
        protect_highlights=bool(raw.get("protect_highlights", base.protect_highlights)),
    )


# Where each AI keeps its model name.
MODEL_FIELDS = {
    "openai": "openai_model",
    "gemini": "gemini_model",
    "openai-cloud": "openai_cloud_model",
    "anthropic": "anthropic_model",
}


@dataclass
class Settings:
    # LLM
    backend: str = "gemini"  # openai (any compatible server, e.g. a local one) | gemini | openai-cloud | anthropic | none
    gemini_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    openai_base_url: str = "http://localhost:11434/v1"
    openai_model: str = "qwen3:30b"
    openai_api_key: str = "none"
    # OpenAI's own API. Apart from the fields above, so the local server's setup is never lost.
    openai_cloud_api_key: str | None = None
    openai_cloud_model: str = "gpt-6.2-sol"
    anthropic_api_key: str | None = None
    anthropic_model: str = "claude-opus-5-6"
    chunk_chars: int | None = None  # None = backend default
    temperature: float = 0.7
    # Transcription
    use_whisper_api: bool = False
    whisper_api_url: str = "http://localhost:9191/inference"
    # faster-whisper is lighter and the only one in the installed app
    whisper_engine: str = field(default_factory=lambda: "faster-whisper" if installed("faster_whisper") else "openai-whisper")
    whisper_model: str = "base"
    language: str | None = None
    cache_dir: Path = field(default_factory=lambda: default_cache_dir())
    use_cache: bool = True
    cache_ttl_days: float = 2.0  # keep cached videos, transcripts and LLM responses for 2 days
    # Clips and rendering
    min_score: float = 8.5  # only suggest clips graded at least this (0 to 10)
    count: int = 0  # 0: every clip that reaches min_score; N: the N best ones, whatever their score
    min_seconds: float = 30
    max_seconds: float = 60
    width: int = 1080
    height: int = 1920
    crop: str = "auto"  # auto | smart | center
    subtitles: SubtitleStyle = field(default_factory=SubtitleStyle)
    # Editing polish
    snap_words: bool = True  # snap clip edges to word/sentence boundaries
    pad_start: float = 0.15  # breathing room before first word (s)
    pad_end: float = 0.45  # breathing room after last word (s)
    audio_fade_in: float = 0.08
    audio_fade_out: float = 0.45
    video_fade_out: float = 0.35
    dynamic_zoom: bool = True  # subtle slow zoom-in across the clip
    progress_bar: bool = False  # thin progress bar at the bottom edge
    pause_min: float = 0.6  # silences from this length on are removed with the pauses button
    pause_keep: float = 0.25  # seconds of air left in each one
    render_engine: str = "ffmpeg"  # ffmpeg | moviepy
    video_encoder: str = "auto"  # auto | libx264 | h264_nvenc | h264_qsv | h264_amf
    grade: VideoGrade = field(default_factory=VideoGrade)
    # Translation and dubbing
    target_language: str = "pt-BR"
    tts_backend: str = "gemini"  # gemini | server
    tts_base_url: str = "http://127.0.0.1:8085/v1"
    tts_model: str = ""
    tts_api_key: str = "none"
    tts_voice: str = ""
    gemini_tts_model: str = "gemini-3.8-flash-tts"
    gemini_tts_voice: str = "Charon"

    @property
    def llm_model(self) -> str:
        if self.backend == "none":
            return "sem IA"
        return getattr(self, MODEL_FIELDS.get(self.backend, "openai_model"))

    @property
    def cloud_ai(self) -> bool:
        """A large model behind a provider's API, as opposed to a local server."""
        return self.backend in ("gemini", "openai-cloud", "anthropic")

    @property
    def effective_chunk_chars(self) -> int:
        if self.chunk_chars:
            return self.chunk_chars
        # Cloud models have a huge context; local servers often default to 4k-8k tokens.
        return 400_000 if self.cloud_ai else 10_000

    @classmethod
    def from_env(cls) -> Settings:
        _load_dotenv()
        style = SubtitleStyle(
            font=_env("SUBTITLE_FONT"),
            size=_env_float("SUBTITLE_SIZE", SubtitleStyle.size),
            color=_env("SUBTITLE_COLOR", SubtitleStyle.color),
            highlight=_env("SUBTITLE_HIGHLIGHT", SubtitleStyle.highlight),
            stroke_color=_env("SUBTITLE_STROKE_COLOR", SubtitleStyle.stroke_color),
            position=_env_float("SUBTITLE_POSITION", SubtitleStyle.position),
            max_words=_env_int("SUBTITLE_WORDS", SubtitleStyle.max_words),
            uppercase=_env_bool("SUBTITLE_UPPERCASE", SubtitleStyle.uppercase),
            animate=_env_bool("SUBTITLE_ANIMATE", SubtitleStyle.animate),
            pop_scale=_env_float("SUBTITLE_POP_SCALE", SubtitleStyle.pop_scale),
            pop_ms=_env_int("SUBTITLE_POP_MS", SubtitleStyle.pop_ms),
            shadow=_env_bool("SUBTITLE_SHADOW", SubtitleStyle.shadow),
            pill=_env_bool("SUBTITLE_PILL", SubtitleStyle.pill),
        )
        chunk = _env("MAX_TRANSCRIPT_CHARS")
        grade = VideoGrade(
            preset=_env("VIDEO_GRADE_PRESET", VideoGrade.preset).lower(),
            brightness=_env_float("VIDEO_BRIGHTNESS", VideoGrade.brightness),
            contrast=_env_float("VIDEO_CONTRAST", VideoGrade.contrast),
            saturation=_env_float("VIDEO_SATURATION", VideoGrade.saturation),
            gamma=_env_float("VIDEO_GAMMA", VideoGrade.gamma),
            sharpness=_env_float("VIDEO_SHARPNESS", VideoGrade.sharpness),
            warmth=_env_float("VIDEO_WARMTH", VideoGrade.warmth),
            denoise=_env_bool("VIDEO_DENOISE", VideoGrade.denoise),
            protect_highlights=_env_bool("VIDEO_PROTECT_HIGHLIGHTS", VideoGrade.protect_highlights),
        )
        return cls(
            backend=_env("CEREBRO_BACKEND", "gemini").lower(),
            gemini_api_key=_env("GEMINI_API_KEY") or _env("GOOGLE_API_KEY"),
            gemini_model=_env("GEMINI_MODEL", cls.gemini_model),
            openai_base_url=_env("OPENAI_BASE_URL", cls.openai_base_url),
            openai_model=_env("OPENAI_MODEL", cls.openai_model),
            openai_api_key=_env("OPENAI_API_KEY", cls.openai_api_key),
            openai_cloud_api_key=_env("OPENAI_CLOUD_API_KEY"),
            openai_cloud_model=_env("OPENAI_CLOUD_MODEL", cls.openai_cloud_model),
            anthropic_api_key=_env("ANTHROPIC_API_KEY"),
            anthropic_model=_env("ANTHROPIC_MODEL", cls.anthropic_model),
            chunk_chars=int(chunk) if chunk else None,
            use_whisper_api=_env_bool("USE_WHISPER_API", False),
            whisper_api_url=_env("WHISPER_API_URL", cls.whisper_api_url),
            whisper_engine=(_env("WHISPER_ENGINE") or cls().whisper_engine).lower(),
            whisper_model=_env("WHISPER_MODEL", cls.whisper_model),
            language=_env("WHISPER_LANGUAGE"),
            cache_dir=default_cache_dir(),
            cache_ttl_days=_env_float("CACHE_TTL_DAYS", cls.cache_ttl_days),
            min_score=_env_float("MIN_CLIP_SCORE", cls.min_score),
            crop=_env("CROP_MODE", cls.crop).lower(),
            subtitles=style,
            snap_words=_env_bool("SNAP_TO_WORDS", cls.snap_words),
            pad_start=_env_float("CLIP_PAD_START", cls.pad_start),
            pad_end=_env_float("CLIP_PAD_END", cls.pad_end),
            audio_fade_in=_env_float("AUDIO_FADE_IN", cls.audio_fade_in),
            audio_fade_out=_env_float("AUDIO_FADE_OUT", cls.audio_fade_out),
            video_fade_out=_env_float("VIDEO_FADE_OUT", cls.video_fade_out),
            dynamic_zoom=_env_bool("DYNAMIC_ZOOM", cls.dynamic_zoom),
            progress_bar=_env_bool("VIDEO_PROGRESS_BAR", cls.progress_bar),
            render_engine=_env("RENDER_ENGINE", cls.render_engine).lower(),
            video_encoder=_env("VIDEO_ENCODER", cls.video_encoder).lower(),
            grade=grade,
            target_language=_env("TRANSLATE_LANGUAGE", cls.target_language),
            tts_backend=_env("TTS_BACKEND", cls.tts_backend).lower(),
            tts_base_url=_env("TTS_BASE_URL", cls.tts_base_url),
            tts_model=_env("TTS_MODEL", cls.tts_model),
            tts_api_key=_env("TTS_API_KEY", cls.tts_api_key),
            tts_voice=_env("TTS_VOICE", cls.tts_voice),
            gemini_tts_model=_env("GEMINI_TTS_MODEL", cls.gemini_tts_model),
            gemini_tts_voice=_env("GEMINI_TTS_VOICE", cls.gemini_tts_voice),
        )


def default_cache_dir() -> Path:
    """Downloads, transcripts and AI answers that can be recreated: they expire after some days."""
    custom = _env("SEMENTE_CACHE_DIR") or _env("MISCOSHORTS_CACHE_DIR")
    return Path(custom).expanduser() if custom else Path.home() / ".cache" / "miscoshorts"


def data_dir() -> Path:
    """Where projects and app settings live (unlike the cache, never expires)."""
    custom = _env("SEMENTE_DATA_DIR")
    return Path(custom).expanduser() if custom else Path.home() / ".semente"
