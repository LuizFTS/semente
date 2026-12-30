"""What works without a cloud: heuristic picker, local server check, framing helpers, word edits."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from engine.ai.clips import Clip
from engine.ai.heuristic import fit_duration, pick_clips, split_sentences
from engine.ai.llm import check_backend, find_clips
from engine.core.cache import prune_expired
from engine.core.config import Settings
from engine.media.framing import YUNET_MODEL, empty_ranges, simplify
from engine.render.captions import Word, retime_words


def talk():
    """Three blocks of speech: a weak one, one opening with a question, and an unfinished one."""
    texts = [
        "e então ele foi embora para casa dele naquele dia.",
        "Você já teve medo de perder a fé? Deus conhece o seu coração. Ele nunca abandona um filho.",
        "e isso aí que eu estava falando né",
    ]
    words, t = [], 0.0
    for text in texts:
        for token in text.split():
            words.append({"word": token, "start": t, "end": t + 0.45})
            t += 0.5
        t += 2.0
    return [{"start": 0.0, "end": t, "text": " ".join(texts), "words": words}]


def test_picker_prefers_strong_openings_and_whole_sentences():
    best = pick_clips(talk(), 1, 5, 12)[0]
    assert best.title.startswith("Você já teve medo")
    assert "sem IA" in best.reason and 5 <= best.duration <= 12
    assert find_clips(talk(), Settings(backend="none", count=1, min_seconds=5, max_seconds=12), log=lambda *_: None)
    assert pick_clips([], 3, 5, 12) == []


def test_picker_grades_every_clip_when_there_is_no_count():
    clips = pick_clips(talk(), None, 3, 5)
    assert len(clips) > 1 and all(0 <= v <= 10 for c in clips for v in c.criteria.values())
    assert "impact" not in clips[0].criteria  # can't be measured without understanding the text


def test_sentences_split_on_punctuation_and_long_pauses():
    assert len(split_sentences(talk())) == 5


def test_wrong_durations_move_the_end_to_a_sentence():
    sentences = split_sentences(talk())
    ends = [s.end for s in sentences]
    for asked_end in (sentences[-1].end, sentences[0].start + 1):  # too long, too short
        clip = Clip(sentences[0].start, asked_end, score=9)
        assert fit_duration(clip, sentences, 5, 12)
        assert clip.start == sentences[0].start and clip.end in ends and 5 <= clip.duration <= 12
    late = Clip(sentences[-1].start, sentences[-1].start + 99, score=9)
    assert not fit_duration(late, sentences, 30, 60) and late.score == 9  # nothing fits: left alone


class LocalServer(BaseHTTPRequestHandler):
    def _reply(self, code, body):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        found = self.path == "/v1/models"
        self._reply(200 if found else 404, {"data": [{"id": "local-model"}]} if found else {})

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        content = '{"clips": [{"first": 1, "last": 2, "title": "ok"}]}'
        message = {"role": "assistant", "content": content}
        self._reply(200, {"id": "1", "object": "chat.completion", "created": 0, "model": "m", "choices": [{"index": 0, "finish_reason": "stop", "message": message}]})

    def log_message(self, *_):
        pass


@pytest.fixture
def server():
    httpd = HTTPServer(("127.0.0.1", 0), LocalServer)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


def test_local_ai_check(server):
    good = check_backend(Settings(backend="openai", openai_base_url=server, openai_model="local-model"))
    assert good["ok"] and good["models"] == ["local-model"]
    assert good["base_url"] == f"{server}/v1"  # finds the missing /v1
    wrong = check_backend(Settings(backend="openai", openai_base_url=f"{server}/v1", openai_model="outro"))
    assert not wrong["ok"] and "outro" in wrong["message"] and wrong["models"] == ["local-model"]


class ChatOnlyServer(LocalServer):
    """No model list and 404 outside the endpoint, like a small custom API."""

    hold: threading.Event | None = None
    dropped = threading.Event()

    def do_GET(self):
        self._reply(404, {"detail": "Not Found"})

    def do_POST(self):
        if self.path != "/v1/chat/completions":
            self.rfile.read(int(self.headers["Content-Length"]))
            self._reply(404, {"detail": "Not Found"})
        elif self.hold is not None:
            self.rfile.read(int(self.headers["Content-Length"]))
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
        else:
            super().do_POST()


@pytest.fixture
def chat_only():
    ChatOnlyServer.hold = None
    ChatOnlyServer.dropped.clear()
    httpd = HTTPServer(("127.0.0.1", 0), ChatOnlyServer)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{httpd.server_port}"
    httpd.shutdown()
    httpd.server_close()


def test_local_ai_check_without_a_model_list(chat_only):
    for typed in (chat_only, f"{chat_only}/v1/chat/completions"):
        result = check_backend(Settings(backend="openai", openai_base_url=typed, openai_model="any"))
        assert result["ok"] and result["base_url"] == f"{chat_only}/v1", result["message"]
    assert "base_url" not in check_backend(Settings(backend="openai", openai_base_url=f"{chat_only}/v1"))


def test_cancelling_drops_the_connection(chat_only):
    ChatOnlyServer.hold = threading.Event()
    cancel = threading.Event()
    settings = Settings(backend="openai", openai_base_url=f"{chat_only}/v1", use_cache=False)
    errors = []

    def ask():
        try:
            find_clips(talk(), settings, log=lambda *_: None, cancel_event=cancel)
        except Exception as exc:
            errors.append(exc)

    thread = threading.Thread(target=ask, daemon=True)
    thread.start()
    assert ChatOnlyServer.hold.wait(10)
    cancel.set()
    assert ChatOnlyServer.dropped.wait(5)  # the server can stop generating
    thread.join(5)
    assert errors and not thread.is_alive()


def test_local_ai_check_explains_a_server_that_is_off():
    result = check_backend(Settings(backend="openai", openai_base_url="http://127.0.0.1:9/v1"))
    assert not result["ok"] and "Nada respondeu" in result["message"]


def test_empty_ranges_need_an_exit_by_the_edge_or_total_stillness():
    times = [0.0, 1.0, 2.0, 3.0, 4.0]
    left = empty_ranges(times, [0.4, 0.05, None, None, 0.1], [True] * 5, 1.0)
    assert left == [(2.0, 4.0)]
    assert empty_ranges(times, [0.5, 0.5, None, None, 0.5], [True] * 5, 1.0) == []  # turned around
    assert empty_ranges(times, [0.5, 0.5, None, None, 0.5], [False] * 5, 1.0) == [(2.0, 4.0)]


def test_simplify_keeps_the_turns():
    path = [(0, 0.5), (1, 0.5), (2, 0.5), (3, 0.7), (4, 0.9), (5, 0.9)]
    assert simplify(path, 0.001) == [(0, 0.5), (2, 0.5), (4, 0.9), (5, 0.9)]


def test_face_model_is_bundled():
    assert YUNET_MODEL.is_file()


@pytest.mark.parametrize(
    "text, expected",
    [
        ("um dois três", [("um", 0, 1), ("dois", 1, 2), ("três", 2, 3)]),
        ("um três", [("um", 0, 1), ("três", 2, 3)]),
        ("Um, dois. três", [("Um,", 0, 1), ("dois.", 1, 2), ("três", 2, 3)]),
    ],
)
def test_retime_keeps_unchanged_words(text, expected):
    old = [Word(0, 1, "um"), Word(1, 2, "dois"), Word(2, 3, "três")]
    assert [(w.text, w.start, w.end) for w in retime_words(old, text, 0, 3)] == expected


def test_retime_inserted_word_only_borrows_from_its_neighbour():
    old = [Word(0, 1, "um"), Word(1, 2, "três"), Word(2, 3, "quatro")]
    new = retime_words(old, "um dois três quatro", 0, 3)
    assert [w.text for w in new] == ["um", "dois", "três", "quatro"]
    assert (new[2].start, new[3].start) == (1, 2)
    assert retime_words(old, "zero um três quatro", 0, 3)[0].start == 0
    assert retime_words(old, "  ", 0, 3) == []


def test_cache_never_expires_videos_used_by_projects(tmp_path):
    import os

    for name in ("a.mp4", "b.mp4"):
        (tmp_path / name).touch()
        os.utime(tmp_path / name, (0, 0))
    prune_expired(tmp_path, 2, keep={"a"})
    assert [p.name for p in tmp_path.iterdir()] == ["a.mp4"]
