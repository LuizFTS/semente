"""The clips to publish, the connected channels and the queue that sends one video at a time."""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from engine.ai.clips import parse_hashtags
from engine.core.config import data_dir
from engine.core.projects import write_json
from engine.publish import youtube
from engine.publish.archive import day_folder, file_copy, find_drive
from engine.publish.vault import protect, reveal

TITLE_LIMIT, DESCRIPTION_LIMIT, TAGS_LIMIT = 100, 5000, 500
MARGIN = timedelta(minutes=5)  # a date in the past would publish at once
EDITABLE = ("draft", "error", "unsure")
_PRIVATE = ("session", "archive_own", "archive_size", "archive_of", "size", "mtime", "finishing", "key")
_UNSURE = (
    "O envio foi interrompido no fim e o vídeo pode ter chegado. "
    "Confira no YouTube Studio antes de enviar de novo."
)


class _Stopped(Exception):
    pass


def parse_when(text: str) -> datetime | None:
    """Local date and time, as the interface writes them, with the offset of that day."""
    try:
        return datetime.fromisoformat(text).replace(tzinfo=None).astimezone() if text else None
    except (ValueError, OverflowError, OSError):
        raise ValueError("Data de publicação inválida.") from None


def video_tags(hashtags: list[str]) -> list[str]:
    """Tags for YouTube: without "#", without repeating, as many as its field takes."""
    out: list[str] = []
    size = 0
    for tag in (h.lstrip("#") for h in hashtags):
        if not tag or tag.lower() in (t.lower() for t in out) or size + len(tag) + bool(out) > TAGS_LIMIT:
            continue
        size += len(tag) + bool(out)
        out.append(tag)
    return out


def video_body(post: dict[str, Any]) -> dict[str, Any]:
    when = parse_when(post["when"])
    assert when is not None
    return {
        "snippet": {
            "title": post["title"],
            "description": post["description"],
            "tags": video_tags(post["hashtags"]),
        },
        "status": {
            "privacyStatus": "private",
            "publishAt": when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "selfDeclaredMadeForKids": bool(post["kids"]),
            "containsSyntheticMedia": bool(post["synthetic"]),
        },
        "paidProductPlacementDetails": {"hasPaidProductPlacement": bool(post["paid"])},
    }


class Publisher:
    def __init__(self, changed: Callable[[dict[str, Any]], None], root: Path | None = None) -> None:
        self._root = root or data_dir() / "publish"
        self._changed = changed
        self._lock = threading.RLock()
        self._emitting = threading.Lock()
        self._wake = threading.Condition(self._lock)
        self._files = ThreadPoolExecutor(max_workers=1, thread_name_prefix="archive")
        self._posts: list[dict[str, Any]] = []
        self._channels: list[dict[str, Any]] = []
        self._archive_root = ""
        self._paused = ""
        self._login: youtube.Login | None = None
        self._login_error = ""
        self._tokens: dict[str, tuple[str, float]] = {}
        self._current = ""
        self._abort = threading.Event()
        self._closing = False
        self._worker: threading.Thread | None = None
        self._last_emit = 0.0
        self._drive: str | None = None
        self._load()

    # --- Disk ------------------------------------------------------------------------------

    def _load(self) -> None:
        def read(name: str) -> dict[str, Any]:
            path = self._root / name
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                return data if isinstance(data, dict) else {}
            except FileNotFoundError:
                return {}
            except ValueError:
                os.replace(path, path.with_suffix(".damaged.json"))  # never overwritten by an empty list
                return {}

        posts, channels = read("posts.json"), read("channels.json")
        self._posts = posts.get("posts") or []
        self._archive_root = str(posts.get("archive_root") or "")
        self._paused = str(posts.get("paused") or "")
        self._channels = channels.get("channels") or []
        for post in self._posts:
            if post["state"] == "sending":  # the app was closed: continues from where it stopped
                post["state"] = "waiting"

    def _save(self) -> None:
        write_json(
            self._root / "posts.json",
            {"posts": self._posts, "archive_root": self._archive_root, "paused": self._paused},
        )

    def _save_channels(self) -> None:
        write_json(self._root / "channels.json", {"channels": self._channels})
        if os.name != "nt":
            self._root.chmod(0o700)
            (self._root / "channels.json").chmod(0o600)

    # --- State -----------------------------------------------------------------------------

    def state(self) -> dict[str, Any]:
        if self._drive is None:
            self._drive = find_drive()
        with self._lock:
            return {
                "posts": [
                    {**{k: v for k, v in p.items() if k not in _PRIVATE}, "available": self._source(p) is not None}
                    for p in self._posts
                ],
                "channels": [{"id": c["id"], "title": c["title"]} for c in self._channels],
                "archive_root": self._archive_root,
                "drive": self._drive,
                "paused": self._paused,
                "connecting": self._login is not None,
                "login_error": self._login_error,
            }

    def open(self) -> dict[str, Any]:
        """First look at the list: what was being sent when the app closed goes on."""
        with self._lock:
            if any(p["state"] == "waiting" for p in self._posts):
                self._start()
        return self.state()

    def _emit(self, throttle: bool = False) -> None:
        with self._emitting:  # the last event must be the newest
            now = time.monotonic()
            if self._closing or (throttle and now - self._last_emit < 0.4):
                return
            self._last_emit = now
            self._changed(self.state())

    def _find(self, post_id: str) -> dict[str, Any]:
        post = next((p for p in self._posts if p["id"] == post_id), None)
        if post is None:
            raise ValueError("Este vídeo não está mais na lista.")
        return post

    @staticmethod
    def _source(post: dict[str, Any]) -> Path | None:
        """The render, or its copy in the archive when the original was deleted."""
        for name in (post["file"], post.get("archive")):
            if name and Path(name).is_file():
                return Path(name)
        return None

    # --- List ------------------------------------------------------------------------------

    def add(self, file: Path, data: dict[str, Any], dubbed: bool | None, key: str = "") -> None:
        """A clip was rendered. A new render of the same clip takes the place of the one not sent yet."""
        text = {
            "title": str(data.get("title") or file.stem).strip(),
            "description": str(data.get("description") or "").strip(),
            "hashtags": parse_hashtags(data.get("hashtags")),
        }
        with self._lock:
            old = next(
                (p for p in self._posts if key and p["key"] == key and p["state"] in ("draft", "error")), None
            )
            if old is not None:
                old.update(file=str(file), session="", finishing=False, state="draft", message="", percent=0.0)
                if not old["edited"]:
                    old.update(text)
                if old["dubbed"] != dubbed:
                    old.update(dubbed=dubbed, synthetic=None if dubbed else False)
                post = old
            else:
                post = {
                    "id": uuid.uuid4().hex[:12],
                    "file": str(file),
                    **text,
                    "channel": self._usual_channel(),
                    "when": "",
                    "dubbed": dubbed,
                    "synthetic": False if dubbed is False else None,
                    "paid": False,
                    "kids": False,
                    "state": "draft",
                    "percent": 0.0,
                    "message": "",
                    "video": "",
                    "created": time.time(),
                    "edited": False,
                    "archive": "",
                    "archive_error": "",
                    "archive_own": False,
                    "archive_size": 0,
                    "archive_of": "",
                    "session": "",
                    "size": 0,
                    "mtime": 0.0,
                    "finishing": False,
                    "key": key,
                }
                self._posts.append(post)
            self._save()
        self._archive_later([post["id"]])
        self._emit()

    def _usual_channel(self) -> str:
        known = {c["id"] for c in self._channels}
        last = next((p["channel"] for p in reversed(self._posts) if p["channel"] in known), "")
        return last or (self._channels[0]["id"] if self._channels else "")

    def scan(self, folder: Path) -> int:
        """Bring the clips rendered before, each one with the ``.json`` saved next to it."""
        with self._lock:
            known = {os.path.normcase(os.path.abspath(p["file"])) for p in self._posts}
        found = 0
        for meta in sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime) if folder.is_dir() else []:
            video = meta.with_suffix(".mp4")
            if not video.is_file() or os.path.normcase(os.path.abspath(video)) in known:
                continue
            try:
                data = json.loads(meta.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict) and data.get("title"):
                dubbed = data.get("dubbed")
                self.add(video, data, dubbed if isinstance(dubbed, bool) else None)
                found += 1
        return found

    def update(self, changes: dict[str, dict[str, Any]]) -> None:
        moved = []
        with self._lock:
            ready = []
            for post_id, raw in changes.items():
                post, patch = self._find(post_id), {}
                if post["state"] not in EDITABLE:
                    raise ValueError(f"“{post['title']}” já está na fila ou foi enviado.")
                for field in ("title", "description"):
                    if field in raw:
                        patch[field] = str(raw[field] or "").strip()
                if "hashtags" in raw:
                    patch["hashtags"] = parse_hashtags(raw["hashtags"])
                if "channel" in raw:
                    patch["channel"] = str(raw["channel"] or "")
                if "when" in raw:
                    patch["when"] = str(raw["when"] or "")
                    parse_when(patch["when"])
                for field in ("paid", "kids", "synthetic"):
                    if field in raw and raw[field] is not None:
                        patch[field] = bool(raw[field])
                ready.append((post, patch))
            for post, patch in ready:
                if {"title", "description", "hashtags"} & patch.keys():
                    post["edited"] = True
                if "when" in patch and patch["when"] != post["when"]:
                    moved.append(post["id"])
                post.update(patch)
                if post["state"] != "unsure":  # an upload already started carries the old data
                    post.update(state="draft", message="", session="", percent=0.0, finishing=False)
            self._save()
        self._archive_later(moved)
        self._emit()

    def remove(self, ids: list[str]) -> None:
        """Out of the list. Files and videos already at YouTube stay where they are."""
        with self._lock:
            if self._current in ids:
                raise ValueError("Pare o envio antes de tirar este vídeo da lista.")
            self._posts = [p for p in self._posts if p["id"] not in ids]
            self._save()
        self._emit()

    # --- Archive ---------------------------------------------------------------------------

    def set_archive_root(self, folder: str) -> None:
        if folder and not Path(folder).is_dir():
            raise ValueError("Esta pasta não existe.")
        with self._lock:
            self._archive_root = folder
            self._save()
            pending = [p["id"] for p in self._posts if p["state"] != "sent" and p["when"]]
        self._archive_later(pending)
        self._emit()

    def _archive_later(self, ids: list[str]) -> None:
        for post_id in ids:
            if not self._closing:
                self._files.submit(self._archive, post_id)

    def _archive(self, post_id: str) -> None:
        with self._lock:
            post = next((p for p in self._posts if p["id"] == post_id), None)
            if post is None or not post["when"] or not self._archive_root or post["state"] == "sent":
                return
            root, when, source = Path(self._archive_root), parse_when(post["when"]), Path(post["file"])
            copy = Path(post["archive"]) if post["archive"] and post["archive_own"] else None
            size, copied_from = post["archive_size"], post["archive_of"]
        assert when is not None
        if when < datetime.now(timezone.utc):
            return
        try:
            if not root.is_dir():
                raise OSError("a pasta não está disponível")
            ours = copy is not None and copy.is_file() and copy.stat().st_size == size
            replaced = ours and copied_from != str(source)  # copy of the render this one took the place of
            previous = copy if ours and not replaced else None
            if previous is None and not source.is_file():
                raise OSError("o vídeo renderizado não foi encontrado")
            path, own = file_copy(source, day_folder(root, when), previous)
            if replaced and copy is not None:
                copy.unlink(missing_ok=True)
            result = {
                "archive": str(path),
                "archive_own": own,
                "archive_size": path.stat().st_size,
                "archive_of": str(source),
                "archive_error": "",
            }
        except OSError as exc:
            result = {"archive_error": f"Não foi possível copiar para a pasta do dia: {exc.strerror or exc}"}
        with self._lock:
            post.update(result)
            self._save()
        self._emit()

    # --- Channels --------------------------------------------------------------------------

    def connect(self, file: str = "", channel: str = "") -> str:
        """Address of the Google page where the user allows the access."""
        if channel:
            with self._lock:
                known = next((c for c in self._channels if c["id"] == channel), None)
            if known is None:
                raise ValueError("Este canal não está mais conectado.")
            client = {"client_id": known["client_id"], "client_secret": reveal(known["client_secret"])}
            if not client["client_secret"]:
                raise ValueError("O acesso salvo não pode ser lido neste computador. Conecte com o arquivo JSON.")
        else:
            client = youtube.read_client(Path(file))
        with self._lock:
            if self._login is not None:
                self._login.close()
            self._login_error = ""
            login = self._login = youtube.Login(client, lambda result: self._connected(login, client, result))
        self._emit()
        return login.url

    def cancel_connect(self) -> None:
        with self._lock:
            if self._login is not None:
                self._login.close()
            self._login, self._login_error = None, ""
        self._emit()

    def _connected(self, login: youtube.Login, client: dict[str, str], result: Any) -> None:
        with self._lock:
            if self._login is not login:
                return
            self._login = None
            if isinstance(result, Exception):
                self._login_error = str(result) or type(result).__name__
            else:
                refresh_token, channel = result
                entry = {
                    **channel,
                    "client_id": client["client_id"],
                    "client_secret": protect(client["client_secret"]),
                    "refresh_token": protect(refresh_token),
                }
                self._tokens.pop(channel["id"], None)
                if any(c["id"] == channel["id"] for c in self._channels):
                    self._channels = [entry if c["id"] == channel["id"] else c for c in self._channels]
                else:
                    self._channels.append(entry)
                self._save_channels()
                for post in self._posts:
                    if not post["channel"] and post["state"] in EDITABLE:
                        post["channel"] = channel["id"]
                self._save()
        self._emit()

    def disconnect(self, channel: str) -> None:
        with self._lock:
            entry = next((c for c in self._channels if c["id"] == channel), None)
            if entry is None:
                return
            if any(p["channel"] == channel and p["state"] in ("waiting", "sending") for p in self._posts):
                raise ValueError("Há vídeos deste canal na fila. Tire-os da fila antes de desconectar.")
            self._channels.remove(entry)
            self._tokens.pop(channel, None)
            shared = any(c["client_id"] == entry["client_id"] for c in self._channels)
            for post in self._posts:
                if post["channel"] == channel and post["state"] in EDITABLE:
                    post["channel"] = ""
            self._save_channels()
            self._save()
        if not shared and (token := reveal(entry["refresh_token"])):
            youtube.revoke(token)
        self._emit()

    def _access(self, channel: str, renew: bool) -> str:
        with self._lock:
            token, until = self._tokens.get(channel, ("", 0.0))
            entry = next((c for c in self._channels if c["id"] == channel), None)
        if entry is None:
            raise youtube.AccessError("O canal deste vídeo não está mais conectado.")
        if renew or time.time() >= until:
            client = {"client_id": entry["client_id"], "client_secret": reveal(entry["client_secret"])}
            refresh_token = reveal(entry["refresh_token"])
            if not refresh_token:
                raise youtube.AccessError("O acesso ao canal não pode ser lido neste computador. Conecte de novo.")
            token, until = youtube.refresh(client, refresh_token)
            with self._lock:
                self._tokens[channel] = (token, until)
        return token

    # --- Queue -----------------------------------------------------------------------------

    def _problem(self, post: dict[str, Any]) -> str:
        if self._source(post) is None:
            return "o vídeo não está mais no computador"
        if not post["title"] or len(post["title"]) > TITLE_LIMIT:
            return f"o título precisa ter de 1 a {TITLE_LIMIT} caracteres"
        if len(post["description"]) > DESCRIPTION_LIMIT:
            return f"a descrição passa de {DESCRIPTION_LIMIT} caracteres"
        if any(c in post["title"] + post["description"] for c in "<>"):
            return "o YouTube não aceita < e > no título nem na descrição"
        if not any(c["id"] == post["channel"] for c in self._channels):
            return "escolha o canal"
        if post["synthetic"] is None:
            return "diga se há conteúdo gerado por IA"
        return self._late(post)

    @staticmethod
    def _late(post: dict[str, Any]) -> str:
        when = parse_when(post["when"])
        if when is None:
            return "defina a data e a hora"
        if when < datetime.now(timezone.utc) + MARGIN:
            return "a data já passou ou está próxima demais. Escolha outra"
        return ""

    def send(self, ids: list[str]) -> None:
        with self._lock:
            posts = [self._find(i) for i in ids]
            for post in posts:
                if post["state"] not in EDITABLE:
                    raise ValueError(f"“{post['title']}” já está na fila ou foi enviado.")
                if problem := self._problem(post):
                    raise ValueError(f"“{post['title']}”: {problem}.")
            for post in posts:
                if post["state"] == "unsure":  # checked by the user: starts again
                    post.update(session="", finishing=False)
                post.update(state="waiting", message="", percent=0.0)
            self._paused = ""
            self._save()
            self._start()
        self._emit()

    def unqueue(self, ids: list[str]) -> None:
        with self._lock:
            for post in self._posts:
                if post["id"] in ids and post["state"] == "waiting":
                    post.update(state="draft", message="")
            self._save()
        self._emit()

    def pause(self, reason: str = "Envio parado por você.") -> None:
        with self._lock:
            self._paused = reason
            self._abort.set()
            self._save()
        self._emit()

    def resume(self) -> None:
        with self._lock:
            self._paused = ""
            self._save()
            self._start()
        self._emit()

    def sending(self) -> bool:
        with self._lock:
            return bool(self._current)

    def close(self) -> None:
        with self._lock:
            self._closing = True
            self._abort.set()
            if self._login is not None:
                self._login.close()
            self._wake.notify_all()
        self._files.shutdown(wait=False, cancel_futures=True)

    def _start(self) -> None:
        if self._worker is None:
            self._worker = threading.Thread(target=self._work, name="publish", daemon=True)
            self._worker.start()
        self._wake.notify_all()

    def _next(self) -> dict[str, Any] | None:
        waiting = [p for p in self._posts if p["state"] == "waiting"]
        return min(waiting, key=lambda p: p["when"]) if waiting and not self._paused else None

    def _work(self) -> None:
        while True:
            with self._lock:
                while not self._closing and (post := self._next()) is None:
                    self._wake.wait()
                if self._closing:
                    return
                self._current = post["id"]
                self._abort.clear()
                post.update(state="sending", message="")
                self._save()
            self._emit()
            result: dict[str, Any] = {}
            reason = ""
            try:
                result = self._upload(post)
            except _Stopped:
                result = {"state": "waiting", "message": ""}
            except youtube.PauseError as exc:
                result, reason = {"state": "waiting", "message": ""}, str(exc)
            except Exception as exc:
                lost = post["finishing"] and not isinstance(exc, youtube.PublishError)
                result = {"state": "unsure", "message": _UNSURE, "session": ""} if lost else {"state": "error", "message": str(exc) or type(exc).__name__, "session": "", "percent": 0.0}
            with self._lock:
                self._current = ""
                post.update(result)
                self._paused = reason or self._paused
                self._save()
            self._emit()

    def _upload(self, post: dict[str, Any]) -> dict[str, Any]:
        file = self._source(post)
        if file is None:
            raise youtube.PublishError("O vídeo não está mais no computador.")
        info = file.stat()

        def check() -> None:
            if self._abort.is_set():
                raise _Stopped
            # With everything sent, only YouTube knows whether the video is there: ask before giving up.
            if not post["finishing"] and (problem := self._late(post)):
                raise youtube.PublishError(problem[0].upper() + problem[1:] + ".")

        def save(session: str, finishing: bool) -> None:
            with self._lock:
                post.update(
                    session=protect(session), finishing=finishing, size=info.st_size, mtime=info.st_mtime
                )
                self._save()

        def progress(percent: float, message: str) -> None:
            with self._lock:
                if percent >= 0:
                    post["percent"] = round(percent, 1)
                post["message"] = message
            self._emit(throttle=not message)

        session = reveal(post["session"]) if post["session"] else ""
        if (post["size"], post["mtime"]) != (info.st_size, info.st_mtime) and not post["finishing"]:
            session = ""  # rendered again meanwhile
        if post["finishing"] and not session:
            return {"state": "unsure", "message": _UNSURE}
        for _ in range(2):
            upload = youtube.Upload(
                file, video_body(post), lambda renew: self._access(post["channel"], renew), save, progress, check, session
            )
            try:
                video = upload.run()
            except youtube.SessionExpired:
                if post["finishing"]:
                    return {"state": "unsure", "message": _UNSURE, "session": ""}
                session = ""
                continue
            scheduled = (video.get("status") or {}).get("publishAt")
            return {
                "state": "sent",
                "video": str(video.get("id") or ""),
                "percent": 100.0,
                "session": "",
                "finishing": False,
                "message": "" if scheduled else "O YouTube não confirmou o agendamento. Confira no YouTube Studio.",
            }
        raise youtube.PauseError("O YouTube encerrou o envio antes do fim. Retome mais tarde.")
