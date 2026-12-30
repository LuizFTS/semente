"""Get the source video: download it from a URL with yt-dlp, or use a local file."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
from collections.abc import Callable, Collection
from dataclasses import dataclass
from pathlib import Path

from engine.core.cache import is_fresh, prune_expired

# Best MP4 video + M4A audio merged by yt-dlp (needs FFmpeg), falling back to the best single file.
FORMAT = "bestvideo[ext=mp4][vcodec^=avc1]+bestaudio[ext=m4a]/bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best"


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
) -> Source:
    """Local file or downloaded video. ``keep``: cached videos (by stem) that never expire."""
    if not is_url(value):
        path = Path(value).expanduser()
        if not path.is_file():
            raise FileNotFoundError(f"O arquivo não existe nem é uma URL: {value}")
        log(f"Usando vídeo local: {path}")
        return Source(path=path, id=local_id(path), title=path.stem, original=value)

    videos_dir = (cache_dir / "videos") if (use_cache and cache_dir is not None and cache_ttl_days > 0) else None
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

    import yt_dlp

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
        target_dir = videos_dir
        outtmpl = str(videos_dir / f"{_url_cache_base(cache_dir, value).name}.%(ext)s")
    else:
        temp_dir = Path(tempfile.mkdtemp(prefix="semente-"))
        target_dir = temp_dir
        outtmpl = str(temp_dir / "%(id)s.%(ext)s")

    opts = {
        "format": FORMAT,
        "merge_output_format": "mp4",
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
    }
    if progress is not None:
        opts["progress_hooks"] = [_hook]
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(value, download=True)
        path = Path(ydl.prepare_filename(info)).with_suffix(".mp4")
    if not path.exists():  # e.g. single-file formats with another extension
        stem = _url_cache_base(cache_dir, value).name if videos_dir is not None else info["id"]
        files = sorted(f for f in target_dir.glob(f"{stem}.*") if f.suffix != ".json")
        if not files:
            raise RuntimeError("yt-dlp não baixou nenhum arquivo")
        path = files[0]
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
