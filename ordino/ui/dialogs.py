"""The app's dialogs: checking a batch before it's done, and correcting dates."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QDateTime, QModelIndex, Qt
from PySide6.QtWidgets import (
    QButtonGroup,
    QDateTimeEdit,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QRadioButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from .. import moves
from ..dates import MANUAL, Media
from ..i18n import N_, ntr, tr
from ..library import Archive
from ..moves import FOLDER, History, Outcome, Plan
from .calendar import Calendar
from .common import Task, button, day_text, files_text, hint, when_text

PROBLEMS = {
    moves.MISSING: N_("It isn't there any more: {path}"),
    moves.TAKEN: N_("Something with that name is there already: {path}"),
    moves.TWICE: N_("Two would get the same name: {path}"),
    moves.LONG_NAME: N_("The name is too long for Linux: {path}"),
    moves.LONG_PATH: N_("Some Windows programs can't open a path this long: {path}"),
    moves.NO_SPACE: N_("There isn't enough free space in {path}"),
}


class MovesModel(QAbstractTableModel):
    def __init__(self, plan_moves: list[moves.Move], archive: Archive, parent=None, done: bool = False) -> None:
        super().__init__(parent)
        self.moves, self.archive, self.done = plan_moves, archive, done

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.moves)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else 3

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            if self.done:
                return (tr("Before"), tr("After"), tr("In the folder"))[section]
            return (tr("Now"), tr("Will be"), tr("In the folder"))[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        move = self.moves[index.row()]
        path = move.target if index.column() else move.source
        if role == Qt.ItemDataRole.DisplayRole:
            if index.column() == 2:
                return self.archive.relative(path.parent)
            return f"{path.name}/" if move.kind == FOLDER else path.name
        if role == Qt.ItemDataRole.ToolTipRole:
            return str(path)
        return None


class ApplyDialog(QDialog):
    """Shows every old and new name, and does the plan once the user agrees. outcome tells how it went."""

    def __init__(self, archive: Archive, plan: Plan, problems: list[tuple[str, Path]], parent: QWidget | None = None, step: str = "") -> None:
        super().__init__(parent)
        self.archive, self.plan = archive, plan
        self.outcome: Outcome | None = None
        self.task: Task | None = None
        self.setWindowTitle(" ".join(filter(None, (tr("Check before applying"), step))))
        self.resize(1000, 640)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)
        into = QHBoxLayout()
        name = QLabel(tr("Archive: {name}", name=archive.name), objectName="archiveName")
        if archive.color:
            name.setStyleSheet(f"border-left: 5px solid {archive.color}; padding-left: 9px;")
        into.addWidget(name)
        where = QLabel(str(archive.root), objectName="hint")
        into.addWidget(where, 1)
        if step:
            into.addWidget(QLabel(step, objectName="fieldLabel"))
        layout.addLayout(into)
        folders = len(plan.moves) - plan.files
        parts = [ntr("{n} file", "{n} files", plan.files)] if plan.files else []
        if folders:
            parts.append(ntr("{n} folder", "{n} folders", folders))
        self.title = QLabel(tr("{what} will get new names or places", what=" + ".join(parts)), objectName="cardTitle")
        layout.addWidget(self.title)
        layout.addWidget(hint(tr("Nothing is overwritten or deleted, and you can undo all of it from History.")))
        blocking = [p for p in problems if p[0] in moves.BLOCKING]
        if problems:
            lines = [tr(PROBLEMS[code], path=archive.relative(path)) for code, path in (blocking or problems)[:6]]
            if len(blocking or problems) > 6:
                lines.append(ntr("…and {n} more", "…and {n} more", len(blocking or problems) - 6))
            if blocking:
                lines.insert(0, tr("Go back and fix this first:"))
            label = QLabel("\n".join(lines), objectName="hint" if blocking else "warning", wordWrap=True)
            label.setProperty("error", bool(blocking))
            layout.addWidget(label)
        self.table = QTableView()
        self.table.setModel(MovesModel(plan.moves, archive, self))
        self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.table.setShowGrid(False)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignLeft)
        layout.addWidget(self.table, 1)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)
        self.progress.hide()
        layout.addWidget(self.progress)
        row = QHBoxLayout()
        row.addStretch()
        self.btn_cancel = button(tr("Go back"), self.reject)
        self.btn_apply = button(tr("Apply to “{name}”", name=archive.name).replace("&", "&&"), self.start, primary=True)
        self.btn_apply.setEnabled(bool(plan.moves) and not blocking)
        self.btn_apply.setDefault(True)
        row.addWidget(self.btn_cancel)
        row.addWidget(self.btn_apply)
        layout.addLayout(row)

    def start(self) -> None:
        if self.task or not self.btn_apply.isEnabled():
            return
        history = History(self.archive)
        self.btn_apply.setEnabled(False)
        self.btn_cancel.setText(tr("Stop"))
        self.progress.show()
        self.task = Task(lambda stop, progress: history.apply(self.plan, progress, stop), self)
        self.task.progress.connect(self._on_progress)
        self.task.succeeded.connect(self._finish)
        self.task.failed.connect(self._on_failed)
        self.task.start()

    def _on_progress(self, done: int, total: int) -> None:
        self.progress.setRange(0, total)
        self.progress.setValue(done)

    def _finish(self, outcome: Outcome) -> None:
        self.outcome = outcome
        self._let_go()
        self.accept()

    def _on_failed(self, reason: str) -> None:
        self._finish(Outcome(failed=[(self.archive.root, reason)]))

    def _let_go(self) -> None:
        if self.task:
            self.task.wait()
            self.task = None

    def reject(self) -> None:  # Go back, Stop, Esc or the close button
        if self.task:
            self.task.stop()  # it ends after the file it's on, and _finish closes the window
            self.btn_cancel.setEnabled(False)
            return
        super().reject()


def outcome_text(outcome: Outcome) -> str:
    text = ntr("{n} file or folder is in its place.", "{n} files and folders are in their place.", outcome.done)
    if outcome.stopped:
        text += " " + tr("The rest were left as they were, as you stopped it.")
    if outcome.failed:
        text += " " + ntr("{n} couldn't be moved, and is where it was.", "{n} couldn't be moved, and are where they were.", len(outcome.failed))
    return text


def failures_text(outcome: Outcome) -> str:
    return "\n".join(f"{path}\n    {reason}" for path, reason in outcome.failed[:200])


class FixDatesDialog(QDialog):
    """Corrects when photos were taken: moves a camera's wrong clock, or gives one date to all."""

    def __init__(self, reference: Media, selected: list[Media], everything: list[Media], suggested: datetime | None, parent=None) -> None:
        super().__init__(parent)
        self.reference, self.selected = reference, selected
        self.camera = [m for m in everything if m.camera and m.camera == reference.camera and m.read_date] if reference.read_date else []
        self.setWindowTitle(tr("Correct dates"))
        self.setMinimumWidth(520)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(10)
        layout.addWidget(QLabel(reference.path.name, objectName="cardTitle"))
        said = tr("It says {when}.", when=when_text(reference.taken)) if reference.taken else tr("It doesn't say when it was taken.")
        said += " " + tr("The file was last changed on {when}.", when=when_text(reference.modified))
        layout.addWidget(hint(said))
        layout.addWidget(QLabel(tr("When was this photo really taken?"), objectName="fieldLabel"))
        start = reference.taken if reference.usable_date else suggested or reference.taken or reference.modified
        self.when = QDateTimeEdit(QDateTime(start.replace(microsecond=0)))
        self.when.setDisplayFormat("dd/MM/yyyy  HH:mm:ss")
        self.when.setCalendarPopup(True)
        self.when.setCalendarWidget(Calendar(self.when))
        layout.addWidget(self.when)

        layout.addSpacing(6)
        layout.addWidget(QLabel(tr("Then correct"), objectName="fieldLabel"))
        self.group = QButtonGroup(self)
        self.by_camera = QRadioButton(
            ntr(
                "all {n} photo from {camera}, by as much: its clock was wrong",
                "all {n} photos from {camera}, by as much: its clock was wrong",
                len(self.camera),
                camera=reference.camera,
            )
        )
        dated = [m for m in selected if m.taken]
        self.by_same = QRadioButton(ntr("only the {n} selected, by as much", "only the {n} selected, by as much", len(selected)))
        self.all_equal = QRadioButton(
            ntr("only the {n} selected: they're all from then", "only the {n} selected: they're all from then", len(selected))
        )
        self.all_equal.setToolTip(tr("They keep the order they're in now."))
        for choice in (self.by_camera, self.by_same, self.all_equal):
            self.group.addButton(choice)
            layout.addWidget(choice)
        self.by_camera.setVisible(len(self.camera) > len(selected))
        self.by_same.setVisible(reference.taken is not None and len(dated) == len(selected))
        first = self.by_camera if self.camera and len(self.camera) > len(selected) else None
        (first or (self.by_same if reference.taken and len(dated) == len(selected) else self.all_equal)).setChecked(True)
        layout.addWidget(hint(tr("The photos themselves aren't changed. The archive remembers the corrected dates.")))
        row = QHBoxLayout()
        row.addStretch()
        row.addWidget(button(tr("Cancel"), self.reject))
        ok = button(tr("Correct"), self.accept, primary=True)
        ok.setDefault(True)
        row.addWidget(ok)
        layout.addLayout(row)

    def apply(self) -> list[Media]:
        """Correct the dates, and give the files that changed."""
        when = self.when.dateTime().toPython()
        if self.all_equal.isChecked():
            for number, media in enumerate(self.selected):
                media.fixed, media.source = when + timedelta(seconds=number), MANUAL
            return self.selected
        items = self.camera if self.by_camera.isChecked() else self.selected
        assert self.reference.taken is not None
        shift = when - self.reference.taken.replace(microsecond=0)
        changed = [(m, m.taken + shift) for m in items if m.taken]
        for media, fixed in changed:
            media.fixed, media.source = fixed, MANUAL
        return [m for m, _ in changed]


__all__ = ["ApplyDialog", "FixDatesDialog", "day_text", "failures_text", "files_text", "outcome_text"]
