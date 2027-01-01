"""Get the source video: download it from a URL with yt-dlp, or use a local file."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
from collections.abc import Callable, Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from engine.core.cache import is_fresh, prune_expired

# Best MP4 video + M4A audio merged by yt-dlp (needs FFmpeg), falling back to the best single file.
FORMAT = "bestvideo[ext=mp4][vcodec^=avc1]+bestaudio[ext=m4a]/bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"

# The same qualities as a stream of small pieces (HLS): YouTube serves it from other addresses, which
# keep working when the direct files answer 403.
_STREAM = "[protocol^=m3u8]"
STREAM_FORMAT = (
    f"bestvideo{_STREAM}[vcodec^=avc1]+bestaudio{_STREAM}/best{_STREAM}[vcodec^=avc1]"
    f"/bestvideo{_STREAM}+bestaudio{_STREAM}/best{_STREAM}"
)

# Trying another way can't help with these.
_PERMANENT = re.compile(
    r"private video|video unavailable|has been removed|no longer available|account .*terminated|members[- ]only"
    r"|join this channel|premieres in|live event will begin|not available in your country|unsupported url"
    r"|is not a valid url|no space left|getaddrinfo|name resolution|ffmpeg is not installed",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Attempt:
    """One way of downloading; ``options`` are added to the yt-dlp options."""

    name: str
    options: dict[str, Any]


def _client(name: str) -> dict[str, Any]:
    return {"extractor_args": {"youtube": {"player_client": [name]}}}


def attempts_for(url: str) -> list[Attempt]:
    """The ways to download ``url``, from the best to the last resort."""
    attempts = [
        Attempt("arquivo direto", {"format": FORMAT}),
        Attempt("transmissão em partes", {"format": f"{STREAM_FORMAT}/{FORMAT}"}),
    ]
    if re.match(r"^https?://([\w-]+\.)*(youtube(-nocookie)?\.com|youtu\.be)/", url.strip(), re.IGNORECASE):
        attempts += [
            Attempt("player incorporado", {"format": f"{STREAM_FORMAT}/{FORMAT}", **_client("web_embedded")}),
            Attempt("versão para celular, com qualidade menor", {"format": "best", **_client("mweb")}),
        ]
    return attempts


class _Quiet:
    """yt-dlp prints errors on its own; here the caller reports them."""

    def debug(self, _msg: str) -> None: ...

    info = warning = error = debug


def _reason(exc: Exception) -> str:
    text = re.sub(r"\x1b\[[0-9;]*m", "", str(exc)).strip()
    text = re.sub(r"^(ERROR:\s*)+", "", text)
    return re.split(r"; please report this issue", text)[0]


def _discard_partial(folder: Path, stem: str) -> None:
    """Remove what a failed attempt left: another format must not continue the same file."""
    for file in folder.glob(f"{stem}.*"):
        if file.suffix != ".json":
            try:
                file.unlink()
            except OSError:
                pass


def _download(
    url: str,
    options: dict[str, Any],
    log: Callable[[str], None],
    progress: Callable[[float, str], None] | None,
    discard: Callable[[], None],
) -> tuple[dict[str, Any], Path]:
    """Download ``url``, moving on to the next way when the site refuses one."""
    import yt_dlp

    attempts = attempts_for(url)
    failures: list[str] = []
    for number, attempt in enumerate(attempts, start=1):
        if number > 1:
            log(f"Tentando de outra forma ({number} de {len(attempts)}): {attempt.name}...")
        if progress is not None:
            progress(0.0, "")  # also where a cancel is noticed between attempts
        try:
            with yt_dlp.YoutubeDL({**options, **attempt.options}) as ydl:
                info = ydl.extract_info(url, download=True)
            files = [Path(d["filepath"]) for d in (info or {}).get("requested_downloads") or [] if d.get("filepath")]
            if files and files[0].is_file():
                height = info.get("height")
                if number > 1 and height and height < 720:
                    log(f"   Atenção: só foi possível baixar em {height}p; os cortes terão menos definição.")
                return info, files[0]
            reason = "nenhum arquivo foi baixado"
        except yt_dlp.utils.DownloadError as exc:
            reason = _reason(exc)
            if _PERMANENT.search(reason):
                raise RuntimeError(f"Não foi possível baixar o vídeo: {reason}") from exc
        failures.append(reason)
        log(f"   Não funcionou: {reason}")
        discard()
    raise RuntimeError(
        f"O site recusou o download de {len(attempts)} formas diferentes. Tente de novo em alguns minutos "
        "ou baixe o vídeo por outro meio e escolha o arquivo do computador. "
        f"Último erro: {failures[-1]}"
    )


@dataclass
class Source:
    path: Path
    id: str  # stable id, used as the transcript cache key
    title: str
    temp_dir: Path | None = None  # set when downloaded; deleted after rendering
    original: str = ""  # the URL or path as given


def is_url(value: str) -> bool:
    return bool(re.match(r"^https?://", value.strip(), re.IGNORECASE))


def local_id(path: Path) -> str:
    stat = path.stat()
    key = f"{path.resolve()}|{stat.st_size}|{int(stat.st_mtime)}"
    return "file-" + hashlib.sha1(key.encode()).hexdigest()[:16]


def _url_cache_base(cache_dir: Path, url: str) -> Path:
    digest = hashlib.sha1(url.strip().encode("utf-8")).hexdigest()[:16]
    return cache_dir / "videos" / digest


def get_source(
    value: str,
    log=print,
    progress: Callable[[float, str], None] | None = None,
    cache_dir: Path | None = None,
    cache_ttl_days: float = 2.0,
    use_cache: bool = True,
    keep: Collection[str] = (),
    target_dir: Path | None = None,
) -> Source:
    """Local file or downloaded video.

    ``keep``: cached videos (by stem) that never expire. ``target_dir``: download there, as
    ``video.*``, leaving the cache alone.
    """
    if not is_url(value):
        path = Path(value).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"O arquivo não existe nem é uma URL: {value}")
        log(f"Usando vídeo local: {path}")
        return Source(path=path, id=local_id(path), title=path.stem, original=value)

    videos_dir = (cache_dir / "videos") if (use_cache and cache_dir is not None and cache_ttl_days > 0) else None
    if target_dir is not None:
        videos_dir = None
    meta_path: Path | None = None
    if videos_dir is not None:
        base = _url_cache_base(cache_dir, value)
        meta_path = base.with_suffix(".json")
        kept = base.name in keep and meta_path.is_file()
        if kept or is_fresh(meta_path, cache_ttl_days):
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
                cached_video = Path(meta.get("path", ""))
                if (kept and cached_video.is_file()) or is_fresh(cached_video, cache_ttl_days):
                    log(f"Vídeo em cache: {meta.get('title') or cached_video.name}")
                    if progress is not None:
                        progress(100.0, "cache")
                    return Source(
                        path=cached_video,
                        id=meta["id"],
                        title=meta.get("title") or cached_video.stem,
                        temp_dir=None,
                        original=value,
                    )
            except (OSError, KeyError, ValueError):
                pass
        videos_dir.mkdir(parents=True, exist_ok=True)
        prune_expired(videos_dir, cache_ttl_days, keep)

    def _hook(d: dict) -> None:
        if progress is None:
            return
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            downloaded = d.get("downloaded_bytes") or 0
            if total > 0:
                pct = min(100.0, (downloaded / total) * 100.0)
                speed = d.get("_speed_str", "").strip()
                eta = d.get("_eta_str", "").strip()
                detail = " • ".join(p for p in (f"{downloaded / 1e6:.1f}/{total / 1e6:.1f} MB", speed, eta) if p)
                progress(pct, detail)
        elif status == "finished":
            progress(100.0, "Processando arquivo baixado...")

    log(f"Baixando vídeo: {value}...")
    if videos_dir is not None:
        temp_dir = None
        folder = videos_dir
        stem = _url_cache_base(cache_dir, value).name
    elif target_dir is not None:
        temp_dir, folder, stem = None, target_dir, "video"
        target_dir.mkdir(parents=True, exist_ok=True)
        _discard_partial(target_dir, stem)
    else:
        temp_dir = Path(tempfile.mkdtemp(prefix="semente-"))
        folder = temp_dir
        stem = "video"

    opts: dict[str, Any] = {
        "merge_output_format": "mp4",
        "outtmpl": str(folder / f"{stem}.%(ext)s"),
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "logger": _Quiet(),
        "noplaylist": True,
        "retries": 5,
        "fragment_retries": 5,
        "skip_unavailable_fragments": False,  # fail (and try another way) instead of leaving holes in the video
        "concurrent_fragment_downloads": 4,
    }
    if progress is not None:
        opts["progress_hooks"] = [_hook]
    try:
        info, path = _download(value, opts, log, progress, lambda: _discard_partial(folder, stem))
    except BaseException:
        if temp_dir is not None:
            shutil.rmtree(temp_dir, ignore_errors=True)
        raise
    height = info.get("height")
    log(f"   {info.get('title', '')} ({height}p)" if height else f"   {info.get('title', '')}")

    source_id = f"{info.get('extractor_key', 'url').lower()}-{info['id']}"
    title = info.get("title") or info["id"]
    if meta_path is not None:
        try:
            meta_path.write_text(
                json.dumps({"path": str(path), "id": source_id, "title": title}, ensure_ascii=False),
                encoding="utf-8",
            )
        except OSError:
            pass
    return Source(
        path=path,
        id=source_id,
        title=title,
        temp_dir=temp_dir,
        original=value,
    )
