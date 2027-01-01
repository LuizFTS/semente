"""Publishing: the channel connection, resumable uploads, the day folders and the queue."""

import json
import os
import re
import threading
import time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from engine.publish import archive, vault, youtube
from engine.publish.publisher import Publisher, video_tags

SECRETS = ("segredo-do-cliente", "token-longo", "token-curto")


class FakeGoogle:
    """Token, channel and resumable upload endpoints, with failures on demand."""

    def __init__(self):
        self.videos, self.sessions, self.started = [], {}, []
        self.cut_after = []  # bytes accepted before the connection drops, one per upload attempt
        self.lose_answer = False  # everything arrives, but the answer never comes back
        self.refuse = None  # (status, reason) when a session starts
        self.expire = self.expire_next = False
        self.channel = ("UC1", "Canal Um")
        self.scope = youtube.SCOPES
        self.renewed = 0
        self.revoked = []
        self.hold = threading.Event()
        self.hold.set()
        google = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_):
                pass

            def reply(self, status, data=None, **headers):
                body = json.dumps(data).encode() if data is not None else b""
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                for k, v in headers.items():
                    self.send_header(k, v)
                self.end_headers()
                self.wfile.write(body)

            def body(self):
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))

            def do_GET(self):
                item = {"id": google.channel[0], "snippet": {"title": google.channel[1]}}
                self.reply(200, {"items": [item]})

            def do_POST(self):
                path, body = urlsplit(self.path), self.body()
                if path.path == "/token":
                    form = {k: v[0] for k, v in parse_qs(body.decode()).items()}
                    google.renewed += form["grant_type"] == "refresh_token"
                    if form.get("refresh_token") == "revogado":
                        return self.reply(400, {"error": "invalid_grant"})
                    answer = {"access_token": "token-curto", "expires_in": 3600, "scope": google.scope}
                    if form["grant_type"] == "authorization_code":
                        assert form["code"] == "codigo" and form["code_verifier"]
                        answer["refresh_token"] = "token-longo"
                    return self.reply(200, answer)
                if path.path == "/revoke":
                    google.revoked.append(body.decode())
                    return self.reply(200, {})
                assert self.headers["Authorization"] == "Bearer token-curto"
                if google.refuse:
                    status, reason = google.refuse
                    return self.reply(status, {"error": {"message": "não", "errors": [{"reason": reason}]}})
                sid = str(len(google.started))
                google.started.append(json.loads(body))
                google.sessions[sid] = {"body": google.started[-1], "data": b"", "video": None}
                self.reply(200, {}, Location=f"{google.url}/session/{sid}")

            def do_PUT(self):
                google.hold.wait(10)
                session = google.sessions.get(self.path.rpartition("/")[2])
                if session is None or google.expire:
                    self.close_connection = True
                    return self.reply(404)
                size = int(self.headers["Content-Range"].rpartition("/")[2])
                length = int(self.headers["Content-Length"])
                if length:
                    first = int(re.match(r"bytes (\d+)-", self.headers["Content-Range"])[1])
                    assert first == len(session["data"])  # never repeats nor skips
                    if google.cut_after:
                        session["data"] += self.rfile.read(google.cut_after.pop(0))
                        self.close_connection = True
                        return self.connection.close()
                    session["data"] += self.rfile.read(length)
                if len(session["data"]) < size:
                    got = {"Range": f"bytes=0-{len(session['data']) - 1}"} if session["data"] else {}
                    return self.reply(308, **got)
                if session["video"] is None:
                    session["video"] = {"id": f"v{len(google.videos)}", "status": session["body"]["status"]}
                    google.videos.append(session)
                if google.lose_answer:
                    google.lose_answer = False
                    google.expire = google.expire_next
                    self.close_connection = True
                    return self.connection.close()
                self.reply(200, session["video"])

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, args=(0.02,), daemon=True).start()


@pytest.fixture
def google(monkeypatch):
    fake = FakeGoogle()
    for name, path in {"TOKEN_URL": "/token", "REVOKE_URL": "/revoke", "API_URL": "", "UPLOAD_URL": "/upload"}.items():
        monkeypatch.setattr(youtube, name, fake.url + path)
    monkeypatch.setattr(youtube, "_FIRST_WAIT", 0.02)
    yield fake
    fake.hold.set()
    fake.server.shutdown()


class Box:
    def __init__(self, root):
        self.root, self.events = root, []
        self.start()

    def start(self):
        self.pub = Publisher(self.events.append, self.root / "publish")

    def until(self, check, seconds=15):
        limit = time.monotonic() + seconds
        while time.monotonic() < limit:
            state = self.pub.state()
            if check(state):
                return state
            time.sleep(0.02)
        raise AssertionError(state)

    def connect(self, file, **answer):
        query = {k: v[0] for k, v in parse_qs(urlsplit(self.pub.connect(str(file))).query).items()}
        assert query["code_challenge_method"] == "S256" and query["access_type"] == "offline"
        assert httpx.get(query["redirect_uri"], params={"code": "x", "state": "outro"}).status_code == 404
        httpx.get(query["redirect_uri"], params={"state": query["state"], **(answer or {"code": "codigo"})})
        return self.until(lambda s: not s["connecting"])

    def clip(self, name="corte", size=1_000_000, dubbed=False, **data):
        path = self.root / f"{name}.mp4"
        path.write_bytes(os.urandom(size))
        self.pub.add(path, {"title": name, "hashtags": ["#fe"], **data}, dubbed, key=data.get("key", ""))
        return self.pub.state()["posts"][-1]["id"]

    def post(self, post_id):
        return next(p for p in self.pub.state()["posts"] if p["id"] == post_id)

    def disk(self):
        return "".join(p.read_text("utf-8") for p in (self.root / "publish").glob("*.json"))


@pytest.fixture
def client_file(tmp_path):
    path = tmp_path / "client.json"
    path.write_text(json.dumps({"installed": {"client_id": "id", "client_secret": "segredo-do-cliente"}}))
    return path


@pytest.fixture
def box(tmp_path, google, monkeypatch):
    monkeypatch.setattr("engine.publish.publisher.find_drive", lambda: "")
    b = Box(tmp_path)
    yield b
    b.pub.close()


@pytest.fixture
def ready(box, client_file):
    box.connect(client_file)
    return box


def later(**delta):
    return (datetime.now() + timedelta(**(delta or {"days": 2}))).strftime("%Y-%m-%dT%H:%M")


def sent(box, *ids):
    return box.until(lambda s: all(p["state"] == "sent" for p in s["posts"] if p["id"] in ids))


def test_secrets_come_back_and_are_not_readable():
    stored = vault.protect("token ção")
    assert "token" not in stored and vault.reveal(stored) == "token ção"
    assert vault.reveal("dpapi:AAAA") == "" and vault.reveal("lixo") == ""


def test_connecting_keeps_secrets_away_from_screen_and_disk(box, client_file):
    state = box.connect(client_file)
    assert state["channels"] == [{"id": "UC1", "title": "Canal Um"}] and not state["login_error"]
    seen = box.disk() + json.dumps(box.events)
    assert not [s for s in SECRETS if s in seen]
    box.pub.close()
    box.start()
    assert box.pub.state()["channels"] == state["channels"]


def test_a_refused_or_incomplete_permission_is_explained(box, client_file, google):
    assert "não foi concedida" in box.connect(client_file, error="access_denied")["login_error"]
    google.scope = "https://www.googleapis.com/auth/youtube.readonly"
    state = box.connect(client_file)
    assert "marque todas" in state["login_error"] and not state["channels"]


def test_only_a_desktop_client_is_accepted(box, tmp_path):
    for content, message in (('{"web": {"client_id": "a", "client_secret": "b"}}', "Desktop"), ("[]", "JSON"), ("x", "JSON")):
        (tmp_path / "c.json").write_text(content)
        with pytest.raises(ValueError, match=message):
            box.pub.connect(str(tmp_path / "c.json"))


def test_a_video_goes_private_scheduled_and_declared(ready, google):
    clip = ready.clip(title="Fé", description="Texto", hashtags=["#fe", "#Fe", "#vida"])
    when = later()
    ready.pub.update({clip: {"when": when}})
    ready.pub.send([clip])
    post = next(p for p in sent(ready, clip)["posts"])
    assert post["video"] == "v0" and post["percent"] == 100
    video = google.videos[0]
    assert video["data"] == Path(post["file"]).read_bytes()
    assert video["body"]["snippet"] == {"title": "Fé", "description": "Texto", "tags": ["fe", "vida"]}
    status = video["body"]["status"]
    assert status["privacyStatus"] == "private" and status["containsSyntheticMedia"] is False
    assert datetime.fromisoformat(status["publishAt"]).timestamp() == datetime.fromisoformat(when).timestamp()
    assert video["body"]["paidProductPlacementDetails"] == {"hasPaidProductPlacement": False}


def test_a_dropped_connection_continues_without_duplicating(ready, google):
    google.cut_after = [300_000, 0, 200_000]
    clip = ready.clip()
    ready.pub.update({clip: {"when": later()}})
    ready.pub.send([clip])
    sent(ready, clip)
    assert len(google.started) == 1 and len(google.videos) == 1
    assert google.videos[0]["data"] == (ready.root / "corte.mp4").read_bytes()


def test_a_lost_answer_does_not_send_again(ready, google):
    google.lose_answer = True
    clip = ready.clip()
    ready.pub.update({clip: {"when": later()}})
    ready.pub.send([clip])
    sent(ready, clip)
    assert len(google.started) == 1 and len(google.videos) == 1


def test_closing_the_app_continues_the_same_upload(ready, google):
    clip = ready.clip()
    ready.pub.update({clip: {"when": later()}})
    google.hold.clear()
    ready.pub.send([clip])
    ready.until(lambda s: len(google.started) == 1 and "session" in ready.disk())
    ready.until(lambda s: '"session": "dpapi:' in ready.disk() or '"session": "plain:' in ready.disk())
    assert "/session/0" not in ready.disk()
    ready.pub.close()
    google.hold.set()
    time.sleep(0.3)
    ready.start()
    assert ready.pub.open()["posts"][0]["state"] in ("waiting", "sending")
    sent(ready, clip)
    assert len(google.started) == 1 and len(google.videos) == 1


def test_an_expired_session_restarts_unless_the_video_may_have_arrived(ready, google):
    clip = ready.clip()
    ready.pub.update({clip: {"when": later()}})
    google.lose_answer = google.expire_next = True
    ready.pub.send([clip])
    state = ready.until(lambda s: s["posts"][0]["state"] in ("unsure", "error") or s["paused"])
    assert state["posts"][0]["state"] == "unsure" and "YouTube Studio" in state["posts"][0]["message"]
    google.expire = False
    ready.pub.send([clip])
    sent(ready, clip)

    other = ready.clip("outro")
    ready.pub.update({other: {"when": later(), "title": "outro"}})
    google.cut_after, real = [1000], google.sessions
    google.sessions = type("Forgets", (dict,), {"get": lambda s, k: None if s[k]["data"] else s[k]})()
    ready.pub.send([other])
    sent(ready, other)  # only part of it had arrived: starts again by itself
    google.sessions = real
    assert [v["body"]["snippet"]["title"] for v in google.videos].count("outro") == 1


def test_the_daily_limit_pauses_the_queue_and_keeps_the_order(ready, google):
    first, second = ready.clip("um"), ready.clip("dois")
    ready.pub.update({first: {"when": later(days=3)}, second: {"when": later(days=2)}})
    google.refuse = (400, "uploadLimitExceeded")
    ready.pub.send([first, second])
    state = ready.until(lambda s: s["paused"])
    assert "limite diário" in state["paused"] and {p["state"] for p in state["posts"]} == {"waiting"}
    google.refuse = None
    ready.pub.resume()
    sent(ready, first, second)
    assert [v["body"]["snippet"]["title"] for v in google.videos] == ["dois", "um"]


def test_one_refused_video_does_not_stop_the_others(ready, google):
    first, second = ready.clip("um"), ready.clip("dois")
    ready.pub.update({first: {"when": later(days=2)}, second: {"when": later(days=3)}})
    google.refuse = (400, "invalidTitle")
    ready.pub.send([first])
    assert "título" in ready.until(lambda s: s["posts"][0]["state"] == "error")["posts"][0]["message"]
    google.refuse = None
    ready.pub.send([second])
    sent(ready, second)


def test_lost_access_asks_to_connect_again(ready, google, monkeypatch):
    clip = ready.clip()
    ready.pub.update({clip: {"when": later()}})
    ready.pub._channels[0]["refresh_token"] = vault.protect("revogado")
    ready.pub.send([clip])
    assert "Conecte o canal de novo" in ready.until(lambda s: s["paused"])["paused"]
    assert not google.started


def test_nothing_incomplete_or_late_is_sent(ready, google):
    clip = ready.clip(dubbed=True)
    steps = [
        ({"synthetic": None}, "IA"),
        ({"synthetic": True}, "data e a hora"),
        ({"when": later(minutes=-10)}, "já passou"),
        ({"when": later(), "title": "x" * 101}, "título"),
        ({"title": "a <b>"}, "< e >"),
        ({"title": "ok", "channel": "outro"}, "canal"),
    ]
    for patch, message in steps:
        ready.pub.update({clip: patch})
        with pytest.raises(ValueError, match=message):
            ready.pub.send([clip])
    assert not google.started


def test_a_date_that_passes_while_waiting_is_never_published_at_once(ready, google, monkeypatch):
    clip = ready.clip()
    ready.pub.update({clip: {"when": later()}})
    google.cut_after = [1000]
    real = ready.pub._late
    monkeypatch.setattr(ready.pub, "_late", lambda p: "a data já passou" if google.started and not google.cut_after else real(p))
    ready.pub.send([clip])
    state = ready.until(lambda s: s["posts"][0]["state"] == "error")
    assert "já passou" in state["posts"][0]["message"] and not google.videos


def test_stopping_and_editing(ready, google):
    clip, other = ready.clip("um"), ready.clip("dois")
    ready.pub.update({clip: {"when": later(days=1)}, other: {"when": later(days=2)}})
    google.hold.clear()
    ready.pub.send([clip, other])
    ready.until(lambda s: len(google.started) == 1)
    with pytest.raises(ValueError, match="na fila"):
        ready.pub.update({other: {"title": "novo"}})
    with pytest.raises(ValueError, match="Pare o envio"):
        ready.pub.remove([clip])
    ready.pub.unqueue([other])
    ready.pub.pause()
    google.hold.set()
    ready.until(lambda s: not ready.pub.sending())
    assert ready.post(other)["state"] == "draft" and ready.pub.state()["paused"]
    ready.pub.resume()
    sent(ready, clip)
    assert len(google.started) == 1 and len(google.videos) == 1


def test_a_new_render_replaces_the_one_not_sent(ready):
    clip = ready.clip("v1", key="p/c/", title="Antes")
    ready.pub.update({clip: {"when": later(), "title": "Meu título"}})
    ready.clip("v2", key="p/c/", title="Depois")
    posts = ready.pub.state()["posts"]
    assert len(posts) == 1 and posts[0]["title"] == "Meu título" and posts[0]["file"].endswith("v2.mp4") and posts[0]["when"]


def test_older_renders_come_from_the_output_folder(box, tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    for name, extra in (("a", {}), ("b", {"dubbed": True}), ("c", {"dubbed": False})):
        (out / f"{name}.mp4").write_bytes(b"x")
        (out / f"{name}.json").write_text(json.dumps({"title": name, "hashtags": ["#x"], **extra}))
    (out / "sem-video.json").write_text('{"title": "x"}')
    (out / "ruim.json").write_text("{")
    (out / "ruim.mp4").write_bytes(b"x")
    assert box.pub.scan(out) == 3 and box.pub.scan(out) == 0
    assert [p["synthetic"] for p in box.pub.state()["posts"]] == [None, None, False]  # asks when it can't know


def test_the_copy_follows_the_date_and_only_ours_moves(ready, tmp_path):
    drive = tmp_path / "Drive"
    (drive / "2099" / "1 - Janeiro").mkdir(parents=True)
    ready.pub.set_archive_root(str(drive))
    clip = ready.clip()
    ready.pub.update({clip: {"when": "2099-01-20T18:00"}})
    ready.until(lambda s: s["posts"][0]["archive"])
    first = drive / "2099" / "1 - Janeiro" / "20" / "corte.mp4"
    assert first.read_bytes() == (tmp_path / "corte.mp4").read_bytes()
    ready.pub.update({clip: {"when": "2099-02-03T18:00"}})
    second = drive / "2099" / "02" / "03" / "corte.mp4"
    ready.until(lambda s: s["posts"][0]["archive"] == str(second))
    assert second.is_file() and not first.exists()

    other = drive / "2099" / "02" / "04" / "corte.mp4"  # put there by hand
    other.parent.mkdir()
    other.write_bytes(second.read_bytes())
    second.unlink()
    ready.pub.update({clip: {"when": "2099-02-04T18:00"}})
    ready.until(lambda s: s["posts"][0]["archive"] == str(other))
    ready.pub.update({clip: {"when": "2099-02-05T18:00"}})
    ready.until(lambda s: "05" in s["posts"][0]["archive"])
    assert other.is_file()


def test_a_new_render_replaces_its_copy(ready, tmp_path):
    drive = tmp_path / "Drive"
    drive.mkdir()
    ready.pub.set_archive_root(str(drive))
    clip = ready.clip("v1", key="p/c/")
    ready.pub.update({clip: {"when": "2099-01-20T18:00"}})
    ready.until(lambda s: s["posts"][0]["archive"])
    ready.clip("v2", key="p/c/")
    ready.until(lambda s: s["posts"][0]["archive"].endswith("v2.mp4"))
    assert [p.name for p in drive.rglob("*.mp4")] == ["v2.mp4"]


def test_a_missing_drive_does_not_block_publishing(ready, tmp_path, google):
    drive = tmp_path / "Drive"
    drive.mkdir()
    ready.pub.set_archive_root(str(drive))
    drive.rmdir()
    clip = ready.clip()
    ready.pub.update({clip: {"when": later()}})
    assert "disponível" in ready.until(lambda s: s["posts"][0]["archive_error"])["posts"][0]["archive_error"]
    ready.pub.send([clip])
    sent(ready, clip)


@pytest.mark.parametrize("name", ["Janeiro", "01", "1", "01 - Janeiro", "janeiro 2099"])
def test_existing_month_folders_are_reused(tmp_path, name):
    (tmp_path / "2099" / name).mkdir(parents=True)
    found = archive.day_folder(tmp_path, datetime(2099, 1, 5)).parent.name
    assert found == (name if name != "janeiro 2099" else "01")


def test_disconnecting_revokes_and_frees_the_clips(ready, google):
    clip = ready.clip()
    assert ready.post(clip)["channel"] == "UC1"
    ready.pub.disconnect("UC1")
    assert google.revoked == ["token=token-longo"] and ready.post(clip)["channel"] == "" and not ready.pub.state()["channels"]


def test_a_second_channel_keeps_its_own_access(ready, google, client_file):
    google.channel = ("UC2", "Canal Dois")
    assert [c["title"] for c in ready.connect(client_file)["channels"]] == ["Canal Um", "Canal Dois"]
    clip = ready.clip()
    ready.pub.update({clip: {"channel": "UC2", "when": later()}})
    ready.pub.send([clip])
    sent(ready, clip)
    ready.pub.disconnect("UC2")
    assert not google.revoked  # same client as the other channel


def test_tags_fit_the_field():
    tags = video_tags([f"#tag{i:04d}" for i in range(100)])
    assert len(" ".join(tags)) <= 500 < len(" ".join([*tags, "tag9999"]))


def test_a_damaged_list_is_kept_aside(box):
    box.clip()
    box.pub.close()
    (box.root / "publish" / "posts.json").write_text("{")
    box.start()
    assert box.pub.state()["posts"] == [] and (box.root / "publish" / "posts.damaged.json").is_file()
