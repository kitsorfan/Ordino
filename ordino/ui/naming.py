"""What the user gives a name to: a photo, a subfolder of an event, and an event that's there already."""

from __future__ import annotations

import re
from datetime import date
from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import names
from ..i18n import tr
from ..library import Archive, Event
from .common import button, days_text, hint


class PartField(QComboBox):
    """The subfolder of the event that photos go in: typed, or one of those it has."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)  # a long one mustn't widen it
        self.setMinimumContentsLength(8)
        self.completer().setCompletionMode(QCompleter.CompletionMode.PopupCompletion)  # it mustn't finish the word by itself
        self.completer().setFilterMode(Qt.MatchFlag.MatchContains)
        self.lineEdit().setPlaceholderText(tr("None, or such as: Preparation"))
        self.lineEdit().setMaxLength(150)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def offer(self, parts: list[str]) -> None:
        """Have these to choose from, and leave what's typed."""
        if [self.itemText(n) for n in range(self.count())] == parts:
            return
        text, blocked = self.currentText(), self.blockSignals(True)
        self.clear()
        self.addItems(parts)
        self.setCurrentIndex(-1)
        self.setEditText(text)
        self.blockSignals(blocked)

    def wheelEvent(self, event) -> None:
        event.ignore()  # scrolling over it mustn't choose another


class NameDialog(QDialog):
    """Asks what to call something, and shows what comes of it below. text is the answer."""

    def __init__(self, title: str, question: str, field: QLineEdit | PartField, about: Callable[[str], str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.field, self.about = field, about
        self.line = field if isinstance(field, QLineEdit) else field.lineEdit()
        self.setWindowTitle(title)
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)
        layout.addWidget(QLabel(question, objectName="fieldLabel", wordWrap=True))
        layout.addWidget(field)
        self.said = hint()
        self.said.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.said)
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(button(tr("Cancel"), self.reject))
        self.btn_ok = button(tr("OK"), self.accept, primary=True)
        self.btn_ok.setDefault(True)
        row.addWidget(self.btn_ok)
        layout.addLayout(row)
        self.line.textChanged.connect(self._look)
        self._look()
        self.line.selectAll()
        field.setFocus()

    @property
    def text(self) -> str:
        return self.line.text()

    def _look(self, *_) -> None:
        self.said.setText(self.about(self.text))


class EventPicker(QDialog):
    """Every event of an archive, the newest first, to find one by its name or its date. chosen is the answer."""

    def __init__(self, archive: Archive, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("Open an event"))
        self.resize(560, 560)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)
        layout.addWidget(QLabel(tr("Which event of “{archive}”?", archive=archive.name), objectName="cardTitle"))
        layout.addWidget(
            hint(tr("Its photos come in to be changed: give it another name or dates, name its photos, put them in subfolders, or add new ones."))
        )
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Search by name or date"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.search.returnPressed.connect(self.accept)
        layout.addWidget(self.search)
        self.list = QListWidget()
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.itemDoubleClicked.connect(lambda _: self.accept())
        self.list.currentItemChanged.connect(lambda *_: self._refresh())
        layout.addWidget(self.list, 1)
        self._words: list[tuple[str, set[str]]] = []  # what each says, and its numbers
        for event in sorted(archive.events, key=lambda e: e.start or date(e.year, e.month or 1, 1), reverse=True):
            text = f"{days_text(event.start, event.parsed.end) if event.start else event.year} · {event.title or event.path.name}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, event)
            item.setToolTip(archive.relative(event.path))
            self.list.addItem(item)
            words = names.loose_key(f"{text} {archive.relative(event.path)}")
            self._words.append((words, {str(int(number)) for number in re.findall(r"\d+", words)}))
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(button(tr("Cancel"), self.reject))
        self.btn_open = button(tr("Open"), self.accept, primary=True)
        self.btn_open.setAutoDefault(False)  # Enter in the search does it once, by itself
        row.addWidget(self.btn_open)
        layout.addLayout(row)
        self._filter("")

    @property
    def chosen(self) -> Event | None:
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item and not item.isHidden() else None

    def _filter(self, text: str) -> None:
        """Show those that have every word. A day or a month has to be one, and not a part of the year."""
        wanted = names.loose_key(text).split()
        first = None
        for row, (words, numbers) in enumerate(self._words):
            found = all(str(int(word)) in numbers if word.isdecimal() and len(word) < 3 else word in words for word in wanted)
            self.list.item(row).setHidden(not found)
            if found and first is None:
                first = row
        self.list.setCurrentRow(-1 if first is None else first)
        self._refresh()

    def _refresh(self) -> None:
        self.btn_open.setEnabled(self.chosen is not None)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up) and self.search.hasFocus():
            self.list.setFocus()
        super().keyPressEvent(event)

    def accept(self) -> None:
        if self.chosen:
            super().accept()
