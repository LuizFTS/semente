"""YouTube Data API: connect a channel and upload a video that can continue after an interruption."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import threading
import time
from collections.abc import Callable, Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API_URL = "https://www.googleapis.com/youtube/v3"
UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"
SCOPES = f"{UPLOAD_SCOPE} https://www.googleapis.com/auth/youtube.readonly"
LOGIN_SECONDS = 600
_BLOCK = 256 * 1024
_TRIES = 8
_FIRST_WAIT = 1.0  # seconds, doubled after each failure
_TIMEOUT = httpx.Timeout(60.0, read=180.0)

_LIMITS = {
    "uploadLimitExceeded": "O canal atingiu o limite diário de envios do YouTube. Retome em 24 horas.",
    "quotaExceeded": "O limite diário da API do YouTube foi atingido. Ele renova à meia-noite do horário do Pacífico.",
    "dailyLimitExceeded": "O limite diário da API do YouTube foi atingido. Ele renova à meia-noite do horário do Pacífico.",
}
_ACCESS = {
    "accessNotConfigured": "Ative a YouTube Data API v3 no projeto do Google Cloud e tente de novo.",
    "SERVICE_DISABLED": "Ative a YouTube Data API v3 no projeto do Google Cloud e tente de novo.",
    "youtubeSignupRequired": "Esta conta do Google não tem um canal no YouTube.",
    "authError": "O acesso ao canal não vale mais. Conecte o canal de novo.",
    "insufficientPermissions": "Falta permissão para enviar vídeos. Conecte o canal de novo e marque todas as permissões.",
}
_VIDEO = {
    "invalidTitle": "O YouTube recusou o título.",
    "invalidDescription": "O YouTube recusou a descrição.",
    "invalidTags": "O YouTube recusou as hashtags.",
    "invalidPublishAt": "O YouTube recusou a data de publicação.",
}


class PublishError(RuntimeError):
    """Something wrong with this one video."""


class PauseError(PublishError):
    """The next videos would fail too: limit reached or no access."""


class AccessError(PauseError):
    pass


class SessionExpired(PublishError):
    pass


class _Temporary(Exception):
    pass


def read_client(path: Path) -> dict[str, str]:
    """Client id and secret from the JSON downloaded from Google Cloud."""
    try:
        if path.stat().st_size > 100_000:
            raise ValueError
        data = json.loads(path.read_text(encoding="utf-8"))
        kind, client = next(iter(data.items()))
        found = {"client_id": str(client["client_id"]), "client_secret": str(client["client_secret"])}
    except (OSError, ValueError, KeyError, TypeError, AttributeError, StopIteration):
        raise ValueError("Este não é o arquivo JSON do cliente OAuth baixado do Google Cloud.") from None
    if kind != "installed":
        raise ValueError("Este acesso não é do tipo “Desktop app”. Crie outro no Google Cloud com esse tipo.")
    return found


def _failure(response: httpx.Response) -> Exception:
    try:
        error = response.json().get("error") or {}
    except (ValueError, AttributeError):
        error = {}
    if not isinstance(error, dict):
        error = {"message": str(error)}
    reasons = [str(e.get("reason") or "") for e in (error.get("errors") or []) + (error.get("details") or [])]
    for reason in reasons:
        if reason in _LIMITS:
            return PauseError(_LIMITS[reason])
        if reason in _ACCESS:
            return AccessError(_ACCESS[reason])
        if reason in _VIDEO:
            return PublishError(_VIDEO[reason])
    if response.status_code >= 500 or response.status_code == 429 or "rateLimitExceeded" in reasons:
        return _Temporary()
    if response.status_code == 401:
        return AccessError(_ACCESS["authError"])
    return PublishError(f"O YouTube recusou o pedido ({response.status_code}): {error.get('message') or 'sem detalhes'}")


def _token(fields: dict[str, str]) -> dict[str, Any]:
    response = httpx.post(TOKEN_URL, data=fields, timeout=30)
    if response.status_code >= 500:
        raise httpx.TransportError("token endpoint unavailable")
    try:
        data = response.json()
    except ValueError:
        data = {}
    if response.status_code != 200 or not data.get("access_token"):
        if data.get("error") == "invalid_client":
            raise AccessError("O Google não reconhece mais este acesso. Conecte o canal com um arquivo JSON novo.")
        raise AccessError(_ACCESS["authError"])
    return data


def refresh(client: dict[str, str], refresh_token: str) -> tuple[str, float]:
    """A new access token and when it stops working."""
    data = _token({**client, "refresh_token": refresh_token, "grant_type": "refresh_token"})
    return data["access_token"], time.time() + float(data.get("expires_in") or 3600) - 120


def revoke(refresh_token: str) -> None:
    try:
        httpx.post(REVOKE_URL, data={"token": refresh_token}, timeout=15)
    except httpx.HTTPError:
        pass


def own_channel(access_token: str) -> dict[str, str]:
    response = httpx.get(
        f"{API_URL}/channels",
        params={"part": "snippet", "mine": "true"},
        headers={"Authorization": f"Bearer {access_token}"},
        timeout=30,
    )
    if response.status_code != 200:
        error = _failure(response)
        raise PublishError("O YouTube não respondeu. Tente de novo.") if isinstance(error, _Temporary) else error
    items = response.json().get("items") or []
    if not items:
        raise AccessError(_ACCESS["youtubeSignupRequired"])
    return {"id": str(items[0]["id"]), "title": str(items[0]["snippet"]["title"])}


_PAGE = """<!doctype html><html lang="pt-BR"><meta charset="utf-8"><title>Semente</title>
<body style="font:16px system-ui;background:#0c0c0e;color:#f4f4f5;display:grid;place-items:center;height:95vh">
<p>{}</p></body></html>"""


class Login:
    """One visit to the Google consent page, answered on a port of this computer.

    ``done`` gets ``(refresh token, channel)`` or an exception, once, outside the caller's thread.
    """

    def __init__(self, client: dict[str, str], done: Callable[[tuple[str, dict[str, str]] | Exception], None]):
        self._client, self._done = client, done
        self._state, self._verifier = secrets.token_urlsafe(24), secrets.token_urlsafe(64)
        self._answer: dict[str, str] | None = None
        self._closed = threading.Event()
        login = self

        class Handler(BaseHTTPRequestHandler):
            timeout = 10

            def log_message(self, *_args) -> None:
                pass  # the address holds the code

            def do_GET(self) -> None:
                query = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
                mine = hmac.compare_digest(query.get("state", "").encode(), login._state.encode())
                if mine:
                    login._answer = query
                text = "Pode fechar esta página e voltar ao Semente." if mine else "Nada por aqui."
                body = _PAGE.format(text).encode()
                self.send_response(200 if mine else 404)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self._server = HTTPServer(("127.0.0.1", 0), Handler)
        self._server.timeout = 0.5
        self._redirect = f"http://127.0.0.1:{self._server.server_port}"
        challenge = base64.urlsafe_b64encode(hashlib.sha256(self._verifier.encode()).digest()).rstrip(b"=").decode()
        self.url = f"{AUTH_URL}?" + urlencode(
            {
                "client_id": client["client_id"],
                "redirect_uri": self._redirect,
                "response_type": "code",
                "scope": SCOPES,
                "state": self._state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
                "access_type": "offline",
                "prompt": "consent select_account",
            }
        )
        threading.Thread(target=self._wait, name="youtube-login", daemon=True).start()

    def close(self) -> None:
        self._closed.set()

    def _wait(self) -> None:
        limit = time.monotonic() + LOGIN_SECONDS
        try:
            while self._answer is None and not self._closed.is_set() and time.monotonic() < limit:
                self._server.handle_request()
        finally:
            self._server.server_close()
        if self._closed.is_set():
            return
        try:
            result: Any = self._finish()
        except httpx.HTTPError:
            result = PublishError("Sem resposta do Google. Confira a internet e conecte de novo.")
        except Exception as exc:
            result = exc
        if not self._closed.is_set():
            self._done(result)

    def _finish(self) -> tuple[str, dict[str, str]]:
        if self._answer is None:
            raise PublishError("A conexão não foi concluída no navegador. Tente de novo.")
        if not self._answer.get("code"):
            raise PublishError("A permissão não foi concedida no Google.")
        data = _token(
            {
                **self._client,
                "code": self._answer["code"],
                "code_verifier": self._verifier,
                "redirect_uri": self._redirect,
                "grant_type": "authorization_code",
            }
        )
        if UPLOAD_SCOPE not in str(data.get("scope") or "").split() or not data.get("refresh_token"):
            raise AccessError(_ACCESS["insufficientPermissions"])
        return data["refresh_token"], own_channel(data["access_token"])


class Upload:
    """One video on its way. ``save`` keeps the session address and whether the last byte left.

    ``check`` raises to stop; what was sent stays at YouTube and a new ``run`` continues from there.
    """

    def __init__(
        self,
        file: Path,
        body: dict[str, Any],
        token: Callable[[bool], str],
        save: Callable[[str, bool], None],
        progress: Callable[[float, str], None],
        check: Callable[[], None],
        session: str = "",
    ):
        self.file, self.body, self.session = file, body, session
        self._token, self._save, self._progress, self._check = token, save, progress, check
        self._size = file.stat().st_size
        self._failures = 0

    def run(self) -> dict[str, Any]:
        """The video as YouTube stored it."""
        ask = bool(self.session)  # continuing: YouTube says how much arrived
        offset, renewed = 0, False
        with httpx.Client(timeout=_TIMEOUT) as http:
            while True:
                self._check()
                try:
                    if not self.session:
                        response = self._start(http)
                        if response.status_code == 200 and "location" in response.headers:
                            self.session, offset, ask = response.headers["location"], 0, False
                            self._save(self.session, False)
                            continue
                    else:
                        response = self._ask(http) if ask else self._put(http, offset)
                        if response.status_code in (200, 201):
                            return response.json()
                        if response.status_code == 308:
                            if not ask:
                                raise _Temporary  # only part of it was taken
                            received = self._received(response)
                            if received > offset:
                                self._failures = 0
                            offset, ask = received, False
                            self._save(self.session, False)
                            continue
                        if response.status_code in (404, 410):
                            raise SessionExpired("O envio expirou.")
                    if response.status_code == 401 and not renewed:
                        renewed, ask = True, bool(self.session)
                        self._token(True)
                        continue
                    raise _failure(response)
                except httpx.TransportError:
                    self._wait("Sem resposta da internet. Tentando de novo…", give_up=False)
                except _Temporary:
                    self._wait("O YouTube está instável. Tentando de novo…", give_up=True)
                ask = bool(self.session)

    def _headers(self, extra: dict[str, str]) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token(False)}", **extra}

    def _start(self, http: httpx.Client) -> httpx.Response:
        return http.post(
            UPLOAD_URL,
            params={"uploadType": "resumable", "part": ",".join(self.body)},
            json=self.body,
            headers=self._headers({"X-Upload-Content-Length": str(self._size), "X-Upload-Content-Type": "video/mp4"}),
        )

    def _ask(self, http: httpx.Client) -> httpx.Response:
        return http.put(
            self.session, headers=self._headers({"Content-Length": "0", "Content-Range": f"bytes */{self._size}"})
        )

    def _put(self, http: httpx.Client, offset: int) -> httpx.Response:
        return http.put(
            self.session,
            content=self._blocks(offset),
            headers=self._headers(
                {
                    "Content-Type": "video/mp4",
                    "Content-Length": str(self._size - offset),
                    "Content-Range": f"bytes {offset}-{self._size - 1}/{self._size}",
                }
            ),
        )

    def _blocks(self, offset: int) -> Iterator[bytes]:
        with self.file.open("rb") as f:
            f.seek(offset)
            while block := f.read(_BLOCK):
                self._check()
                offset += len(block)
                if offset >= self._size:
                    self._save(self.session, True)  # from here on the video may be complete at YouTube
                yield block
                self._progress(offset / self._size * 100, "")

    @staticmethod
    def _received(response: httpx.Response) -> int:
        end = response.headers.get("range", "").rpartition("-")[2]
        return int(end) + 1 if end.isdigit() else 0

    def _wait(self, message: str, give_up: bool) -> None:
        self._failures += 1
        if give_up and self._failures >= _TRIES:
            raise PauseError("O YouTube não está respondendo. Retome mais tarde.")
        self._progress(-1, message)
        limit = time.monotonic() + min(60.0, _FIRST_WAIT * 2 ** min(self._failures - 1, 6))
        while time.monotonic() < limit:
            self._check()
            time.sleep(min(0.2, _FIRST_WAIT))

