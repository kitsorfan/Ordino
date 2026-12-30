"""The parts of the form that says which event a group of photos is: its name, names to choose from, and what comes of it."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ..i18n import tr
from .common import button
from .places_bar import plain

NEW, ADD, RENAME, SAME = "new", "add", "rename", "same"  # what happens to the event's folder: see theme.py for their colours


class NameField(QLineEdit):
    """An event's name. The arrow down goes to the events listed under it."""

    down = Signal()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Down:
            self.down.emit()
        else:
            super().keyPressEvent(event)


class EventList(QListWidget):
    """The events there are to choose from: with a click, or with the arrow keys, and then Enter."""

    picked = Signal(QListWidgetItem)
    agreed = Signal()  # Enter

    def __init__(self) -> None:
        super().__init__()
        self.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumHeight(76)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)  # what the rest leaves
        self.itemClicked.connect(self.picked)

    def sizeHint(self) -> QSize:
        return QSize(super().sizeHint().width(), self.minimumHeight())  # or what's above it would be squeezed

    def enter(self) -> None:
        """Come in from the name, to the event that's chosen or to the first one."""
        if self.currentItem() is None:
            self.setCurrentRow(0)
            self._pick()
        if self.currentItem():
            self.setFocus()

    def _pick(self) -> None:
        item = self.currentItem()
        if item and item.flags() & Qt.ItemFlag.ItemIsEnabled:
            self.picked.emit(item)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.agreed.emit()
            return
        before = self.currentRow()
        super().keyPressEvent(event)
        if self.currentRow() != before:
            self._pick()


class NameChips(QWidget):
    """A few names to call the event, each a button: as many as fit in one line."""

    chosen = Signal(str)

    def __init__(self) -> None:
        super().__init__()
        self.names: list[tuple[str, str]] = []
        self.buttons: list[QPushButton] = []
        self.row = QHBoxLayout(self)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(6)
        self.row.addStretch()
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)  # a long name mustn't widen the form
        self.hide()

    def offer(self, names: list[tuple[str, str]]) -> None:
        """Show these, each with a tip."""
        if names == self.names:
            return
        self.names = names
        for made in self.buttons:
            made.hide()  # deleteLater() leaves it in sight until the next event
            self.row.removeWidget(made)
            made.deleteLater()
        self.buttons = []
        for number, (name, tip) in enumerate(names):
            made = button("", lambda name=name: self.chosen.emit(name), tip)
            made.setObjectName("nameChip")
            made.setAccessibleName(name)
            self.row.insertWidget(number, made)
            self.buttons.append(made)
        self.setVisible(bool(names))
        self._fit()

    def _fit(self) -> None:
        """Leave out those there's no room for, and cut the first one short if even that is too long."""
        room = self.width()
        for number, (made, (name, _)) in enumerate(zip(self.buttons, self.names)):
            made.ensurePolished()
            made.setText(plain(name))
            width = made.sizeHint().width()
            if number == 0 and width > room:
                edges = width - made.fontMetrics().horizontalAdvance(name)
                made.setText(plain(made.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, max(40, room - edges))))
                width = room
            made.setVisible(width <= room)
            room = room - width - self.row.spacing() if width <= room else 0

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()


class CutLabel(QLabel):
    """One line, cut short to the width there is."""

    def __init__(self, name: str) -> None:
        super().__init__(objectName=name)
        self.full = ""
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

    def say(self, text: str) -> None:
        self.full = text
        self._cut()

    def _cut(self) -> None:
        self.ensurePolished()
        self.setText(self.fontMetrics().elidedText(self.full, Qt.TextElideMode.ElideMiddle, self.width()))

    def sizeHint(self) -> QSize:
        return QSize(0, super().sizeHint().height())

    minimumSizeHint = sizeHint

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._cut()


class ResultBox(QFrame):
    """What comes of the form: whether the event is a new one, and what its folder is called."""

    subfolder = Signal()  # the user wants to say one

    def __init__(self) -> None:
        super().__init__(objectName="result")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(3)
        self.head = QWidget()
        row = QHBoxLayout(self.head)
        row.setContentsMargins(0, 0, 0, 0)
        self.tag = QLabel(objectName="tag")
        row.addWidget(self.tag)
        row.addStretch()
        self.link = button(tr("+ Subfolder"), self.subfolder.emit)
        self.link.setObjectName("link")
        row.addWidget(self.link)
        layout.addWidget(self.head)
        self.folder = QLabel(objectName="resultFolder", wordWrap=True)
        self.folder.setTextFormat(Qt.TextFormat.PlainText)
        self.folder.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        policy = QSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)  # one long word mustn't widen the form
        policy.setHeightForWidth(True)
        self.folder.setSizePolicy(policy)
        layout.addWidget(self.folder)
        self.place = CutLabel("hint")
        layout.addWidget(self.place)
        self.note = QLabel(objectName="hint", wordWrap=True)
        layout.addWidget(self.note)
        self.say("")

    def say(self, text: str) -> None:
        """Only a text: there's nothing to come of it yet."""
        for made in (self.head, self.folder, self.place):
            made.hide()
        self.note.setText(text)
        self.note.show()
        self.setToolTip("")

    def show_folder(self, kind: str, tag: str, folder: str, place: str, note: str = "", tip: str = "") -> None:
        self.tag.setText(tag)
        if self.tag.property("kind") != kind:
            self.tag.setProperty("kind", kind)
            self.tag.style().polish(self.tag)
        self.folder.setText(folder)
        self.place.say(place)
        self.note.setText(note)
        self.note.setVisible(bool(note))
        for made in (self.head, self.folder, self.place):
            made.show()
        self.setToolTip(tip)

    def text(self) -> str:
        """All that it says."""
        shown = [(self.tag, self.tag.text()), (self.folder, self.folder.text()), (self.place, self.place.full), (self.note, self.note.text())]
        return "\n".join(text for made, text in shown if text and made.isVisibleTo(self))
