"""Go through a year that was sorted by hand, and propose what to tidy. Nothing is done until it's approved."""

from __future__ import annotations

import os
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from . import names
from .dates import CAMERA, Media, is_media, read_media, sys_path
from .dupes import Stop, Stopped, find_in_archive, never
from .library import Archive, Event, list_dir, walk_media
from .moves import FOLDER, MOVE, WINDOWS_PATH_LIMIT, Move, Plan, plan_event

RENAME, LOOSE, DUPLICATES, WRONG_MONTH = "rename", "loose", "duplicates", "wrong_month"

# Why a proposal needs a look, as codes the window puts into words
FROM_PHOTOS, NAMED_DAY, NO_DATE, OTHER_MONTH, PHOTOS_DIFFER, SHORTENED, TOO_LONG, ELSEWHERE = (
    "from_photos", "named_day", "no_date", "other_month", "photos_differ", "shortened", "too_long", "elsewhere",
)  # fmt: skip


@dataclass(eq=False)
class Proposal:
    kind: str
    path: Path  # the folder it's about
    ticked: bool = False
    notes: list[tuple[str, date | None]] = field(default_factory=list)
    files: list[Path] = field(default_factory=list)
    # RENAME: what the event becomes
    title: str = ""
    start: date | None = None
    end: date | None = None
    # DUPLICATES
    keep: Path | None = None  # the folder with the copies that stay
    size: int = 0

    @property
    def can_do(self) -> bool:
        return self.kind == DUPLICATES or (self.kind == RENAME and self.start is not None and bool(names.clean(self.title)))


def read_many(paths: list[Path], archive: Archive | None = None, stop: Stop = never, progress=None) -> list[Media]:
    """read_media for many files at once. Ones that can't be read are left out."""

    def one(path: Path) -> Media | None:
        if stop():
            return None
        try:
            media = read_media(path)
        except OSError:
            return None
        if archive:
            archive.corrections.apply(media)
        return media

    found = []
    with ThreadPoolExecutor(6) as pool:
        for number, media in enumerate(pool.map(one, paths), 1):
            if media:
                found.append(media)
            if progress and number % 20 == 0:
                progress(number, len(paths))
    if stop():
        raise Stopped
    return found


def scan_year(archive: Archive, number: int, stop: Stop = never, progress=None, duplicates: bool = True) -> list[Proposal]:
    """What to tidy in one year."""
    year = archive.years[number]
    paths = list(walk_media(year.path))
    by_folder: dict[Path, list[Media]] = {}
    for media in read_many(paths, archive, stop, progress):
        by_folder.setdefault(media.path.parent, []).append(media)

    proposals: list[Proposal] = []
    for event in year.events:
        if event.general or (archive.by_topic and not event.start):
            continue  # a topic, not an event
        inside = [m for folder, items in by_folder.items() if folder.is_relative_to(event.path) for m in items]
        if renamed := propose_name(archive, event, inside):
            proposals.append(renamed)
        if event.month and (strays := wrong_month(event, inside)):
            proposals.append(strays)
    for month, folder in sorted(year.months.items()):
        loose = [folder / name for name in list_dir(folder)[1] if is_media(name)]
        if loose:
            proposals.append(Proposal(LOOSE, folder, files=loose))
    loose = [year.path / name for name in list_dir(year.path)[1] if is_media(name)]
    if loose:
        proposals.append(Proposal(LOOSE, year.path, files=loose))
    if duplicates:
        proposals += propose_duplicates(archive, year.path, stop)
    return proposals


def _main_days(items: list[Media], event: Event) -> tuple[date, date, float] | None:
    """(first, last, share on the busiest day) of the event's photos, leaving out dates far from the rest."""
    days = Counter(m.usable_date.date() for m in items if m.usable_date)
    if event.month:
        in_month = {d: n for d, n in days.items() if (d.year, d.month) == (event.year, event.month)}
        days = Counter(in_month) if in_month else Counter()
    else:
        days = Counter({d: n for d, n in days.items() if d.year == event.year})
    if not days:
        return None
    busiest, most = days.most_common(1)[0]
    first = last = busiest
    while before := [d for d in days if first - timedelta(days=2) <= d < first]:
        first = min(before)
    while after := [d for d in days if last < d <= last + timedelta(days=2)]:
        last = max(after)
    return first, last, most / sum(days.values())


def _meet(start: date, end: date, first: date, last: date) -> bool:
    """Whether the event and its photos were at about the same time."""
    return start <= last + timedelta(days=3) and first <= end + timedelta(days=3)


def propose_name(archive: Archive, event: Event, items: list[Media]) -> Proposal | None:
    parsed = event.parsed
    if parsed.tidy:
        return None
    proposal = Proposal(RENAME, event.path, title=parsed.title or event.path.name, start=parsed.start, end=parsed.end)
    photos = _main_days(items, event)
    if parsed.start and parsed.sure:
        proposal.ticked = True
        months = {(parsed.start.year, parsed.start.month), ((parsed.end or parsed.start).year, (parsed.end or parsed.start).month)}
        if event.month and (event.year, event.month) not in months:
            proposal.notes.append((OTHER_MONTH, None))
        elif photos and not _meet(parsed.start, parsed.end or parsed.start, *photos[:2]):
            proposal.notes.append((PHOTOS_DIFFER, photos[0]))
    elif parsed.start and photos and photos[0] <= parsed.start <= photos[1]:
        proposal.ticked = True  # "25η Μαρτίου", and the photos agree
    elif photos:
        first, last, share = photos
        if share >= 0.8 or first == last:
            days = Counter(m.usable_date.date() for m in items if m.usable_date and first <= m.usable_date.date() <= last)
            proposal.start, proposal.end = days.most_common(1)[0][0], None
        else:
            proposal.start, proposal.end = first, last
        proposal.notes.append((FROM_PHOTOS, None))
    elif parsed.start:
        proposal.notes.append((NAMED_DAY, None))
    else:
        proposal.notes.append((NO_DATE, None))
    refresh_length_notes(archive, proposal, items)
    if proposal.notes:
        proposal.ticked = False
    return proposal


def refresh_length_notes(archive: Archive, proposal: Proposal, items: list[Media] | None = None) -> None:
    proposal.notes = [n for n in proposal.notes if n[0] not in (SHORTENED, TOO_LONG)]
    if not proposal.can_do or proposal.start is None:
        return
    target = rename_target(archive, proposal)
    if not target.name.endswith(names.clean(proposal.title)):
        proposal.notes.append((SHORTENED, None))
    longer = len(str(target)) - len(str(proposal.path))
    if longer > 0 and any(len(str(m.path)) + longer > WINDOWS_PATH_LIMIT for m in items or []):
        proposal.notes.append((TOO_LONG, None))


def rename_target(archive: Archive, proposal: Proposal) -> Path:
    """The event's new path: in the month folder it's in, if the event was on then, else in its own month's."""
    assert proposal.start is not None
    folder = proposal.path.parent
    month = names.month_of_folder(folder.name)
    end = proposal.end or proposal.start
    name = names.event_folder(proposal.title, proposal.start, proposal.end)
    if month is None or month in (proposal.start.month, end.month) and folder.parent.name in (str(proposal.start.year), str(end.year)):
        return folder / name
    return archive.month_path(proposal.start) / name


def wrong_month(event: Event, items: list[Media]) -> Proposal | None:
    """Photos in an event that their camera says are from another month."""
    strays = []
    for media in items:
        when = media.usable_date
        if when is None or media.source != CAMERA or media.doubts:
            continue
        if (when.year, when.month) == (event.year, event.month):
            continue
        if event.start and event.days_from(when.date()) <= 3:
            continue
        if abs((when.date() - (event.start or date(event.year, event.month or 6, 15))).days) > 366:
            continue  # that's a camera whose clock was wrong, not a photo in the wrong place
        strays.append(media)
    if not strays:
        return None
    usual = Counter(m.usable_date.date() for m in strays if m.usable_date).most_common(1)[0][0]
    return Proposal(WRONG_MONTH, event.path, notes=[(PHOTOS_DIFFER, usual)], files=[m.path for m in strays])


def propose_duplicates(archive: Archive, within: Path, stop: Stop = never) -> list[Proposal]:
    """Identical files, by the folders they're in. Copies that may be there on purpose aren't ticked."""
    pairs: dict[tuple[Path, Path], Proposal] = {}
    for found in find_in_archive(archive, within, stop):
        for extra in found.extra:
            proposal = pairs.setdefault(
                (extra.parent, found.keep.parent), Proposal(DUPLICATES, extra.parent, ticked=True, keep=found.keep.parent)
            )
            proposal.files.append(extra)
            proposal.size += found.size
    for (folder, keep), proposal in pairs.items():
        marked = any(names.looks_like_a_copy(part) for part in folder.relative_to(archive.root).parts)
        if folder != keep and not marked:
            proposal.ticked = False
            proposal.notes.append((ELSEWHERE, None))
    return sorted(pairs.values(), key=lambda p: (-len(p.files), str(p.path)))


def make_plan(archive: Archive, proposals: list[Proposal], label: str, rename_files: bool = False) -> Plan:
    """The moves for the approved proposals: files first, then folders."""
    plan = Plan(label)
    aside: set[Path] = set()
    for proposal in proposals:
        if proposal.kind == DUPLICATES:
            for path in proposal.files:
                if path not in aside:
                    aside.add(path)
                    plan.moves.append(Move(path, free_name(archive.aside_folder / path.relative_to(archive.root)), MOVE))
    folders = []
    for proposal in proposals:
        if proposal.kind != RENAME or not proposal.can_do:
            continue
        target = rename_target(archive, proposal)
        if rename_files:
            paths = [proposal.path / n for n in list_dir(proposal.path)[1] if is_media(n)]
            items = read_many([p for p in paths if p not in aside], archive)
            # Names are cut to fit the folder's new path, not the one it has now.
            for move in plan_event(target, proposal.title, proposal.start, proposal.end, items, rename_all=True):
                plan.moves.append(Move(move.source, proposal.path / move.target.name, move.kind))
        if target != proposal.path:
            folders.append(Move(proposal.path, target, FOLDER))
    plan.moves = [m for m in plan.moves if m.source != m.target] + folders
    return plan


def free_name(path: Path) -> Path:
    """path, or with (2), (3)... if something is there already from an earlier time."""
    number, candidate = 2, path
    while os.path.lexists(sys_path(candidate)):
        candidate = path.with_name(f"{path.stem} ({number}){path.suffix}")
        number += 1
    return candidate


def timestamp() -> str:
    return datetime.now().isoformat(timespec="seconds")
