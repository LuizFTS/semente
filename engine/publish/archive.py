"""The copy of each clip in ``year/month/day``, usually inside Google Drive."""

from __future__ import annotations

import os
import re
import string
import sys
import unicodedata
from datetime import datetime
from pathlib import Path

from engine.core.projects import copy_file, free_name, move_file

_MONTHS = "janeiro fevereiro marco abril maio junho julho agosto setembro outubro novembro dezembro".split()


def find_drive() -> str:
    """Folder of Google Drive for desktop, if it is there."""
    if sys.platform != "win32":
        return ""
    for letter in string.ascii_uppercase[3:]:
        for name in ("Meu Drive", "My Drive"):
            path = Path(f"{letter}:/{name}")
            try:
                if path.is_dir():
                    return str(path)
            except OSError:
                continue
    return ""


def _plain(name: str) -> str:
    return unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()


def _child(parent: Path, number: int, width: int, month: bool = False) -> Path:
    """The folder that already stands for this number ("1", "01 - Janeiro", "Janeiro"), or a new one."""
    exact = parent / f"{number:0{width}d}"
    if exact.is_dir() or not parent.is_dir():
        return exact
    for child in sorted(p for p in parent.iterdir() if p.is_dir()):
        name = _plain(child.name)
        digits = re.findall(r"\d+", name)
        if len(digits) == 1 and int(digits[0]) == number:
            return child
        if month and not digits and _MONTHS[number - 1] in re.findall(r"[a-z]+", name):
            return child
    return exact


def day_folder(root: Path, when: datetime) -> Path:
    return _child(_child(_child(root, when.year, 4), when.month, 2, month=True), when.day, 2)


def file_copy(source: Path, folder: Path, previous: Path | None) -> tuple[Path, bool]:
    """Put the clip in ``folder``. ``previous`` is a copy made by the app, moved instead of copied again.

    Returns the path and whether the file there belongs to the app, which never touches the others.
    """
    if previous is not None and previous.is_file():
        if previous.parent == folder:
            return previous, True
        folder.mkdir(parents=True, exist_ok=True)
        target = free_name(folder / previous.name)
        move_file(previous, target)
        return target, True
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / source.name
    if target.is_file() and os.path.getsize(target) == os.path.getsize(source):
        return target, False  # put there by hand
    target = free_name(target)
    copy_file(source, target)
    return target, True
