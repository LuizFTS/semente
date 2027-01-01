"""OpenAI and Anthropic through their own APIs, against a fake server (no network)."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

pytest.importorskip("openai")
pytest.importorskip("anthropic")

from engine.ai import llm  # noqa: E402
from engine.ai.llm import GRADE, SPLIT, check_backend, make_backend  # noqa: E402
from engine.core.config import Settings  # noqa: E402
from engine.interfaces.bridge import settings_from_dict, settings_to_dict  # noqa: E402
from engine.interfaces.cli import build_parser, settings_from_args  # noqa: E402

ANSWER = '{"clips": [{"first": 1, "last": 2, "title": "ok"}]}'
CLOUD = ("openai-cloud", "anthropic")


class CloudServer(BaseHTTPRequestHandler):
    """Speaks both formats. ``replies`` scripts the next answers: (status, error) or (text, stop reason)."""

    replies: list = []
    asked: list = []
    keys: list = []
    models: list = []
    hold: threading.Event | None = None
    dropped = threading.Event()

    def _json(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("x-should-retry", "false")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        self.keys.append(self.headers.get("x-api-key") or self.headers.get("Authorization"))
        self._json(200, {"data": [{"id": m, "type": "model"} for m in self.models], "has_more": False})

    def do_POST(self):
        self.keys.append(self.headers.get("x-api-key") or self.headers.get("Authorization"))
        self.asked.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        if self.hold is not None:
            self.hold.set()
            self.connection.settimeout(10)
            try:
                gone = self.connection.recv(1) == b""
            except TimeoutError:
                gone = False
            except OSError:
                gone = True
            if gone:
                self.dropped.set()
            self.close_connection = True
            return
        first, second = self.replies.pop(0) if self.replies else (ANSWER, None)
        if isinstance(first, int):
            self._json(first, {"type": "error", "error": {"type": "error", "message": second, "code": second}})
        elif self.path.endswith("/messages"):
            self._stream(first, second or "end_turn")
        else:
            message = {"role": "assistant", "content": first}
            choice = {"index": 0, "finish_reason": second or "stop", "message": message}
            self._json(200, {"id": "1", "object": "chat.completion", "created": 0, "model": "m", "choices": [choice]})

    def _stream(self, text, stop):
        usage = {"input_tokens": 1, "output_tokens": 1}
        message = {"id": "m", "type": "message", "role": "assistant", "model": "m", "content": [], "stop_reason": None, "stop_sequence": None, "usage": usage}
        events = [
            {"type": "message_start", "message": message},
            {"type": "content_block_start", "index": 0, "content_block": {"type": "thinking", "thinking": "", "signature": ""}},
            {"type": "content_block_stop", "index": 0},
            {"type": "content_block_start", "index": 1, "content_block": {"type": "text", "text": ""}},
            {"type": "content_block_delta", "index": 1, "delta": {"type": "text_delta", "text": text}},
            {"type": "content_block_stop", "index": 1},
            {"type": "message_delta", "delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 1}},
            {"type": "message_stop"},
        ]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for event in events:
            self.wfile.write(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode())
        self.close_connection = True

    def log_message(self, *_):
        pass


@pytest.fixture
def cloud(monkeypatch):
    CloudServer.replies, CloudServer.asked, CloudServer.keys, CloudServer.models = [], [], [], []
    CloudServer.hold = None
    CloudServer.dropped.clear()
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), CloudServer)
    threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    url = f"http://127.0.0.1:{httpd.server_port}"
    monkeypatch.setattr(llm, "OPENAI_URL", f"{url}/v1")
    monkeypatch.setattr(llm, "ANTHROPIC_URL", url)
    yield CloudServer
    httpd.shutdown()
    httpd.server_close()


def settings(backend, **extra):
    return Settings(backend=backend, openai_cloud_api_key="sk-openai", anthropic_api_key="sk-ant", **extra)


@pytest.mark.parametrize("backend", CLOUD)
def test_asks_for_the_schema_and_returns_the_text(cloud, backend):
    assert make_backend(settings(backend)).complete("oi", SPLIT) == ANSWER
    (asked,) = cloud.asked
    assert asked["model"] == settings(backend).llm_model
    sent = asked["output_config"]["format"] if backend == "anthropic" else asked["response_format"]["json_schema"]
    assert sent["schema"] == SPLIT.schema()
    assert "sk-ant" in cloud.keys[0] if backend == "anthropic" else cloud.keys[0] == "Bearer sk-openai"


def test_the_local_server_address_never_receives_the_openai_key(monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:11434/v1")
    client = make_backend(settings("openai-cloud"))._client
    assert str(client.base_url).startswith("https://api.openai.com/v1")


def test_anthropic_never_gets_a_temperature(cloud):
    make_backend(settings("anthropic")).complete("oi", GRADE)
    assert "temperature" not in cloud.asked[0]


def test_openai_models_that_refuse_a_temperature_are_asked_without_it(cloud):
    cloud.replies[:] = [(400, "Unsupported value: 'temperature' does not support 0.2 with this model.")]
    backend = make_backend(settings("openai-cloud"))
    assert backend.complete("oi", SPLIT) == ANSWER
    backend.complete("de novo", SPLIT)
    assert ["temperature" in a for a in cloud.asked] == [True, False, False]  # remembered
    assert all(a["response_format"]["type"] == "json_schema" for a in cloud.asked)  # the schema was not the problem


def test_openai_answers_cut_at_the_model_limit_are_not_asked_with_less_room(cloud):
    cloud.replies[:] = [('{"clips": [', "length")]
    make_backend(settings("openai-cloud")).complete("oi", SPLIT)
    assert len(cloud.asked) == 1


@pytest.mark.parametrize("reason", ["schema_enforcement_failed", "max_tokens"])
def test_incomplete_anthropic_answers_are_invalid(cloud, reason):
    cloud.replies[:] = [(ANSWER, reason)]
    with pytest.raises(ValueError):
        make_backend(settings("anthropic")).complete("oi", SPLIT)


def test_anthropic_refusal_is_explained(cloud):
    cloud.replies[:] = [("", "refusal")]
    with pytest.raises(RuntimeError, match="recusou"):
        make_backend(settings("anthropic")).complete("oi", SPLIT)


@pytest.mark.parametrize("backend", CLOUD)
@pytest.mark.parametrize(
    ("status", "error", "expected"),
    [
        (401, "invalid key", "chave"),
        (403, "forbidden", "permissão"),
        (404, "not found", "não existe"),
        (429, "rate_limit", "limite de uso"),
        (429, "insufficient_quota", "crédito"),
        (400, "Your credit balance is too low to access the API", "crédito"),
        (529, "overloaded", "instável"),
    ],
)
def test_errors_are_explained(cloud, backend, status, error, expected):
    cloud.replies[:] = [(status, error)] * 4
    result = check_backend(settings(backend))
    assert not result["ok"] and expected in result["message"], result["message"]


@pytest.mark.parametrize("backend", CLOUD)
def test_check_lists_the_models_of_the_account(cloud, backend):
    cloud.models = ["gpt-x", "gpt-x-audio", "text-embedding-3", "o9", "claude-x"]
    result = check_backend(settings(backend))
    assert result["ok"], result["message"]
    assert result["models"] == (["gpt-x", "o9"] if backend == "openai-cloud" else sorted(cloud.models))
    assert "base_url" not in result


@pytest.mark.parametrize("backend", CLOUD)
def test_missing_key_is_explained(backend):
    result = check_backend(Settings(backend=backend))
    assert not result["ok"] and result["message"].startswith("Falta a chave")


@pytest.mark.parametrize("backend", CLOUD)
def test_cancelling_drops_the_connection(cloud, backend):
    cloud.hold = threading.Event()
    client = make_backend(settings(backend))
    errors = []

    def ask():
        try:
            client.complete("oi", SPLIT)
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=ask, daemon=True)
    thread.start()
    assert cloud.hold.wait(10)
    client.close()
    assert cloud.dropped.wait(5)
    thread.join(5)
    assert errors and not thread.is_alive()


@pytest.mark.parametrize("backend", CLOUD)
def test_large_context_like_gemini(backend):
    assert settings(backend).effective_chunk_chars == Settings(backend="gemini").effective_chunk_chars
    assert Settings(backend="openai").effective_chunk_chars == 10_000


def test_keys_come_from_the_environment_apart_from_the_local_server(monkeypatch):
    for name, value in {
        "OPENAI_API_KEY": "local",
        "OPENAI_CLOUD_API_KEY": "sk-1",
        "OPENAI_CLOUD_MODEL": "gpt-x",
        "ANTHROPIC_API_KEY": "sk-2",
        "ANTHROPIC_MODEL": "claude-x",
    }.items():
        monkeypatch.setenv(name, value)
    s = Settings.from_env()
    assert (s.openai_api_key, s.openai_cloud_api_key, s.openai_cloud_model) == ("local", "sk-1", "gpt-x")
    assert (s.anthropic_api_key, s.anthropic_model) == ("sk-2", "claude-x")


def test_settings_survive_the_trip_to_the_app():
    s = settings("anthropic", anthropic_model="claude-x", openai_cloud_model="gpt-x")
    back = settings_from_dict(settings_to_dict(s))
    assert settings_to_dict(back) == settings_to_dict(s)


@pytest.mark.parametrize(("backend", "field"), [("openai-cloud", "openai_cloud_model"), ("anthropic", "anthropic_model")])
def test_cli_model_goes_to_the_chosen_provider(backend, field):
    s = settings_from_args(build_parser().parse_args(["v.mp4", "--backend", backend, "--model", "x"]))
    assert s.backend == backend and getattr(s, field) == "x" and s.llm_model == "x"
