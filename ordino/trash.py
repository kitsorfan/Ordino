"""Puts photos in the system's recycle bin, from where the user can take them back.

Nothing is ever deleted for good: a file that can't go there, as on a disk that has no recycle bin, stays where it is.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

from .dates import sys_path
from .dupes import Stop, Stopped, never
from .moves import left_alone

WAITS = (0.05, 0.1, 0.2, 0.4, 0.8)  # seconds, for a file that's in use


@dataclass
class Binned:
    """How it went."""

    gone: set[Path] = field(default_factory=set)
    failed: list[Path] = field(default_factory=list)  # they're where they were


def _to_bin(path: Path) -> bool:
    from PySide6.QtCore import QFile

    return QFile(str(path)).moveToTrash()


def _in_use(path: Path) -> bool:
    """Whether a program has it open, so that Windows won't move it."""
    try:
        os.rename(sys_path(path), sys_path(path))
    except OSError as exc:
        return getattr(exc, "winerror", None) == 32
    return False


def put(path: Path) -> bool:
    """Put a file in the recycle bin, and give whether it's there. This app itself may still be reading it, to show it."""
    for wait in WAITS:
        if _to_bin(path):
            return True
        if not _in_use(path):
            return False
        time.sleep(wait)
    return _to_bin(path)


def put_all(paths: Iterable[Path], stop: Stop = never, progress=None) -> Binned:
    """Put photos and videos in the recycle bin, each with what belongs to it, such as its edits."""
    result, paths = Binned(), list(paths)
    for number, path in enumerate(paths, 1):
        if stop():
            raise Stopped
        if put(path):
            result.gone.add(path)
            for sidecar in left_alone(path):
                put(sidecar)
        else:
            result.failed.append(path)
        if progress:
            progress(number, len(paths))
    return result
