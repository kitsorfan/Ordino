"""Sort new photos: they come in as suggested events, and go out into the archive."""

from __future__ import annotations

from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import (
    QAbstractListModel,
    QItemSelectionModel,
    QMimeData,
    QModelIndex,
    QRect,
    QSettings,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import QBrush, QColor, QFontMetrics, QIcon, QKeySequence, QPainter, QPen, QPixmap, QPolygon, QShortcut
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDateEdit,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QProgressBar,
    QRadioButton,
    QSplitter,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from .. import dates, grouping, names
from ..backfill import free_name, read_many
from ..dates import MEDIA_TYPES, Media, is_media
from ..dupes import mark_duplicates
from ..grouping import Group, Target
from ..i18n import N_, ntr, tr
from ..library import Archive, Event, list_dir, walk_media
from ..moves import COPY, Move, Outcome, Plan, check, plan_event
from .common import Task, Thumbnails, button, card, days_text, files_text, from_qdate, hint, open_path, to_qdate, when_text
from .dialogs import ApplyDialog, FixDatesDialog
from .theme import theme

MIME = "application/x-ordino-photos"
GAPS = (
    (3, N_("3 hours")),
    (8, N_("8 hours")),
    (24, N_("a day")),
    (48, N_("2 days")),
    (96, N_("4 days")),
)
DOUBTS = {
    dates.NO_DATE: N_("It doesn't say when it was taken."),
    dates.FUTURE: N_("Its date is in the future."),
    dates.TOO_OLD: N_("Its date is too old for a digital photo."),
    dates.RESET: N_("It says 1 January: the camera's clock had probably started again."),
    dates.CONFLICT: N_("Its name gives another date than the camera."),
    dates.EARLIER_FILE: N_("The file is older than the date the camera gives."),
    dates.ODD: N_("This camera's date is far from all the others."),
}

PlanFor = tuple[Archive, Plan, list[tuple[str, Path]]]


class PhotoModel(QAbstractListModel):
    def __init__(self, thumbnails: Thumbnails, parent=None) -> None:
        super().__init__(parent)
        self.items: list[Media] = []
        self.thumbnails = thumbnails
        self._rows: dict[Path, int] = {}
        thumbnails.changed.connect(self._on_thumbnail)

    def show(self, items: list[Media]) -> None:
        self.beginResetModel()
        self.items = list(items)
        self._rows = {m.path: row for row, m in enumerate(self.items)}
        self.endResetModel()

    def _on_thumbnail(self, path: Path) -> None:
        if (row := self._rows.get(path)) is not None:
            index = self.index(row)
            self.dataChanged.emit(index, index)

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.items)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        media = self.items[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return media.path.name
        if role == Qt.ItemDataRole.UserRole:
            return media
        if role == Qt.ItemDataRole.ToolTipRole:
            lines = [media.path.name, when_text(media.taken) if media.taken else tr("No date")]
            if media.camera:
                lines.append(media.camera)
            if media.fixed:
                lines.append(tr("You corrected its date."))
            elif media.doubts:
                lines += [tr(DOUBTS[d]) for d in sorted(media.doubts)]
            if media.duplicate_of:
                lines.append(tr("The same as {path}", path=media.duplicate_of))
            return "\n".join(lines)
        return None

    def flags(self, index):
        return super().flags(index) | Qt.ItemFlag.ItemIsDragEnabled

    def mimeTypes(self) -> list[str]:
        return [MIME]

    def mimeData(self, indexes) -> QMimeData:
        data = QMimeData()
        data.setData(MIME, b"1")  # the drop asks the grid what's selected
        return data


class PhotoDelegate(QStyledItemDelegate):
    CELL = QSize(150, 158)

    def __init__(self, thumbnails: Thumbnails, parent=None) -> None:
        super().__init__(parent)
        self.thumbnails = thumbnails

    def sizeHint(self, option, index) -> QSize:
        return self.CELL

    def paint(self, painter: QPainter, option, index) -> None:
        media: Media = index.data(Qt.ItemDataRole.UserRole)
        look = theme()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        cell = option.rect.adjusted(4, 4, -4, -4)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        if selected or option.state & QStyle.StateFlag.State_MouseOver:
            tint = QColor(look.accent)
            tint.setAlphaF(0.24 if selected else 0.08)
            painter.setBrush(tint)
            painter.setPen(QPen(QColor(look.accent), 1.5) if selected else Qt.PenStyle.NoPen)
            painter.drawRoundedRect(cell, 8, 8)
        frame = cell.adjusted(6, 6, -6, -24)
        pixmap = self.thumbnails.get(media.path)
        if pixmap:
            size = pixmap.size().scaled(frame.size(), Qt.AspectRatioMode.KeepAspectRatio)
            place = QRect(0, 0, size.width(), size.height())
            place.moveCenter(frame.center())
            painter.drawPixmap(place, pixmap)
        else:
            place = frame
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(look.track))
            painter.drawRoundedRect(frame, 6, 6)
            painter.setPen(QColor(look.muted))
            if not media.is_video:
                painter.drawText(frame, Qt.AlignmentFlag.AlignCenter, media.path.suffix[1:].upper())
        if media.is_video:
            middle = frame.center()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(0, 0, 0, 130))
            painter.drawEllipse(middle, 18, 18)
            painter.setBrush(QBrush(QColor("white")))
            painter.drawPolygon(QPolygon([middle + QPoint(-5, -8), middle + QPoint(-5, 8), middle + QPoint(9, 0)]))
        if media.doubtful or media.fixed:
            spot = QRect(place.right() - 20, place.top() + 3, 18, 18)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(look.success if media.fixed else look.warning))
            painter.drawEllipse(spot)
            painter.setPen(QColor("white" if media.fixed or look.name == "light" else "black"))
            painter.drawText(spot, Qt.AlignmentFlag.AlignCenter, "✓" if media.fixed else "!")
        font = painter.font()
        font.setPointSizeF(8.5)
        painter.setFont(font)
        caption = cell.adjusted(4, cell.height() - 22, -4, -3)
        painter.setPen(QColor(look.warning if media.doubtful else look.muted))
        text = f"{media.taken:%d/%m/%y  %H:%M}" if media.taken else media.path.name
        text = QFontMetrics(font).elidedText(text, Qt.TextElideMode.ElideMiddle, caption.width())
        painter.drawText(caption, Qt.AlignmentFlag.AlignCenter, text)
        painter.restore()


class GroupList(QListWidget):
    """The suggested events. Photos can be dropped on one."""

    dropped = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.setAcceptDrops(True)
        self.setIconSize(QSize(52, 52))
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setWordWrap(True)
        self.setSpacing(1)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasFormat(MIME) and self.itemAt(event.position().toPoint()):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event) -> None:
        if item := self.itemAt(event.position().toPoint()):
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            row = self.row(item)
            QTimer.singleShot(0, lambda: self.dropped.emit(row))


class SortPage(QWidget):
    done = Signal(object, list)  # Outcome, and the archives it was in
    other_archive = Signal(object)  # Path: show this archive, as the chosen event is for it
    temp_chosen = Signal(object)  # Path

    def __init__(self, thumbnails: Thumbnails, settings: QSettings, parent=None) -> None:
        super().__init__(parent)
        self.settings = settings
        self.thumbnails = thumbnails
        self.archive: Archive | None = None  # the one the form is about
        self.picked: Archive | None = None  # the one the user chose last, for the events to come
        self.archives: dict[Path, Archive] = {}
        self.temp: Path | None = None
        self.items: list[Media] = []
        self.groups: list[Group] = []
        self.task: Task | None = None
        self.waiting: list[Path] = []
        self.existing: Event | None = None  # the event picked from the list, if the form still says the same
        self._filling = False
        self.setAcceptDrops(True)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack)
        self.stack.addWidget(self._build_empty())
        self.stack.addWidget(self._build_work())

    # ---------------------------------------------------------------- building

    def _build_empty(self) -> QWidget:
        zone = QFrame(objectName="dropZone")
        layout = QVBoxLayout(zone)
        layout.addStretch()
        self.empty_title = QLabel(objectName="dropTitle")
        self.empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty_title)
        self.empty_hint = hint()
        self.empty_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.empty_hint)
        row = QHBoxLayout()
        row.addStretch()
        self.btn_temp = button("", self.read_temp, primary=True)
        row.addWidget(self.btn_temp)
        self.btn_other = button(tr("Another folder…"), self.choose_folder)
        row.addWidget(self.btn_other)
        row.addWidget(button(tr("Choose photos…"), self.choose_files))
        row.addStretch()
        layout.addSpacing(10)
        layout.addLayout(row)
        self.empty_progress = QProgressBar()
        self.empty_progress.setTextVisible(False)
        self.empty_progress.setFixedHeight(8)
        self.empty_progress.setFixedWidth(360)
        self.empty_progress.hide()
        layout.addSpacing(16)
        layout.addWidget(self.empty_progress, 0, Qt.AlignmentFlag.AlignCenter)
        layout.addStretch()
        self.set_temp(None)
        return zone

    def _build_work(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(button(tr("Add a folder…"), self.choose_folder))
        top.addWidget(button(tr("Add photos…"), self.choose_files))
        top.addSpacing(12)
        top.addWidget(QLabel(tr("New event when nothing was taken for"), objectName="hint"))
        self.gap = QComboBox()
        for hours, text in GAPS:
            self.gap.addItem(tr(text), hours)
        self.gap.setCurrentIndex(max(0, self.gap.findData(self.settings.value("gap_hours", 8, type=int))))
        self.gap.activated.connect(self._gap_chosen)
        top.addWidget(self.gap)
        top.addSpacing(12)
        self.by_folder = QCheckBox(tr("One event per subfolder"))
        self.by_folder.setToolTip(tr("Photos in a subfolder with a name, such as “Trip to Crete”, are suggested as one event with that name."))
        self.by_folder.setChecked(self.settings.value("by_folder", True, type=bool))
        self.by_folder.toggled.connect(self._by_folder_chosen)
        top.addWidget(self.by_folder)
        top.addStretch()
        self.busy = QProgressBar()
        self.busy.setTextVisible(False)
        self.busy.setFixedSize(160, 8)
        self.busy.hide()
        top.addWidget(self.busy)
        top.addWidget(button(tr("Clear the list"), self.clear, tr("Empties this list. The files stay where they are.")))
        layout.addLayout(top)

        split = QSplitter()
        split.setHandleWidth(10)
        split.setChildrenCollapsible(False)
        layout.addWidget(split, 1)

        left = card()
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(8, 12, 8, 8)
        left_layout.addWidget(QLabel("  " + tr("Suggested events"), objectName="fieldLabel"))
        self.group_list = GroupList()
        self.group_list.currentRowChanged.connect(self._group_chosen)
        self.group_list.dropped.connect(self._dropped_on)
        left_layout.addWidget(self.group_list)
        split.addWidget(left)

        middle = card()
        middle_layout = QVBoxLayout(middle)
        middle_layout.setContentsMargins(14, 12, 8, 8)
        self.summary = QLabel(objectName="sectionTitle")
        middle_layout.addWidget(self.summary)
        tools = QHBoxLayout()
        tools.setSpacing(6)
        self.btn_new = button(tr("New event"), self.new_group, tr("Make an event of the selected photos."))
        self.btn_split = button(tr("Split here"), self.split_here, tr("The selected photo and all after it become another event."))
        self.btn_join = button(tr("Join with previous"), self.join_previous, tr("Add all of these to the event above."))
        self.btn_dates = button(tr("Correct dates…"), self.fix_dates, tr("For the selected photos, or for a camera whose clock was wrong."))
        self.btn_include = button(tr("Sort them anyway"), self.include_duplicates, tr("Treat the selected duplicates like the other photos."))
        self.btn_remove = button(tr("Leave out"), self.remove_selected, tr("Take the selected photos off this list. The files stay where they are."))
        for made in (self.btn_new, self.btn_split, self.btn_join, self.btn_dates, self.btn_include, self.btn_remove):
            tools.addWidget(made)
        tools.addStretch()
        middle_layout.addLayout(tools)
        self.model = PhotoModel(self.thumbnails, self)
        self.grid = QListView()
        self.grid.setModel(self.model)
        self.grid.setItemDelegate(PhotoDelegate(self.thumbnails, self.grid))
        self.grid.setViewMode(QListView.ViewMode.IconMode)
        self.grid.setResizeMode(QListView.ResizeMode.Adjust)
        self.grid.setMovement(QListView.Movement.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.grid.setDragEnabled(True)
        self.grid.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.grid.setMouseTracking(True)
        self.grid.doubleClicked.connect(lambda index: open_path(self.model.items[index.row()].path))
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._grid_menu)
        self.grid.selectionModel().selectionChanged.connect(lambda *_: self._refresh_buttons())
        self.model.modelReset.connect(self._refresh_buttons)
        QShortcut(QKeySequence.StandardKey.Delete, self.grid, self.remove_selected, context=Qt.ShortcutContext.WidgetShortcut)
        middle_layout.addWidget(self.grid, 1)
        split.addWidget(middle)

        split.addWidget(self._build_form())
        split.setSizes([260, 640, 340])
        split.setStretchFactor(1, 1)

        bottom = QHBoxLayout()
        self.how = QComboBox()
        self.how.addItem(tr("Move the files to the archives"), "move")
        self.how.addItem(tr("Copy them, and keep the originals"), "copy")
        self.how.setCurrentIndex(max(0, self.how.findData(self.settings.value("how", "move"))))
        self.how.activated.connect(self._how_chosen)
        bottom.addWidget(self.how)
        self.aside = QCheckBox(tr("Move duplicates to a folder for review"))
        self.aside.setChecked(self.settings.value("aside", True, type=bool))
        self.aside.toggled.connect(lambda on: (self.settings.setValue("aside", on), self._refresh_buttons()))
        bottom.addWidget(self.aside)
        bottom.addStretch()
        self.ready_label = hint()
        self.ready_label.setWordWrap(False)
        bottom.addWidget(self.ready_label)
        self.btn_apply = button(tr("Check and apply…"), self.preview, primary=True)
        bottom.addWidget(self.btn_apply)
        layout.addLayout(bottom)
        return page

    def _build_form(self) -> QWidget:
        form = card()
        layout = QVBoxLayout(form)
        layout.setContentsMargins(16, 12, 16, 14)
        layout.setSpacing(8)
        layout.addWidget(QLabel(tr("Which event is it?"), objectName="sectionTitle"))
        kinds = QHBoxLayout()
        self.is_event = QRadioButton(tr("An event"))
        self.is_topic = QRadioButton(tr("A general topic"))
        self.is_topic.setToolTip(tr("For photos that aren't from one event, such as funny pictures or screenshots."))
        self.is_event.setChecked(True)
        self.is_event.toggled.connect(self._kind_changed)
        kinds.addWidget(self.is_event)
        kinds.addWidget(self.is_topic)
        kinds.addStretch()
        layout.addLayout(kinds)

        layout.addWidget(QLabel(tr("Date"), objectName="fieldLabel"))
        self.start = QDateEdit()
        self.end = QDateEdit()
        for field in (self.start, self.end):
            field.setCalendarPopup(True)
            field.setDisplayFormat("ddd d MMM yyyy")
            field.dateChanged.connect(self._form_changed)
        layout.addWidget(self.start)
        self.date_note = QLabel(objectName="warning", wordWrap=True)
        self.date_note.hide()
        layout.addWidget(self.date_note)
        self.several = QCheckBox(tr("Several days, until"))
        self.several.setToolTip(tr("Off: only the first day goes in the names. On: each photo's name has its own day."))
        self.several.toggled.connect(self._form_changed)
        layout.addWidget(self.several)
        layout.addWidget(self.end)

        self.near_label = QLabel(objectName="fieldLabel", wordWrap=True)
        layout.addWidget(self.near_label)
        self.near = QListWidget()
        self.near.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.near.itemClicked.connect(self._existing_chosen)
        layout.addWidget(self.near, 1)

        layout.addWidget(QLabel(tr("Name"), objectName="fieldLabel"))
        self.title = QLineEdit()
        self.title.setPlaceholderText(tr("Such as: Odysseus's birthday"))
        self.title.setMaxLength(150)
        self.title.textEdited.connect(self._form_changed)
        self.title.returnPressed.connect(self.set_event)
        layout.addWidget(self.title)
        self.example = QLabel(objectName="preview", wordWrap=True)
        self.example.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.example)
        row = QHBoxLayout()
        self.btn_unset = button(tr("Not yet"), self.unset_event, tr("Leave these photos where they are for now."))
        self.btn_set = button("", self.set_event)
        self.btn_set.setMinimumHeight(38)
        row.addWidget(self.btn_unset)
        row.addWidget(self.btn_set, 1)
        layout.addLayout(row)
        return form

    # ---------------------------------------------------------------- bringing files in

    def set_temp(self, folder: Path | None) -> None:
        self.temp = folder
        self.btn_other.setVisible(folder is not None)
        if folder:
            self.empty_title.setText(tr("Sort the photos in “{folder}”", folder=folder.name or str(folder)))
            self.btn_temp.setText(tr("Read the temp folder"))
            text = tr("Or drop another folder here. Each event can go to a different archive.")
        else:
            self.empty_title.setText(tr("Where do new photos wait to be sorted?"))
            self.btn_temp.setText(tr("Choose the temp folder…"))
            text = tr("From a camera, a phone or a shared album. They'll be suggested as events by when they were taken.")
        self.empty_hint.setText(text)

    def read_temp(self) -> None:
        if not self.temp:
            self.temp_chosen.emit(None)
        elif not self.temp.is_dir():
            QMessageBox.warning(self, tr("The temp folder isn't there"), tr("Is its disk connected? {path}", path=self.temp))
        else:
            self.add([self.temp])

    def set_archives(self, archives: dict[Path, Archive]) -> None:
        self.archives = archives
        self.forget_targets({g.target.archive for g in self.groups if g.target} - set(archives))

    def forget_targets(self, roots) -> None:
        """Ask again about the events for these archives: their folders may be others now."""
        for group in self.groups:
            if group.target and group.target.archive in roots:
                group.target = None
        if self.items:
            self._refresh_list()

    def set_archive(self, archive: Archive | None, user_chose: bool = True) -> None:
        self.archive = archive
        if user_chose:
            self.picked = archive
        if archive:
            completer = QCompleter(archive.titles(), self)
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
            completer.activated.connect(lambda _: QTimer.singleShot(0, self._form_changed))
            self.title.setCompleter(completer)
            if user_chose and self.group and not self.group.target:
                self._filling = True
                topic = self._probably_topic(self.group)
                self.is_topic.setChecked(topic)
                self.is_event.setChecked(not topic)
                self._filling = False
        self._form_changed()

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls() and self.archive:
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        self.add([Path(url.toLocalFile()) for url in event.mimeData().urls() if url.isLocalFile()])

    def choose_folder(self) -> None:
        from .common import ask_folder

        if folder := ask_folder(self, tr("Which folder has the photos?"), str(self.settings.value("last_source", ""))):
            self.settings.setValue("last_source", str(folder))
            self.add([folder])

    def choose_files(self) -> None:
        kinds = " ".join(f"*{kind}" for kind in sorted(MEDIA_TYPES))
        found, _ = QFileDialog.getOpenFileNames(
            self, tr("Which photos?"), str(self.settings.value("last_source", "")), tr("Photos and videos ({kinds})", kinds=kinds)
        )
        if found:
            self.settings.setValue("last_source", str(Path(found[0]).parent))
            self.add([Path(name) for name in found])

    def add(self, paths: list[Path]) -> None:
        """Read files and folders, and suggest events for what's new."""
        if not paths or not self.archive:
            return
        if any(path.is_dir() and (path == root or path in root.parents) for path in paths for root in self.archives):
            QMessageBox.information(self, tr("That's the archive itself"), tr("To go through what's in the archive already, use Tidy up."))
            return
        if self.task:
            self.waiting += paths
            return
        archive, archives = self.archive, list(self.archives.values())
        known, before = {m.path for m in self.items}, list(self.items)

        def work(stop, progress):
            found: dict[Path, Path | None] = {}  # and the subfolder that's its event
            for path in paths:
                if path.is_dir():
                    found.update((file, grouping.event_folder(file, path)) for file in walk_media(path))
                elif is_media(path):
                    found.setdefault(path, None)
            new = read_many([p for p in found if p not in known], archive, stop, progress)
            for media in new:
                media.event_folder = found.get(media.path)
            mark_duplicates(before + new, *archives, stop=stop)
            return new

        self._run(work, self._added)

    def _run(self, work, then) -> None:
        self.task = Task(work, self)
        for bar in (self.busy, self.empty_progress):
            bar.setRange(0, 0)
            bar.show()
            self.task.progress.connect(lambda done, total, bar=bar: (bar.setRange(0, total), bar.setValue(done)))
        self.task.succeeded.connect(lambda result: self._ran(then, result))
        self.task.failed.connect(lambda reason: self._ran(self._failed, reason))
        self.task.stopped.connect(lambda: self._ran(lambda _: None, None))
        self._refresh_buttons()
        self.task.start()

    def _ran(self, then, result) -> None:
        if self.task:
            self.task.wait()
            self.task.deleteLater()
        self.task = None
        self.busy.hide()
        self.empty_progress.hide()
        then(result)
        self._refresh_buttons()
        if self.waiting and not self.task:
            paths, self.waiting = self.waiting, []
            self.add(paths)

    def _failed(self, reason: str) -> None:
        QMessageBox.warning(self, tr("That didn't work"), reason)

    @property
    def gap_time(self) -> timedelta:
        return timedelta(hours=self.gap.currentData())

    def _added(self, new: list[Media]) -> None:
        if not new:
            QMessageBox.information(self, tr("Nothing new"), tr("There are no photos or videos there that aren't in the list already."))
            return
        self.items += new
        dates.doubt_together(self.items)
        sortable = [m for m in new if not m.duplicate_of]
        self.groups = [g for g in self.groups if not g.duplicates]
        self.groups = grouping.put_back(self.groups, sortable, self.gap_time, self.by_folder.isChecked())
        for group in self.groups:  # a duplicate found just now of one that was in a group already
            group.items = [m for m in group.items if not m.duplicate_of]
        self._gather_duplicates()
        self._refresh_list(select=0)

    def _gather_duplicates(self) -> None:
        self.groups = [g for g in self.groups if g.items and not g.duplicates]
        if twins := [m for m in self.items if m.duplicate_of]:
            self.groups.append(Group(twins, dated=False, duplicates=True))

    def _gap_chosen(self) -> None:
        self.settings.setValue("gap_hours", self.gap.currentData())
        kept = [g for g in self.groups if g.target or g.duplicates]
        free = [m for g in self.groups if g not in kept for m in g.items]
        self.groups = grouping.in_order([g for g in kept if not g.duplicates] + grouping.suggest(free, self.gap_time, self.by_folder.isChecked()))
        self._gather_duplicates()
        self._refresh_list(select=0)

    def _by_folder_chosen(self, on: bool) -> None:
        self.settings.setValue("by_folder", on)
        self._gap_chosen()

    def clear(self) -> None:
        if any(g.target for g in self.groups) and not self._sure(tr("The events you chose haven't been applied yet. Clear the list anyway?")):
            return
        self.items, self.groups = [], []
        self._refresh_list()

    def _sure(self, question: str) -> bool:
        return QMessageBox.question(self, tr("Are you sure?"), question) == QMessageBox.StandardButton.Yes

    # ---------------------------------------------------------------- the list of groups

    @property
    def group(self) -> Group | None:
        row = self.group_list.currentRow()
        return self.groups[row] if 0 <= row < len(self.groups) else None

    def _group_title(self, group: Group) -> str:
        if group.duplicates:
            return tr("Duplicates")
        if not group.dated and not group.target:
            return tr("Without a sure date")
        if days := group.days:
            return days_text(*days)
        return tr("No date")

    def _refresh_list(self, select: int | Group | None = None) -> None:
        """Show the groups again, with one of them chosen."""
        if select is None:
            select = self.group_list.currentRow()
        if isinstance(select, Group):
            select = self.groups.index(select) if select in self.groups else 0
        self.group_list.blockSignals(True)
        self.group_list.clear()
        for group in self.groups:
            second = files_text(len(group.items))
            if group.target:
                second = f"✓ {group.target.title} · {second}\n→ {self._archive_of(group).name}"
            elif doubtful := sum(m.doubtful for m in group.items):
                second += " · " + ntr("{n} to check", "{n} to check", doubtful) if group.dated else ""
            title = self._group_title(group)
            if group.name and not group.target:
                title, second = group.name, f"{title}\n{second}"
            item = QListWidgetItem(f"{title}\n{second}")
            item.setToolTip(item.text())
            item.setIcon(self._cover(group))
            if group.target:
                item.setForeground(QColor(theme().success))
            self.group_list.addItem(item)
        self.group_list.blockSignals(False)
        self.stack.setCurrentIndex(1 if self.items else 0)
        if self.groups:
            self.group_list.setCurrentRow(max(0, min(select, len(self.groups) - 1)))
        self._group_chosen(self.group_list.currentRow())

    def _archive_of(self, group: Group) -> Archive:
        assert group.target and group.target.archive
        return self.archives[group.target.archive]

    def _cover(self, group: Group) -> QIcon:
        side = 52
        canvas = QPixmap(side * 2, side * 2)
        canvas.fill(Qt.GlobalColor.transparent)
        first = next((m for m in group.items if not m.is_video), None)
        pixmap = self.thumbnails.get(first.path) if first else None
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if pixmap:
            square = min(pixmap.width(), pixmap.height())
            source = QRect((pixmap.width() - square) // 2, (pixmap.height() - square) // 2, square, square)
            painter.drawPixmap(canvas.rect(), pixmap, source)
        else:
            painter.fillRect(canvas.rect(), QColor(theme().track))
        if group.target:
            painter.fillRect(0, 0, 14, canvas.height(), QColor(self._archive_of(group).color or theme().success))
        painter.end()
        return QIcon(canvas)

    def refresh_cover(self, path: Path) -> None:
        for row, group in enumerate(self.groups):
            first = next((m for m in group.items if not m.is_video), None)
            if first and first.path == path and (item := self.group_list.item(row)):
                item.setIcon(self._cover(group))

    def _group_chosen(self, _row: int) -> None:
        group = self.group
        wanted = self._archive_of(group) if group and group.target else self.picked
        if wanted and wanted is not self.archive:
            self.other_archive.emit(wanted.root)
        self.model.show(group.items if group else [])
        self.grid.scrollToTop()
        if group:
            name = f"{group.name} · " if group.name and not group.target else ""
            text = f"{name}{self._group_title(group)} · {files_text(len(group.items))}"
            self.summary.setText(text)
            self._fill_form(group)
        self._refresh_buttons()

    def selected(self) -> list[Media]:
        rows = sorted(index.row() for index in self.grid.selectionModel().selectedIndexes())
        return [self.model.items[row] for row in rows]

    def _refresh_buttons(self) -> None:
        group, chosen = self.group, len(self.grid.selectionModel().selectedIndexes())
        free = self.task is None and group is not None
        twins = bool(group and group.duplicates)
        row = self.group_list.currentRow()
        self.btn_new.setEnabled(free and not twins and 0 < chosen < len(self.model.items))
        self.btn_split.setEnabled(free and not twins and chosen > 0 and self._first_selected() > 0)
        self.btn_join.setEnabled(free and not twins and row > 0)
        self.btn_dates.setEnabled(free and not twins)
        self.btn_include.setVisible(twins)
        self.btn_include.setEnabled(free)
        self.by_folder.setEnabled(self.task is None)
        self.gap.setEnabled(self.task is None)
        for made in (self.btn_new, self.btn_split, self.btn_join, self.btn_dates):
            made.setVisible(not twins)
        self.btn_remove.setEnabled(free and chosen > 0)
        self.btn_set.setEnabled(free and not twins and bool(names.clean(self.title.text())))
        self.btn_unset.setVisible(bool(group and group.target))
        ready = [g for g in self.groups if g.target]
        files = sum(len(g.items) for g in ready)
        self.aside.setVisible(any(g.duplicates for g in self.groups) and self.how.currentData() == "move")
        aside = self.aside.isVisibleTo(self) and self.aside.isChecked()
        counts = Counter(self._archive_of(g).name for g in ready)
        self.ready_label.setText(
            ntr("{n} event ready, {files}", "{n} events ready, {files}", len(ready), files=files_text(files))
            + "  →  "
            + ", ".join(f"{name} ({n})" if len(counts) > 1 else name for name, n in counts.items())
            if ready
            else ""
        )
        if self.archive:
            self.btn_set.setText(tr("To “{archive}”", archive=self.archive.name).replace("&", "&&"))
            color = self.archive.color or theme().accent
            self.btn_set.setStyleSheet(
                f"QPushButton:enabled {{ background: {color}; border-color: {color}; color: white; font-weight: 700; }}"
                f"QPushButton:enabled:hover {{ background: {QColor(color).darker(112).name()}; }}"
            )
            self.btn_set.setToolTip(tr("Put these photos in this event of “{archive}”. Nothing moves until you check and apply.", archive=self.archive.name))
        self.btn_apply.setEnabled(self.task is None and (bool(ready) or aside))

    def _first_selected(self) -> int:
        return min((i.row() for i in self.grid.selectionModel().selectedIndexes()), default=0)

    # ---------------------------------------------------------------- changing the groups

    def new_group(self) -> None:
        chosen, group = self.selected(), self.group
        if not chosen or not group:
            return
        group.items = [m for m in group.items if m not in chosen]
        self._now_in(chosen, None)
        made = Group(chosen, dated=any(m.taken for m in chosen))
        self.groups = [g for g in [*self.groups, made] if g.items]
        self._reorder()
        self._refresh_list(select=made)

    def split_here(self) -> None:
        group, row = self.group, self._first_selected()
        if not group or not row:
            return
        rest = Group(group.items[row:], name=group.name)
        self._now_in(rest.items, None)
        rest.dated = group.dated and any(m.usable_date for m in rest.items)
        group.items = group.items[:row]
        self.groups.insert(self.groups.index(group) + 1, rest)
        self._refresh_list(select=rest)

    def join_previous(self) -> None:
        row, group = self.group_list.currentRow(), self.group
        if row > 0 and group:
            before = self.groups[row - 1]
            before.items += group.items
            self._now_in(group.items, before.folder)
            before.sort()
            self.groups.remove(group)
            self._refresh_list(select=before)

    @staticmethod
    def _now_in(items: list[Media], folder: Path | None) -> None:
        """The user moved these: correcting their dates mustn't put them back with their subfolder's."""
        for media in items:
            media.event_folder = folder

    def _reorder(self) -> None:
        twins = [g for g in self.groups if g.duplicates]
        self.groups = grouping.in_order([g for g in self.groups if not g.duplicates]) + twins

    def _dropped_on(self, row: int) -> None:
        if 0 <= row < len(self.groups) and row != self.group_list.currentRow():
            self.move_to(self.groups[row])

    def move_to(self, target: Group) -> None:
        chosen, group = self.selected(), self.group
        if not chosen or not group or target.duplicates or group.duplicates:
            return
        group.items = [m for m in group.items if m not in chosen]
        target.items += chosen
        self._now_in(chosen, target.folder)
        target.sort()
        self.groups = [g for g in self.groups if g.items]
        self._refresh_list(select=group if group.items else target)

    def include_duplicates(self) -> None:
        chosen = self.selected() or list(self.model.items)
        for media in chosen:
            media.duplicate_of, media.keep_anyway = None, True
        self.groups = grouping.put_back([g for g in self.groups if not g.duplicates], chosen, self.gap_time, self.by_folder.isChecked())
        self._gather_duplicates()
        self._refresh_list(select=next((g for g in self.groups if chosen[0] in g.items), 0))

    def remove_selected(self) -> None:
        gone = set(self.selected())
        if gone and self.task is None:
            self._forget(gone)
            self._refresh_list()

    def _forget(self, gone: set[Media]) -> None:
        self.items = [m for m in self.items if m not in gone]
        for group in self.groups:
            group.items = [m for m in group.items if m not in gone]
        self.groups = [g for g in self.groups if g.items]

    def fix_dates(self) -> None:
        group = self.group
        if not group:
            return
        chosen = self.selected() or list(group.items)
        sure = [g.first for g in self.groups if g.first and g is not group and not g.duplicates]
        dialog = FixDatesDialog(chosen[0], chosen, [m for m in self.items if not m.duplicate_of], sure[-1] if sure else None, self)
        if dialog.exec():
            self.dates_fixed(dialog.apply())

    def dates_fixed(self, changed: list[Media]) -> None:
        self.groups = [g for g in self.groups if not g.duplicates]
        self.groups = grouping.put_back(self.groups, changed, self.gap_time, self.by_folder.isChecked())
        self._gather_duplicates()
        self._refresh_list(select=next((g for g in self.groups if changed[0] in g.items), 0))

    def _grid_menu(self, where) -> None:
        index = self.grid.indexAt(where)
        if not index.isValid():
            return
        if not self.grid.selectionModel().isSelected(index):
            self.grid.selectionModel().select(index, QItemSelectionModel.SelectionFlag.ClearAndSelect)
        media = self.model.items[index.row()]
        menu = QMenu(self)
        menu.addAction(tr("Open"), lambda: open_path(media.path))
        menu.addAction(tr("Open its folder"), lambda: open_path(media.path.parent))
        menu.addSeparator()
        for made in (self.btn_new, self.btn_split, self.btn_dates, self.btn_include, self.btn_remove):
            if made.isVisibleTo(self):
                action = menu.addAction(made.text(), made.click)
                action.setEnabled(made.isEnabled())
        others = [g for g in self.groups if g is not self.group and not g.duplicates]
        if others and self.group and not self.group.duplicates:
            to = menu.addMenu(tr("Move to"))
            for other in others:
                text = other.target.title if other.target else self._group_title(other)
                to.addAction(text, lambda other=other: self.move_to(other))
        menu.exec(self.grid.viewport().mapToGlobal(where))

    # ---------------------------------------------------------------- the event's form

    def _probably_topic(self, group: Group) -> bool:
        """An archive without months is one of topics, and so is a subfolder with photos from several months."""
        long = group.folder and group.days and (group.days[1] - group.days[0]).days > 60
        return bool(long or (self.archive and self.archive.by_topic))

    def _fill_form(self, group: Group) -> None:
        self._filling = True
        self.existing = None
        days = group.days
        undated = sum(m.usable_date is None for m in group.items)
        note = ""
        if group.folder and not days:
            saved = Counter(m.modified.date() for m in group.items).most_common(1)[0][0]
            days = (saved, saved)
            note = tr("None of these has a sure date. This is when the files were saved: check it.")
        elif group.folder and undated and undated < len(group.items):
            note = ntr("{n} has no sure date, and goes last.", "{n} have no sure date, and go last.", undated)
        elif not days or not group.dated:  # never offer a date that can't be right: rather that of the sure photos
            sure = [g.days for g in self.groups if g.dated and g.days and g is not group]
            days = (sure[-1][0],) * 2 if sure else (date.today(),) * 2
        self.date_note.setText(note)
        self.date_note.setVisible(bool(note))
        target = group.target
        self.is_topic.setChecked(target.start is None if target else self._probably_topic(group))
        self.is_event.setChecked(not self.is_topic.isChecked())
        start = target.start if target and target.start else days[0]
        end = (target.end if target else days[1]) or start
        self.start.setDate(to_qdate(start))
        self.end.setDate(to_qdate(max(start, end)))
        self.several.setChecked(end > start)
        self.title.setText(target.title if target else group.name)
        self._filling = False
        self._form_changed()
        if target and self.archive:
            self.existing = next((e for e in self.archive.events if e.path == target.folder), None)
            self._form_look()

    def _kind_changed(self) -> None:
        self._form_changed()

    def _form_changed(self, *_) -> None:
        if self._filling:
            return
        self.existing = None
        self._show_near()
        self._form_look()

    def _show_near(self) -> None:
        self.near.clear()
        if not self.archive:
            return
        day = from_qdate(self.start.date())
        topic = self.is_topic.isChecked()
        events = self.archive.topics(day.year) if topic else self.archive.near(day)
        for event in events:
            text = event.title if topic or not event.start else f"{days_text(event.start, event.parsed.end)} · {event.title}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, event)
            item.setToolTip(self.archive.relative(event.path))
            if not topic and event.start and event.days_from(day) == 0:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.near.addItem(item)

    def _existing_chosen(self, item: QListWidgetItem) -> None:
        event: Event = item.data(Qt.ItemDataRole.UserRole)
        self._filling = True
        if event.start:
            self.start.setDate(to_qdate(event.start))
            self.end.setDate(to_qdate(event.end or event.start))
            self.several.setChecked(event.parsed.end is not None)
        self.title.setText(event.title)
        self._filling = False
        self.existing = event
        self._form_look()

    def _form_look(self) -> None:
        topic = self.is_topic.isChecked()
        self.several.setVisible(not topic)
        self.end.setVisible(not topic and self.several.isChecked())
        self.end.setMinimumDate(self.start.date())
        name = self.archive.name if self.archive else ""
        self.near_label.setText(tr("Topics of that year in “{archive}”", archive=name) if topic else tr("In “{archive}” around then", archive=name))
        group, target = self.group, self.form_target()
        if target and group and self.archive:
            day = next((m.usable_date.date() for m in group.items if m.usable_date), target.start)
            if target.start and not target.end:
                day = target.start
            suffix = group.items[0].path.suffix.lower() if group.items else ".jpg"
            stem = names.file_stem(target.title, day, 1, limit=names.title_limit(len(str(target.folder))))
            known = tr("Adds to an event that's there already:") if target.folder.is_dir() else tr("Makes a new folder:")
            self.example.setText(f"{known}\n{self.archive.name} / {self.archive.relative(target.folder)}/\n{stem}{suffix}")
        else:
            self.example.setText(tr("Pick an event above, or type a name for a new one."))
        self._refresh_buttons()

    def form_target(self) -> Target | None:
        """The event the form describes now."""
        title = names.clean(self.title.text())
        if not title or not self.archive:
            return None
        start = from_qdate(self.start.date())
        end = from_qdate(self.end.date()) if self.several.isChecked() else None
        end = end if end and end > start else None
        existing = self.existing
        if self.is_topic.isChecked():
            existing = existing or next((e for e in self.archive.topics(start.year) if names.key(e.title) == names.key(title)), None)
            folder = existing.path if existing else self.archive.general_path(start.year) / title
            return Target(folder, title, archive=self.archive.root)
        if existing is None:  # typed, but it's one that's there
            existing = next((e for e in self.archive.near(start, 0) if e.start == start and names.key(e.title) == names.key(title)), None)
        folder = existing.path if existing else self.archive.event_path(title, start, end)
        return Target(folder, title, start, end, self.archive.root)

    def set_event(self) -> None:
        group, target = self.group, self.form_target()
        if not group or not target or group.duplicates or self.task:
            return
        group.target = target
        self.picked = self.archive  # the next one is probably for the same
        row = self.groups.index(group)
        order = [*range(row + 1, len(self.groups)), *range(row)]
        following = next((n for n in order if not self.groups[n].target and not self.groups[n].duplicates), row)
        self._refresh_list(select=following)

    def unset_event(self) -> None:
        if self.group:
            self.group.target = None
            self._refresh_list()

    # ---------------------------------------------------------------- applying

    def _how_chosen(self) -> None:
        self.settings.setValue("how", self.how.currentData())
        self._refresh_buttons()

    def _holder(self, media: Media) -> Archive:
        """The archive a duplicate is in already, or the chosen one if it's only among the new files."""
        assert self.archive is not None
        inside = (a for root, a in self.archives.items() if media.duplicate_of and media.duplicate_of.is_relative_to(root))
        return next(inside, self.picked or self.archive)

    def make_plans(self, stop=lambda: False, progress=None) -> list[PlanFor]:
        """The moves for the events chosen, for each archive, and what's wrong with them. Reads the events that are there."""
        copy = self.how.currentData() == "copy"
        aside = not copy and self.aside.isChecked()
        by_folder: dict[tuple[Path, str], tuple[Target, list[Media]]] = {}
        twins: dict[Path, list[Media]] = {}
        for group in self.groups:
            if group.target and group.target.archive:
                key = (group.target.archive, names.key(str(group.target.folder)))
                by_folder.setdefault(key, (group.target, []))[1].extend(group.items)
            for media in group.items if group.duplicates and aside else []:
                twins.setdefault(self._holder(media).root, []).append(media)
        made = []
        for root, archive in self.archives.items():
            events = [event for (where, _), event in by_folder.items() if where == root]
            if not events and root not in twins:
                continue
            plan = Plan(", ".join(target.title for target, _ in events) or tr("Duplicates"))
            for target, items in events:
                coming = {m.path for m in items}
                there = [target.folder / n for n in list_dir(target.folder)[1] if is_media(n)]
                existing = read_many([p for p in there if p not in coming], archive, stop)
                items = sorted(items, key=grouping.order_key)
                plan.moves += plan_event(target.folder, target.title, target.start, target.end, items, existing, copy)
                plan.corrected += [m for m in items if m.fixed]
            folder = archive.aside_folder / f"{datetime.now():%Y-%m-%d}"
            used: set[str] = set()
            for media in twins.get(root, []):
                target_path, number = free_name(folder / media.path.name), 2
                while names.key(target_path.name) in used:
                    target_path = free_name(folder / f"{media.path.stem} ({number}){media.path.suffix}")
                    number += 1
                used.add(names.key(target_path.name))
                plan.moves.append(Move(media.path, target_path))
            made.append((archive, plan, check(plan)))
        return made

    def preview(self) -> None:
        if self.task is None:
            self._run(self.make_plans, self._show_plans)

    def _show_plans(self, plans: list[PlanFor]) -> None:
        """Check and apply one archive after the other. Going back leaves that one and the rest for later."""
        total, done = Outcome(), []
        for number, (archive, plan, problems) in enumerate(plans, 1):
            step = tr("{n} of {total}", n=number, total=len(plans)) if len(plans) > 1 else ""
            dialog = ApplyDialog(archive, plan, problems, self, step)
            if not dialog.exec() or not dialog.outcome:
                break
            outcome = dialog.outcome
            self._take_off(plan, outcome)
            total.done += outcome.done
            total.failed += outcome.failed
            total.stopped = outcome.stopped
            done.append(archive)
            if outcome.stopped:
                break
        if done:
            self._refresh_list(select=0)
            self.done.emit(total, done)

    def _take_off(self, plan: Plan, outcome: Outcome) -> None:
        """Take what's in its place off the list."""
        failed = {path for path, _ in outcome.failed}
        done = {m.source for m in plan.moves if m.source not in failed and (m.kind == COPY and m.target.exists() or not m.source.exists())}
        self._forget({m for m in self.items if m.path in done})

    @property
    def unsaved(self) -> bool:
        return any(g.target for g in self.groups)

    def close_work(self) -> None:
        if self.task:
            self.task.stop()
            self.task.wait()
