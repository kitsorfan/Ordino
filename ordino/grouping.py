"""Suggest events: photos taken close together in time belong together."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from . import names
from .dates import Media

DEFAULT_GAP = timedelta(hours=8)


# Folders that cameras, phones and programs make, or that only say what kind of files are inside
_NOT_AN_EVENT = re.compile(
    r"videos?|movies|photos?|pictures|images|dcim|camera( roll)?|screenshots?|(viber|whatsapp|messenger|telegram|signal)\b.*"
    r"|downloads?|new folder.*|temp|tmp|new|misc|other|\d{3}[a-z_]\w*"
    r"|βιντεο|φωτογραφιες|φωτο|εικονες|νεος φακελος.*|νεες|νεα|διαφορα|αλλα|ληψεις|στιγμιοτυπα"
)


def _is_event(name: str) -> bool:
    if re.fullmatch(r"[\d\W_]+", name):  # only numbers: an event if it's a whole date
        return names.parse_event(name).start is not None
    return names.month_of_folder(name) is None and not _NOT_AN_EVENT.fullmatch(names.loose_key(name).strip())


def event_folder(file: Path, root: Path) -> Path | None:
    """The innermost folder under root with an event's name, or a whole date, that file is in."""
    for folder in file.parents:
        if folder == root or root not in folder.parents:
            return None
        if _is_event(folder.name):
            return folder
    return None


def natural_key(name: str) -> list:
    """Sorts IMG_9 before IMG_10."""
    return [(0, int(part), "") if part.isdecimal() else (1, 0, part.casefold()) for part in re.split(r"(\d+)", name) if part]


def order_key(media: Media):
    """In the order they were taken, and those without a sure date last, as in the event's folder."""
    return (media.usable_date or datetime.max, natural_key(media.path.name))


@dataclass(frozen=True)
class Target:
    """The event a group goes to."""

    folder: Path
    title: str
    start: date | None = None  # None for a general topic
    end: date | None = None
    archive: Path | None = None  # the root of the one it's in
    was: Path | None = None  # its folder now, if it gets another name or other dates as well
    part: str = ""  # the subfolder of it they go in, such as "Preparation"

    @property
    def now(self) -> Path:
        """The event's folder, by the name it has until everything is in it."""
        return self.was or self.folder

    @property
    def inside(self) -> Path:
        """The folder the files are put in, by that name too."""
        return self.now / self.part if self.part else self.now

    @property
    def name(self) -> str:
        return f"{self.title} / {self.part}" if self.part else self.title

    @property
    def file_title(self) -> str:
        """What its files are called: those in a subfolder have its name."""
        return self.part.rsplit("/", 1)[-1] or self.title

    def same_event(self, other: Target) -> bool:
        return self.archive == other.archive and names.key(str(self.now)) == names.key(str(other.now))

    def same_place(self, other: Target) -> bool:
        """The same event, and the same subfolder of it."""
        return self.same_event(other) and names.key(self.part) == names.key(other.part)

    def covers(self, days: tuple[date, date] | None) -> bool:
        """Whether its dates are right for photos of those days. A topic's always are, and so are they for a subfolder:
        what's in that can be from any time."""
        return bool(self.part) or not self.start or not days or (self.start <= days[0] and days[1] <= (self.end or self.start))


@dataclass(eq=False)
class Group:
    """Files that will go to the same event, or to the same ones: they can have a copy in several."""

    items: list[Media] = field(default_factory=list)
    dated: bool = True
    duplicates: bool = False  # files that are there already
    holder: Path | None = None  # of duplicates: the event that has the other copies. None: they're only among the new ones
    targets: list[Target] = field(default_factory=list)  # the events chosen for them
    folder: Path | None = None  # the subfolder they came in, if they're together for that
    name: str = ""  # what that suggests to call the event
    named_days: tuple[date, date] | None = None  # when the folder's name says it was

    def sort(self) -> None:
        self.items.sort(key=order_key)

    @property
    def target(self) -> Target | None:
        """The event chosen for them, or the first of several."""
        return self.targets[0] if self.targets else None

    def place(self, event: Target | None) -> Target | None:
        """The one of its targets that's this event, and this subfolder of it."""
        return next((t for t in self.targets if event and t.same_place(event)), None)

    def same_places(self, other: Group) -> bool:
        return len(self.targets) == len(other.targets) and all(other.place(t) for t in self.targets)

    @property
    def _times(self) -> list[datetime]:
        sure = [m.usable_date for m in self.items if m.usable_date]
        return sure or [m.taken for m in self.items if m.taken and not self.folder]

    @property
    def first(self) -> datetime | None:
        return min(self._times, default=None)

    @property
    def last(self) -> datetime | None:
        return max(self._times, default=None)

    @property
    def days(self) -> tuple[date, date] | None:
        """The first and last day. Up to 5 in the morning still belongs to the day before."""
        if self.named_days:
            return self.named_days
        if not self.first or not self.last:
            return None
        start, end = self.first.date(), self.last.date()
        if end > start and self.last.hour < 5:
            end = max(start, end - timedelta(days=1))
        return start, end


def _of_folder(folder: Path, items: list[Media]) -> Group:
    parsed = names.parse_event(folder.name)
    group = Group(sorted(items, key=order_key), folder=folder)
    group.name = "" if re.fullmatch(r"[\d\W_]+", folder.name) else parsed.title
    if parsed.start and parsed.sure:
        group.named_days = (parsed.start, parsed.end or parsed.start)
    group.dated = group.days is not None
    return group


def suggest(items: list[Media], gap: timedelta = DEFAULT_GAP, by_folder: bool = False) -> list[Group]:
    """Groups in order of time, then one for the files whose date is missing or can't be right.

    by_folder first makes a group of each subfolder that has an event's name, whatever the dates in it.
    """
    if by_folder:
        folders: dict[Path, list[Media]] = {}
        for media in items:
            if media.event_folder:
                folders.setdefault(media.event_folder, []).append(media)
        rest = suggest([m for m in items if not m.event_folder], gap)
        return in_order([_of_folder(folder, inside) for folder, inside in folders.items()] + rest)
    dated = sorted((m for m in items if m.usable_date), key=order_key)
    undated = [m for m in items if not m.usable_date]
    groups: list[Group] = []
    last: datetime | None = None
    for media in dated:
        assert media.taken is not None
        if last is None or media.taken - last > gap:
            groups.append(Group())
        groups[-1].items.append(media)
        last = media.taken
    if undated:
        group = Group(undated, dated=False)
        group.items.sort(key=lambda m: natural_key(m.path.name))
        groups.append(group)
    return groups


def join(groups: list[Group]) -> Group:
    """One group of several, which may be days apart. It's called what the first one with a name is."""
    lead = next((g for g in groups if g.targets), None) or next((g for g in groups if g.name), groups[0])
    items = [m for g in groups for m in g.items]
    made = Group(items, any(g.dated for g in groups), targets=list(lead.targets), folder=lead.folder, name=lead.name)
    made.sort()
    if any(g.named_days for g in groups):
        days = [g.days for g in groups if g.dated and g.days]
        made.named_days = (min(start for start, _ in days), max(end for _, end in days))
    return made


def put_back(groups: list[Group], items: list[Media], gap: timedelta = DEFAULT_GAP, by_folder: bool = False) -> list[Group]:
    """Take items, whose dates changed, out of the groups, and into the ones they now belong in."""
    moved = set(items)
    for group in groups:
        group.items = [m for m in group.items if m not in moved]
    groups = [g for g in groups if g.items]
    for new in suggest(items, gap, by_folder):
        home = None
        for group in groups:
            if group.folder != new.folder:
                continue
            if new.folder:
                home = group
                break
            if group.dated != new.dated:
                continue
            if not new.dated:
                home = group
                break
            # Near one of its photos, and not only between them: an event of many days has others in the middle.
            if new.first and new.last and any(new.first - gap <= m.taken <= new.last + gap for m in group.items if m.usable_date and m.taken):
                home = group
                break
        if home:
            home.items += new.items
            home.sort()
            if home.folder:
                home.dated = home.days is not None
        else:
            groups.append(new)
    return in_order(groups)


def in_order(groups: list[Group]) -> list[Group]:
    return sorted(groups, key=lambda g: (not g.dated, _start(g)))


def _start(group: Group) -> datetime:
    if group.named_days:
        return datetime.combine(group.named_days[0], datetime.min.time())
    return group.first or datetime.max
