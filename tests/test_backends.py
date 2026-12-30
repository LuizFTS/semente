"""OpenAI-compatible backend: structured output with fallbacks (no network)."""

import pytest

openai = pytest.importorskip("openai")
httpx = pytest.importorskip("httpx")

from engine.ai.llm import GRADE, SPLIT, OpenAIBackend, api_base  # noqa: E402
from engine.core.config import Settings  # noqa: E402


def test_schema_requires_every_field_in_strict_mode():
    schema = SPLIT.schema()
    item = schema["properties"]["clips"]["items"]
    assert set(item["required"]) == set(item["properties"])
    assert item["additionalProperties"] is False
    assert "additionalProperties" not in GRADE.schema(strict=False)


class FakeCompletions:
    def __init__(self, reject):
        self.reject = reject
        self.formats = []

    def create(self, **kwargs):
        fmt = kwargs.get("response_format")
        self.formats.append(fmt["type"] if fmt else None)
        if fmt and fmt["type"] in self.reject:
            request = httpx.Request("POST", "http://test/v1/chat/completions")
            raise openai.BadRequestError(
                "unsupported", response=httpx.Response(400, request=request), body=None
            )
        message = type("M", (), {"content": '{"clips": []}'})
        return type("R", (), {"choices": [type("C", (), {"message": message})]})


@pytest.mark.parametrize(
    ("reject", "expected"),
    [
        (set(), ["json_schema"]),
        ({"json_schema"}, ["json_schema", "json_object"]),
        ({"json_schema", "json_object"}, ["json_schema", "json_object", None]),
    ],
)
def test_falls_back_and_remembers(reject, expected):
    backend = OpenAIBackend(Settings(backend="openai"))
    fake = FakeCompletions(reject)
    backend._client = type("Client", (), {"chat": type("Chat", (), {"completions": fake})})
    assert backend.complete("hola", SPLIT) == '{"clips": []}'
    assert fake.formats == expected
    fake.formats.clear()
    backend.complete("otra vez", SPLIT)
    assert fake.formats == expected[-1:]  # the working format is remembered


class Completions:
    """Answers one scripted (text, finish_reason) per call and keeps what was asked."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        text, reason = self.answers.pop(0)
        message = type("M", (), {"content": text})
        return type("R", (), {"choices": [type("C", (), {"message": message, "finish_reason": reason})]})


def scripted(*answers):
    backend = OpenAIBackend(Settings(backend="openai"))
    fake = Completions(*answers)
    backend._client = type("Client", (), {"chat": type("Chat", (), {"completions": fake})})
    return backend, fake


def test_answers_cut_by_the_server_limit_are_asked_again_with_more_room():
    backend, fake = scripted(('{"clips": [', "length"), ('{"clips": []}', "stop"), ('{"clips": []}', "stop"))
    assert backend.complete("oi", SPLIT) == '{"clips": []}'
    backend.complete("de novo", SPLIT)
    assert [c.get("max_tokens") for c in fake.calls] == [None, 8192, 8192]  # remembered


def test_text_larger_than_the_context_is_explained():
    backend, fake = scripted()

    def refuse(**_):
        response = httpx.Response(400, request=httpx.Request("POST", "http://test"))
        body = {"detail": "request (20013 tokens) exceeds the available context size (16384 tokens)"}
        raise openai.BadRequestError(f"Error code: 400 - {body}", response=response, body=body)

    fake.create = refuse
    with pytest.raises(RuntimeError, match="MAX_TRANSCRIPT_CHARS"):
        backend.complete("texto enorme", SPLIT)


@pytest.mark.parametrize("url", ["http://h:1/v1", "http://h:1/v1/", " http://h:1/v1/chat/completions "])
def test_base_url_accepts_the_full_endpoint(url):
    assert api_base(url) == "http://h:1/v1"
