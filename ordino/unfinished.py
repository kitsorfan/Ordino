"""Keeps the work that isn't applied yet while the app is closed: the photos in the list, and the events chosen for them.

It's a file of the user's own, and not of an archive: it's about photos that aren't in one yet. The photos are
read again when it comes back, as they may have moved or changed in the meantime.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Container

from .backfill import read_many
from .dates import MANUAL, Media, sys_path
from .dupes import Stop, never
from .grouping import Group, Target

VERSION = 1


def default_file() -> Path:
    from PySide6.QtCore import QStandardPaths

    return Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation)) / "unfinished.json"


@dataclass
class Work:
    """What came back."""

    items: list[Media] = field(default_factory=list)
    groups: list[Group] = field(default_factory=list)
    redated: set[Media] = field(default_factory=set)  # photos in an archive whose dates were corrected
    lost: int = 0  # files that aren't there any more, or aren't the same
    undecided: int = 0  # groups whose event has to be chosen again


def _day(value: date | None) -> str | None:
    return value.isoformat() if value else None


def _path(value: Path | None) -> str | None:
    return str(value) if value else None


def _short(**fields: object) -> dict[str, object]:
    """Only what says something. An empty name isn't nothing: it's what brings back a photo's number."""
    return {key: value for key, value in fields.items() if value is not None and value is not False and value != []}


def save(file: Path, items: list[Media], groups: list[Group], redated: Container[Media] = ()) -> None:
    """Write it all down. The file is replaced only once the new one is complete."""
    number = {media: n for n, media in enumerate(items)}
    data = {
        "version": VERSION,
        "files": [
            _short(
                path=str(m.path),
                size=m.size,
                read=_day(m.read_date),
                fixed=_day(m.fixed),
                called=m.called,
                keep=m.keep_anyway,
                opened=m.opened,
                redated=m in redated,
                event_folder=_path(m.event_folder),
            )
            for m in items
        ],
        "groups": [
            _short(
                items=[number[m] for m in group.items],
                dated=group.dated or None,
                folder=_path(group.folder),
                name=group.name or None,
                days=[_day(day) for day in group.named_days or ()],
                targets=[
                    _short(
                        folder=str(t.folder),
                        title=t.title,
                        start=_day(t.start),
                        end=_day(t.end),
                        archive=str(t.archive),
                        was=_path(t.was),
                        part=t.part or None,
                        there=os.path.isdir(sys_path(t.now)),
                    )
                    for t in group.targets
                ],
            )
            for group in groups
            if not group.duplicates  # those are looked for again
        ],
    }
    file.parent.mkdir(parents=True, exist_ok=True)
    partial = file.with_suffix(".tmp")
    partial.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    os.replace(partial, file)


def load(file: Path) -> dict[str, Any] | None:
    """What was saved, or nothing if there's none, or it's from another version."""
    try:
        data = json.loads(file.read_text(encoding="utf-8"))
        return data if data["version"] == VERSION and data["files"] else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _target(said: dict[str, Any], archives: Container[Path]) -> Target | None:
    """The event, if its archive and its folder are where they were."""
    start, end, was = said.get("start"), said.get("end"), said.get("was")
    target = Target(
        Path(said["folder"]),
        said["title"],
        date.fromisoformat(start) if start else None,
        date.fromisoformat(end) if end else None,
        Path(said["archive"]),
        Path(was) if was else None,
        said.get("part", ""),
    )
    if target.archive not in archives or not target.folder.is_relative_to(target.archive):
        return None
    return None if said.get("there") and not os.path.isdir(sys_path(target.now)) else target


def bring_back(data: dict[str, Any], archives: Container[Path], stop: Stop = never, progress=None) -> Work:
    """Read the photos again, and put them in the groups they were in, with the events chosen for them.

    A photo with the same path but another size or date is another one, such as the next IMG_0001 of a camera: what
    was said of the first isn't for it. When one of a group's events can't be found, they're all asked for again, or
    the photos would leave without a copy for it.
    """
    work, files = Work(), data["files"]
    found = {media.path: media for media in read_many([Path(said["path"]) for said in files], None, stop, progress)}
    same: list[Media | None] = []
    for said in files:
        media = found.get(Path(said["path"]))
        if media is None or media.size != said["size"] or _day(media.read_date) != said.get("read"):
            same.append(None)
            continue
        if fixed := said.get("fixed"):
            media.fixed, media.source = datetime.fromisoformat(fixed), MANUAL
        media.called = said.get("called")
        media.keep_anyway, media.opened = said.get("keep", False), said.get("opened", False)
        media.event_folder = Path(said["event_folder"]) if "event_folder" in said else None
        if said.get("redated"):
            work.redated.add(media)
        same.append(media)
    work.lost = same.count(None)
    home: set[Media] = set()  # photos of an event that was opened, which has gone: they're where they belong
    for said in data["groups"]:
        items = [media for n in said["items"] if (media := same[n])]
        if not items:
            continue
        targets = [_target(target, archives) for target in said.get("targets", [])]
        sure = [target for target in targets if target]
        if len(sure) < len(targets):
            sure = []
            work.undecided += 1
            home.update(m for m in items if m.opened)
            items = [m for m in items if not m.opened]
        days = [date.fromisoformat(day) for day in said.get("days", [])]
        folder = said.get("folder")
        group = Group(items, said.get("dated", False), targets=sure, folder=Path(folder) if folder else None, name=said.get("name", ""))
        group.named_days = (days[0], days[1]) if days else None
        if items:
            work.groups.append(group)
    work.items = [media for media in same if media and media not in home]
    work.redated -= home
    return work
