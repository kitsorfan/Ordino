"""When a photo or video was taken: from the camera, else from its file's name. The file's own date
is kept as a hint, but is never taken for the truth: copying and editing change it."""

from __future__ import annotations

import os
import re
import struct
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import names

PHOTO_TYPES = {
    ".jpg", ".jpeg", ".jpe", ".png", ".heic", ".heif", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".avif",
    ".cr2", ".cr3", ".nef", ".arw", ".dng", ".orf", ".rw2", ".raf", ".pef",
}  # fmt: skip
VIDEO_TYPES = {
    ".mp4", ".m4v", ".mov", ".avi", ".mpg", ".mpeg", ".mod", ".tod", ".mts", ".m2ts", ".3gp", ".3g2", ".wmv",
    ".asf", ".mkv", ".webm", ".flv", ".vob", ".dv",
}  # fmt: skip
MEDIA_TYPES = PHOTO_TYPES | VIDEO_TYPES
SIDECAR_TYPES = {".xmp", ".aae", ".thm"}  # edits and thumbnails that belong to a photo or video

CAMERA, FILENAME, MANUAL, NONE = "camera", "filename", "manual", "none"

# Why a date looks wrong
NO_DATE, FUTURE, TOO_OLD, RESET = "no_date", "future", "too_old", "reset"
CONFLICT, EARLIER_FILE, ODD = "conflict", "earlier_file", "odd"
UNLIKELY = {NO_DATE, FUTURE, TOO_OLD, RESET}  # don't put these in an event without asking


@dataclass(eq=False)
class Media:
    """One photo or video, and what's known about when it was taken."""

    path: Path
    size: int
    modified: datetime
    read_date: datetime | None = None  # what the camera or the name says
    source: str = NONE
    camera: str = ""
    name_date: datetime | None = None
    fixed: datetime | None = None  # what the user says
    doubts: set[str] = field(default_factory=set)
    duplicate_of: Path | None = None
    event_folder: Path | None = None  # the subfolder it came in, if that's an event: see grouping.event_folder
    keep_anyway: bool = False  # the user wants it sorted, duplicate or not
    opened: bool = False  # it's in the archive already, in an event that was opened to be changed
    called: str | None = None  # the name the user gives its file, or "" for one with a number. None: it's up to the app

    @property
    def taken(self) -> datetime | None:
        return self.fixed or self.read_date

    @property
    def given_name(self) -> str:
        """The name its file has from the user, before or now, that it takes along wherever it goes."""
        if self.called is not None:
            return self.called
        return self.path.stem if self.opened and names.looks_given(self.path.stem) else ""

    @property
    def is_video(self) -> bool:
        return self.path.suffix.lower() in VIDEO_TYPES

    @property
    def doubtful(self) -> bool:
        return self.fixed is None and bool(self.doubts)

    @property
    def usable_date(self) -> datetime | None:
        """taken, unless it can't be right."""
        return None if self.fixed is None and self.doubts & UNLIKELY else self.taken


def sys_path(path: str | os.PathLike[str]) -> str:
    """path, in the form Windows needs when it's over 259 characters."""
    text = os.fspath(path)
    if os.name == "nt" and len(text) > 240 and not text.startswith("\\\\?\\"):
        text = os.path.abspath(text)
        return "\\\\?\\UNC\\" + text[2:] if text.startswith("\\\\") else "\\\\?\\" + text
    return text


def is_media(name: str | Path) -> bool:
    name = os.fspath(name)
    return os.path.splitext(name)[1].lower() in MEDIA_TYPES and not os.path.basename(name).startswith("._")


def _enable_heic() -> bool:
    try:
        import pi_heif

        pi_heif.register_heif_opener()
        return True
    except ImportError:
        return False


HEIC = _enable_heic()


# ---------------------------------------------------------------- the camera's date


def _exif_datetime(value: object) -> datetime | None:
    match = re.match(r"(\d{4})[:\-/](\d\d)[:\-/](\d\d)[ T](\d\d):(\d\d):(\d\d)", str(value).strip("\x00 "))
    if not match:
        return None
    try:
        return datetime(*map(int, match.groups()))  # type: ignore[arg-type]
    except ValueError:
        return None


def read_photo(path: Path) -> tuple[datetime | None, str]:
    """(when, camera) from a photo's EXIF."""
    from PIL import Image

    with Image.open(sys_path(path)) as image:
        exif = image.getexif()
        details = exif.get_ifd(0x8769)
        when = _exif_datetime(details.get(0x9003, "")) or _exif_datetime(details.get(0x9004, ""))
        camera = str(exif.get(0x0110) or "").split("\x00")[0].strip()
        fraction = str(details.get(0x9291) or "").strip("\x00 ")
        if when and fraction.isdigit():  # keeps a burst in order
            when = when.replace(microsecond=int(fraction[:6].ljust(6, "0")))
        return when, camera


def _boxes(file, start: int, end: int):
    """(type, start of contents, end) of each MP4 box between start and end."""
    at = start
    while at + 8 <= end:
        file.seek(at)
        header = file.read(16)
        if len(header) < 8:
            return
        size, kind = struct.unpack(">I4s", header[:8])
        body = at + 8
        if size == 1 and len(header) == 16:
            size, body = struct.unpack(">Q", header[8:])[0], at + 16
        elif size == 0:
            size = end - at
        if size < body - at:
            return
        yield kind, body, min(at + size, end)
        at += size


def read_mp4(path: Path, modified: datetime) -> datetime | None:
    """When an MP4, MOV or 3GP was recorded, in local time."""
    with open(sys_path(path), "rb") as file:
        length = os.fstat(file.fileno()).st_size
        for kind, body, end in _boxes(file, 0, length):
            if kind != b"moov":
                continue
            file.seek(body)
            moov = file.read(min(end - body, 16 * 1024 * 1024))
            # iPhones also keep the local time, with its time zone
            if b"com.apple.quicktime.creationdate" in moov:
                if match := re.search(rb"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)[+-]\d\d:?\d\d", moov):
                    return datetime.fromisoformat(match[1].decode())
            at = moov.find(b"mvhd")
            if at < 0 or len(moov) < at + 24:
                return None
            wide = moov[at + 4] == 1
            seconds = struct.unpack(">Q", moov[at + 8 : at + 16])[0] if wide else struct.unpack(">I", moov[at + 8 : at + 12])[0]
            if not seconds:
                return None
            try:
                clock = datetime(1904, 1, 1) + timedelta(seconds=seconds)
                if clock.year < 1990:  # some old phones count from 1970
                    clock = datetime(1970, 1, 1) + timedelta(seconds=seconds)
                local = clock.replace(tzinfo=timezone.utc).astimezone().replace(tzinfo=None)
            except (OverflowError, OSError, ValueError):
                return None
            # It should be in UTC, but many cameras write their own time: the file's date tells which.
            if abs(modified - clock) < timedelta(minutes=20) and abs(modified - local) > timedelta(minutes=40):
                return clock
            return local
    return None


def read_avi(path: Path) -> datetime | None:
    with open(sys_path(path), "rb") as file:
        head = file.read(128 * 1024)
    at = head.find(b"IDIT")
    if at < 0:
        return None
    text = head[at + 8 : at + 40].split(b"\x00")[0].decode("ascii", "replace").strip()
    if when := _exif_datetime(text):
        return when
    match = re.match(r"\w{3} (\w{3}) +(\d+) (\d\d):(\d\d):(\d\d) (\d{4})", text)  # MON JUN 05 10:11:12 2011
    months = "jan feb mar apr may jun jul aug sep oct nov dec".split()
    if match and match[1].lower() in months:
        try:
            return datetime(
                int(match[6]), months.index(match[1].lower()) + 1, int(match[2]), int(match[3]), int(match[4]), int(match[5])
            )
        except ValueError:
            return None
    return None


# ---------------------------------------------------------------- the name's date

_NAME_TIME = re.compile(
    r"(?<!\d)(19[89]\d|20\d\d)([-_.]?)(0[1-9]|1[0-2])\2(0[1-9]|[12]\d|3[01])"
    r"(?:(?:[-_ T.]|\s+at\s+|_?WA)?([01]\d|2[0-3])[-_.:h]?([0-5]\d)[-_.:m]?([0-5]\d))?(?!\d{1,2}(?!\d))"
)
_LUMIA_TIME = re.compile(r"^P([5-9])(\d\d)(\d\d)-(\d\d)(\d\d)(\d\d)")  # P70614-101112: 2017-06-14


def name_datetime(name: str) -> datetime | None:
    """The date in names such as IMG_20260115_101112.jpg, VID20200705101112.mp4 or IMG-20230501-WA0007.jpg."""
    if match := _NAME_TIME.search(name):
        year, _, month, day, hour, minute, second = match.groups()
        try:
            return datetime(int(year), int(month), int(day), int(hour or 0), int(minute or 0), int(second or 0))
        except ValueError:
            return None
    if match := _LUMIA_TIME.match(name):
        digit, *rest = map(int, match.groups())
        try:
            return datetime(2010 + digit, *rest)  # type: ignore[arg-type]
        except ValueError:
            return None
    return None


# ---------------------------------------------------------------- reading one file, and doubting it


def read_media(path: Path, now: datetime | None = None) -> Media:
    """What's known about the file. OSError if it isn't there; a damaged one simply has no date."""
    stat = os.stat(sys_path(path))
    media = Media(path, stat.st_size, datetime.fromtimestamp(max(stat.st_mtime, 0)))
    suffix = path.suffix.lower()
    camera_date = None
    try:
        if suffix in PHOTO_TYPES:
            camera_date, media.camera = read_photo(path)
        elif suffix in (".mp4", ".mov", ".m4v", ".3gp", ".3g2"):
            camera_date = read_mp4(path, media.modified)
        elif suffix == ".avi":
            camera_date = read_avi(path)
    except Exception:  # Pillow raises many kinds for damaged files, and none of them matter here
        camera_date = None
    media.name_date = name_datetime(path.name)
    has_time = media.name_date is not None and media.name_date.time() != datetime.min.time()
    if media.is_video and media.name_date and has_time:  # in local time, which a video's own may not be
        media.read_date, media.source = media.name_date, FILENAME
    elif camera_date:
        media.read_date, media.source = camera_date, CAMERA
    elif media.name_date:
        media.read_date, media.source = media.name_date, FILENAME
    doubt(media, now or datetime.now())
    return media


def doubt(media: Media, now: datetime) -> None:
    """Note what looks wrong with the date of one file, by itself."""
    media.doubts.clear()
    when = media.read_date
    if when is None:
        media.doubts.add(NO_DATE)
        return
    if when > now + timedelta(days=1):
        media.doubts.add(FUTURE)
    if when.year < 1995:
        media.doubts.add(TOO_OLD)
    if media.source == CAMERA:
        if media.name_date and abs((when.date() - media.name_date.date()).days) > 1:
            media.doubts.add(CONFLICT)
        if media.modified < when - timedelta(days=2):  # a file can't be older than its photo
            media.doubts.add(EARLIER_FILE)


def doubt_together(items: list[Media]) -> None:
    """Note the dates that only look wrong among the others: a camera whose clock started again on 1 January."""
    days = {media.read_date.date() for media in items if media.read_date}
    by_camera: dict[str, list[Media]] = {}
    for media in items:
        if media.source == CAMERA:
            by_camera.setdefault(media.camera, []).append(media)
    for group in by_camera.values():
        suspects = [m for m in group if m.read_date and (m.read_date.month, m.read_date.day) == (1, 1)]
        for media in suspects:
            assert media.read_date is not None
            eve = media.read_date.date() - timedelta(days=1)
            if eve not in days and media.modified.date() != media.read_date.date():
                media.doubts.add(RESET)


    usual = usual_day(items)
    if usual is not None:
        dated = [m for m in items if m.read_date]
        near = sum(abs((m.read_date.date() - usual).days) <= 60 for m in dated if m.read_date)
        for media in dated if near >= 0.7 * len(dated) else []:
            if media.read_date and media.source == CAMERA and abs((media.read_date.date() - usual).days) > 300:
                media.doubts.add(ODD)


def usual_day(items: list[Media]):
    """The day most of the files were taken, going by the dates that look right."""
    days = Counter(m.usable_date.date() for m in items if m.usable_date)
    return days.most_common(1)[0][0] if days else None
