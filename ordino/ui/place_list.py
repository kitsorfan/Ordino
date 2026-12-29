"""The events a group of photos goes to, when it has some: each can be looked at, or taken back."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QSizePolicy, QVBoxLayout, QWidget

from ..grouping import Target
from ..i18n import tr
from ..library import Archive
from .common import button, days_text, hint
from .places_bar import dot, plain
from .theme import theme


class PlaceButton(QPushButton):
    """An archive and an event of it, cut short to the width there is."""

    def __init__(self, target: Target, archive: Archive) -> None:
        super().__init__(dot(archive.color or theme().accent), "", objectName="place")
        self.target = target
        self.full = f"{archive.name} · {target.name}"
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        when = f"{days_text(target.start, target.end)}\n" if target.start else ""
        self.setToolTip(f"{self.full}\n{when}{archive.relative(target.folder / target.part)}")

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        room = self.width() - self.iconSize().width() - 26
        self.setText(plain(self.fontMetrics().elidedText(self.full, Qt.TextElideMode.ElideRight, room)))


class PlaceList(QWidget):
    chosen = Signal(object)  # Target: show this one in the form
    removed = Signal(object)  # Target: they don't go there after all

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.buttons: list[PlaceButton] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 4)
        layout.setSpacing(4)
        layout.addWidget(QLabel(tr("They go to"), objectName="fieldLabel"))
        self.rows = QVBoxLayout()
        self.rows.setSpacing(4)
        layout.addLayout(self.rows)
        self.more = hint(tr("For a copy somewhere else as well, choose another archive at the top, or another event here."))
        layout.addWidget(self.more)
        self.hide()

    def show_places(self, places: list[tuple[Target, Archive]], explain: bool = True) -> None:
        while self.rows.count():
            row = self.rows.takeAt(0).widget()
            row.hide()  # deleteLater() leaves it in sight until the next event
            row.deleteLater()
        self.buttons = []
        for target, archive in places:
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(4)
            made = PlaceButton(target, archive)
            made.clicked.connect(lambda _=False, target=target: self.chosen.emit(target))
            line.addWidget(made, 1)
            away = button("✕", lambda target=target: self.removed.emit(target), tr("Don't put them there"))
            away.setObjectName("placeAway")
            line.addWidget(away)
            self.rows.addWidget(row)
            self.buttons.append(made)
        self.more.setVisible(explain and len(places) == 1)
        self.setVisible(bool(places))

    def mark(self, target: Target | None) -> None:
        """Show which of them the form is about, if it's about one."""
        for made in self.buttons:
            made.setChecked(target is not None and made.target.same_place(target))
