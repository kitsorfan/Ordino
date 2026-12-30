"""What the pages share: background work, thumbnails, and dates in words."""

from __future__ import annotations

import os
import subprocess
import sys
import time
import traceback
from collections import OrderedDict
from datetime import date, datetime
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QDate, QObject, QPoint, QRect, QRunnable, QSize, QStandardPaths, Qt, QThread, QThreadPool, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QImage, QPixmap
from PySide6.QtWidgets import QFileDialog, QFrame, QLabel, QLayout, QPushButton, QWidget

from .. import names
from ..dates import VIDEO_TYPES, sys_path
from ..dupes import Stopped
from ..i18n import language, tr


class Task(QThread):
    """Runs work(stop, progress) away from the window, and tells how it went. One of the last three comes once."""

    progress = Signal(int, int)
    succeeded = Signal(object)
    failed = Signal(str)
    stopped = Signal()

    def __init__(self, work: Callable, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._work = work
        self._stop = False
        self._last = 0.0

    def stop(self) -> None:
        self._stop = True

    def _progress(self, done: int, total: int) -> None:
        now = time.monotonic()
        if done == total or now - self._last > 0.05:
            self._last = now
            self.progress.emit(done, total)

    def run(self) -> None:
        try:
            result = self._work(lambda: self._stop, self._progress)
        except Stopped:
            self.stopped.emit()
        except Exception as exc:
            traceback.print_exc()
            self.failed.emit(str(exc) or type(exc).__name__)
        else:
            self.succeeded.emit(result)


# ---------------------------------------------------------------- thumbnails

THUMB = 160  # the longer side, before the screen's scale


def load_image(path: Path, width: int, height: int) -> QImage:
    """The photo, the right way up, and small enough to fit."""
    from PIL import Image, ImageOps

    longer = max(width, height)
    with Image.open(sys_path(path)) as image:
        image.draft("RGB", (longer, longer))  # lets JPEGs be read at a fraction of their size
        if longer <= THUMB * 2:
            image.thumbnail((longer * 2, longer * 2))
        small = ImageOps.exif_transpose(image).convert("RGB")
    small.thumbnail((width, height))
    return QImage(small.tobytes(), small.width, small.height, small.width * 3, QImage.Format.Format_RGB888).copy()


class ImageSignals(QObject):
    ready = Signal(object, object, int, int)  # the path, its QImage or None, and the size asked for


class ImageJob(QRunnable):
    def __init__(self, path: Path, width: int, height: int, signals: ImageSignals) -> None:
        super().__init__()
        self.path, self.width, self.height, self.signals = path, width, height, signals

    def run(self) -> None:
        try:
            image = load_image(self.path, self.width, self.height)
        except Exception:  # damaged, or gone in the meantime
            image = None
        try:
            self.signals.ready.emit(self.path, image, self.width, self.height)
        except RuntimeError:
            pass  # what asked for it has closed


class Thumbnails(QObject):
    """Loads thumbnails in the background, the last asked for first, and keeps the latest ones."""

    changed = Signal(object)  # Path

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.side = THUMB * 2
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(max(2, min(4, (os.cpu_count() or 4) // 2)))
        self._signals = ImageSignals(self)
        self._signals.ready.connect(self._on_ready)
        self._kept: OrderedDict[Path, QPixmap | None] = OrderedDict()
        self._asked: set[Path] = set()
        self._priority = 0

    def get(self, path: Path) -> QPixmap | None:
        """The thumbnail, or None if there isn't one yet: changed tells when there is."""
        if path in self._kept:
            self._kept.move_to_end(path)
            return self._kept[path]
        if path not in self._asked and path.suffix.lower() not in VIDEO_TYPES:
            self._asked.add(path)
            self._priority += 1
            self._pool.start(ImageJob(path, self.side, self.side, self._signals), self._priority)
        return None

    def _on_ready(self, path: Path, image: QImage | None, *_) -> None:
        self._asked.discard(path)
        self.keep(path, QPixmap.fromImage(image) if image else None)

    def keep(self, path: Path, picture: QPixmap | None) -> None:
        self._kept[path] = picture
        while len(self._kept) > 600:
            self._kept.popitem(last=False)
        self.changed.emit(path)

    def forget(self) -> None:
        """Read them again: the files may have each other's names now."""
        self._kept.clear()

    def close(self) -> None:
        self._pool.clear()
        self._pool.waitForDone(3000)


# ---------------------------------------------------------------- words

_GENITIVE = (
    "Ιανουαρίου", "Φεβρουαρίου", "Μαρτίου", "Απριλίου", "Μαΐου", "Ιουνίου",
    "Ιουλίου", "Αυγούστου", "Σεπτεμβρίου", "Οκτωβρίου", "Νοεμβρίου", "Δεκεμβρίου",
)  # fmt: skip


def day_text(day: date) -> str:
    month = _GENITIVE[day.month - 1] if language() == "el" else names.MONTHS["en"][day.month - 1]
    return f"{day.day} {month} {day.year}"


def days_text(start: date, end: date | None = None) -> str:
    if not end or end <= start:
        return day_text(start)
    if (start.year, start.month) == (end.year, end.month):
        return f"{start.day}–{day_text(end)}"
    return f"{day_text(start)} – {day_text(end)}"


def when_text(when: datetime) -> str:
    return f"{day_text(when.date())}, {when:%H:%M}"


def size_text(size: float) -> str:
    from ..i18n import number

    for unit in ("B", "KB", "MB", "GB"):
        if size < 1000 or unit == "GB":
            return f"{number(size, 0 if size >= 100 or unit in ('B', 'KB') else 1)} {unit}"
        size /= 1000
    return ""


def to_qdate(day: date) -> QDate:
    return QDate(day.year, day.month, day.day)


def from_qdate(day: QDate) -> date:
    return date(day.year(), day.month(), day.day())


# ---------------------------------------------------------------- small widgets


class Flow(QLayout):
    """Widgets in a row, and in another one below when there's no room, as words in a text.

    With fill the rows are as wide as there's room for: those whose policy is Expanding get what's left, or all if none is.
    """

    def __init__(self, spacing: int = 6, fill: bool = False) -> None:
        super().__init__()
        self._items: list = []
        self._fill = fill
        self.setSpacing(spacing)
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index: int):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def expandingDirections(self) -> Qt.Orientation:
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._place(QRect(0, 0, width, 0), move=False)

    def sizeHint(self) -> QSize:
        shown = [item.sizeHint() for item in self._items if not item.isEmpty()]
        width = sum(size.width() for size in shown) + self.spacing() * max(0, len(shown) - 1)
        return QSize(width, max((size.height() for size in shown), default=0))

    def minimumSize(self) -> QSize:
        shown = [item.sizeHint() for item in self._items if not item.isEmpty()]
        return QSize(max((size.width() for size in shown), default=0), max((size.height() for size in shown), default=0))

    def setGeometry(self, rect: QRect) -> None:
        super().setGeometry(rect)
        self._place(rect, move=True)

    def _place(self, rect: QRect, move: bool) -> int:
        """Put them in rect, and give the height they take."""
        rows: list[list] = [[]]
        left = 0
        for item in self._items:
            if item.isEmpty():  # hidden
                continue
            width = item.sizeHint().width()
            if rows[-1] and left + width > rect.width():
                rows.append([])
                left = 0
            rows[-1].append((item, left))
            left += width + self.spacing()
        top = rect.top()
        for row in rows:
            tall = max((item.sizeHint().height() for item, _ in row), default=0)
            growing = [item for item, _ in row if item.expandingDirections() & Qt.Orientation.Horizontal] or [item for item, _ in row]
            spare = rect.width() - sum(item.sizeHint().width() for item, _ in row) - self.spacing() * (len(row) - 1)
            more = 0  # how far those before it have pushed it
            for item, left in row if move else []:
                size = item.sizeHint()
                wider = max(0, spare) // len(growing) if self._fill and item in growing else 0
                size.setWidth(min(size.width() + wider, rect.width()))
                item.setGeometry(QRect(QPoint(rect.left() + left + more, top + (tall - size.height()) // 2), size))
                more += wider
            top += tall + self.spacing()
        return top - self.spacing() - rect.top()


def card() -> QFrame:
    return QFrame(objectName="card")


def hint(text: str = "") -> QLabel:
    label = QLabel(text, objectName="hint")
    label.setWordWrap(True)
    return label


def button(text: str, slot: Callable, tip: str = "", primary: bool = False) -> QPushButton:
    made = QPushButton(text)
    if primary:
        made.setObjectName("primary")
    if tip:
        made.setToolTip(tip)
    made.setCursor(Qt.CursorShape.PointingHandCursor)
    made.clicked.connect(lambda: slot())
    return made


def host_environment() -> dict[str, str]:
    """The environment for the system's own programs: a packaged Linux app points it at its own libraries."""
    environment = dict(os.environ)
    if getattr(sys, "frozen", False):
        for name in ("LD_LIBRARY_PATH", "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH"):
            original = environment.pop(f"{name}_ORIG", None)
            environment.pop(name, None)
            if original:
                environment[name] = original
    return environment


def open_path(path: Path) -> None:
    """Open a file or folder in the program the system uses for it."""
    if sys.platform.startswith("linux"):
        try:
            subprocess.Popen(["xdg-open", str(path)], env=host_environment(), start_new_session=True)
            return
        except OSError:
            pass
    QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))


def ask_folder(parent: QWidget, title: str, start: str = "") -> Path | None:
    start = start or QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
    found = QFileDialog.getExistingDirectory(parent, title, start)
    return Path(found) if found else None


def files_text(count: int) -> str:
    from ..i18n import ntr

    return ntr("{n} file", "{n} files", count)


def nothing_yet() -> str:
    return tr("No date")
