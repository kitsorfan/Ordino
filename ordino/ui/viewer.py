"""One photo as large as the window, with the ones before and after it a key away."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QPointF, QRect, QRectF, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPixmap, QPolygonF
from PySide6.QtWidgets import QHBoxLayout, QLabel, QMessageBox, QVBoxLayout, QWidget

from .. import trash
from ..dates import VIDEO_TYPES
from ..grouping import natural_key
from ..i18n import ntr, tr
from ..library import walk_media
from .common import ImageJob, ImageSignals, Thumbnails, button, open_path

LOOK = """
QLabel { color: #e8e8e8; background: transparent; }
QLabel#viewerName { font-weight: 700; }
QPushButton { color: #f2f2f2; background: #2e2e2e; border: 1px solid #4a4a4a; border-radius: 7px; padding: 6px 12px; }
QPushButton#viewerArrow { font-size: 30px; padding: 0 0 6px 0; }
QPushButton:hover { background: #444444; }
QPushButton:disabled { color: #777777; background: #242424; border-color: #333333; }
"""
KEPT = 7  # photos ready at once: the one shown, and some on either side

Files = tuple[list[Path], int]


@dataclass
class Action:
    """Something to do with the photo shown. do(row) gives the files to go on with, or None to close."""

    text: str
    tip: str
    key: Qt.Key
    do: Callable[[int], Files | None]
    can: Callable[[int], bool] = lambda row: True
    shift: bool = False  # whether its key is for Shift held down as well


class Viewer(QWidget):
    """Covers its window until it's closed. closed tells the row that was shown last, or -1 if none is left."""

    closed = Signal(int)

    def __init__(
        self,
        window: QWidget,
        thumbnails: Thumbnails,
        paths: list[Path],
        row: int = 0,
        about: Callable[[int], str] | None = None,
        actions: list[Action] | None = None,
    ) -> None:
        super().__init__(window)
        self.thumbnails, self.paths, self.row = thumbnails, paths, row
        self.about, self.actions = about, actions or []
        self._kept: OrderedDict[Path, QPixmap | None] = OrderedDict()  # None: it can't be shown
        self._asked: set[Path] = set()
        self._size = QSize()  # what they were read for
        self._turned = 0
        self._signals = ImageSignals(self)
        self._signals.ready.connect(self._on_ready)
        self._pool = QThreadPool(self)
        self._pool.setMaxThreadCount(2)
        self._resized = QTimer(self, singleShot=True, interval=150)
        self._resized.timeout.connect(self._ask)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setStyleSheet(LOOK)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 12, 16, 12)
        top = QHBoxLayout()
        self.name = QLabel(objectName="viewerName")
        self.name.setTextFormat(Qt.TextFormat.PlainText)
        self.count = QLabel()
        top.addWidget(self.name)
        top.addStretch()
        top.addWidget(self.count)
        top.addSpacing(10)
        self.btn_close = button("✕", self.finish, tr("Close (Esc)"))
        top.addWidget(self.btn_close)
        layout.addLayout(top)
        middle = QHBoxLayout()
        self.btn_before = button("‹", lambda: self.go(-1), tr("The one before (←)"))
        self.btn_after = button("›", lambda: self.go(1), tr("The next one (→)"))
        for made in (self.btn_before, self.btn_after):
            made.setObjectName("viewerArrow")
            made.setFixedSize(44, 72)
        middle.addWidget(self.btn_before)
        middle.addStretch()
        middle.addWidget(self.btn_after)
        layout.addStretch(1)
        layout.addLayout(middle)
        layout.addStretch(1)
        bottom = QHBoxLayout()
        self.said = QLabel(wordWrap=True)
        self.said.setTextFormat(Qt.TextFormat.PlainText)
        bottom.addWidget(self.said, 1)
        self.buttons = [button(a.text, lambda a=a: self._act(a), a.tip) for a in self.actions]
        self.btn_open = button(tr("Open"), lambda: open_path(self.path), tr("Open it in the program your computer uses for it (Enter)"))
        for made in (*self.buttons, self.btn_open):
            bottom.addWidget(made)
        layout.addLayout(bottom)
        for made in (self.btn_close, self.btn_before, self.btn_after, self.btn_open, *self.buttons):
            made.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # so that the keys keep coming here

        self._before = window.focusWidget()
        thumbnails.changed.connect(self._on_thumbnail)
        window.installEventFilter(self)
        self.setGeometry(window.rect())
        self.show()
        self.raise_()
        self.setFocus()
        self._show()

    @property
    def path(self) -> Path:
        return self.paths[self.row]

    @property
    def is_video(self) -> bool:
        return self.path.suffix.lower() in VIDEO_TYPES

    # ---------------------------------------------------------------- which one

    def go(self, step: int) -> None:
        self.go_to(self.row + step)

    def go_to(self, row: int) -> None:
        row = max(0, min(row, len(self.paths) - 1))
        if row != self.row:
            self.row = row
            self._show()

    def _act(self, action: Action) -> None:
        if not action.can(self.row):
            return
        left = action.do(self.row)
        if not left or not left[0]:
            self.row = -1
            self.finish()
            return
        self.paths, self.row = left
        self.setFocus()
        self._show()

    def finish(self) -> None:
        self._stop()
        if self._before:
            self._before.setFocus()
        self.hide()
        self.closed.emit(self.row)
        self.deleteLater()

    def _stop(self) -> None:
        self.window().removeEventFilter(self)
        self._resized.stop()
        self._pool.clear()
        self._pool.waitForDone(3000)

    def _show(self) -> None:
        self.name.setText(self.path.name)
        self.count.setText(tr("{n} of {total}", n=self.row + 1, total=len(self.paths)))
        self.said.setText(self.about(self.row) if self.about else "")
        self.btn_before.setEnabled(self.row > 0)
        self.btn_after.setEnabled(self.row < len(self.paths) - 1)
        for made, action in zip(self.buttons, self.actions):
            made.setEnabled(action.can(self.row))
        self._ask()
        self.update()

    # ---------------------------------------------------------------- reading them

    def _ask(self) -> None:
        """Read the photo shown, then those next to it."""
        size = (self._frame().size() * self.devicePixelRatioF()).toSize()
        if size != self._size:
            self._size = size
            self._kept.clear()
        self._pool.clear()  # the ones passed by already
        self._asked.clear()
        for step in (0, 1, -1, 2):
            row = self.row + step
            if not 0 <= row < len(self.paths):
                continue
            path = self.paths[row]
            if path in self._kept:
                self._kept.move_to_end(path)
            elif path.suffix.lower() not in VIDEO_TYPES and path not in self._asked:
                self._asked.add(path)
                self._pool.start(ImageJob(path, size.width(), size.height(), self._signals), 10 - abs(step))

    def _on_ready(self, path: Path, image, width: int, height: int) -> None:
        if QSize(width, height) != self._size:
            return  # it was for the window's size before
        self._kept[path] = QPixmap.fromImage(image) if image else None
        while len(self._kept) > KEPT:
            self._kept.popitem(last=False)
        if path == self.path:
            self.update()

    def _on_thumbnail(self, path: Path) -> None:
        if path == self.path and path not in self._kept:
            self.update()

    # ---------------------------------------------------------------- the look

    def _frame(self) -> QRectF:
        return QRectF(self.rect()).adjusted(70, 56, -70, -62)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(self.rect(), QColor(18, 18, 18))
        frame = self._frame()
        if self.is_video:
            middle = frame.center()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 40))
            painter.drawEllipse(middle, 54, 54)
            painter.setBrush(QColor("white"))
            painter.drawPolygon(QPolygonF([middle + QPointF(-16, -26), middle + QPointF(-16, 26), middle + QPointF(28, 0)]))
            self._say(painter, tr("Press Enter to play the video"), 90)
            return
        pixmap, small = self._kept.get(self.path), False
        if pixmap is None and self.path not in self._kept:
            pixmap, small = self.thumbnails.get(self.path), True
        if pixmap is None:
            self._say(painter, tr("Reading it…") if small else tr("This one can't be shown."))
            return
        scale = min(frame.width() / pixmap.width(), frame.height() / pixmap.height())
        if not small:  # an old phone's small photo isn't blown up to the whole window
            scale = min(scale, 2 / self.devicePixelRatioF())
        place = QRectF(0, 0, pixmap.width() * scale, pixmap.height() * scale)
        place.moveCenter(frame.center())
        painter.drawPixmap(place, pixmap, QRectF(pixmap.rect()))

    def _say(self, painter: QPainter, text: str, below: int = 0) -> None:
        painter.setPen(QColor("#cccccc"))
        painter.drawText(QRect(self.rect()).translated(0, below), Qt.AlignmentFlag.AlignCenter, text)

    # ---------------------------------------------------------------- keys and the mouse

    def event(self, event) -> bool:
        if event.type() == event.Type.ShortcutOverride:
            event.accept()  # the keys are for this, whatever they do underneath
            return True
        if event.type() == event.Type.KeyPress and event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
            return True  # not on to what's underneath
        return super().event(event)

    def keyPressEvent(self, event) -> None:
        key = event.key()
        shift = bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        action = next((a for a in sorted(self.actions, key=lambda a: not a.shift) if a.key == key and (shift or not a.shift)), None)
        if action:
            if not event.isAutoRepeat():
                self._act(action)
        elif key in (Qt.Key.Key_Escape, Qt.Key.Key_Space):
            self.finish()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            open_path(self.path)
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_Down, Qt.Key.Key_PageDown):
            self.go(1)
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Up, Qt.Key.Key_PageUp):
            self.go(-1)
        elif key == Qt.Key.Key_Home:
            self.go_to(0)
        elif key == Qt.Key.Key_End:
            self.go_to(len(self.paths) - 1)
        event.accept()

    def wheelEvent(self, event) -> None:
        self._turned += event.angleDelta().y()
        if steps := int(self._turned / 120):
            self._turned -= steps * 120
            self.go(-steps)
        event.accept()

    def mousePressEvent(self, event) -> None:
        event.accept()

    def mouseDoubleClickEvent(self, event) -> None:
        open_path(self.path) if self.is_video else self.finish()
        event.accept()

    def eventFilter(self, watched, event) -> bool:
        if watched is self.parent():
            if event.type() == event.Type.Resize:
                self.setGeometry(watched.rect())
                self._resized.start()
            elif event.type() == event.Type.Close:
                self._pool.clear()
                self._pool.waitForDone(3000)
        return False


def say_not_binned(page: QWidget, failed: list[Path]) -> None:
    text = ntr(
        "{n} file couldn't go to the recycle bin, and is where it was.",
        "{n} files couldn't go to the recycle bin, and are where they were.",
        len(failed),
    )
    why = tr("Maybe another program has it open, or its disk has no recycle bin, like a memory card or a network folder.")
    listed = "\n".join(path.name for path in failed[:5]) + ("\n…" if len(failed) > 5 else "")
    QMessageBox.warning(page.window(), tr("That didn't work"), f"{text} {why}\n\n{listed}")


def put_in_bin(page: QWidget, path: Path) -> bool:
    """Put one photo in the recycle bin right away, or say that it couldn't go there."""
    failed = trash.put_all([path]).failed
    if failed:
        say_not_binned(page, failed)
    return not failed


def bin_action(do: Callable[[int], Files | None]) -> Action:
    tip = tr("Take it out of its folder. You can put it back from the recycle bin. (Shift+Delete)")
    return Action(tr("To the recycle bin"), tip, Qt.Key.Key_Delete, do, shift=True)


def view_folder(
    page: QWidget,
    thumbnails: Thumbnails,
    folder: Path,
    binned: Callable[[set[Path]], None],
    files: list[Path] | None = None,
    first: Path | None = None,
) -> Viewer | None:
    """Show the photos of a folder in the archive, or only those files of it, if there are any. It starts with first.

    binned is told of each photo the user puts in the recycle bin.
    """
    paths = list(files or sorted(walk_media(folder), key=lambda p: (p.parent != folder, str(p.parent), natural_key(p.name))))
    if not paths:
        return None

    def to_bin(row: int) -> Files:
        nonlocal paths
        path = paths[row]
        if put_in_bin(page, path):
            paths = [p for p in paths if p != path]  # another list, as the viewer still shows that one
            binned({path})
        return paths, min(row, len(paths) - 1)

    row = paths.index(first) if first in paths else 0
    return Viewer(page.window(), thumbnails, paths, row, about=lambda row: str(paths[row].parent), actions=[bin_action(to_bin)])
