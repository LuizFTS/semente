"""Shared disk cache helpers with TTL expiration (default: 2 days)."""

from __future__ import annotations

import time
from collections.abc import Collection
from pathlib import Path

SECONDS_PER_DAY = 86_400.0


def is_fresh(path: Path, ttl_days: float) -> bool:
    """Return True if ``path`` exists and is newer than ``ttl_days`` days."""
    if ttl_days <= 0 or not path.is_file():
        return False
    try:
        age = time.time() - path.stat().st_mtime
    except OSError:
        return False
    return age < ttl_days * SECONDS_PER_DAY


def prune_expired(directory: Path, ttl_days: float, keep: Collection[str] = ()) -> None:
    """Delete files older than ``ttl_days`` days (best-effort), except those whose stem is in ``keep``."""
    if ttl_days <= 0 or not directory.is_dir():
        return
    cutoff = time.time() - ttl_days * SECONDS_PER_DAY
    for item in directory.iterdir():
        if not item.is_file() or item.stem in keep:
            continue
        try:
            if item.stat().st_mtime < cutoff:
                item.unlink(missing_ok=True)
        except OSError:
            continue
