"""Text-to-speech backends: Gemini (Interactions API) or a local OpenAI-compatible audio server."""

from __future__ import annotations

import base64
import re
import time
from typing import Any, Protocol

import httpx

from engine.ai.llm import api_base
from engine.core.config import Settings
from engine.core.languages import LANGUAGES

# Prebuilt Gemini TTS voices from the official speech-generation documentation.
GEMINI_VOICES: tuple[tuple[str, str], ...] = (
    ("Zephyr", "Bright"),
    ("Puck", "Upbeat"),
    ("Charon", "Informative"),
    ("Kore", "Firm"),
    ("Fenrir", "Excitable"),
    ("Leda", "Youthful"),
    ("Orus", "Firm"),
    ("Aoede", "Breezy"),
    ("Callirrhoe", "Easy-going"),
    ("Autonoe", "Bright"),
    ("Enceladus", "Breathy"),
    ("Iapetus", "Clear"),
    ("Umbriel", "Easy-going"),
    ("Algieba", "Smooth"),
    ("Despina", "Smooth"),
    ("Erinome", "Clear"),
    ("Algenib", "Gravelly"),
    ("Rasalgethi", "Informative"),
    ("Laomedeia", "Upbeat"),
    ("Achernar", "Soft"),
    ("Alnilam", "Firm"),
    ("Schedar", "Even"),
    ("Gacrux", "Mature"),
    ("Pulcherrima", "Forward"),
    ("Achird", "Friendly"),
    ("Zubenelgenubi", "Casual"),
    ("Vindemiatrix", "Gentle"),
    ("Sadachbia", "Lively"),
    ("Sadaltager", "Knowledgeable"),
    ("Sulafat", "Warm"),
)

_MAX_MESSAGE = 300
_MAX_RETRIES = 3
_MAX_RETRY_WAIT = 60.0
_RETRY_DELAY_RE = re.compile(r'"?retryDelay"?\s*[:=]\s*"?(\d+(?:\.\d+)?)s?"?', re.IGNORECASE)
_MISSING_GEMINI_KEY = (
    "Falta GEMINI_API_KEY. Defina-a no ambiente ou em um arquivo .env, "
    "ou use um modelo local com --backend openai."
)


class Speaker(Protocol):
    engine: str
    model: str

    def speak(self, text: str, voice: str, language: str) -> bytes: ...


def _short(text: str) -> str:
    return " ".join(text.split())[:_MAX_MESSAGE]


def _language_name(code: str) -> str:
    entry = LANGUAGES.get(code)
    return entry[0] if entry else code


def _server_detail(response: httpx.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return _short(response.text)
    if isinstance(data, dict):
        if data.get("detail") is not None:
            return _short(str(data["detail"]))
        err = data.get("error")
        if isinstance(err, dict) and err.get("message"):
            return _short(str(err["message"]))
        if err is not None:
            return _short(str(err))
        if data.get("message") is not None:
            return _short(str(data["message"]))
    return _short(response.text)


def _is_audio_response(response: httpx.Response) -> bool:
    content = response.content
    if not content:
        return False
    if content.startswith(b"RIFF"):
        return True
    ctype = response.headers.get("content-type", "").split(";")[0].strip().lower()
    return ctype.startswith("audio/") and "json" not in ctype and not content.lstrip().startswith((b"{", b"["))


def _voice_id(item: Any) -> str | None:
    if isinstance(item, str):
        return item.strip() or None
    if isinstance(item, dict) and isinstance(item.get("voice"), str):
        return item["voice"].strip() or None
    return None


def _voice_label(voice_id: str, item: Any, kind: str) -> str:
    if kind == "cloned":
        return f"{voice_id} (clonada)"
    if kind == "kokoro" and isinstance(item, dict):
        gender = str(item.get("gender") or "").strip().lower()
        if gender == "female":
            return f"{voice_id} (feminina)"
        if gender == "male":
            return f"{voice_id} (masculina)"
    return voice_id


def _retry_delay_from_dict(data: Any) -> float | None:
    if not isinstance(data, dict):
        return None
    details = data.get("details")
    if not isinstance(details, list) and isinstance(data.get("error"), dict):
        details = data["error"].get("details")
    if not isinstance(details, list):
        return None
    for item in details:
        if not isinstance(item, dict):
            continue
        if str(item.get("@type") or "").endswith("RetryInfo"):
            raw = str(item.get("retryDelay") or "").strip().removesuffix("s")
            try:
                return max(0.0, float(raw))
            except ValueError:
                return None
    return None


def _retry_delay(exc: BaseException) -> float | None:
    for attr in ("details", "body"):
        delay = _retry_delay_from_dict(getattr(exc, attr, None))
        if delay is not None:
            return delay
    match = _RETRY_DELAY_RE.search(str(exc))
    if match:
        return float(match.group(1))
    response = getattr(exc, "response", None)
    header = response.headers.get("retry-after") if response is not None and hasattr(response, "headers") else None
    if header:
        try:
            return max(0.0, float(header))
        except ValueError:
            pass
    return None


def _wait(seconds: float) -> None:
    """Sleep in short slices so a future cancellation check can interrupt long waits."""
    remaining = max(0.0, seconds)
    while remaining > 0:
        step = min(1.0, remaining)
        time.sleep(step)
        remaining -= step


class ServerSpeaker:
    """Speaks through a local server implementing OpenAI's ``/audio/speech`` endpoint."""

    def __init__(self, settings: Settings) -> None:
        self.engine = "server"
        self.model = settings.tts_model
        self._base_url = api_base(settings.tts_base_url)
        self._headers = {"Authorization": f"Bearer {settings.tts_api_key}"}
        # Local TTS models can be slow on CPU, so allow a generous timeout.
        self._client = httpx.Client(timeout=900)
        self._send_language = True

    def speak(self, text: str, voice: str, language: str) -> bytes:
        payload: dict[str, Any] = {
            "input": text,
            "voice": voice,
            "response_format": "wav",
        }
        if self.model:
            payload["model"] = self.model
        if self._send_language:
            payload["language"] = _language_name(language)

        url = f"{self._base_url}/audio/speech"
        for attempt in range(2):
            try:
                response = self._client.post(url, json=payload, headers=self._headers)
            except httpx.TransportError as exc:
                raise RuntimeError(
                    f"Nada respondeu em {self._base_url}. O servidor de voz está ligado? ({type(exc).__name__})"
                ) from exc

            if response.status_code in (401, 403):
                raise RuntimeError(f"O servidor de voz em {self._base_url} recusou a chave de API.")

            # Some OpenAI-compatible servers reject the optional language field.
            if (
                attempt == 0
                and response.status_code in (400, 422)
                and "language" in payload
                and "language" in response.text.lower()
            ):
                self._send_language = False
                payload.pop("language", None)
                continue

            if not response.is_success:
                detail = _server_detail(response)
                suffix = f": {detail}" if detail else "."
                raise RuntimeError(f"O servidor de voz respondeu com erro {response.status_code}{suffix}")

            if not response.content:
                raise RuntimeError("O servidor de voz devolveu um áudio vazio.")

            if not _is_audio_response(response):
                detail = _server_detail(response)
                suffix = f": {detail}" if detail else "."
                raise RuntimeError(f"O servidor de voz não devolveu áudio{suffix}")

            return response.content

        raise RuntimeError("O servidor de voz recusou o pedido de áudio.")


class GeminiSpeaker:
    """Speaks through Gemini's Interactions API (requires ``v1beta`` in google-genai 3.x)."""

    def __init__(self, settings: Settings) -> None:
        if not settings.gemini_api_key:
            raise RuntimeError(_MISSING_GEMINI_KEY)
        from google import genai
        from google.genai import types

        self.engine = "gemini"
        self.model = settings.gemini_tts_model
        self._client = genai.Client(
            api_key=settings.gemini_api_key,
            http_options=types.HttpOptions(api_version="v1beta", timeout=120_000),
        )

    def speak(self, text: str, voice: str, language: str) -> bytes:
        del language  # Gemini infers the language from the text itself.
        for attempt in range(_MAX_RETRIES + 1):
            try:
                interaction = self._client.interactions.create(
                    model=self.model,
                    input=[{"type": "user_input", "content": [{"type": "text", "text": text}]}],
                    response_format={"type": "audio"},
                    generation_config={"speech_config": [{"voice": voice}]},
                )
            except Exception as exc:
                code = getattr(exc, "code", None) or getattr(exc, "status_code", None)
                if code != 429:
                    raise RuntimeError(f"A voz do Gemini respondeu com erro: {_short(str(exc))}") from exc
                delay = _retry_delay(exc)
                if delay is not None and delay > _MAX_RETRY_WAIT:
                    raise RuntimeError(
                        f"Limite de uso do Gemini atingido (tente novamente em cerca de {int(round(delay))} s)."
                    ) from exc
                if attempt >= _MAX_RETRIES:
                    raise RuntimeError("Limite de uso do Gemini atingido. Tente novamente mais tarde.") from exc
                _wait(delay if delay is not None else 5.0 * (attempt + 1))
                continue

            audio = getattr(interaction, "output_audio", None)
            data = getattr(audio, "data", None)
            if not data:
                raise RuntimeError("O Gemini não devolveu áudio para esta frase.")
            return base64.b64decode(data)

        raise RuntimeError("Limite de uso do Gemini atingido. Tente novamente mais tarde.")


def _resolve_engine(settings: Settings, engine: str) -> str:
    chosen = (engine or settings.tts_backend).strip().lower()
    if chosen not in ("gemini", "server"):
        raise ValueError(f"Motor de voz não suportado: {chosen!r} (use 'gemini' ou 'server')")
    return chosen


def make_speaker(settings: Settings, engine: str = "") -> Speaker:
    chosen = _resolve_engine(settings, engine)
    return GeminiSpeaker(settings) if chosen == "gemini" else ServerSpeaker(settings)


def list_voices(settings: Settings, language: str, engine: str = "") -> list[dict[str, str]]:
    """Available voices as ``[{"id", "label"}]`` for the selected engine and target language."""
    chosen = _resolve_engine(settings, engine)
    if chosen == "gemini":
        return [{"id": name, "label": f"{name} ({style})"} for name, style in GEMINI_VOICES]

    base = api_base(settings.tts_base_url)
    headers = {"Authorization": f"Bearer {settings.tts_api_key}"}
    try:
        with httpx.Client(timeout=15) as client:
            response = client.get(f"{base}/voices", headers=headers)
    except httpx.TransportError as exc:
        raise RuntimeError(
            f"Nada respondeu em {base}. O servidor de voz está ligado? ({type(exc).__name__})"
        ) from exc

    if response.status_code == 404:
        return []
    if response.status_code in (401, 403):
        raise RuntimeError(f"O servidor de voz em {base} recusou a chave de API.")
    if not response.is_success:
        detail = _server_detail(response)
        suffix = f": {detail}" if detail else "."
        raise RuntimeError(f"O servidor de voz respondeu com erro {response.status_code}{suffix}")

    try:
        data = response.json()
    except ValueError:
        return []
    if not isinstance(data, dict):
        return []

    target_en = _language_name(language).lower()
    voices: list[dict[str, str]] = []

    kokoro = data.get("kokoro_voices")
    if isinstance(kokoro, list):
        for item in kokoro:
            if not isinstance(item, dict):
                continue
            if str(item.get("language") or "").strip().lower() != target_en:
                continue
            vid = _voice_id(item)
            if vid:
                voices.append({"id": vid, "label": _voice_label(vid, item, "kokoro")})

    for key, kind in (("cloned_voices", "cloned"), ("preset_voices", "preset")):
        items = data.get(key)
        if not isinstance(items, list):
            continue
        for item in items:
            vid = _voice_id(item)
            if vid:
                voices.append({"id": vid, "label": _voice_label(vid, item, kind)})

    return voices


def default_voice(settings: Settings, language: str, engine: str = "") -> str:
    """Configured voice, or the first one that speaks ``language`` when the configured one doesn't."""
    chosen = _resolve_engine(settings, engine)
    if chosen == "gemini":
        return settings.gemini_tts_voice  # every Gemini voice speaks every language
    voices = [v["id"] for v in list_voices(settings, language, chosen)]
    if settings.tts_voice and (not voices or settings.tts_voice in voices):
        return settings.tts_voice
    if voices:
        return voices[0]
    raise RuntimeError("Escolha uma voz em Configurações.")
