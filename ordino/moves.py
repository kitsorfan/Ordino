"""Moving and renaming: planned in full first, then done one file at a time with a history that can undo it.

The rules it keeps to:
- Nothing is ever overwritten.
- A file that goes to several places leaves its own only after every copy is made.
- Between disks, a file is copied and compared before its original is removed.
- Each step is written to the history before it's done, so a batch that was cut short can be undone too.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import shutil
import stat
import uuid
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable, Container, Iterable

from . import APP_VERSION, names
from .dates import SIDECAR_TYPES, Media, is_media, sys_path
from .dupes import CHUNK, Stop, Stopped, full_hash, never, quick_hash
from .grouping import natural_key
from .library import Archive, list_dir

MOVE, COPY, FOLDER = "move", "copy", "folder"
PART_PREFIX = ".ordino-part-"  # a copy that isn't complete yet
SWAP_PREFIX = ".ordino-swap-"  # a file on its way to a name another one still has
WINDOWS_PATH_LIMIT = 259


@dataclass(frozen=True)
class Move:
    source: Path
    target: Path
    kind: str = MOVE


@dataclass
class Plan:
    """What a batch will do."""

    label: str
    moves: list[Move] = field(default_factory=list)
    corrected: list[Media] = field(default_factory=list)  # files whose date the user fixed

    @property
    def files(self) -> int:
        return sum(move.kind != FOLDER for move in self.moves)

    def places(self, path: Path) -> list[Path]:
        """Where a file it puts at path may be afterwards: the folder is renamed after its files, if that goes well."""
        renamed = [m.target / path.relative_to(m.source) for m in self.moves if m.kind == FOLDER and path.is_relative_to(m.source)]
        return [*renamed, path]


# Problems check() finds, as (code, path)
MISSING, TAKEN, TWICE, LONG_NAME, LONG_PATH, NO_SPACE = "missing", "taken", "twice", "long_name", "long_path", "no_space"
BLOCKING = {MISSING, TAKEN, TWICE, LONG_NAME, NO_SPACE}


def path_key(path: Path) -> str:
    return names.key(str(path))


def exists(path: Path) -> bool:
    return os.path.lexists(sys_path(path))


def check(
    plan: Plan, free_space: Callable[[Path], int] | None = None, spent: dict[int, int] | None = None
) -> list[tuple[str, Path]]:
    """What would go wrong with the plan, before anything is touched.

    spent is what the plans before this one will have written on each disk: this one's is added to it.
    """
    problems: list[tuple[str, Path]] = []
    leaving = {path_key(move.source) for move in plan.moves if move.kind != COPY}
    targets = Counter(path_key(move.target) for move in plan.moves)
    needed = 0
    listings: dict[Path, set[str]] = {}
    filled = {path_key(folder) for parent in {m.target.parent for m in plan.moves if m.kind != FOLDER} for folder in (parent, *parent.parents)}

    def taken(path: Path) -> bool:
        """Whether something has that name already, however its letters are composed."""
        if path.parent not in listings:
            try:
                listings[path.parent] = {names.key(name) for name in os.listdir(sys_path(path.parent))}
            except OSError:
                listings[path.parent] = set()
        return names.key(path.name) in listings[path.parent]

    for move in plan.moves:
        if not exists(move.source):
            problems.append((MISSING, move.source))
            continue
        if targets[path_key(move.target)] > 1:
            problems.append((TWICE, move.target))
        elif move.kind == FOLDER and path_key(move.target) in filled and path_key(move.target) != path_key(move.source):
            problems.append((TWICE, move.target))  # a new event is made there by now
        elif path_key(move.target) not in leaving and taken(move.target):
            problems.append((TAKEN, move.target))
        if len(move.target.name.encode("utf-8")) > 255:
            problems.append((LONG_NAME, move.target))
        if len(str(move.target)) > max(WINDOWS_PATH_LIMIT, len(str(move.source))):
            problems.append((LONG_PATH, move.target))
        if move.kind != FOLDER and (move.kind == COPY or not _same_disk(move.source, move.target)):
            needed += os.stat(sys_path(move.source)).st_size
    if needed and plan.moves:
        there = _existing_parent(plan.moves[0].target)
        free = free_space(there) if free_space else shutil.disk_usage(there).free
        if spent is not None:
            disk = os.stat(sys_path(there)).st_dev
            needed = spent[disk] = needed + spent.get(disk, 0)
        if needed + 50 * CHUNK > free:
            problems.append((NO_SPACE, there))
    return problems


def _existing_parent(path: Path) -> Path:
    path = path.parent
    while not path.exists() and path != path.parent:
        path = path.parent
    return path


def _same_disk(source: Path, target: Path) -> bool:
    try:
        return os.stat(sys_path(source)).st_dev == os.stat(sys_path(_existing_parent(target))).st_dev
    except OSError:
        return False


# ---------------------------------------------------------------- planning


def shots(items: list[Media]) -> list[list[Media]]:
    """items in order, with files of the same shot together: a RAW and its JPEG, or an iPhone photo and its video."""
    result: list[list[Media]] = []
    latest: dict[tuple[Path, str], list[Media]] = {}
    for media in items:
        place = (media.path.parent, names.key(media.path.stem))
        shot = latest.get(place)
        if shot and media.path.suffix.lower() not in {m.path.suffix.lower() for m in shot}:
            first = shot[0].taken
            if first is None or media.taken is None or abs((media.taken - first).total_seconds()) <= 5:
                shot.append(media)
                continue
        latest[place] = [media]
        result.append(latest[place])
    return result


def _sidecars(path: Path, stem: str, listings: dict[Path, list[str]]) -> list[tuple[Path, str]]:
    """The files that go along with a photo or video, and their new names."""
    folder = path.parent
    if folder not in listings:
        listings[folder] = [n for n in list_dir(folder)[1] if os.path.splitext(n)[1].lower() in SIDECAR_TYPES]
    found = []
    for name in listings[folder]:
        base, ending = os.path.splitext(name)
        if names.key(base) == names.key(path.name):
            found.append((folder / name, f"{stem}{path.suffix.lower()}{ending.lower()}"))
        elif names.key(base) == names.key(path.stem):
            found.append((folder / name, f"{stem}{ending.lower()}"))
    return found


def left_alone(path: Path) -> list[Path]:
    """What belonged to a photo or video that has gone, but for what also belongs to one still there, such as its RAW."""
    there = {names.key(os.path.splitext(n)[0]) for n in list_dir(path.parent)[1] if is_media(n)}
    shared = names.key(path.stem) in there
    return [file for file, _ in _sidecars(path, path.stem, {}) if not shared or names.key(file.stem) == names.key(path.name)]


def set_aside(wanted: Iterable[tuple[Path, Path]]) -> list[Move]:
    """Put files in the places wanted for them in the folder for review, or by them if something is there already.

    What belongs to a file goes along, but for what also belongs to one that stays, such as the RAW of a JPEG.
    """
    going = dict(wanted)
    listings: dict[Path, list[str]] = {}
    staying: dict[Path, set[str]] = {}
    used: set[str] = set()
    made: dict[Path, Move] = {}

    def free(path: Path) -> Path:
        number, candidate = 2, path
        while path_key(candidate) in used or exists(candidate):
            candidate = path.with_name(f"{path.stem} ({number}){path.suffix}")
            number += 1
        used.add(path_key(candidate))
        return candidate

    for source, target in going.items():
        folder, place = source.parent, free(target)
        made[source] = Move(source, place)
        if folder not in staying:
            staying[folder] = {names.key(os.path.splitext(n)[0]) for n in list_dir(folder)[1] if is_media(n) and folder / n not in going}
        for sidecar, name in _sidecars(source, place.stem, listings):
            shared = names.key(sidecar.stem) == names.key(source.stem) and names.key(source.stem) in staying[folder]
            if sidecar not in made and not shared:
                made[sidecar] = Move(sidecar, free(place.with_name(sidecar.name if place.stem == source.stem else name)))
    return list(made.values())


def plan_event(
    folder: Path,
    title: str,
    start,
    end,
    new: list[Media],
    existing: list[Media] | None = None,
    copy: bool | set[Media] = False,
    was_title: str = "",
    part: bool = False,
) -> list[Move]:
    """Put new files in an event's folder, numbered in the order they were taken.

    The event's files that have this app's names are numbered again, together with the new ones. Those
    named otherwise keep their names. A file the user gives a name gets that instead of a number.
    Without anything new to number, the others keep the numbers they have, even with one missing.
    The new ones are moved, or copied: all of them, or only those in copy.
    was_title is what the event was called until now, if that changes. part is for a subfolder of it,
    where a photo from another day than the event's has its own day in its name.
    """
    existing = list(existing or [])
    old = set(existing)
    has = {m: names.file_parts(m.path.stem, title) or (names.file_parts(m.path.stem, was_title) if was_title else None) for m in existing}
    numbers = {media: parts[1] if parts else None for media, parts in has.items()}

    ordered: list[tuple[tuple, Media]] = []
    before = datetime.min
    for media in sorted(existing, key=lambda m: (numbers[m] is None, numbers[m] or 0, natural_key(m.path.name))):
        before = media.usable_date or before  # one without a date stays after the one it was after
        ordered.append(((before, 0, numbers[media] or 0, natural_key(media.path.name)), media))
    for media in new:
        ordered.append(((media.usable_date or datetime.max, 1, 0, natural_key(media.path.name)), media))
    ordered.sort(key=lambda item: item[0])

    def given(shot: list[Media]) -> str:
        """The name the user gives it. Those in the folder already keep the one they have, if it isn't another."""
        return next(filter(None, (m.called if m in old else m.given_name for m in shot)), "")

    kept, grouped = [], []
    for shot in shots([media for _, media in ordered]):
        stays = all(m in old and numbers[m] is None and m.called is None for m in shot)
        (kept if stays else grouped).append(shot)
    counted = [shot for shot in grouped if not given(shot)]
    now = [next((numbers[m] for m in shot if numbers.get(m) is not None), None) for shot in counted]
    again = None in now or any(a >= b for a, b in zip(now, now[1:]))  # type: ignore[operator]
    digits = names.digits_for(len(counted) if again else max((n or 0 for n in now), default=0))
    limit = names.title_limit(len(str(folder)), digits)
    used = {names.key(m.path.stem) for shot in kept for m in shot}
    listings: dict[Path, list[str]] = {}
    moves: list[Move] = []
    before_day = None
    count = 0
    for shot in grouped:
        day = before_day = day_in_name(shot, before_day, start, end, part)
        if name := given(shot):
            stem, copies = name, 2
            while names.key(stem) in used:
                stem, copies = f"{name} {copies}", copies + 1
            used.add(names.key(stem))
        else:
            number, width = (count + 1, digits) if again else (now[count], next(p[2] for m in shot if (p := has.get(m))))
            assert number is not None
            count += 1
            if not again and all(names.file_parts(m.path.stem, title) == (day.isoformat() if day else None, number, width) for m in shot):
                continue  # it's right already, even if its title was cut for another path
            stem = names.file_stem(title, day, number, width, limit)
        for media in shot:
            kind = COPY if media not in old and (copy is True or copy and media in copy) else MOVE
            wanted = [(media.path, stem + media.path.suffix.lower()), *_sidecars(media.path, stem, listings)]
            for source, file in wanted:
                same = str(source) == str(folder / file) if name else source == folder / file  # its capitals too, if the user says so
                if not same and all(m.source != source for m in moves[-8:]):
                    moves.append(Move(source, folder / file, kind))
    return moves


def day_in_name(shot: list[Media], before: date | None, start: date | None, end: date | None, part: bool) -> date | None:
    """The day that goes in the name of a shot's files, for an event with those dates, or a subfolder of one."""
    when = next((m.usable_date for m in shot if m.usable_date), None)
    if start and end is None:  # only its first day goes in the names. Up to 5 in the morning is still that day
        if not part or when is None or start in (when.date(), (when - timedelta(hours=5)).date()):
            return start
    # one without a date gets that of the one before it, so that sorting by name keeps the order
    return when.date() if when else before or start


def before_renaming(folder: Path, moves: list[Move]) -> list[Move]:
    """The moves plan_event() makes for a folder's new path, which fits its names to that, but in the one it has now."""
    made = [Move(move.source, folder / move.target.name, move.kind) for move in moves]
    return [move for move in made if str(move.source) != str(move.target)]


# ---------------------------------------------------------------- doing


def rename_new(source: Path, target: Path) -> None:
    """Rename, but never over something else. OSError with EXDEV when target is on another disk."""
    if exists(target) and not _only_its_capitals(source, target):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(target))
    if os.name != "nt" and not os.path.isdir(source):
        try:  # unlike rename, link refuses to replace a file that appeared in the meantime
            os.link(source, target)
        except OSError as exc:
            if exc.errno in (errno.EXDEV, errno.EEXIST):
                raise
        else:
            os.unlink(source)
            return
    os.rename(sys_path(source), sys_path(target))


def _only_its_capitals(source: Path, target: Path) -> bool:
    """Whether target is the same folder, on a disk that doesn't tell capitals apart."""
    return path_key(source) == path_key(target) and os.path.isdir(sys_path(source)) and os.path.samefile(sys_path(source), sys_path(target))


def remove(path: Path) -> None:
    try:
        os.unlink(sys_path(path))
    except PermissionError:  # read-only, as on some cards
        os.chmod(sys_path(path), stat.S_IWRITE | stat.S_IREAD)
        os.unlink(sys_path(path))


def copy_checked(source: Path, target: Path, stop: Stop = never) -> None:
    """Copy source to target, and compare what was written with it."""
    if exists(target):
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(target))
    part = target.with_name(f"{PART_PREFIX}{uuid.uuid4().hex[:12]}")
    digest = hashlib.sha256()
    try:
        with open(sys_path(source), "rb") as reader, open(sys_path(part), "xb") as writer:
            while chunk := reader.read(CHUNK):
                if stop():
                    raise Stopped
                digest.update(chunk)
                writer.write(chunk)
            writer.flush()
            os.fsync(writer.fileno())
        if full_hash(part, stop) != digest.hexdigest():
            raise OSError(errno.EIO, "The copy doesn't match the original")
        shutil.copystat(sys_path(source), sys_path(part))
        rename_new(part, target)
    except BaseException:
        if exists(part):
            remove(part)
        raise


def transfer(source: Path, target: Path, kind: str, stop: Stop = never) -> None:
    if kind == COPY:
        copy_checked(source, target, stop)
        return
    try:
        rename_new(source, target)
    except OSError as exc:
        if exc.errno != errno.EXDEV or kind == FOLDER:
            raise
        copy_checked(source, target, stop)
        remove(source)


def in_steps(moves: list[Move]) -> list[Move]:
    """moves in an order where each target is free by the time it's needed, through temporary names if it must.

    A file that's copied as well is moved after its copies are made.
    """
    files = [m for m in moves if m.kind != FOLDER]
    steps: list[Move] = []
    holders = {path_key(m.source): m for m in files if m.kind != COPY}
    copies = Counter(path_key(m.source) for m in files if m.kind == COPY)  # still to be made
    after_copies: dict[str, Move] = {}
    waiting_for: dict[str, list[Move]] = {}
    ready: list[Move] = []
    for move in files:
        if path_key(move.target) in holders:
            waiting_for.setdefault(path_key(move.target), []).append(move)
        else:
            ready.append(move)
    ready.reverse()
    left = {id(m): m for m in files}

    def run() -> None:
        while ready:
            move = ready.pop()
            source = path_key(move.source)
            if id(move) not in left:
                continue
            if move.kind != COPY and copies[source]:
                after_copies[source] = move
                continue
            del left[id(move)]
            steps.append(move)
            if move.kind != COPY:
                ready.extend(waiting_for.pop(source, []))
                continue
            copies[source] -= 1
            if not copies[source] and source in after_copies:
                ready.append(after_copies.pop(source))

    run()
    while left:  # only circles are left, such as two files that swap names
        move = min((m for m in left.values() if m.kind != COPY), key=lambda m: copies[path_key(m.source)] > 0)
        del left[id(move)]
        swap = move.source.with_name(f"{SWAP_PREFIX}{uuid.uuid4().hex[:12]}")
        steps.append(Move(move.source, swap))
        final = Move(swap, move.target, move.kind)
        ready.extend(waiting_for.pop(path_key(move.source), []))
        if final_waits := path_key(move.target) in {path_key(m.source) for m in left.values() if m.kind != COPY}:
            waiting_for.setdefault(path_key(move.target), []).append(final)
            left[id(final)] = final
        if not final_waits:
            left[id(final)] = final
            ready.insert(0, final)
        run()
    return steps + [m for m in moves if m.kind == FOLDER]


@dataclass
class Outcome:
    """How a batch went."""

    done: int = 0
    failed: list[tuple[Path, str]] = field(default_factory=list)
    reached: set[Path] = field(default_factory=set)  # the targets that have their file now
    stopped: bool = False
    batch: Batch | None = None


@dataclass
class Batch:
    """One batch in the history."""

    file: Path
    when: datetime
    label: str
    steps: list[tuple[str, str, str]]  # (kind, from, to)
    made: list[str]  # folders it made
    finished: bool
    undone: datetime | None
    undo_failed: int = 0

    @property
    def files(self) -> int:
        return sum(kind != FOLDER and not to.rsplit("/", 1)[-1].startswith(SWAP_PREFIX) for kind, _, to in self.steps)


class History:
    """The batches done in an archive, in its .ordino/history folder: one file each, a line for each step."""

    def __init__(self, archive: Archive) -> None:
        self.archive = archive
        self.folder = archive.data_folder / "history"

    def batches(self) -> list[Batch]:
        """The newest first."""
        found = []
        for file in sorted(self.folder.glob("*.jsonl"), reverse=True) if self.folder.is_dir() else []:
            if batch := self.read(file):
                found.append(batch)
        return found

    @staticmethod
    def read(file: Path) -> Batch | None:
        batch = None
        try:
            lines = file.read_text(encoding="utf-8").splitlines()
        except OSError:
            return None
        for line in lines:
            try:
                entry = json.loads(line)
            except ValueError:
                continue  # the last line, cut short by a power cut
            if "label" in entry:
                batch = Batch(file, datetime.fromisoformat(entry["when"]), entry["label"], [], [], False, None)
            elif batch is None:
                return None
            elif "made" in entry:
                batch.made.append(entry["made"])
            elif "kind" in entry:
                batch.steps.append((entry["kind"], entry["from"], entry["to"]))
            elif "not_made" in entry and batch.steps:
                batch.steps.pop()  # what's at its target is something else
            elif "finished" in entry:
                batch.finished = True
            elif "undone" in entry:
                batch.undone = datetime.fromisoformat(entry["undone"])
                batch.undo_failed = entry.get("failed", 0)
        return batch

    def next_to_undo(self) -> Batch | None:
        """Only the last batch can be undone, as later ones may have moved its files on."""
        return next((b for b in self.batches() if b.undone is None and b.steps), None)

    # ---- doing a plan

    def apply(self, plan: Plan, progress: Callable[[int, int], None] | None = None, stop: Stop = never) -> Outcome:
        """Do the plan. A file that fails is reported and left where it was, and the rest go on."""
        outcome = Outcome()
        relative = self.archive.relative
        self.folder.mkdir(parents=True, exist_ok=True)
        _hide(self.archive.data_folder)
        now = datetime.now()
        file = self.folder / f"{now:%Y%m%d-%H%M%S-%f}-{uuid.uuid4().hex[:4]}.jsonl"
        steps = in_steps(plan.moves)
        emptied: set[Path] = set()
        cleaned: list[Path] = []
        swapped: dict[Path, Path] = {}
        staying: set[Path] = set()  # files that couldn't be copied somewhere, so they aren't moved either
        with open(file, "x", encoding="utf-8", newline="\n") as log:

            def write(**entry: object) -> None:
                log.write(json.dumps(entry, ensure_ascii=False) + "\n")
                log.flush()

            write(label=plan.label, when=now.isoformat(timespec="seconds"), app=APP_VERSION)
            os.fsync(log.fileno())

            def make_folder(folder: Path) -> None:
                missing = []
                while not folder.exists():
                    missing.append(folder)
                    folder = folder.parent
                for path in reversed(missing):
                    write(made=relative(path))
                    os.mkdir(sys_path(path))

            folders_started = False
            for number, move in enumerate(steps):
                if stop() and not swapped:  # never stop with a file under a temporary name
                    outcome.stopped = True
                    break
                if move.kind == FOLDER and not folders_started:
                    folders_started = True
                    cleaned += self.clean_up(emptied)
                if move.kind == FOLDER and any(move.source == c or c in move.source.parents for c in cleaned):
                    continue
                if move.kind == MOVE and move.source in staying:
                    continue
                try:
                    make_folder(move.target.parent)
                    write(kind=move.kind, **{"from": relative(move.source), "to": relative(move.target)})
                    transfer(move.source, move.target, move.kind, stop if not swapped else never)
                except Stopped:
                    outcome.stopped = True
                    break
                except OSError as exc:
                    outcome.failed.append((swapped.get(move.source, move.source), exc.strerror or str(exc)))
                    if move.kind == COPY:
                        staying.add(move.source)
                        write(not_made=True)
                    if original := swapped.pop(move.source, None):
                        try:
                            rename_new(move.source, original)
                        except OSError:
                            outcome.failed.append((move.source, f"→ {original.name}"))
                    continue
                if move.target.name.startswith(SWAP_PREFIX):
                    swapped[move.target] = move.source
                else:
                    swapped.pop(move.source, None)
                    outcome.reached.add(move.target)
                    outcome.done += 1
                if move.kind == MOVE:
                    emptied.add(move.source.parent)
                if progress:
                    progress(number + 1, len(steps))
            self.clean_up(emptied)
            if not outcome.stopped:
                write(finished=True)
            os.fsync(log.fileno())
        self.remember_dates(plan)
        outcome.batch = self.read(file)
        return outcome

    def remember_dates(self, plan: Plan) -> None:
        targets = {move.source: move.target for move in plan.moves}
        corrected = {}
        for media in plan.corrected:
            for path in (*plan.places(targets.get(media.path, media.path)), media.path):
                try:
                    if media.fixed:
                        corrected[f"{media.size}-{quick_hash(path, media.size)}"] = media.fixed
                    break
                except OSError:
                    continue
        self.archive.corrections.remember(corrected)

    def clean_up(self, folders: set[Path], keep: Container[Path] = ()) -> list[Path]:
        """Remove those of these event folders of the archive that are empty now. Undoing a batch makes them again."""
        gone = []
        for folder in sorted(folders, key=lambda p: len(p.parts), reverse=True):
            while folder not in keep and folder.is_relative_to(self.archive.root) and len(folder.relative_to(self.archive.root).parts) >= 3:
                try:
                    os.rmdir(sys_path(folder))  # only ever an empty one
                except OSError:
                    break
                gone.append(folder)
                folder = folder.parent
        return gone

    # ---- undoing

    def undo(self, batch: Batch, progress: Callable[[int, int], None] | None = None) -> Outcome:
        """Put everything back where it was, in the reverse order. Can be run again if some of it failed."""
        outcome = Outcome(batch=batch)
        for number, (kind, source_text, target_text) in enumerate(reversed(batch.steps)):
            source, target = self.archive.absolute(source_text), self.archive.absolute(target_text)
            try:
                if self._undo_step(kind, source, target):
                    outcome.done += 1
            except OSError as exc:
                outcome.failed.append((target, exc.strerror or str(exc)))
            if progress:
                progress(number + 1, len(batch.steps))
        for made in reversed(batch.made):
            try:
                os.rmdir(sys_path(self.archive.absolute(made)))
            except OSError:
                pass  # something else is in it now
        with open(batch.file, "a", encoding="utf-8", newline="\n") as log:
            entry = {"undone": datetime.now().isoformat(timespec="seconds"), "failed": len(outcome.failed)}
            log.write(json.dumps(entry) + "\n")
        return outcome

    @staticmethod
    def _undo_step(kind: str, source: Path, target: Path) -> bool:
        here, there = exists(target), exists(source)
        if not here:
            if there:
                return False  # it was never done, or it's undone already
            raise FileNotFoundError(errno.ENOENT, os.strerror(errno.ENOENT), str(target))
        if there and kind != FOLDER:  # a copy, or a move that couldn't remove the original
            if os.path.samefile(sys_path(source), sys_path(target)):
                if source.name != target.name:  # only its capitals changed
                    os.rename(sys_path(target), sys_path(source))
                return True
            if full_hash(source) != full_hash(target):
                raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), str(source))
            remove(target)
            return True
        # The original of a copy may have gone to another archive since. This one takes its place again: undoing
        # that one too then finds them the same, and leaves one. So they can be undone in any order.
        os.makedirs(sys_path(source.parent), exist_ok=True)
        transfer(target, source, FOLDER if kind == FOLDER else MOVE)
        return True


def _hide(folder: Path) -> None:
    if os.name == "nt":
        import ctypes

        try:
            ctypes.windll.kernel32.SetFileAttributesW(str(folder), 0x2)
        except (AttributeError, OSError):
            pass
