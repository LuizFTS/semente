"""Tests for TTS settings, local OpenAI-compatible server speaker and Gemini speaker (no network)."""

from __future__ import annotations

import base64
import json
from types import SimpleNamespace

import httpx
import pytest

from engine.core.config import Settings
from engine.interfaces.bridge import settings_from_dict, settings_to_dict
from engine.media import tts as tts_module
from engine.media.tts import default_voice, list_voices, make_speaker

WAV_BYTES = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 16
_REAL_HTTPX_CLIENT = httpx.Client

VOICES_PAYLOAD = {
    "preset_voices": ["Vivian", "Serena"],
    "kokoro_voices": [
        {"voice": "pf_dora", "language": "Portuguese", "gender": "female"},
        {"voice": "pm_alex", "language": "Portuguese", "gender": "male"},
        {"voice": "pm_santa", "language": "Portuguese", "gender": "male"},
        {"voice": "af_alloy", "language": "English", "gender": "female"},
    ],
    "cloned_voices": [
        {
            "voice": "gemini_1",
            "emotions": [{"emotion": "neutro", "language": "Portuguese"}],
        }
    ],
}


def _patch_httpx_client(monkeypatch: pytest.MonkeyPatch, handler):
    transport = httpx.MockTransport(handler)
    created: list[dict] = []

    def fake_client(*args, **kwargs):
        created.append(kwargs)
        kwargs.pop("transport", None)
        return _REAL_HTTPX_CLIENT(*args, transport=transport, **kwargs)

    monkeypatch.setattr(httpx, "Client", fake_client)
    return created


def _fake_genai(monkeypatch: pytest.MonkeyPatch, create_fn):
    init_calls: list[dict] = []

    class FakeClient:
        def __init__(self, **kwargs):
            init_calls.append(kwargs)
            self.interactions = SimpleNamespace(create=create_fn)

    import google.genai

    monkeypatch.setattr(google.genai, "Client", FakeClient)
    return init_calls


def test_settings_roundtrip_and_blank_handling():
    s = Settings(
        target_language="es",
        tts_backend="server",
        tts_base_url="http://127.0.0.1:9000/v1",
        tts_model="kokoro",
        tts_api_key="secret",
        tts_voice="pf_dora",
        gemini_tts_model="gemini-3.8-pro-tts",
        gemini_tts_voice="Kore",
    )
    restored = settings_from_dict(settings_to_dict(s))
    assert restored.target_language == "es"
    assert restored.tts_backend == "server"
    assert restored.tts_base_url == "http://127.0.0.1:9000/v1"
    assert restored.tts_model == "kokoro"
    assert restored.tts_api_key == "secret"
    assert restored.tts_voice == "pf_dora"
    assert restored.gemini_tts_model == "gemini-3.8-pro-tts"
    assert restored.gemini_tts_voice == "Kore"

    blank = settings_from_dict(
        {
            "target_language": "  ",
            "tts_backend": "  ",
            "tts_base_url": "  ",
            "tts_model": "  ",
            "tts_api_key": "  ",
            "tts_voice": "  ",
            "gemini_tts_model": "  ",
            "gemini_tts_voice": "  ",
        }
    )
    assert blank.target_language == "pt-BR"
    assert blank.tts_backend == "gemini"
    assert blank.tts_base_url == "http://127.0.0.1:8085/v1"
    assert blank.tts_model == ""
    assert blank.tts_api_key == "none"
    assert blank.tts_voice == ""
    assert blank.gemini_tts_model == "gemini-3.8-flash-tts"
    assert blank.gemini_tts_voice == "Charon"


def test_server_speak_sends_expected_payload_and_auth(monkeypatch):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=WAV_BYTES, headers={"content-type": "audio/wav"})

    clients = _patch_httpx_client(monkeypatch, handler)
    s = Settings(tts_backend="server", tts_base_url="http://127.0.0.1:8085/v1/", tts_api_key="my-key")
    speaker = make_speaker(s)
    assert speaker.engine == "server"
    assert clients[0]["timeout"] == 900

    audio = speaker.speak("Olá mundo", "pf_dora", "pt-BR")
    assert audio == WAV_BYTES
    req = seen[0]
    assert str(req.url) == "http://127.0.0.1:8085/v1/audio/speech"
    assert req.headers["authorization"] == "Bearer my-key"
    body = json.loads(req.content)
    assert body == {
        "input": "Olá mundo",
        "voice": "pf_dora",
        "response_format": "wav",
        "language": "Portuguese",
    }
    assert "model" not in body

    s_model = Settings(tts_backend="server", tts_model="kokoro-v1")
    speaker_model = make_speaker(s_model)
    speaker_model.speak("Oi", "pf_dora", "pt-BR")
    assert json.loads(seen[1].content)["model"] == "kokoro-v1"


@pytest.mark.parametrize("status", [400, 422])
def test_server_retries_without_language_and_remembers(monkeypatch, status):
    bodies: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if "language" in body:
            return httpx.Response(status, json={"detail": "unknown field: language"})
        return httpx.Response(200, content=WAV_BYTES, headers={"content-type": "audio/wav"})

    _patch_httpx_client(monkeypatch, handler)
    speaker = make_speaker(Settings(tts_backend="server"))

    assert speaker.speak("Primeira", "Vivian", "pt-BR") == WAV_BYTES
    assert speaker.speak("Segunda", "Vivian", "pt-BR") == WAV_BYTES
    assert ["language" in b for b in bodies] == [True, False, False]


def test_server_error_cases_raise_portuguese_runtime_error(monkeypatch):
    def refused(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    _patch_httpx_client(monkeypatch, refused)
    with pytest.raises(RuntimeError, match="respondeu|ligado"):
        make_speaker(Settings(tts_backend="server")).speak("Oi", "pf_dora", "pt-BR")

    def err_500(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"detail": "modelo quebrado"})

    _patch_httpx_client(monkeypatch, err_500)
    with pytest.raises(RuntimeError, match="modelo quebrado"):
        make_speaker(Settings(tts_backend="server")).speak("Oi", "pf_dora", "pt-BR")

    def err_401(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"detail": "bad token"})

    _patch_httpx_client(monkeypatch, err_401)
    with pytest.raises(RuntimeError, match="chave"):
        make_speaker(Settings(tts_backend="server")).speak("Oi", "pf_dora", "pt-BR")

    def json_200(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"detail": "não é áudio"})

    _patch_httpx_client(monkeypatch, json_200)
    with pytest.raises(RuntimeError, match="não é áudio"):
        make_speaker(Settings(tts_backend="server")).speak("Oi", "pf_dora", "pt-BR")

    def json_with_audio_ctype(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b'{"detail": "disguised json"}', headers={"content-type": "audio/wav"})

    _patch_httpx_client(monkeypatch, json_with_audio_ctype)
    with pytest.raises(RuntimeError, match="disguised json"):
        make_speaker(Settings(tts_backend="server")).speak("Oi", "pf_dora", "pt-BR")

    def empty_200(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"", headers={"content-type": "audio/wav"})

    _patch_httpx_client(monkeypatch, empty_200)
    with pytest.raises(RuntimeError, match="vazio"):
        make_speaker(Settings(tts_backend="server")).speak("Oi", "pf_dora", "pt-BR")

    long_msg = "x" * 500

    def long_err(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"detail": long_msg})

    _patch_httpx_client(monkeypatch, long_err)
    with pytest.raises(RuntimeError) as exc_info:
        make_speaker(Settings(tts_backend="server")).speak("Oi", "pf_dora", "pt-BR")
    assert "x" * 301 not in str(exc_info.value)


def test_list_server_voices_filters_orders_and_labels(monkeypatch):
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).endswith("/v1/voices")
        return httpx.Response(200, json=VOICES_PAYLOAD)

    _patch_httpx_client(monkeypatch, handler)
    voices = list_voices(Settings(tts_backend="server"), "pt-BR")
    ids = [v["id"] for v in voices]
    assert ids == ["pf_dora", "pm_alex", "pm_santa", "gemini_1", "Vivian", "Serena"]
    assert "af_alloy" not in ids
    labels = {v["id"]: v["label"] for v in voices}
    assert "feminina" in labels["pf_dora"]
    assert "masculina" in labels["pm_alex"]
    assert "clonada" in labels["gemini_1"]
    assert labels["Vivian"] == "Vivian"


def test_list_server_voices_handles_404_and_unknown_shapes(monkeypatch):
    _patch_httpx_client(monkeypatch, lambda req: httpx.Response(404, text="not found"))
    assert list_voices(Settings(tts_backend="server"), "pt-BR") == []

    _patch_httpx_client(monkeypatch, lambda req: httpx.Response(200, json={"unexpected": [1, 2, 3]}))
    assert list_voices(Settings(tts_backend="server"), "pt-BR") == []

    _patch_httpx_client(
        monkeypatch,
        lambda req: httpx.Response(200, json={"cloned_voices": ["clone_plain", {"bad": 1}], "preset_voices": [{"voice": "p1"}]}),
    )
    voices = list_voices(Settings(tts_backend="server"), "pt-BR")
    assert [v["id"] for v in voices] == ["clone_plain", "p1"]


def test_default_voice(monkeypatch):
    _patch_httpx_client(monkeypatch, lambda req: httpx.Response(200, json=VOICES_PAYLOAD))
    s = Settings(tts_backend="server", tts_voice="pm_alex")
    assert default_voice(s, "pt-BR") == "pm_alex"
    assert default_voice(s, "en") == "af_alloy"  # a Portuguese voice can't read English
    assert default_voice(Settings(tts_backend="server", tts_voice=""), "pt-BR") == "pf_dora"

    _patch_httpx_client(monkeypatch, lambda req: httpx.Response(404))
    assert default_voice(Settings(tts_backend="server", tts_voice="alloy"), "pt-BR") == "alloy"
    with pytest.raises(RuntimeError, match=r"Escolha uma voz em Configurações\."):
        default_voice(Settings(tts_backend="server", tts_voice=""), "pt-BR")

    assert default_voice(Settings(tts_backend="gemini", gemini_tts_voice="Charon"), "pt-BR") == "Charon"


def test_list_gemini_voices():
    voices = list_voices(Settings(tts_backend="gemini"), "pt-BR")
    assert len(voices) == 30
    assert {"id": "Charon", "label": "Charon (Informative)"} in voices
    assert {"id": "Zephyr", "label": "Zephyr (Bright)"} in voices
    assert {"id": "Sulafat", "label": "Sulafat (Warm)"} in voices


def test_gemini_speaker_missing_key():
    with pytest.raises(RuntimeError, match="Falta GEMINI_API_KEY"):
        make_speaker(Settings(tts_backend="gemini", gemini_api_key=None))


def test_gemini_speaker_uses_v1beta_and_decodes_audio(monkeypatch):
    calls: list[dict] = []

    def create(**kwargs):
        calls.append(kwargs)
        encoded = base64.b64encode(WAV_BYTES).decode("ascii")
        return SimpleNamespace(output_audio=SimpleNamespace(data=encoded))

    init_calls = _fake_genai(monkeypatch, create)
    s = Settings(tts_backend="gemini", gemini_api_key="test-key")
    speaker = make_speaker(s)
    assert speaker.engine == "gemini"
    assert speaker.model == "gemini-3.8-flash-tts"

    http_opts = init_calls[0]["http_options"]
    assert http_opts.api_version == "v1beta"
    assert http_opts.timeout == 120_000

    audio = speaker.speak("Olá", "Charon", "pt-BR")
    assert audio == WAV_BYTES
    assert calls[0]["model"] == "gemini-3.8-flash-tts"
    assert calls[0]["response_format"] == {"type": "audio"}
    assert calls[0]["generation_config"] == {"speech_config": [{"voice": "Charon"}]}
    assert calls[0]["input"] == [{"type": "user_input", "content": [{"type": "text", "text": "Olá"}]}]


def test_gemini_speaker_retries_429_and_refuses_long_wait(monkeypatch):
    from google.genai import errors

    slept: list[float] = []
    monkeypatch.setattr(tts_module.time, "sleep", slept.append)

    attempts = 0

    def create_retry(**kwargs):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise errors.ClientError(
                429,
                {
                    "error": {
                        "code": 429,
                        "message": "Quota exceeded",
                        "status": "RESOURCE_EXHAUSTED",
                        "details": [
                            {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "20s"}
                        ],
                    }
                },
            )
        encoded = base64.b64encode(WAV_BYTES).decode("ascii")
        return SimpleNamespace(output_audio=SimpleNamespace(data=encoded))

    _fake_genai(monkeypatch, create_retry)
    speaker = make_speaker(Settings(tts_backend="gemini", gemini_api_key="test-key"))
    assert speaker.speak("Oi", "Charon", "pt-BR") == WAV_BYTES
    assert attempts == 2
    assert sum(slept) == pytest.approx(20.0)
    assert all(0 < step <= 1.0 for step in slept)

    slept.clear()

    def create_long_wait(**kwargs):
        raise errors.ClientError(
            429,
            {
                "error": {
                    "code": 429,
                    "message": "Daily quota exceeded",
                    "status": "RESOURCE_EXHAUSTED",
                    "details": [
                        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "3600s"}
                    ],
                }
            },
        )

    _fake_genai(monkeypatch, create_long_wait)
    speaker_long = make_speaker(Settings(tts_backend="gemini", gemini_api_key="test-key"))
    with pytest.raises(RuntimeError, match="(?i)limite"):
        speaker_long.speak("Oi", "Charon", "pt-BR")
    assert slept == []


def test_unknown_engine_raises_value_error():
    with pytest.raises(ValueError, match="não suportado"):
        make_speaker(Settings(), engine="unknown")
    with pytest.raises(ValueError, match="não suportado"):
        list_voices(Settings(), "pt-BR", engine="unknown")
