"""Go through a year that was sorted by hand, and propose what to tidy. Nothing is done until it's approved."""

from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from . import names
from .dates import CAMERA, Media, is_media, read_media, usual_day
from .dupes import Stop, Stopped, find_in_archive, keep_first, never
from .library import Archive, Event, list_dir, walk_media
from .moves import FOLDER, WINDOWS_PATH_LIMIT, Move, Plan, before_renaming, exists, plan_event, set_aside

RENAME, LOOSE, DUPLICATES, WRONG_MONTH = "rename", "loose", "duplicates", "wrong_month"

# Why a proposal needs a look, as codes the window puts into words
FROM_PHOTOS, NAMED_DAY, NO_DATE, OTHER_MONTH, PHOTOS_DIFFER, SHORTENED, TOO_LONG, ELSEWHERE = (
    "from_photos", "named_day", "no_date", "other_month", "photos_differ", "shortened", "too_long", "elsewhere",
)  # fmt: skip
AROUND_MIDNIGHT = "around_midnight"  # this one is only for information

LATE = timedelta(hours=2)  # how far into another month an event's photos can be, as when it ran past midnight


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
    copies: list[tuple[Path, Path, int]] = field(default_factory=list)  # a file to set aside, the same one that stays, and its size

    @property
    def can_do(self) -> bool:
        return self.kind == DUPLICATES or (self.kind == RENAME and self.start is not None and bool(names.clean(self.title)))

    @property
    def only_information(self) -> bool:
        """Whether it's most likely fine as it is, and only worth a mention."""
        return bool(self.notes) and all(code == AROUND_MIDNIGHT for code, _ in self.notes)

    @property
    def size(self) -> int:
        """How much room the files to set aside take."""
        return sum({path: size for path, _, size in self.copies}.values())

    @property
    def folders(self) -> list[Path]:
        """Where the copies are, in the same order whichever of them stay. It's one folder if they're all in it."""
        return sorted({self.path, self.keep or self.path})

    def swap(self) -> None:
        """Keep the copies in this folder, and set aside those in the other one instead."""
        assert self.keep is not None
        self.path, self.keep = self.keep, self.path
        self.copies = [(stays, path, size) for path, stays, size in self.copies]
        self.files = list(dict.fromkeys(path for path, _, _ in self.copies))  # one that stayed may be there for several

    def leave_out(self, gone: set[Path]) -> None:
        """These files aren't there any more. One whose other copy has gone isn't there twice."""
        self.copies = [(path, stays, size) for path, stays, size in self.copies if path not in gone and stays not in gone]
        left = {path for path, _, _ in self.copies} if self.kind == DUPLICATES else set(self.files) - gone
        self.files = [path for path in self.files if path in left]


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
        proposals += wrong_month(event, inside)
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
    return archive.renamed_path(proposal.path, proposal.title, proposal.start, proposal.end)


def _around_midnight(event: Event, when: datetime) -> bool:
    """Whether when is in the event's month, or so close to it that it can be the same night."""
    return any((near.year, near.month) == (event.year, event.month) for near in (when - LATE, when + LATE))


def wrong_month(event: Event, items: list[Media]) -> list[Proposal]:
    """Photos in an event that their camera says are from another month. Those from around midnight are apart."""
    if not event.month:
        return []
    strays: dict[str, list[Media]] = {PHOTOS_DIFFER: [], AROUND_MIDNIGHT: []}
    for media in items:
        when = media.usable_date
        if when is None or media.source != CAMERA or media.doubts:
            continue
        if (when.year, when.month) == (event.year, event.month):
            continue
        if event.start and event.days_from(when.date()) <= 3:
            continue
        if abs((when.date() - (event.start or date(event.year, event.month, 15))).days) > 366:
            continue  # that's a camera whose clock was wrong, not a photo in the wrong place
        strays[AROUND_MIDNIGHT if _around_midnight(event, when) else PHOTOS_DIFFER].append(media)
    return [
        Proposal(WRONG_MONTH, event.path, notes=[(code, usual_day(found))], files=[m.path for m in found])
        for code, found in strays.items()
        if found
    ]


def propose_duplicates(archive: Archive, within: Path, stop: Stop = never) -> list[Proposal]:
    """Identical files, by the folders they're in. Copies that may be there on purpose aren't ticked."""
    pairs: dict[tuple[Path, Path], Proposal] = {}
    sets = find_in_archive(archive, within, stop)
    apart = [found.keep for found in sets if any(path.parent != found.keep.parent for path in found.extra)]
    taken = {media.path: media.usable_date for media in read_many(apart, archive, stop)}
    for found in sets:
        when = taken.get(found.keep)

        def rank(path: Path):
            """As keep_first, but rather in the event that was on when the photo was taken."""
            copies, general, *rest = keep_first(path)
            event = archive.event_of(path.parent) if when else None
            return (copies, general, event.days_from(when.date()) if when and event else 10_000, *rest)

        keep, *extras = sorted((found.keep, *found.extra), key=rank)
        for extra in extras:
            proposal = pairs.setdefault((extra.parent, keep.parent), Proposal(DUPLICATES, extra.parent, ticked=True, keep=keep.parent))
            proposal.files.append(extra)
            proposal.copies.append((extra, keep, found.size))
    for (folder, keep), proposal in pairs.items():
        marked = any(names.looks_like_a_copy(part) for part in folder.relative_to(archive.root).parts)
        if folder != keep and not marked:
            proposal.ticked = False
            proposal.notes.append((ELSEWHERE, None))
    return sorted(pairs.values(), key=lambda p: (-len(p.files), str(p.path)))


def make_plan(archive: Archive, proposals: list[Proposal], label: str, rename_files: bool = False) -> Plan:
    """The moves for the approved proposals: files first, then folders."""
    copies = [copy for proposal in proposals if proposal.kind == DUPLICATES for copy in proposal.copies]
    aside = {path for path, stays, _ in copies if exists(stays)}  # one that's gone since may have left this the only one
    wanted = dict.fromkeys(path for path, _, _ in copies if path in aside)
    plan = Plan(label, set_aside((path, archive.aside_folder / path.relative_to(archive.root)) for path in wanted))
    folders = []
    for proposal in proposals:
        if proposal.kind != RENAME or not proposal.can_do:
            continue
        target = rename_target(archive, proposal)
        if rename_files:
            paths = [proposal.path / n for n in list_dir(proposal.path)[1] if is_media(n)]
            items = read_many([p for p in paths if p not in aside], archive)
            plan.moves += before_renaming(proposal.path, plan_event(target, proposal.title, proposal.start, proposal.end, items))
        if target != proposal.path:
            folders.append(Move(proposal.path, target, FOLDER))
    plan.moves += folders
    return plan


def timestamp() -> str:
    return datetime.now().isoformat(timespec="seconds")
