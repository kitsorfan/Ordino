"""How the archive's folders and files are named, and how to read the names people gave them by hand.

    2026/12-Δεκέμβριος/2026-12-10-Γενέθλια Οδυσσέα/2026-12-10_Γενέθλια_Οδυσσέα_001.jpg

An event over several days has a range: 2026-12-27_30-Name, 2026-07-30_08-03-Name or
2026-12-30_2027-01-02-Name.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, timedelta

MONTHS = {
    "el": (
        "Ιανουάριος", "Φεβρουάριος", "Μάρτιος", "Απρίλιος", "Μάιος", "Ιούνιος",
        "Ιούλιος", "Αύγουστος", "Σεπτέμβριος", "Οκτώβριος", "Νοέμβριος", "Δεκέμβριος",
    ),
    "en": (
        "January", "February", "March", "April", "May", "June",
        "July", "August", "September", "October", "November", "December",
    ),
}  # fmt: skip
GENERAL = {"el": "Γενικά Θέματα", "en": "General"}

MAX_FOLDER_BYTES = 240  # Linux allows 255 bytes in a name, and a Greek letter takes two
MAX_FILE_BYTES = 180  # leaves room for a number, an extension and temporary endings
MAX_FILE_TITLE = 60  # characters of the event's name in each file's name
MAX_PATH = 255  # Windows programs that don't know about long paths stop at 259


# ---------------------------------------------------------------- cleaning


def clean(name: str) -> str:
    """name without anything Windows or Linux won't have in a folder's name."""
    name = unicodedata.normalize("NFC", name)
    name = re.sub(r"[/\\|]", "-", name)
    name = name.replace('"', "'").replace(":", ".")
    name = re.sub(r"[<>?*\x00-\x1f]", "", name)
    name = re.sub(r"\s+", " ", name).strip(" .-_")
    if re.fullmatch(r"(?i)(con|prn|aux|nul|com\d|lpt\d)", name.split(".")[0]):
        name = f"{name}_"
    return name


def cut(text: str, limit: int) -> str:
    """text in at most limit characters, ending at a word where it can."""
    if len(text) <= limit:
        return text
    head = text[: limit + 1]
    at = max(head.rfind(" "), head.rfind("_"))
    return head[: at if at >= limit // 2 else limit].rstrip(" _-.,(")


def cut_bytes(text: str, limit: int) -> str:
    while len(text.encode("utf-8")) > limit:
        text = text[:-1]
    return text.rstrip(" _-.,(")


def key(text: str) -> str:
    """The same for names that a disk, or a person, would take for one another."""
    return unicodedata.normalize("NFC", text).casefold()


def loose_key(text: str) -> str:
    """key without accents, for searching."""
    decomposed = unicodedata.normalize("NFD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c)).replace("ς", "σ")


def has_words(name: str, text: str) -> bool:
    """Whether every word of text, or the start or a part of one, is in name."""
    there = loose_key(name)
    return all(word in there for word in loose_key(text).split())


# ---------------------------------------------------------------- making names


def date_part(start: date, end: date | None = None) -> str:
    if end is None or end <= start:
        return start.isoformat()
    if end.year != start.year:
        return f"{start.isoformat()}_{end.isoformat()}"
    if end.month != start.month:
        return f"{start.isoformat()}_{end:%m-%d}"
    return f"{start.isoformat()}_{end:%d}"


def event_folder(title: str, start: date, end: date | None = None) -> str:
    return cut_bytes(f"{date_part(start, end)}-{clean(title)}", MAX_FOLDER_BYTES)


def file_title(title: str, limit: int = MAX_FILE_TITLE) -> str:
    """The event's name as it goes in its files' names: Γενέθλια_Οδυσσέα."""
    return cut_bytes(re.sub(r"[ _]+", "_", cut(clean(title), limit)), MAX_FILE_BYTES - 30).strip("_")


def file_stem(title: str, day: date | None, number: int, digits: int = 3, limit: int = MAX_FILE_TITLE) -> str:
    parts = [day.isoformat()] if day else []
    if short := file_title(title, limit):
        parts.append(short)
    return "_".join([*parts, f"{number:0{digits}d}"])


def digits_for(count: int) -> int:
    return max(3, len(str(count)))


def title_limit(folder_length: int, digits: int = 3) -> int:
    """How much of the event's name fits in a file's name, for a folder with a path that long."""
    room = MAX_PATH - folder_length - len("/2026-12-10_") - len("_") - digits - len(".jpeg")
    return max(8, min(MAX_FILE_TITLE, room))


NUMBERED = re.compile(r"(?:(\d{4}-\d\d-\d\d)_)?(.+)_(\d{3,})$")


def file_parts(stem: str, title: str) -> tuple[str | None, int, int] | None:
    """(day, number, its digits) in a file's name, if it's one this app would give a file of the event."""
    match = NUMBERED.match(unicodedata.normalize("NFC", stem))
    if not match:
        return None
    ours, theirs = key(file_title(title)), key(match[2])
    if theirs == ours or (len(theirs) >= 8 and ours.startswith(theirs)):  # cut shorter, in a long path
        return match[1], int(match[3]), len(match[3])
    return None


def file_number(stem: str, title: str) -> int | None:
    parts = file_parts(stem, title)
    return parts[1] if parts else None


# IMG_1234, DSC01234, P1010001, 20260115_101112_HDR, Image (3), WhatsApp Image 2026-01-15 at 10.11.12
_FROM_A_CAMERA = re.compile(
    r"(?:[A-Z]{0,5}[-_]?|(?i:(?:whatsapp )?(?:image|video)|img|photo|foto|vid|dsc|mov|pic|screenshot)[-_ (]*)\d"
    r"(?:[\d\-_ ().~]|[A-Za-z]{1,2}(?![A-Za-z])|(?i:hdr|burst|cover|edited|copy|pano|portrait))*"
)


def looks_given(stem: str) -> bool:
    """Whether a person gave the file this name, and not this app or a camera."""
    return not NUMBERED.match(unicodedata.normalize("NFC", stem)) and not _FROM_A_CAMERA.fullmatch(stem)


def given_name(text: str, suffix: str = "") -> str:
    """What a user typed to call a file, as it can be: without the extension, if that's there too."""
    text = text.strip()
    if suffix and key(text).endswith(key(suffix)):
        text = text[: -len(suffix)]
    return cut_bytes(clean(text), MAX_FILE_BYTES)


def part_name(text: str) -> str:
    """What a user typed to call a subfolder of an event. With a / it's one inside another."""
    return "/".join(filter(None, (cut_bytes(clean(name), MAX_FOLDER_BYTES) for name in re.split(r"[/\\]", text))))


def month_folder(month: int, language: str = "el") -> str:
    return f"{month}-{MONTHS[language][month - 1]}"


def month_of_folder(name: str) -> int | None:
    """12 for "12-Δεκέμβριος", however it's spelled."""
    match = re.match(r"0?(\d{1,2})\s*[-_. ]\s*([^\W\d_]+)$", unicodedata.normalize("NFC", name.strip()))
    if match and 1 <= int(match[1]) <= 12 and _month_word(match[2]) == int(match[1]):
        return int(match[1])
    return None


# ---------------------------------------------------------------- reading names

_MONTH_STEMS = (
    ("ιαν", "jan"), ("φεβ", "feb"), ("μαρ", "mar"), ("απρ", "apr"), ("μαι", "μαη", "may"), ("ιουν", "jun"),
    ("ιουλ", "jul"), ("αυγ", "aug"), ("σεπ", "sep"), ("οκτ", "oct"), ("νοε", "nov"), ("δεκ", "dec"),
)  # fmt: skip


def _month_word(word: str) -> int | None:
    folded = loose_key(word).replace("ϊ", "ι")
    if len(folded) < 3:
        return None
    for number, stems in enumerate(_MONTH_STEMS, 1):
        if folded.startswith(stems):
            return number
    return None


_WEEKDAYS = r"(?:Μεγάλη\s+|Μ\.\s*)?(?:Δευτέρα|Τρίτη|Τετάρτη|Πέμπτη|Παρασκευή|Σάββατο|Σαββάτο|Κυριακή)"
_MONTH_NAMES = r"(?:Ιαν|Φεβ|Μ[αά]ρ|Απρ|Μ[αά][ιίϊΐη]|Ιο[υύ]ν|Ιο[υύ]λ|Α[υύ]γ|Σεπ|Οκτ|Νο[εέ]|Δεκ)[^\W\d_]*"
_JOIN = r"\s*(?:-|–|_|έως|εώς|ως|με|μέχρι)\s*"

_ISO = re.compile(r"(\d{4})-(\d\d)-(\d\d)(?:_(?:(\d{4})-(\d\d)-(\d\d)|(\d\d)-(\d\d)|(\d\d))(?=[- ]|$))?")
# At the start: 5-12, 16_18-7, 14_27, 4-10 ως 7-10, 8-2-2023
_LEAD_RANGE = re.compile(rf"(\d{{1,2}})-(\d{{1,2}}){_JOIN}(\d{{1,2}})-(\d{{1,2}})(?![\d-])")
_LEAD_DAYS = re.compile(r"(\d{1,2})_(\d{1,2})(?:-(\d{1,2}))?(?![\d-])")
_LEAD_FULL = re.compile(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})(?!\d)")
_LEAD_DAY = re.compile(r"(\d{1,2})-(\d{1,2})(?![\d-])")
# Anywhere: 13-15 Μαΐου 2011, 9 Φεβρουαρίου 2014, 9-5-2012
_TEXT_RANGE = re.compile(rf"(?<!\d)(\d{{1,2}}){_JOIN}(\d{{1,2}})\s+({_MONTH_NAMES})(?:\s+(\d{{4}}))?", re.I)
_TEXT_SPAN = re.compile(
    rf"(?<!\d)(\d{{1,2}})\s+({_MONTH_NAMES}){_JOIN}(?:{_WEEKDAYS}\s+)?(\d{{1,2}})\s+({_MONTH_NAMES})(?:\s+(\d{{4}}))?", re.I
)
_TEXT_DAY = re.compile(rf"(?<!\d)(?<!\d-)(\d{{1,2}})(ης|η|ή|ῃ)?\s+({_MONTH_NAMES})(?:\s+(\d{{4}}))?", re.I)
_TEXT_FULL = re.compile(r"(?<!\d)(?<!\d-)(\d{1,2})[-/.](\d{1,2})[-/.](\d{4}|\d{2})(?![\d-])")


@dataclass(frozen=True)
class ParsedName:
    title: str  # what's left without the date
    start: date | None
    end: date | None = None
    sure: bool = False  # the date is where a date belongs, and not part of what the event is called
    tidy: bool = False  # it's already named as this app names events


def _day(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _year(text: str | None, default: int | None) -> int | None:
    if not text:
        return default
    return int(text) if len(text) == 4 else 2000 + int(text)


def _tidy_title(text: str) -> str:
    """The title without a weekday in brackets next to where the date was, or stray dashes."""
    text = re.sub(rf"^\s*\(\s*{_WEEKDAYS}(?:\s*[-–]\s*{_WEEKDAYS})?\s*\)", "", text)
    text = re.sub(rf"\s*\(\s*{_WEEKDAYS}(?:\s*[-–]\s*{_WEEKDAYS})?\s*\)\s*$", "", text)
    text = re.sub(r"\(\s*\)", "", text)
    return clean(text)


def _without_ending(text: str, at: int, end: int) -> str:
    """text without the date at [at:end], if only the date and the words leading to it are there."""
    if re.fullmatch(rf"\s*(?:{_WEEKDAYS}\s*)?", text[:at]):
        at = 0
    if at == 0 and text[end:].strip(" )."):
        rest = _tidy_title(text[end:])
        return rest[:1].upper() + rest[1:]
    if text[end:].strip(" )."):
        return _tidy_title(text)  # it's in the middle: taking it out could leave nonsense
    head = text[:at].rstrip(" (")
    if re.search(r"(?i)καθαρά\s+δευτέρα$", head):
        return _tidy_title(head)
    head = re.sub(rf"[\s\-–(,_]*(?:(?:την|τη|το|στις|στη|στην)\s+)?(?:ημέρα\s+)?{_WEEKDAYS}$", "", head, flags=re.I)
    head = re.sub(r"[\s\-–(,]+(?:στις|στην|στη|την|τη|τις|από)$", "", head, flags=re.I)
    return _tidy_title(head) or _tidy_title(text)


def _led(text: str) -> str:
    """The title after a date at the start, without the month said again: 13_18-11 Νοεμβρίου Εκδρομή."""
    return _tidy_title(re.sub(rf"^\s*{_MONTH_NAMES}(?=\s+\S)", "", text)) or _tidy_title(text)


def month_first(folders: list[str]) -> bool:
    """Whether these names have the month before the day, as 10-31 does and 31-10 doesn't."""
    pairs = [(int(m[1]), int(m[2])) for m in map(_LEAD_DAY.match, folders) if m]
    american = sum(first <= 12 < second <= 31 for first, second in pairs)
    return american > sum(second <= 12 < first <= 31 for first, second in pairs)


def _lead_day(match: re.Match, text: str, year: int, month: int | None, months_first: bool) -> date | None:
    """The date of a name that starts with two numbers: 27-12, or 12-27 if that's what makes sense there."""
    if (word := re.match(rf"\s+({_MONTH_NAMES})", text[match.end() :], re.I)) and _month_word(word[1]) != int(match[2]):
        return None  # "1-6 Δεκεμβρίου" is from the 1st to the 6th
    usual, other = _day(year, int(match[2]), int(match[1])), _day(year, int(match[1]), int(match[2]))
    if usual and other and month and month in (usual.month, other.month):
        return usual if usual.month == month else other
    return (other or usual) if months_first else (usual or other)


def parse_event(name: str, year: int | None = None, month: int | None = None, months_first: bool = False) -> ParsedName:
    """The date and title in an event folder's name, for a folder that's in that year and month.

    months_first is for names that could be read both ways, such as 10-5: see month_first().
    """
    text = unicodedata.normalize("NFC", name).strip()

    if match := _ISO.match(text):
        start = _day(*map(int, match.group(1, 2, 3)))
        if start:
            end = None
            if match[4]:
                end = _day(*map(int, match.group(4, 5, 6)))
            elif match[7]:
                end = _day(start.year, int(match[7]), int(match[8]))
            elif match[9]:
                end = _day(start.year, start.month, int(match[9]))
            rest = text[match.end() :]
            end = end if end and end > start else None
            title = _tidy_title(rest)
            return ParsedName(title, start, end, True, bool(title) and event_folder(title, start, end) == text)

    if match := _LEAD_FULL.match(text):
        full_year = _year(match[3], None)
        if full_year and (start := _day(full_year, int(match[2]), int(match[1]))):
            return ParsedName(_led(text[match.end() :]), start, None, True)
    if year:
        if match := _LEAD_RANGE.match(text):
            start = _day(year, int(match[2]), int(match[1]))
            end = _day(year, int(match[4]), int(match[3]))
            if start and end and end < start:  # over New Year
                end = _day(year + 1, end.month, end.day)
            if start and end:
                return ParsedName(_led(text[match.end() :]), start, end if end > start else None, True)
        if match := _LEAD_DAYS.match(text):
            days_month = int(match[3]) if match[3] else month
            if days_month:
                start = _day(year, days_month, int(match[1]))
                end = _day(year, days_month, int(match[2]))
                if start and end and end < start and not match[3] and int(match[1]) == month:  # 10_8 in October
                    return ParsedName(_led(text[match.end() :]), end, None, True)
                if end and not start or (start and end and end < start):  # 30_2-8: from the month before
                    before = date(year, days_month, 1) - timedelta(days=1)
                    start = _day(before.year, before.month, int(match[1]))
                if start and end:
                    return ParsedName(_led(text[match.end() :]), start, end if end > start else None, True)
        if match := _LEAD_DAY.match(text):
            if start := _lead_day(match, text, year, month, months_first):
                return ParsedName(_led(text[match.end() :]), start, None, True)

    if match := _TEXT_SPAN.search(text):
        its_year = _year(match[5], year)
        months = _month_word(match[2]), _month_word(match[4])
        if its_year and months[0] and months[1]:
            start, end = _day(its_year, months[0], int(match[1])), _day(its_year, months[1], int(match[3]))
            if start and end and end > start:
                return ParsedName(_without_ending(text, match.start(), match.end()), start, end, True)
    if match := _TEXT_RANGE.search(text):
        its_year, its_month = _year(match[4], year), _month_word(match[3])
        if its_year and its_month:
            start, end = _day(its_year, its_month, int(match[1])), _day(its_year, its_month, int(match[2]))
            if start and end and end > start:
                return ParsedName(_without_ending(text, match.start(), match.end()), start, end, True)

    found: list[tuple[bool, int, int, date]] = []  # (it's a day's name such as 25η Μαρτίου, start, end, date)
    for match in _TEXT_FULL.finditer(text):
        full_year = _year(match[3], None)
        if full_year and (start := _day(full_year, int(match[2]), int(match[1]))):
            found.append((False, match.start(), match.end(), start))
    for match in _TEXT_DAY.finditer(text):
        its_year, its_month = _year(match[4], year), _month_word(match[3])
        if its_year and its_month and (start := _day(its_year, its_month, int(match[1]))):
            found.append((bool(match[2]), match.start(), match.end(), start))
    if found:
        named_day, at, end_at, start = min(found, key=lambda item: (item[0], -item[1]))  # the last plain date
        if named_day:  # "Παρέλαση 25ης Μαρτίου" is what it's called, and most likely when it was too
            return ParsedName(_tidy_title(text), start, None, False)
        return ParsedName(_without_ending(text, at, end_at), start, None, True)
    return ParsedName(_tidy_title(text), None)


COPY_MARK = re.compile(r"^(Αντίγραφο από|Copy of) |( - Copy| - Αντίγραφο)?( \(\d+\)| - Copy| - Αντίγραφο)(?=$|\.)", re.I)


def looks_like_a_copy(name: str) -> bool:
    return bool(COPY_MARK.search(unicodedata.normalize("NFC", name)))
