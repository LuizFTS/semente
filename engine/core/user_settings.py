"""Settings changed in the desktop app, stored as differences from the environment/.env."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from engine.core.config import data_dir
from engine.core.projects import write_json


def _file() -> Path:
    return data_dir() / "settings.json"


def diff(current: dict[str, Any], base: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, value in current.items():
        if key not in base:
            continue
        if isinstance(value, dict) and isinstance(base[key], dict):
            nested = diff(value, base[key])
            if nested:
                out[key] = nested
        elif value != base[key]:
            out[key] = value
    return out


def overlay(base: dict[str, Any], changes: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in changes.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = overlay(out[key], value)
        elif key in out:
            out[key] = value
    return out


def load() -> dict[str, Any]:
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save(current: dict[str, Any], base: dict[str, Any]) -> None:
    write_json(_file(), diff(current, base))


def reset() -> None:
    _file().unlink(missing_ok=True)
