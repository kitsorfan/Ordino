"""The folders the user works with: the temp folder new photos wait in, and the archives they go to."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QSettings

from .i18n import tr

# Told apart by these, in the order they're listed. None is the app's own orange, or a warning's yellow or red.
COLORS = ("#3b82f6", "#16a34a", "#a855f7", "#ec4899", "#0d9488", "#6366f1", "#84765a", "#64748b")


@dataclass(frozen=True)
class Place:
    """An archive in the list, with the name the user calls it."""

    root: Path
    name: str


def color(number: int) -> str:
    return COLORS[number % len(COLORS)]


class Places:
    def __init__(self, settings: QSettings) -> None:
        self.settings = settings

    @property
    def archives(self) -> list[Place]:
        found = self.settings.value("archives", [])
        roots = [found] if isinstance(found, str) else list(found or [])
        try:
            names = json.loads(str(self.settings.value("archive_names", "") or "{}"))
        except ValueError:
            names = {}
        return [Place(Path(root), str(names.get(root) or Path(root).name or root)) for root in roots if root]

    @property
    def temp(self) -> Path | None:
        found = str(self.settings.value("temp_folder", "") or "")
        return Path(found) if found else None

    def save(self, temp: Path | None, archives: list[Place]) -> None:
        self.settings.setValue("temp_folder", str(temp) if temp else "")
        self.settings.setValue("archives", [str(place.root) for place in archives])
        # one text, as the registry's value names can't hold paths
        self.settings.setValue("archive_names", json.dumps({str(p.root): p.name for p in archives}, ensure_ascii=False))


def _within(inner: Path, outer: Path) -> bool:
    return inner == outer or outer in inner.parents


def archive_problem(folder: Path, archives: list[Place], temp: Path | None) -> str:
    """Why folder can't be one more archive, or nothing if it can."""
    if temp == folder:
        return tr("That's the temp folder. An archive is a folder the photos go to.")
    for place in archives:
        if place.root == folder:
            return tr("It's in the list already, as “{name}”.", name=place.name)
        if _within(folder, place.root) or _within(place.root, folder):
            return tr("One archive can't be inside another: see “{name}”.", name=place.name)
    return ""


def temp_problem(folder: Path, archives: list[Place]) -> str:
    """Why folder can't be the temp folder, or nothing if it can."""
    for place in archives:
        if _within(place.root, folder):
            return tr("That's the archive “{name}”, or has it inside. The temp folder is where new photos wait.", name=place.name)
    return ""
