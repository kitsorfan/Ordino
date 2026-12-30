"""The archive on disk: its years, months and events."""

from __future__ import annotations

import json
import os
import re
from calendar import monthrange
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from . import names
from .dates import MANUAL, Media, is_media, sys_path

DATA_FOLDER = ".ordino"  # history and corrected dates, inside the archive so that they go where it goes
ASIDE_FOLDER = {"el": "Διπλότυπα για έλεγχο", "en": "Duplicates to review"}
SKIPPED = {DATA_FOLDER, "$recycle.bin", "system volume information", ".git", ".dtrash", "@eadir"}
_EARLIER = re.compile(r"(\d{4})?\s?-\s?(\d{4})")  # "-2010": the years up to 2010, or "1960-2010"


def _skip(name: str) -> bool:
    return name.casefold() in SKIPPED or name.startswith(".") or name in ASIDE_FOLDER.values()


def list_dir(folder: Path) -> tuple[list[str], list[str]]:
    """(folders, files) in folder, without the ones the app keeps away from."""
    folders, files = [], []
    try:
        with os.scandir(sys_path(folder)) as entries:
            for entry in entries:
                if entry.is_dir(follow_symlinks=False):
                    if not _skip(entry.name):
                        folders.append(entry.name)
                elif entry.is_file(follow_symlinks=False):
                    files.append(entry.name)
    except OSError:
        pass
    return sorted(folders), sorted(files)


def walk_media(folder: Path):
    """Every photo and video under folder."""
    folders, files = list_dir(folder)
    for name in files:
        if is_media(name):
            yield folder / name
    for name in folders:
        yield from walk_media(folder / name)


def subfolders(folder: Path) -> list[str]:
    """The folders in an event's, such as "Preparation", and "Preparation/Hair" for one inside it."""
    found = []
    for name in list_dir(folder)[0]:
        found += [name, *(f"{name}/{inner}" for inner in subfolders(folder / name))]
    return found


@dataclass(frozen=True)
class Event:
    """An event's folder, or one of general topics, which have no date."""

    path: Path
    year: int
    month: int | None
    parsed: names.ParsedName
    general: bool = False

    @property
    def title(self) -> str:
        return self.parsed.title

    @property
    def start(self) -> date | None:
        return self.parsed.start

    @property
    def end(self) -> date | None:
        return self.parsed.end or self.parsed.start

    def days_from(self, day: date) -> int:
        """How far it is from day: 0 when the event was on then."""
        if self.start is None or self.end is None:
            return 10_000
        if day < self.start:
            return (self.start - day).days
        return max(0, (day - self.end).days)


def _years_later(event: Event, years: int) -> str:
    """An event's name for another year: "New Year 2026" was that of its own."""
    own = {day.year for day in (event.start, event.end) if day}
    return re.sub(r"(?<!\d)\d{4}(?!\d)", lambda found: str(int(found[0]) + years) if int(found[0]) in own else found[0], event.title)


@dataclass
class Year:
    number: int
    path: Path
    months: dict[int, Path] = field(default_factory=dict)
    general: Path | None = None
    events: list[Event] = field(default_factory=list)


class Archive:
    """The folders of one archive, as found by scan()."""

    def __init__(self, root: Path, language: str = "el", name: str = "", color: str = "") -> None:
        self.root = root
        self.name = name or root.name or str(root)  # what the user calls it
        self.color = color  # what it's told apart by in the window
        self.language = language  # of the folders it makes: the archive's own, or this for an empty one
        self.years: dict[int, Year] = {}
        self._at: dict[Path, Event] = {}  # the events, by their folders
        self.earlier: list[tuple[int, int, Path]] = []  # (0, 2010, .../-2010): the first and last year in it
        self.corrections = Corrections(root)

    @property
    def data_folder(self) -> Path:
        return self.root / DATA_FOLDER

    @property
    def aside_folder(self) -> Path:
        for name in ASIDE_FOLDER.values():
            if (self.root / name).is_dir():
                return self.root / name
        return self.root / ASIDE_FOLDER[self.language]

    def scan(self) -> None:
        self.years, self.earlier = {}, []
        month_names: list[str] = []
        for name in list_dir(self.root)[0]:
            if re.fullmatch(r"\d{4}", name):
                self._scan_year(int(name), self.root / name, month_names)
            elif match := _EARLIER.fullmatch(name):
                self.earlier.append((int(match[1] or 0), int(match[2]), self.root / name))
                for inner in list_dir(self.root / name)[0]:
                    if re.fullmatch(r"\d{4}", inner):
                        self._scan_year(int(inner), self.root / name / inner, month_names)
        self.earlier.sort(key=lambda item: item[1])
        self._at = {event.path: event for event in self.events}
        if month_names:
            greek = sum(bool(re.search(r"[Α-Ωα-ωά-ώ]", n)) for n in month_names)
            self.language = "el" if greek * 2 >= len(month_names) else "en"

    def _scan_year(self, number: int, path: Path, month_names: list[str]) -> None:
        year = self.years.setdefault(number, Year(number, path))
        here = list_dir(path)[0]
        inside = {name: list_dir(path / name)[0] for name in here if names.month_of_folder(name)}
        months_first = names.month_first([*here, *(inner for found in inside.values() for inner in found)])
        for name in here:
            month = names.month_of_folder(name)
            if month:
                month_names.append(name)
                year.months.setdefault(month, path / name)
                for inner in inside[name]:
                    parsed = names.parse_event(inner, number, month, months_first)
                    year.events.append(Event(path / name / inner, number, month, parsed))
            elif names.loose_key(name).startswith(("γενικ", "general")):
                year.general = path / name
                for inner in list_dir(path / name)[0]:
                    topic = names.ParsedName(inner, None)
                    year.events.append(Event(path / name / inner, number, None, topic, general=True))
            else:  # a year without months: its events are right in it
                year.events.append(Event(path / name, number, None, names.parse_event(name, number, None, months_first)))

    @property
    def events(self) -> list[Event]:
        return [event for _, year in sorted(self.years.items()) for event in year.events]

    @property
    def by_topic(self) -> bool:
        """Whether its years have folders of topics right in them, and no months."""
        return any(year.events for year in self.years.values()) and not any(year.months for year in self.years.values())

    # ---- where things go

    def year_path(self, number: int) -> Path:
        if number in self.years:
            return self.years[number].path
        for first, last, path in self.earlier:
            if first <= number <= last:
                return path / str(number)
        return self.root / str(number)

    def month_path(self, day: date) -> Path:
        year = self.years.get(day.year)
        if year and day.month in year.months:
            return year.months[day.month]
        return self.year_path(day.year) / names.month_folder(day.month, self.language)

    def general_path(self, number: int) -> Path:
        year = self.years.get(number)
        if self.by_topic and not (year and year.general):
            return self.year_path(number)
        return year.general if year and year.general else self.year_path(number) / names.GENERAL[self.language]

    def event_path(self, title: str, start: date, end: date | None = None) -> Path:
        return self.month_path(start) / names.event_folder(title, start, end)

    def renamed_path(self, folder: Path, title: str, start: date, end: date | None = None) -> Path:
        """Where an event's folder goes with these dates: it stays in its month, if the event was on then."""
        month, last = names.month_of_folder(folder.parent.name), end or start
        name = names.event_folder(title, start, end)
        if month is None or month in (start.month, last.month) and folder.parent.parent.name in (str(start.year), str(last.year)):
            return folder.parent / name
        return self.month_path(start) / name

    # ---- finding events

    def between(self, first: date, last: date) -> list[Event]:
        """The events that were on at some time between two days."""
        return [e for e in self.events if not e.general and e.start and e.end and e.start <= last and e.end >= first]

    def undated(self, year: int, month: int) -> list[Event]:
        """The events in a month's folder that don't say which day they were on."""
        return [e for e in self.events if not e.general and not e.start and (e.year, e.month) == (year, month)]

    def near(self, day: date, within: int = 10) -> list[Event]:
        """The events of a day's month and those not long before or after it, the closest first, then those without a date."""
        first, last = day.replace(day=1), day.replace(day=monthrange(day.year, day.month)[1])
        that_month = set(self.between(first, last))
        dated = [
            e
            for e in self.events
            if not e.general and e.start and (e in that_month or (e.year, e.month) == (day.year, day.month) or e.days_from(day) <= within)
        ]
        dated.sort(key=lambda e: (e.days_from(day), e.start))
        return dated + self.undated(day.year, day.month)

    def called(self, title: str, day: date, within: int = 90) -> list[Event]:
        """The events with that name not long before or after a day, the closest first."""
        wanted = names.key(names.clean(title))
        found = [e for e in self.events if not e.general and e.start and e.days_from(day) <= within and names.key(e.title) == wanted]
        return sorted(found, key=lambda e: e.days_from(day))

    def like(self, text: str, day: date, within: int | None = 90) -> list[Event]:
        """The events with every word of text in their names, the closest to a day first. Without within, from any time."""
        found = [e for e in self.events if not e.general and e.start and (within is None or e.days_from(day) <= within) and names.has_words(e.title, text)]
        return sorted(found, key=lambda e: e.days_from(day))

    def yearly(self, day: date, within: int = 7) -> dict[str, list[Event]]:
        """What the events around the same day of other years were called, and those events, the newest first.

        The names of most years come first, then the closest to the day. A year in a name becomes the one of day.
        An event of over a month says nothing about the day.
        """
        found: dict[str, list[Event]] = {}
        said: dict[str, str] = {}
        away: dict[str, int] = {}
        for event in sorted((e for e in self.events if e.start and not e.general), key=lambda e: e.start or day, reverse=True):
            if not event.title or not event.start or not event.end or (event.end - event.start).days > 31:
                continue
            for year in range(event.start.year - 1, event.end.year + 2):  # New Year's Eve is near the January after it
                if year == day.year or not date.min.year <= year <= date.max.year:
                    continue
                then = day.replace(year=year, day=min(day.day, monthrange(year, day.month)[1]))
                if event.days_from(then) > within:
                    continue
                title = _years_later(event, day.year - year)
                key = names.loose_key(title)
                said.setdefault(key, title)
                found.setdefault(key, []).append(event)
                away[key] = min(away.get(key, within), event.days_from(then))
                break
        ranked = sorted(found, key=lambda key: (-len({e.year for e in found[key]}), away[key]))
        return {said[key]: found[key] for key in ranked}

    def topic_titles(self) -> list[str]:
        """The names of general topics, those of most years first."""
        said: dict[str, str] = {}
        count: Counter[str] = Counter()
        for year in sorted(self.years, reverse=True):
            for event in self.topics(year):
                said.setdefault(names.loose_key(event.title), event.title)
                count[names.loose_key(event.title)] += 1
        return [said[key] for key, _ in count.most_common()]

    def topics(self, year: int) -> list[Event]:
        """The general topics of a year. In an archive without months, the years' own folders are that."""
        found = self.years[year].events if year in self.years else []
        return [event for event in found if self.is_topic(event)]

    def event_at(self, path: Path) -> Event | None:
        return next((event for event in self.events if event.path == path), None)

    def event_of(self, folder: Path) -> Event | None:
        """The event a folder is in: it's the event's own, or a subfolder of it."""
        return next((self._at[path] for path in (folder, *folder.parents) if path in self._at), None)

    def is_topic(self, event: Event) -> bool:
        return event.general or (self.by_topic and not event.start)

    def titles(self) -> list[str]:
        """Names used before, the newest first, to complete new ones from."""
        seen: dict[str, str] = {}
        for event in sorted(self.events, key=lambda e: e.start or date(e.year, 1, 1), reverse=True):
            if event.title and not event.general:
                seen.setdefault(names.key(event.title), event.title)
        return list(seen.values())

    def relative(self, path: Path) -> str:
        """path as the archive's history keeps it: relative and with /, if it's inside the archive."""
        try:
            return path.relative_to(self.root).as_posix()
        except ValueError:
            return str(path)

    def absolute(self, text: str) -> Path:
        path = Path(text)
        return path if path.is_absolute() else self.root / path


class Corrections:
    """Dates the user corrected, kept in the archive as the photos themselves are never edited.

    They're found again by what's in the file, so renaming and moving it doesn't lose them.
    """

    def __init__(self, root: Path) -> None:
        self.file = root / DATA_FOLDER / "dates.json"
        self._dates: dict[str, str] | None = None
        self._sizes: set[int] = set()

    def _load(self) -> dict[str, str]:
        if self._dates is None:
            try:
                data = json.loads(self.file.read_text(encoding="utf-8"))
                self._dates = {str(k): str(v) for k, v in data.items()}
            except (OSError, ValueError, AttributeError):
                self._dates = {}
            self._sizes = {int(k.split("-")[0]) for k in self._dates if k.split("-")[0].isdigit()}
        return self._dates

    def apply(self, media: Media) -> None:
        """Use the date corrected before, if there is one."""
        from .dupes import quick_hash

        dates = self._load()
        if media.size not in self._sizes:
            return
        try:
            found = dates.get(f"{media.size}-{quick_hash(media.path, media.size)}")
            if found:
                media.fixed, media.source = datetime.fromisoformat(found), MANUAL
        except (OSError, ValueError):
            pass

    def remember(self, corrected: dict[str, datetime]) -> None:
        """Keep corrected dates, by "size-quick hash"."""
        if not corrected:
            return
        dates = self._load()
        dates.update({k: v.isoformat() for k, v in corrected.items()})
        self._sizes.update(int(k.split("-")[0]) for k in corrected)
        self.file.parent.mkdir(parents=True, exist_ok=True)
        partial = self.file.with_suffix(".tmp")
        partial.write_text(json.dumps(dates, ensure_ascii=False, indent=0), encoding="utf-8")
        os.replace(partial, self.file)
