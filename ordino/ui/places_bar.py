"""Where photos come from and which archive they go to: the bar that shows it, and the window that sets it."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr
from ..places import Place, Places, archive_problem, color, temp_problem
from .common import ask_folder, button, card, hint, open_path


def dot(shade: str) -> QIcon:
    pixmap = QPixmap(32, 32)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(shade))
    painter.drawEllipse(4, 4, 24, 24)
    painter.end()
    return QIcon(pixmap)


def plain(text: str) -> str:
    """text for a button, where & marks a shortcut."""
    return text.replace("&", "&&")


class PlacesBar(QWidget):
    """From the temp folder, to one of the archives."""

    chosen = Signal(object)  # Path of the archive
    read_temp = Signal()
    choose_temp = Signal()
    edit = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.temp: Path | None = None
        self.buttons: dict[Path, QPushButton] = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = card()
        outer.addWidget(frame)
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(16, 10, 12, 10)
        layout.setSpacing(14)

        self.source = QWidget()
        source = QHBoxLayout(self.source)
        source.setContentsMargins(0, 0, 0, 0)
        source.setSpacing(14)
        left = QVBoxLayout()
        left.setSpacing(4)
        left.addWidget(QLabel(tr("From the temp folder"), objectName="fieldLabel"))
        self.btn_temp = QPushButton()
        self.btn_temp.setMinimumHeight(36)
        self.btn_temp.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_temp.clicked.connect(self._temp_menu)
        left.addWidget(self.btn_temp)
        source.addLayout(left)
        source.addWidget(QLabel("→", objectName="dropTitle"), 0, Qt.AlignmentFlag.AlignBottom)
        layout.addWidget(self.source)

        right = QVBoxLayout()
        right.setSpacing(4)
        head = QHBoxLayout()
        self.to_label = QLabel(objectName="fieldLabel")
        head.addWidget(self.to_label)
        self.path_label = QLabel(objectName="hint")
        self.path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.path_label.setMinimumWidth(1)
        head.addWidget(self.path_label, 1)
        right.addLayout(head)
        self.row = QHBoxLayout()
        self.row.setSpacing(8)
        self.row.addStretch()
        right.addLayout(self.row)
        layout.addLayout(right, 1)
        layout.addWidget(button(tr("Folders…"), self.edit.emit, tr("The temp folder, and the archives and their names")), 0, Qt.AlignmentFlag.AlignBottom)
        self.group = QButtonGroup(self)
        self.set_sorting(True)

    def set_sorting(self, sorting: bool) -> None:
        """Only sorting takes photos from the temp folder. The other pages work in an archive."""
        self.source.setVisible(sorting)
        self.to_label.setText(tr("To the archive") if sorting else tr("Archive"))

    def show_places(self, temp: Path | None, archives: list[Place], missing: set[Path]) -> None:
        self.temp = temp
        self.btn_temp.setText(plain(temp.name or str(temp)) if temp else tr("Choose it…"))
        self.btn_temp.setToolTip(str(temp) if temp else tr("The folder where new photos wait to be sorted"))
        for made in self.buttons.values():
            self.group.removeButton(made)
            self.row.removeWidget(made)
            made.deleteLater()
        self.buttons = {}
        for number, place in enumerate(archives):
            made = QPushButton(dot(color(number)), plain(place.name))
            made.setCheckable(True)
            made.setMinimumHeight(36)
            made.setCursor(Qt.CursorShape.PointingHandCursor)
            shade = QColor(color(number))
            made.setStyleSheet(
                "QPushButton { font-weight: 600; }"
                f"QPushButton:checked {{ background: rgba({shade.red()},{shade.green()},{shade.blue()},64);"
                f" border: 2px solid {color(number)}; }}"
            )
            made.setToolTip(str(place.root) + ("\n" + tr("It isn't there. Is its disk connected?") if place.root in missing else ""))
            if place.root in missing:
                made.setText(made.text() + " ⚠")
            made.clicked.connect(lambda _=False, root=place.root: self.chosen.emit(root))
            self.group.addButton(made)
            self.row.insertWidget(number, made)
            self.buttons[place.root] = made

    def show_current(self, root: Path | None) -> None:
        self.group.setExclusive(False)
        for path, made in self.buttons.items():
            made.setChecked(path == root)
        self.group.setExclusive(root is not None)
        self.path_label.setText(str(root) if root else "")

    def _temp_menu(self) -> None:
        if not self.temp:
            self.choose_temp.emit()
            return
        menu = QMenu(self)
        menu.addAction(tr("Sort the photos in it"), self.read_temp.emit)
        menu.addAction(tr("Open the folder"), lambda: open_path(self.temp))
        menu.addAction(tr("Choose another…"), self.choose_temp.emit)
        menu.exec(self.btn_temp.mapToGlobal(self.btn_temp.rect().bottomLeft()))


class FoldersDialog(QDialog):
    """Sets the temp folder, and the archives with the names to call them."""

    def __init__(self, places: Places, parent=None) -> None:
        super().__init__(parent)
        self.places = places
        self.temp = places.temp
        self.archives = places.archives
        self.setWindowTitle(tr("Folders"))
        self.setMinimumWidth(760)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)
        layout.addWidget(QLabel(tr("From: the temp folder"), objectName="cardTitle"))
        layout.addWidget(hint(tr("Where new photos wait, all mixed up, until they're sorted.")))
        row = QHBoxLayout()
        self.temp_label = QLabel(objectName="preview")
        row.addWidget(self.temp_label, 1)
        row.addWidget(button(tr("Choose…"), self.pick_temp))
        layout.addLayout(row)
        layout.addSpacing(10)
        layout.addWidget(QLabel(tr("To: the archives"), objectName="cardTitle"))
        layout.addWidget(hint(tr("The tidy folders that have a folder for each year, or empty ones to start in. Give each a short name.")))
        self.rows = QVBoxLayout()
        self.rows.setSpacing(8)
        layout.addLayout(self.rows)
        self.fields: list[QLineEdit] = []
        layout.addWidget(button(tr("Add an archive…"), self.pick_archive), 0, Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(hint(tr("Taking an archive off the list doesn't touch its folder.")))
        layout.addStretch()
        last = QHBoxLayout()
        last.addStretch()
        last.addWidget(button(tr("Cancel"), self.reject))
        self.btn_ok = button(tr("Save"), self.accept, primary=True)
        last.addWidget(self.btn_ok)
        layout.addLayout(last)
        self._show()

    def _show(self) -> None:
        self.temp_label.setText(str(self.temp) if self.temp else tr("Not chosen yet"))
        while self.rows.count():
            gone = self.rows.takeAt(0).widget()
            gone.hide()
            gone.deleteLater()
        self.fields = []
        for number, place in enumerate(self.archives):
            line = QWidget()
            row = QHBoxLayout(line)
            row.setContentsMargins(0, 0, 0, 0)
            mark = QLabel()
            mark.setPixmap(dot(color(number)).pixmap(16, 16))
            row.addWidget(mark)
            name = QLineEdit(place.name)
            name.setMaxLength(40)
            name.setFixedWidth(210)
            row.addWidget(name)
            path = QLabel(str(place.root), objectName="hint", wordWrap=True)
            row.addWidget(path, 1)
            row.addWidget(button("✕", lambda number=number: self.remove(number), tr("Take it off the list")))
            self.rows.addWidget(line)
            self.fields.append(name)

    def _keep_names(self) -> None:
        self.archives = [Place(p.root, f.text().strip() or p.root.name or str(p.root)) for p, f in zip(self.archives, self.fields)]

    def pick_temp(self) -> None:
        if folder := ask_folder(self, tr("Where do new photos wait to be sorted?"), str(self.temp or "")):
            if problem := temp_problem(folder, self.archives):
                QMessageBox.warning(self, tr("Folders"), problem)
                return
            self._keep_names()
            self.temp = folder
            self._show()

    def pick_archive(self) -> None:
        start = str(self.archives[-1].root.parent) if self.archives else ""
        if folder := ask_folder(self, tr("Which folder is the archive?"), start):
            if problem := archive_problem(folder, self.archives, self.temp):
                QMessageBox.warning(self, tr("Folders"), problem)
                return
            self._keep_names()
            self.archives.append(Place(folder, folder.name or str(folder)))
            self._show()
            self.fields[-1].setFocus()
            self.fields[-1].selectAll()

    def remove(self, number: int) -> None:
        self._keep_names()
        del self.archives[number]
        self._show()

    def accept(self) -> None:
        self._keep_names()
        self.places.save(self.temp, self.archives)
        super().accept()
