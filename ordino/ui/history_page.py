"""What was done in the archive, and undoing it."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QProgressBar,
    QTableView,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..i18n import ntr, tr
from ..library import Archive
from ..moves import SWAP_PREFIX, Batch, History, Move
from .common import Task, button, card, hint, when_text
from .dialogs import MovesModel, failures_text
from .theme import theme


class HistoryPage(QWidget):
    undone = Signal(object)  # Outcome

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.archive: Archive | None = None
        self.batches: list[Batch] = []
        self.task: Task | None = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        frame = card()
        outer.addWidget(frame)
        layout = QVBoxLayout(frame)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.addWidget(QLabel(tr("What was done in this archive"), objectName="sectionTitle"))
        layout.addWidget(hint(tr("Undo puts every file back where it was, with its old name. The last batch goes first, then the one before it.")))
        self.list = QTreeWidget()
        self.list.setRootIsDecorated(False)
        self.list.setHeaderLabels([tr("When"), tr("What"), tr("Files"), ""])
        self.list.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.list.header().setStretchLastSection(False)
        for column, width in ((0, 230), (2, 110), (3, 220)):
            self.list.header().resizeSection(column, width)
        self.list.itemDoubleClicked.connect(lambda *_: self.details())
        self.list.itemSelectionChanged.connect(self._refresh)
        layout.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.btn_details = button(tr("See the names…"), self.details)
        row.addWidget(self.btn_details)
        row.addStretch()
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedSize(200, 8)
        self.progress.hide()
        row.addWidget(self.progress)
        self.btn_undo = button(tr("Undo the last batch"), self.undo)
        row.addWidget(self.btn_undo)
        layout.addLayout(row)

    def set_archive(self, archive: Archive | None) -> None:
        self.archive = archive
        self.batches = History(archive).batches() if archive else []
        self.list.clear()
        for batch in self.batches:
            if not batch.steps:
                continue
            state = ""
            if batch.undone:
                state = tr("Undone")
                if batch.undo_failed:
                    state = ntr("Undone, but for {n}", "Undone, but for {n}", batch.undo_failed)
            elif not batch.finished:
                state = tr("Stopped half-way")
            files = batch.files or sum(kind == "folder" for kind, *_ in batch.steps)
            item = QTreeWidgetItem([when_text(batch.when), batch.label, str(files), state])
            item.setData(0, Qt.ItemDataRole.UserRole, batch)
            item.setToolTip(1, batch.label)
            if batch.undone:
                for column in range(4):
                    item.setForeground(column, QColor(theme().muted))
            self.list.addTopLevelItem(item)
        self._refresh()

    def _refresh(self) -> None:
        self.btn_undo.setEnabled(self.task is None and self._next() is not None)
        self.btn_details.setEnabled(bool(self.list.selectedItems()))

    def _next(self) -> Batch | None:
        return next((b for b in self.batches if b.undone is None and b.steps), None)

    def details(self) -> None:
        chosen = self.list.selectedItems()
        if not chosen or not self.archive:
            return
        batch: Batch = chosen[0].data(0, Qt.ItemDataRole.UserRole)
        dialog = QDialog(self)
        dialog.setWindowTitle(batch.label)
        dialog.resize(1000, 560)
        layout = QVBoxLayout(dialog)
        table = QTableView()
        table.setWordWrap(False)
        moves = [
            Move(self.archive.absolute(source), self.archive.absolute(target), kind)
            for kind, source, target in batch.steps
            if SWAP_PREFIX not in target
        ]
        model = MovesModel(moves, self.archive, table, done=True)
        table.setModel(model)
        table.setShowGrid(False)
        table.verticalHeader().hide()
        table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(table)
        dialog.exec()

    def undo(self) -> None:
        batch = self._next()
        if self.task or not self.archive or not batch:
            return
        question = tr("Put everything from “{what}” ({when}) back where it was?", what=batch.label, when=when_text(batch.when))
        if QMessageBox.question(self, tr("Undo"), question) == QMessageBox.StandardButton.Yes:
            self.undo_batch(batch)

    def undo_batch(self, batch: Batch) -> None:
        assert self.archive is not None
        history = History(self.archive)
        self.task = Task(lambda stop, progress: history.undo(batch, progress), self)
        self.progress.show()
        self.task.progress.connect(lambda done, total: (self.progress.setRange(0, total), self.progress.setValue(done)))
        self.task.succeeded.connect(self._finished)
        self.task.failed.connect(lambda reason: self._finished(None, reason))
        self._refresh()
        self.task.start()

    def _finished(self, outcome, reason: str = "") -> None:
        if self.task:
            self.task.wait()
            self.task.deleteLater()
        self.task = None
        self.progress.hide()
        self._refresh()
        if reason or outcome.failed:
            box = QMessageBox(QMessageBox.Icon.Warning, tr("Undo"), "", parent=self)
            box.setText(reason or ntr("{n} couldn't be put back.", "{n} couldn't be put back.", len(outcome.failed)))
            if outcome:
                box.setDetailedText(failures_text(outcome))
            box.exec()
        if outcome:
            self.undone.emit(outcome)

    def close_work(self) -> None:
        if self.task:
            self.task.wait()
