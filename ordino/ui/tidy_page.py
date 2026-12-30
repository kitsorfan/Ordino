"""Tidy up what's in the archive already, one year at a time: the app proposes, the user approves."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QRadioButton,
    QSplitter,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import backfill, names
from ..backfill import DUPLICATES, LOOSE, RENAME, WRONG_MONTH, Proposal
from ..i18n import N_, ntr, tr
from ..library import Archive
from ..moves import check
from .calendar import DateField
from .common import (
    Flow,
    Task,
    Thumbnails,
    button,
    card,
    day_text,
    files_text,
    from_qdate,
    hint,
    open_path,
    size_text,
    to_qdate,
)
from .dialogs import ApplyDialog
from .places_bar import plain
from .theme import theme
from .viewer import view_folder

SECTIONS = {
    RENAME: N_("Event folders to rename"),
    DUPLICATES: N_("Files that are there twice"),
    LOOSE: N_("Photos outside any event"),
    WRONG_MONTH: N_("Photos that say they're from another month"),
}
NOTES = {
    backfill.FROM_PHOTOS: N_("Date taken from its photos"),
    backfill.NAMED_DAY: N_("Date guessed from its name"),
    backfill.NO_DATE: N_("No date found: set one"),
    backfill.OTHER_MONTH: N_("Its date is from another month than its folder"),
    backfill.SHORTENED: N_("The name is too long, and will be cut"),
    backfill.TOO_LONG: N_("Some paths would be too long for some Windows programs"),
    backfill.ELSEWHERE: N_("Maybe on purpose: you choose"),
}
PROPOSAL = Qt.ItemDataRole.UserRole


def note_text(proposal: Proposal) -> str:
    texts = []
    for code, day in proposal.notes:
        if code == backfill.PHOTOS_DIFFER:
            texts.append(tr("Its photos say {day}", day=day_text(day)) if day else "")
        elif code == backfill.AROUND_MIDNIGHT:
            texts.append(tr("Around midnight, {day}: probably fine", day=day_text(day)) if day else "")
        else:
            texts.append(tr(NOTES[code]))
    if proposal.kind == DUPLICATES:
        texts.insert(0, size_text(proposal.size))
    return " · ".join(filter(None, texts))


def told_apart(folders: list[Path]) -> list[str]:
    """What to call these folders: their names, and the folders above them only as far as they differ."""
    above = os.path.commonpath([folder.parent for folder in folders])
    return [folder.relative_to(above).as_posix() for folder in folders]


class TidyPage(QWidget):
    done = Signal(object)  # Outcome
    sort_these = Signal(list)  # paths, for the sorting page
    binned = Signal(object)  # set[Path]: these went to the recycle bin

    def __init__(self, thumbnails: Thumbnails, settings: QSettings, parent=None) -> None:
        super().__init__(parent)
        self.thumbnails = thumbnails
        self.settings = settings
        self.archive: Archive | None = None
        self.proposals: list[Proposal] = []
        self.task: Task | None = None
        self.next_year: int | None = None  # chosen while another was being read
        self._filling = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)
        self.sync_hint = QWidget()
        sync = QHBoxLayout(self.sync_hint)
        sync.setContentsMargins(0, 0, 0, 0)
        self.sync_text = QLabel(objectName="warning", wordWrap=True)
        sync.addWidget(self.sync_text, 1)
        sync.addWidget(button(tr("Don't show this again"), self._hide_sync_hint))
        self.sync_hint.hide()
        layout.addWidget(self.sync_hint)

        split = QSplitter()
        split.setHandleWidth(10)
        split.setChildrenCollapsible(False)
        layout.addWidget(split, 1)
        left = card()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(8, 12, 8, 8)
        left_layout.addWidget(QLabel("  " + tr("Year"), objectName="fieldLabel"))
        self.years = QListWidget()
        self.years.currentItemChanged.connect(lambda *_: self.scan())
        left_layout.addWidget(self.years)
        split.addWidget(left)

        right = card()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(14, 12, 14, 12)
        head = QHBoxLayout()
        self.title = QLabel(tr("Choose a year to see what could be tidier"), objectName="sectionTitle")
        head.addWidget(self.title, 1)
        self.busy = QProgressBar()
        self.busy.setTextVisible(False)
        self.busy.setFixedSize(160, 8)
        self.busy.hide()
        head.addWidget(self.busy)
        self.btn_all = button(tr("Tick all"), lambda: self.tick_all(True))
        self.btn_none = button(tr("Untick all"), lambda: self.tick_all(False))
        head.addWidget(self.btn_all)
        head.addWidget(self.btn_none)
        right_layout.addLayout(head)
        right_layout.addWidget(hint(tr("What's sure is ticked already. Look at the rest, and tick what you agree with.")))
        self.tree = QTreeWidget()
        self.tree.setColumnCount(3)
        self.tree.setHeaderLabels([tr("Now"), tr("Will be"), tr("Note")])
        self.tree.setRootIsDecorated(True)
        self.tree.setIndentation(16)
        self.tree.setTextElideMode(Qt.TextElideMode.ElideRight)
        header = self.tree.header()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.resizeSection(2, 260)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft)
        self.tree.itemChanged.connect(self._ticked)
        self.tree.currentItemChanged.connect(lambda *_: self._show_editor())
        self.tree.itemDoubleClicked.connect(lambda *_: self.current and open_path(self.current.path))
        right_layout.addWidget(self.tree, 1)

        self.editor = QWidget()
        editor = QHBoxLayout(self.editor)
        editor.setContentsMargins(0, 0, 0, 0)
        self.start = DateField("d MMM yyyy")
        self.end = DateField("d MMM yyyy")
        for field in (self.start, self.end):
            field.picker.archive = lambda: self.archive
        self.several = QCheckBox(tr("until"))
        self.name = QLineEdit()
        self.name.setMaxLength(200)
        editor.addWidget(self.start)
        editor.addWidget(self.several)
        editor.addWidget(self.end)
        editor.addWidget(self.name, 1)
        for signal in (self.start.dateChanged, self.end.dateChanged, self.several.toggled, self.name.textEdited):
            signal.connect(self._edited)
        right_layout.addWidget(self.editor)
        self.choice = QWidget()
        choice = QVBoxLayout(self.choice)
        choice.setContentsMargins(0, 0, 0, 0)
        self.question = hint()
        choice.addWidget(self.question)
        choices = Flow(spacing=18)
        self.keep_all, *self.keep_in = (QRadioButton() for _ in range(3))
        for number, made in enumerate((self.keep_all, *self.keep_in)):
            made.clicked.connect(lambda _=False, number=number: self._choose(number))
            choices.addWidget(made)
        choice.addLayout(choices)
        right_layout.addWidget(self.choice)
        self.actions = QWidget()
        actions = Flow()
        self.actions.setLayout(actions)
        self.btn_view = button(tr("View large"), self.view_photos, tr("See its photos one by one."))
        self.btn_open = button(tr("Open the folder"), lambda: self.current and open_path(self.current.folders[0]))
        self.btn_open_other = button("", lambda: self.current and open_path(self.current.folders[-1]))
        self.btn_sort = button(tr("Sort these into events…"), lambda: self.current and self.sort_these.emit(self.current.files))
        for made in (self.btn_view, self.btn_open, self.btn_open_other, self.btn_sort):
            actions.addWidget(made)
        right_layout.addWidget(self.actions)
        split.addWidget(right)
        split.setSizes([170, 1000])
        split.setStretchFactor(1, 1)

        bottom = QHBoxLayout()
        self.rename_files = QCheckBox(tr("Rename the photos inside too"))
        self.rename_files.setToolTip(
            tr("Gives the photos of the ticked events names such as 2026-12-10_Name_001. Photos in subfolders keep theirs.")
        )
        bottom.addWidget(self.rename_files)
        bottom.addStretch()
        self.count = hint()
        self.count.setWordWrap(False)
        bottom.addWidget(self.count)
        self.btn_apply = button(tr("Check and apply…"), self.preview, primary=True)
        bottom.addWidget(self.btn_apply)
        layout.addLayout(bottom)
        self._show_editor()
        self._refresh()

    # ---------------------------------------------------------------- years

    def set_archive(self, archive: Archive | None) -> None:
        """Show an archive, or the same one again after something changed in it."""
        same = archive is not None and self.archive is not None and archive.root == self.archive.root
        chosen = self.year if same else None
        self.archive = archive
        self.proposals = []
        self.tree.clear()
        self.years.blockSignals(True)
        self.years.clear()
        for number, year in sorted(archive.years.items(), reverse=True) if archive else []:
            item = QListWidgetItem(str(number))
            item.setData(PROPOSAL, number)
            item.setToolTip(ntr("{n} folder", "{n} folders", len(year.events)))
            self.years.addItem(item)
            if number == chosen:
                self.years.setCurrentItem(item)
        self.years.blockSignals(False)
        synced = archive and any((folder / "sync.ffs_db").exists() for folder in (archive.root, *archive.root.parents))
        self.sync_hint.setVisible(bool(synced) and not self.settings.value("sync_hint_hidden", False, type=bool))
        self.sync_text.setText(
            tr(
                "This archive is synced with FreeFileSync. Before renaming a lot, turn on “Detect moved files” there, "
                "or it will copy every renamed file again. A separate backup is a good idea too."
            )
        )
        self._refresh()

    def _hide_sync_hint(self) -> None:
        self.settings.setValue("sync_hint_hidden", True)
        self.sync_hint.hide()

    @property
    def year(self) -> int | None:
        item = self.years.currentItem()
        return item.data(PROPOSAL) if item else None

    def scan(self) -> None:
        archive, year = self.archive, self.year
        if archive is None or year is None:
            return
        if self.task:
            self.next_year = year
            self.task.stop()
            return
        self.title.setText(tr("Reading {year}…", year=year))
        self.tree.clear()
        self.proposals = []
        self._run(lambda stop, progress: backfill.scan_year(archive, year, stop, progress), self._scanned)

    def _run(self, work, then) -> None:
        self.task = Task(work, self)
        self.busy.setRange(0, 0)
        self.busy.show()
        self.task.progress.connect(lambda done, total: (self.busy.setRange(0, total), self.busy.setValue(done)))
        self.task.succeeded.connect(lambda result: self._ran(then, result))
        self.task.failed.connect(lambda reason: self._ran(lambda text: QMessageBox.warning(self, tr("That didn't work"), text), reason))
        self.task.stopped.connect(lambda: self._ran(lambda _: None, None))
        self._refresh()
        self.task.start()

    def _ran(self, then, result) -> None:
        if self.task:
            self.task.wait()
            self.task.deleteLater()
        self.task = None
        self.busy.hide()
        if self.next_year is not None:
            self.next_year = None
            self.scan()
            return
        then(result)
        self._refresh()

    def _scanned(self, proposals: list[Proposal]) -> None:
        self.proposals = proposals
        assert self.archive is not None
        count = sum(not p.only_information for p in proposals)
        self.title.setText(
            ntr("{year}: {n} thing to look at", "{year}: {n} things to look at", count, year=self.year)
            if count
            else tr("{year} is tidy", year=self.year)
        )
        self.tree.blockSignals(True)
        for kind, text in SECTIONS.items():
            rows = [p for p in proposals if p.kind == kind]
            if not rows:
                continue
            section = QTreeWidgetItem([f"{tr(text)} ({len(rows)})"])
            section.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.tree.addTopLevelItem(section)
            section.setFirstColumnSpanned(True)
            font = section.font(0)
            font.setBold(True)
            section.setFont(0, font)
            for proposal in rows:
                item = QTreeWidgetItem()
                item.setData(0, PROPOSAL, proposal)
                section.addChild(item)
                self._show_row(item)
            section.setExpanded(True)
        self.tree.blockSignals(False)
        self._show_editor()

    # ---------------------------------------------------------------- the rows

    @property
    def current(self) -> Proposal | None:
        item = self.tree.currentItem()
        return item.data(0, PROPOSAL) if item else None

    def _show_row(self, item: QTreeWidgetItem) -> None:
        proposal: Proposal = item.data(0, PROPOSAL)
        assert self.archive is not None
        year = self.archive.years[self.year].path if self.year else self.archive.root

        def place(folder: Path) -> str:
            return folder.relative_to(year).as_posix() if folder.is_relative_to(year) else self.archive.relative(folder)

        here = place(proposal.path)
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if proposal.kind == RENAME:
            item.setText(0, proposal.path.name)
            target = backfill.rename_target(self.archive, proposal) if proposal.can_do else None
            text = ""
            if target:
                text = target.name if target.parent == proposal.path.parent else f"{target.parent.name}/{target.name}"
            item.setText(1, text)
        elif proposal.kind == DUPLICATES:
            self._show_duplicates(item, proposal, here)
        else:
            item.setText(0, f"{files_text(len(proposal.files))}: {here}")
        item.setText(2, note_text(proposal))
        for column in range(3):
            item.setToolTip(column, item.text(column))
        if proposal.kind == DUPLICATES:
            item.setToolTip(0, "\n".join(map(place, proposal.folders)))
        item.setForeground(2, QColor(theme().warning if proposal.notes and not proposal.only_information else theme().muted))
        if proposal.can_do:
            flags |= Qt.ItemFlag.ItemIsUserCheckable
            item.setCheckState(0, Qt.CheckState.Checked if proposal.ticked else Qt.CheckState.Unchecked)
        item.setFlags(flags)

    def _show_duplicates(self, item: QTreeWidgetItem, proposal: Proposal, here: str) -> None:
        """Which files are there twice, and what was chosen: a tick is for keeping only one of each."""
        files, count = files_text(len(proposal.files)), len(proposal.files)
        if proposal.keep == proposal.path:
            item.setText(0, tr("{files}, more than once in “{folder}”", files=files, folder=here))
            item.setText(1, tr("Only one of each. The rest go for review") if proposal.ticked else tr("As now"))
            return
        called = dict(zip(proposal.folders, told_apart(proposal.folders)))
        first, second = called.values()
        item.setText(0, tr("{files}: “{first}” and “{second}”", files=files, first=first, second=second))
        only = ntr(
            "Only in “{folder}”. The other copy goes for review",
            "Only in “{folder}”. The other copies go for review",
            count,
            folder=called[proposal.keep],
        )
        item.setText(1, only if proposal.ticked else tr("As now, in both"))

    def _ticked(self, item: QTreeWidgetItem, column: int) -> None:
        proposal = item.data(0, PROPOSAL)
        if proposal and column == 0 and proposal.can_do:
            proposal.ticked = item.checkState(0) == Qt.CheckState.Checked
            if proposal.kind == DUPLICATES:
                self._chosen(item)
            self._refresh()

    def tick_all(self, on: bool) -> None:
        self.tree.blockSignals(True)
        for section in map(self.tree.topLevelItem, range(self.tree.topLevelItemCount())):
            for item in map(section.child, range(section.childCount())):
                proposal = item.data(0, PROPOSAL)
                if proposal.can_do:
                    proposal.ticked = on
                    self._show_row(item)
        self.tree.blockSignals(False)
        self._show_editor()
        self._refresh()

    def _show_editor(self) -> None:
        proposal = self.current
        self.editor.setVisible(bool(proposal and proposal.kind == RENAME))
        self.choice.setVisible(bool(proposal and proposal.kind == DUPLICATES))
        self.actions.setVisible(proposal is not None)
        if not proposal:
            return
        self.btn_open.setText(tr("Open the folder"))
        self.btn_open_other.setVisible(len(proposal.folders) > 1)
        if proposal.kind == DUPLICATES:
            self._show_choice(proposal)
        self.btn_sort.setVisible(proposal.kind in (LOOSE, WRONG_MONTH))
        if proposal.kind == RENAME:
            self._filling = True
            day = proposal.start
            if day is None:
                month = names.month_of_folder(proposal.path.parent.name)
                from datetime import date

                day = date(self.year or 2000, month or 1, 1)
            self.start.setDate(to_qdate(day))
            self.end.setDate(to_qdate(proposal.end or day))
            self.several.setChecked(proposal.end is not None)
            self.end.setEnabled(proposal.end is not None)
            self.name.setText(proposal.title)
            self._filling = False

    def view_photos(self) -> None:
        proposal = self.current
        if proposal and proposal.path.is_dir() and not self.task:
            view_folder(self, self.thumbnails, proposal.path, self._binned, proposal.files)

    def _binned(self, gone: set[Path]) -> None:
        self.binned.emit(gone)  # first, as the folder of an event that has no photos left goes too
        self.forget_files(gone)

    def forget_files(self, gone: set[Path]) -> None:
        """These went to the recycle bin. The proposals stay as they are, ticks and all, but for what was about them."""
        if self.task or not self.proposals:
            return
        chosen = self.current
        for proposal in self.proposals:
            proposal.leave_out(gone)
        self.tree.clear()
        self._scanned([p for p in self.proposals if (p.path.is_dir() if p.kind == RENAME else p.files)])
        for section in map(self.tree.topLevelItem, range(self.tree.topLevelItemCount())):
            for item in map(section.child, range(section.childCount())):
                if item.data(0, PROPOSAL) is chosen:
                    self.tree.setCurrentItem(item)
        self._refresh()

    def _show_choice(self, proposal: Proposal) -> None:
        """Which copies can stay, by the folders they're in, and which of them do."""
        self.question.setText(
            ntr(
                "Which copy stays? The other isn't deleted: it goes to the folder for review.",
                "Which copies stay? The others aren't deleted: they go to the folder for review.",
                len(proposal.files),
            )
        )
        folders = proposal.folders
        apart = len(folders) > 1
        self.keep_all.setText(tr("Keep both") if apart else tr("Keep them all"))
        self.keep_all.setChecked(not proposal.ticked)
        for made, folder, called in zip(self.keep_in, folders, told_apart(folders)):
            short = plain(self.fontMetrics().elidedText(called, Qt.TextElideMode.ElideMiddle, 280))
            made.setText(tr("Only in “{folder}”", folder=short) if apart else tr("Only one of each"))
            made.setToolTip(called if apart else "")
            made.setChecked(proposal.ticked and folder == proposal.keep)
            if apart:
                opens = self.btn_open if folder == folders[0] else self.btn_open_other
                opens.setText(tr("Open “{folder}”", folder=short))
        self.keep_in[1].setVisible(apart)

    def _choose(self, number: int) -> None:
        """Keep all the copies, for 0, or else only those in the first folder, or in the second."""
        proposal, item = self.current, self.tree.currentItem()
        if self.task or not proposal or proposal.kind != DUPLICATES:
            self._show_editor()  # a plan is being made of what was chosen before, so that's still what holds
            return
        proposal.ticked = number > 0
        if number and proposal.folders[number - 1] != proposal.keep:
            proposal.swap()
        self._chosen(item)
        self._refresh()

    def _chosen(self, item: QTreeWidgetItem) -> None:
        item.data(0, PROPOSAL).notes = []  # it's what the user says now
        self.tree.blockSignals(True)
        self._show_row(item)
        self.tree.blockSignals(False)
        self._show_editor()

    def _edited(self, *_) -> None:
        proposal, item = self.current, self.tree.currentItem()
        if self._filling or not proposal or proposal.kind != RENAME or not self.archive:
            return
        proposal.title = self.name.text()
        proposal.start = from_qdate(self.start.date())
        end = from_qdate(self.end.date())
        proposal.end = end if self.several.isChecked() and end > proposal.start else None
        self.end.setEnabled(self.several.isChecked())
        proposal.notes = []  # it's what the user says now
        proposal.ticked = proposal.can_do
        backfill.refresh_length_notes(self.archive, proposal)
        self.tree.blockSignals(True)
        self._show_row(item)
        self.tree.blockSignals(False)
        self._refresh()

    def _refresh(self) -> None:
        ticked = [p for p in self.proposals if p.ticked and p.can_do]
        self.count.setText(ntr("{n} ticked", "{n} ticked", len(ticked)) if self.proposals else "")
        self.btn_apply.setEnabled(bool(ticked) and self.task is None)
        for made in (self.btn_all, self.btn_none):
            made.setEnabled(any(p.can_do for p in self.proposals))

    # ---------------------------------------------------------------- applying

    def preview(self) -> None:
        archive = self.archive
        ticked = [p for p in self.proposals if p.ticked and p.can_do]
        if self.task or not archive or not ticked:
            return
        label, inside = tr("Tidy up {year}", year=self.year), self.rename_files.isChecked()

        def work(stop, progress):
            plan = backfill.make_plan(archive, ticked, label, inside)
            return plan, check(plan)

        self._run(work, self._show_plan)

    def _show_plan(self, made) -> None:
        assert self.archive is not None
        dialog = ApplyDialog(self.archive, *made, self)
        if dialog.exec() and dialog.outcome:
            self.done.emit(dialog.outcome)

    def close_work(self) -> None:
        self.next_year = None
        if self.task:
            self.task.stop()
            self.task.wait()


