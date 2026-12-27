"""Find files that are exactly the same, whatever they're called."""

from __future__ import annotations

import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable

from . import names
from .dates import Media, is_media, sys_path
from .library import Archive, list_dir

CHUNK = 1024 * 1024
ENDS = 64 * 1024
Stop = Callable[[], bool]


def never() -> bool:
    return False


class Stopped(Exception):
    """The user cancelled."""


def quick_hash(path: Path, size: int) -> str:
    """A hash of the start and end, which rules out nearly every file that only has the same size."""
    with open(sys_path(path), "rb") as file:
        data = file.read(ENDS)
        if size > ENDS:
            file.seek(max(ENDS, size - ENDS))
            data += file.read(ENDS)
    return hashlib.sha256(data).hexdigest()[:32]


def full_hash(path: Path, stop: Stop = never) -> str:
    digest = hashlib.sha256()
    with open(sys_path(path), "rb") as file:
        while chunk := file.read(CHUNK):
            if stop():
                raise Stopped
            digest.update(chunk)
    return digest.hexdigest()


def files_by_size(folder: Path, stop: Stop = never) -> dict[int, list[Path]]:
    """Every photo and video under folder, by size. Reads only the folders, not the files."""
    found: dict[int, list[Path]] = {}
    pending = [folder]
    while pending:
        if stop():
            raise Stopped
        here = pending.pop()
        folders, files = list_dir(here)
        pending += [here / name for name in folders]
        for name in files:
            if is_media(name):
                try:
                    size = os.stat(sys_path(here / name)).st_size
                except OSError:
                    continue
                if size:
                    found.setdefault(size, []).append(here / name)
    return found


def same_files(sets: Iterable[tuple[int, list[Path]]], stop: Stop = never) -> list[list[Path]]:
    """The groups of identical files among sets of files that have the same size."""

    def hashed(paths: list[Path], hasher) -> list[list[Path]]:
        def one(path: Path) -> str | None:
            if stop():
                return None
            try:
                return hasher(path)
            except (OSError, Stopped):
                return None

        by_hash: dict[str, list[Path]] = {}
        for path, value in zip(paths, pool.map(one, paths)):
            if value:
                by_hash.setdefault(value, []).append(path)
        return [group for group in by_hash.values() if len(group) > 1]

    result = []
    with ThreadPoolExecutor(4) as pool:
        for size, paths in sets:
            if stop():
                raise Stopped
            if len(paths) < 2:
                continue
            for group in hashed(paths, lambda p, size=size: quick_hash(p, size)):
                result += hashed(group, lambda p: full_hash(p, stop)) if size > 2 * ENDS else [group]
    if stop():
        raise Stopped
    return result


def mark_duplicates(items: list[Media], *archives: Archive, stop: Stop = never) -> int:
    """Point each new file that's already in one of the archives, or twice among the new ones, at the other copy."""
    with ThreadPoolExecutor(4) as pool:
        there = list(pool.map(lambda archive: files_by_size(archive.root, stop), archives))
    new = {media.path: media for media in items}
    sets: dict[int, list[Path]] = {}
    for media in items:
        media.duplicate_of = None
        if media.size:
            sets.setdefault(media.size, []).append(media.path)
    for size, paths in sets.items():
        paths += [p for found in there for p in found.get(size, []) if p not in new]
    count = 0
    for group in same_files(sets.items(), stop):
        kept = [p for p in group if p not in new]
        fresh = sorted((p for p in group if p in new and not new[p].keep_anyway), key=keep_first)
        wanted = [p for p in group if p in new and new[p].keep_anyway]
        if not fresh:
            continue
        original = kept[0] if kept else wanted[0] if wanted else fresh.pop(0)
        for path in fresh:
            new[path].duplicate_of = original
            count += 1
    return count


def keep_first(path: Path):
    """Sorts the copy to keep first: not one marked as a copy, and rather in an event than in general topics."""
    copies = sum(names.looks_like_a_copy(part) for part in path.parts)
    general = any(names.loose_key(part).startswith(("γενικα", "general")) for part in path.parts)
    return (copies, general, len(path.parts), len(str(path)), str(path))


@dataclass(frozen=True)
class DuplicateSet:
    keep: Path
    extra: list[Path]
    size: int


def find_in_archive(archive: Archive, within: Path | None = None, stop: Stop = never) -> list[DuplicateSet]:
    """Identical files in the archive, with at least one of them under within."""
    sets = files_by_size(archive.root, stop)
    wanted = {
        size: paths
        for size, paths in sets.items()
        if len(paths) > 1 and (within is None or any(p.is_relative_to(within) for p in paths))
    }
    found = []
    for group in same_files(wanted.items(), stop):
        if within is not None and not any(p.is_relative_to(within) for p in group):
            continue
        keep, *extra = sorted(group, key=keep_first)
        found.append(DuplicateSet(keep, extra, os.stat(sys_path(keep)).st_size))
    return found
