"""Sort new photos: they come in as suggested events, and go out into the archive."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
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
    QScrollArea,
    QSizePolicy,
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
from ..moves import COPY, FOLDER, Move, Outcome, Plan, before_renaming, check, plan_event
from .calendar import DateField, Days
from .common import Task, Thumbnails, button, card, days_text, files_text, from_qdate, hint, open_path, to_qdate, when_text
from .dialogs import ApplyDialog, FixDatesDialog
from .place_list import PlaceList
from .preview import HoverPreview
from .theme import theme
from .viewer import Action, Viewer, view_folder

MIME = "application/x-ordino-photos"
PATH = Qt.ItemDataRole.UserRole + 1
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
        if role == PATH:
            return media.path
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
        self.preview: HoverPreview | None = None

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
        playing = self.preview.of(media.path) if self.preview else None
        pixmap = playing.picture if playing else self.thumbnails.get(media.path)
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
        if playing:  # how far it is, along the bottom
            line = QRect(place.left(), place.bottom() - 2, place.width(), 3)
            painter.fillRect(line, QColor(0, 0, 0, 120))
            painter.fillRect(QRect(line.topLeft(), QSize(round(line.width() * playing.progress), 3)), QColor(look.accent))
        elif media.is_video:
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
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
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
        self.together: Group | None = None  # the suggestions chosen, as the one event they'd be, when they're several
        self.existing: Event | Target | None = None  # the event picked from the list, if the form still says the same
        self.place: Target | None = None  # which of the events chosen for the group was shown last: another can replace it
        self._shown: set[Group] = set()  # what the form was filled for
        self._given = ""  # the name it was filled with, to know one that was typed
        self.viewer: Viewer | None = None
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
        self.group_list.itemSelectionChanged.connect(self._group_chosen)
        self.group_list.dropped.connect(self._dropped_on)
        left_layout.addWidget(self.group_list)
        left_layout.addWidget(hint(tr("Hold Ctrl and click to choose several: they become one event.")))
        split.addWidget(left)

        middle = card()
        middle_layout = QVBoxLayout(middle)
        middle_layout.setContentsMargins(14, 12, 8, 8)
        head = QHBoxLayout()
        self.summary = QLabel(objectName="sectionTitle")
        head.addWidget(self.summary, 1)
        self.btn_view = button(tr("View large"), self.view_photo, tr("Or double-click a photo, or press Space. ← and → go to the others."))
        head.addWidget(self.btn_view)
        middle_layout.addLayout(head)
        tools = QHBoxLayout()
        tools.setSpacing(6)
        self.btn_new = button(tr("New event"), self.new_group, tr("Make an event of the selected photos."))
        self.btn_split = button(tr("Split here"), self.split_here, tr("The selected photo and all after it become another event."))
        self.btn_join = button("", self.join)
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
        delegate = PhotoDelegate(self.thumbnails, self.grid)
        self.grid.setItemDelegate(delegate)
        self.preview_on_hover = delegate.preview = HoverPreview(self.grid, self.thumbnails, PATH)
        self.grid.setViewMode(QListView.ViewMode.IconMode)
        self.grid.setResizeMode(QListView.ResizeMode.Adjust)
        self.grid.setMovement(QListView.Movement.Static)
        self.grid.setUniformItemSizes(True)
        self.grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.grid.setDragEnabled(True)
        self.grid.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.grid.setMouseTracking(True)
        self.grid.doubleClicked.connect(lambda index: self.view_photo(index.row()))
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.grid.customContextMenuRequested.connect(self._grid_menu)
        self.grid.selectionModel().selectionChanged.connect(lambda *_: self._refresh_buttons())
        self.model.modelReset.connect(self._refresh_buttons)
        keys = {Qt.Key.Key_Delete: self.remove_selected}
        keys |= dict.fromkeys((Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter), self.view_photo)
        for key, slot in keys.items():  # given together with the slot, the context would be ignored
            shortcut = QShortcut(QKeySequence(key), self.grid, context=Qt.ShortcutContext.WidgetShortcut)
            shortcut.activated.connect(slot)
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
        outer = QVBoxLayout(form)
        outer.setContentsMargins(16, 12, 6, 14)
        outer.setSpacing(8)
        scroll = QScrollArea(objectName="settingsScroll")  # for a low window: what's under it is always in sight
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        fields = QWidget(objectName="settingsBody")
        scroll.setWidget(fields)
        outer.addWidget(scroll, 1)
        layout = QVBoxLayout(fields)
        layout.setContentsMargins(0, 0, 10, 0)
        layout.setSpacing(8)
        self.place_list = PlaceList()
        self.place_list.chosen.connect(self.show_place)
        self.place_list.removed.connect(self.remove_place)
        layout.addWidget(self.place_list)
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
        self.start = DateField("ddd d MMM yyyy")
        self.end = DateField("ddd d MMM yyyy")
        for field in (self.start, self.end):
            field.picker.archive = lambda: self.archive
            field.picker.others = self._ready_days
            field.picker.span = self._form_days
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
        self.btn_within = button("", self.choose_within, tr("Choose the other suggested events from those days as well, to make one event of them all."))
        layout.addWidget(self.btn_within)

        self.near_label = QLabel(objectName="fieldLabel", wordWrap=True)
        layout.addWidget(self.near_label)
        self.near = QListWidget()
        self.near.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.near.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.near.setMinimumHeight(96)
        self.near.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)  # what the rest leaves
        self.near.itemClicked.connect(self._existing_chosen)
        self.near.itemDoubleClicked.connect(self._view_event)
        layout.addWidget(self.near, 1)
        self.longer = QCheckBox()
        self.longer.setToolTip(tr("The event gets these photos' days as well, and its folder is renamed to match. Off: its folder's name stays as it is."))
        self.longer.toggled.connect(lambda _: self._filling or self._form_look())
        layout.addWidget(self.longer)

        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 10, 0)
        layout.setSpacing(8)
        outer.addLayout(layout)
        layout.addWidget(QLabel(tr("Name"), objectName="fieldLabel"))
        self.title = QLineEdit()
        self.title.setPlaceholderText(tr("Such as: Odysseus's birthday"))
        self.title.setMaxLength(150)
        self.title.textEdited.connect(self._form_changed)
        self.title.returnPressed.connect(lambda: self.set_event(also=self._elsewhere))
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
        self.btn_also = button("", lambda: self.set_event(also=True))
        layout.addWidget(self.btn_also)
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
        self.forget_targets({t.archive for g in self.groups for t in g.targets} - set(archives))

    def forget_targets(self, roots) -> None:
        """Ask again about the events for these archives: their folders may be others now.

        Photos that go to others too are asked about from the start, or they'd leave with a copy missing.
        """
        for group in self.groups:
            if any(target.archive in roots for target in group.targets):
                group.targets = []
        if self.items:
            self._refresh_list()

    def set_archive(self, archive: Archive | None, user_chose: bool = True) -> None:
        changed, self.archive = archive is not self.archive, archive
        if user_chose:
            self.picked = archive
        group = self.group if user_chose else None
        here = [t for t in group.targets if archive and t.archive == archive.root] if group and changed else []
        if archive:
            completer = QCompleter(archive.titles(), self)
            completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
            completer.setFilterMode(Qt.MatchFlag.MatchContains)
            completer.activated.connect(lambda _: QTimer.singleShot(0, self._form_changed))
            self.title.setCompleter(completer)
            if group and not here and (changed or not group.targets):
                self._filling = True
                topic = self._probably_topic(group)
                self.is_topic.setChecked(topic)
                self.is_event.setChecked(not topic)
                self._filling = False
        if here and group:  # they go to an event of this archive already
            self.place = here[0]
            self._fill_form(group)
        else:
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
        self.preview_on_hover.stop()  # it may be about to move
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
    def chosen_groups(self) -> list[Group]:
        rows = sorted(index.row() for index in self.group_list.selectedIndexes())
        return [self.groups[row] for row in rows if row < len(self.groups)]

    @property
    def group(self) -> Group | None:
        """The suggestion that's shown, or what several would be together."""
        return self.together or next(iter(self.chosen_groups), None)

    def _group_title(self, group: Group) -> str:
        if group.duplicates:
            return tr("Duplicates")
        if not group.dated and not group.target:
            return tr("Without a sure date")
        if days := group.days:
            return days_text(*days)
        return tr("No date")

    def _refresh_list(self, select: int | Group | None = None) -> None:
        """Show the groups again, with one of them chosen, or the same ones as before."""
        if select is None:
            row = self.group_list.currentRow()
            chosen = [self.groups.index(g) for g in self._shown if g in self.groups] or [row]
        else:
            chosen = [self.groups.index(select) if select in self.groups else 0 if isinstance(select, Group) else select]
        self.group_list.blockSignals(True)
        self.group_list.clear()
        for group in self.groups:
            second = files_text(len(group.items))
            if group.targets:
                titles = " / ".join(dict.fromkeys(t.title for t in group.targets))
                second = f"✓ {titles} · {second}\n→ {', '.join(dict.fromkeys(a.name for a in self._archives_of(group)))}"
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
        self.stack.setCurrentIndex(1 if self.items else 0)
        if self.groups:
            self.group_list.setCurrentRow(max(0, min(min(chosen), len(self.groups) - 1)))
            for row in chosen if len(chosen) > 1 else []:
                self.group_list.item(row).setSelected(True)
        self.group_list.blockSignals(False)
        self._group_chosen()

    def _archive_of(self, target: Target) -> Archive:
        assert target.archive
        return self.archives[target.archive]

    def _archives_of(self, group: Group) -> list[Archive]:
        return [self._archive_of(target) for target in group.targets]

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
        archives = self._archives_of(group)
        for n, archive in enumerate(archives):  # a stripe down the side, in the colour of each
            top, bottom = (canvas.height() * k // len(archives) for k in (n, n + 1))
            painter.fillRect(0, top, 14, bottom - top, QColor(archive.color or theme().success))
        painter.end()
        return QIcon(canvas)

    def refresh_cover(self, path: Path) -> None:
        for row, group in enumerate(self.groups):
            first = next((m for m in group.items if not m.is_video), None)
            if first and first.path == path and (item := self.group_list.item(row)):
                item.setIcon(self._cover(group))

    def _group_chosen(self) -> None:
        chosen = self.chosen_groups
        if not chosen and self.groups:  # Ctrl and a click on the only one
            self.group_list.setCurrentRow(max(0, self.group_list.currentRow()))
            chosen = self.chosen_groups
        if len(chosen) > 1 and chosen[-1].duplicates:  # they're in the archive already
            self.group_list.blockSignals(True)
            self.group_list.item(len(self.groups) - 1).setSelected(False)
            self.group_list.blockSignals(False)
            chosen.pop()
        now = set(chosen)
        more = bool(self._shown) and (self._shown < now or now < self._shown and len(now) > 1)
        self._shown = now
        self.together = self._as_one(chosen) if len(chosen) > 1 else None
        group = self.group
        self.place = (group.place(self.place) or group.target) if group else None
        wanted = self._archive_of(self.place) if self.place else self.picked
        if wanted and wanted is not self.archive:
            self.other_archive.emit(wanted.root)
        self.model.show(group.items if group else [])
        self.grid.scrollToTop()
        if group:
            name = f"{group.name} · " if group.name and not group.target else ""
            text = f"{name}{self._group_title(group)} · {files_text(len(group.items))}"
            if self.together:
                text = ntr("{n} chosen", "{n} chosen", len(chosen)) + f": {text}"
            self.summary.setText(text)
            self._fill_form(group, keep=more)
        self._refresh_buttons()

    def selected(self) -> list[Media]:
        rows = sorted(index.row() for index in self.grid.selectionModel().selectedIndexes())
        return [self.model.items[row] for row in rows]

    def _refresh_buttons(self) -> None:
        group, chosen = self.group, len(self.grid.selectionModel().selectedIndexes())
        free = self.task is None and group is not None
        twins = bool(group and group.duplicates)
        several = len(self.chosen_groups) if self.together else 0
        self.btn_new.setEnabled(free and not twins and 0 < chosen < len(self.model.items))
        self.btn_split.setEnabled(free and not twins and not several and chosen > 0 and self._first_selected() > 0)
        self.btn_join.setEnabled(free and not twins and (several > 0 or self.group_list.currentRow() > 0))
        self.btn_join.setText(ntr("Join the {n} chosen", "Join the {n} chosen", several) if several else tr("Join with previous"))
        self.btn_join.setToolTip(tr("Make one event of them.") if several else tr("Add all of these to the event above."))
        self.btn_dates.setEnabled(free and not twins)
        self.btn_include.setVisible(twins)
        self.btn_include.setEnabled(free)
        self.by_folder.setEnabled(self.task is None)
        self.gap.setEnabled(self.task is None)
        for made in (self.btn_new, self.btn_split, self.btn_join, self.btn_dates):
            made.setVisible(not twins)
        self.btn_remove.setEnabled(free and chosen > 0)
        self.btn_set.setEnabled(free and not twins and bool(names.clean(self.title.text())))
        self.btn_unset.setVisible(bool(group and group.targets))
        ready = [g for g in self.groups if g.targets]
        files = sum(len(g.items) for g in ready)
        self.aside.setVisible(any(g.duplicates for g in self.groups) and self.how.currentData() == "move")
        aside = self.aside.isVisibleTo(self) and self.aside.isChecked()
        counts = Counter(archive.name for g in ready for archive in dict.fromkeys(self._archives_of(g)))
        self.ready_label.setText(
            ntr("{n} event ready, {files}", "{n} events ready, {files}", len(ready), files=files_text(files))
            + "  →  "
            + ", ".join(f"{name} ({n})" if len(counts) > 1 else name for name, n in counts.items())
            if ready
            else ""
        )
        if self.archive:
            self._look_of_set(self.archive, free and not twins)
        self.btn_apply.setEnabled(self.task is None and (bool(ready) or aside))

    @property
    def _elsewhere(self) -> bool:
        """Whether the photos go somewhere already, and the user has turned to an archive they don't go to."""
        return bool(self.group and self.group.targets and self.archive and all(t.archive != self.archive.root for t in self.group.targets))

    def _look_of_set(self, archive: Archive, free: bool) -> None:
        """The two buttons: one puts the photos in the form's event, the other there as well as where they go already.

        The one that's probably meant has the archive's colour.
        """
        group, target = self.group, self.form_target()
        new = bool(target and group and not group.place(target))
        self.place_list.mark(target)
        self.btn_also.setEnabled(free and new)
        self.btn_also.setVisible(bool(group and not group.duplicates and (group.targets or len(self.archives) > 1)))
        to = tr("To “{archive}”", archive=archive.name)
        tip = tr("Put these photos in this event of “{archive}”. Nothing moves until you check and apply.", archive=archive.name)
        also, also_tip = tr("Here and elsewhere…"), tr("Put these photos in this event, and then choose another one for them too. Each gets a copy.")
        if self.place:
            also, also_tip = tr("Also to “{archive}”", archive=archive.name), tr("Put a copy of these photos in this event too.")
            if self._elsewhere:
                to = tr("Instead of “{archive}”", archive=self._archive_of(self.place).name)
            if new:
                tip = tr("Put these photos in this event, and not in “{event}” any more.", event=self.place.title)
        color = archive.color or theme().accent
        style = (
            f"QPushButton:enabled {{ background: {color}; border-color: {color}; color: white; font-weight: 700; }}"
            f"QPushButton:enabled:hover {{ background: {QColor(color).darker(112).name()}; }}"
        )
        for made, text, about, meant in ((self.btn_set, to, tip, not self._elsewhere), (self.btn_also, also, also_tip, self._elsewhere)):
            made.setText(text.replace("&", "&&"))
            made.setToolTip(about)
            made.setStyleSheet(style if meant else "")

    def _first_selected(self) -> int:
        return min((i.row() for i in self.grid.selectionModel().selectedIndexes()), default=0)

    # ---------------------------------------------------------------- changing the groups

    def new_group(self) -> None:
        chosen, group = self.selected(), self.group
        if not chosen or not group:
            return
        self._take_out(chosen)
        self._now_in(chosen, None)
        made = Group(chosen, dated=any(m.taken for m in chosen))
        self.groups.append(made)
        self._reorder()
        self._refresh_list(select=made)

    def split_here(self) -> None:
        group, row = self.group, self._first_selected()
        if not group or not row or self.together:
            return
        rest = Group(group.items[row:], name=group.name)
        self._now_in(rest.items, None)
        rest.dated = group.dated and any(m.usable_date for m in rest.items)
        group.items = group.items[:row]
        self.groups.insert(self.groups.index(group) + 1, rest)
        self._refresh_list(select=rest)

    def join(self) -> None:
        """Make one event of the suggestions chosen, or of the only one and the one above it."""
        chosen, row = self.chosen_groups, self.group_list.currentRow()
        if len(chosen) == 1 and row > 0:
            chosen = self.groups[row - 1 : row + 1]
        if len(chosen) > 1 and not any(g.duplicates for g in chosen):
            self._refresh_list(select=self._join(chosen))

    def _as_one(self, groups: list[Group]) -> Group:
        """What groups would be together. If one has its event already, that gets the others' days too."""
        made, lead = grouping.join(groups), next((g for g in groups if g.targets), None)
        for n, target in enumerate(made.targets):
            if all(t.covers(g.days) for g in groups for t in g.targets if g is not lead or t is target):
                made.targets[n] = self._stretched(target, made.days)
        return made

    def _join(self, groups: list[Group]) -> Group:
        made, lead = self._as_one(groups), next((g for g in groups if g.targets), None)
        self._now_in(made.items, made.folder)
        self.groups[self.groups.index(groups[0])] = made
        self.groups = [g for g in self.groups if g not in groups]
        for before, now in zip(lead.targets if lead else [], made.targets):
            self._change_event(before, now)
        self._reorder()
        return made

    def _stretched(self, target: Target, days: tuple[date, date] | None) -> Target:
        """target with those days in it as well. An event that's in the archive has its folder renamed for it."""
        if not target.start or not days or target.covers(days):
            return target
        archive = self.archives[target.archive] if target.archive else self.archive
        assert archive is not None
        start, end = min(target.start, days[0]), max(target.end or target.start, days[1])
        there = target.was or target.folder
        event = next((e for e in archive.events if e.path == there), None)
        if event is None:
            return replace(target, folder=archive.event_path(target.title, start, end), start=start, end=end)
        if not (event.start and event.parsed.sure):  # its folder doesn't say when it was
            return replace(target, start=start, end=end)
        return replace(target, folder=archive.renamed_path(there, target.title, start, end), start=start, end=end, was=there)

    def _change_event(self, before: Target, now: Target) -> None:
        """An event got other dates: all the groups that go to it have to say the same."""
        for group in self.groups:
            group.targets = [now if t.same_event(before) else t for t in group.targets]

    def _take_out(self, items: list[Media]) -> None:
        gone = set(items)
        for group in self.groups:
            group.items = [m for m in group.items if m not in gone]
        self.groups = [g for g in self.groups if g.items]

    @staticmethod
    def _now_in(items: list[Media], folder: Path | None) -> None:
        """The user moved these: correcting their dates mustn't put them back with their subfolder's."""
        for media in items:
            media.event_folder = folder

    def _reorder(self) -> None:
        twins = [g for g in self.groups if g.duplicates]
        self.groups = grouping.in_order([g for g in self.groups if not g.duplicates]) + twins

    def _dropped_on(self, row: int) -> None:
        if 0 <= row < len(self.groups):
            self.move_to(self.groups[row])

    def move_to(self, target: Group) -> None:
        chosen, group = [m for m in self.selected() if m not in target.items], self.group
        if not chosen or not group or target.duplicates or group.duplicates:
            return
        right = [t for t in target.targets if t.covers(target.days)]
        self._take_out(chosen)
        target.items += chosen
        self._now_in(chosen, target.folder)
        target.sort()
        for event in right:
            self._change_event(event, self._stretched(event, target.days))
        self._refresh_list(select=None if self._shown & set(self.groups) else target)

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
        menu.addAction(tr("View large"), lambda: self.view_photo(index.row()))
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

    # ---------------------------------------------------------------- one photo, large

    def view_photo(self, row: int | None = None) -> None:
        """Show a photo of the event over the whole window: that one, or the one selected."""
        if not self.model.items or self.task:
            return
        self.preview_on_hover.stop()
        if row is None:
            current = self.grid.currentIndex()
            selected = self.grid.selectionModel().isSelected(current) if current.isValid() else False
            row = current.row() if selected else self._first_selected()
        actions = [
            Action(
                tr("Split here"),
                tr("This photo and all after it become another event. (S)"),
                Qt.Key.Key_S,
                self._split_viewed,
                lambda row: row > 0 and not self.together and bool(self.group and not self.group.duplicates),
            ),
            Action(tr("Leave out"), tr("Take it off this list. The file stays where it is. (Delete)"), Qt.Key.Key_Delete, self._leave_out_viewed),
        ]
        self.viewer = Viewer(self.window(), self.thumbnails, self._paths(), row, self._about_viewed, actions)
        self.viewer.closed.connect(self._viewed)

    def _paths(self) -> list[Path]:
        return [m.path for m in self.model.items]

    def _about_viewed(self, row: int) -> str:
        return "  ·  ".join(self.model.index(row).data(Qt.ItemDataRole.ToolTipRole).split("\n")[1:])

    def _only(self, row: int) -> None:
        self.grid.selectionModel().setCurrentIndex(self.model.index(row), QItemSelectionModel.SelectionFlag.ClearAndSelect)

    def _split_viewed(self, row: int) -> tuple[list[Path], int]:
        self._only(row)
        self.split_here()
        return self._paths(), 0

    def _leave_out_viewed(self, row: int) -> tuple[list[Path], int] | None:
        shown = self._shown
        self._only(row)
        self.remove_selected()
        if not self.items or not self._shown & shown:
            return None  # that was the last one of the event
        return self._paths(), min(row, len(self.model.items) - 1)

    def _viewed(self, row: int) -> None:
        """Select the photo seen last, unless it's one of several that were selected before."""
        self.viewer = None
        if row < len(self.model.items):
            if not self.grid.selectionModel().isSelected(self.model.index(row)):
                self._only(row)
            self.grid.scrollTo(self.model.index(row))

    def _view_event(self, item: QListWidgetItem) -> None:
        if isinstance(event := item.data(Qt.ItemDataRole.UserRole), Event):
            view_folder(self, self.thumbnails, event.path)

    # ---------------------------------------------------------------- the event's form

    def _probably_topic(self, group: Group) -> bool:
        """An archive without months is one of topics, and so is a subfolder with photos from several months."""
        long = group.folder and group.days and (group.days[1] - group.days[0]).days > 60
        return bool(long or (self.archive and self.archive.by_topic))

    def _fill_form(self, group: Group, keep: bool = False) -> None:
        """Describe group's event. With keep, it's what was chosen before and more, so what was typed stays."""
        keep = keep and self.title.text() != self._given
        typed = (self.title.text(), self.existing, from_qdate(self.end.date()) if self.several.isChecked() else None) if keep else None
        self._filling = True
        self.existing = None
        days = group.days
        undated = sum(m.usable_date is None for m in group.items)
        note = ""
        if group.folder and not days:
            saved = Counter(m.modified.date() for m in group.items).most_common(1)[0][0]
            days = (saved, saved)
            note = tr("None of these has a sure date. This is when the files were saved: check it.")
        elif group.dated and undated and undated < len(group.items):
            note = ntr("{n} has no sure date, and goes last.", "{n} have no sure date, and go last.", undated)
        elif not days or not group.dated:  # never offer a date that can't be right: rather that of the sure photos
            sure = [g.days for g in self.groups if g.dated and g.days and g is not group]
            days = (sure[-1][0],) * 2 if sure else (date.today(),) * 2
        self.date_note.setText(note)
        self.date_note.setVisible(bool(note))
        target = self.place
        self.place_list.show_places([(t, self._archive_of(t)) for t in group.targets])
        if not typed:
            self._given = target.title if target else group.name
            self.is_topic.setChecked(target.start is None if target else self._probably_topic(group))
            self.is_event.setChecked(not self.is_topic.isChecked())
        start = target.start if target and target.start else days[0]
        end = (target.end if target else days[1]) or start
        if typed and typed[2] and not target:
            end = max(end, typed[2])
        self.start.setDate(to_qdate(start))
        self.end.setDate(to_qdate(max(start, end)))
        self.several.setChecked(end > start)
        self.title.setText(typed[0] if typed else self._given)
        self._filling = False
        self._form_changed()
        if typed and typed[1] and not (isinstance(typed[1], Target) and any(g.place(typed[1]) for g in self._shown)):
            self._pick(typed[1])
        elif target and self.archive and names.key(self.title.text()) == names.key(target.title):
            if event := next((e for e in self.archive.events if e.path == (target.was or target.folder)), None):
                self._pick(event, longer=target.was is not None or target.covers(group.days))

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
        for target in self._ready_near(day, topic):  # not in the archive yet, but it's where this one may belong
            when = "" if topic or not target.start else f"{days_text(target.start, target.end)} · "
            item = QListWidgetItem(f"✓ {when}{target.title}")
            item.setData(Qt.ItemDataRole.UserRole, target)
            item.setToolTip(tr("You chose this event for other photos just now."))
            item.setForeground(QColor(theme().success))
            self.near.addItem(item)
        if topic:
            events = self.archive.topics(day.year)
        else:  # first those with the name typed, as the photos of a long event come in little by little
            events = list(dict.fromkeys([*self.archive.called(self.title.text(), day), *self.archive.near(day)]))
        for event in events:
            text = event.title if topic or not event.start else f"{days_text(event.start, event.parsed.end)} · {event.title}"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, event)
            item.setToolTip(self.archive.relative(event.path) + "\n" + tr("Double-click to see its photos."))
            if not topic and event.start and event.days_from(day) == 0:
                font = item.font()
                font.setBold(True)
                item.setFont(font)
            self.near.addItem(item)
        if not self.near.count():
            text = tr("No topics yet") if topic else tr("Nothing that month yet")
            item = QListWidgetItem(text)
            item.setFlags(Qt.ItemFlag.NoItemFlags)
            self.near.addItem(item)

    def _form_days(self) -> tuple[date, date] | None:
        """The days the form says, if they're several."""
        if self.is_topic.isChecked() or not self.several.isChecked():
            return None
        return from_qdate(self.start.date()), from_qdate(self.end.date())

    def _ready(self) -> list[Target]:
        """The events of this archive that are chosen for other groups, but not applied yet."""
        ready: list[Target] = []
        for target in (t for g in self.groups if g not in self._shown for t in g.targets):
            if self.archive and target.archive == self.archive.root and not any(t.same_event(target) for t in ready):
                ready.append(target)
        return ready

    def _ready_days(self) -> list[Days]:
        """The same for the calendar, but for those it knows of from the archive."""
        there = {e.path for e in self.archive.events} if self.archive else set()
        return [(t.start, t.end or t.start, f"✓ {t.title}") for t in self._ready() if t.start and (t.was or t.folder) not in there]

    def _ready_near(self, day: date, topic: bool) -> list[Target]:
        """Those that are around then."""
        assert self.archive is not None
        found = []
        for target in self._ready():
            if topic != (target.start is None):
                continue
            if target.start:
                away = (target.start - day).days if day < target.start else (day - (target.end or target.start)).days
                if away <= 60:
                    found.append((away, target))
            elif target.folder.is_relative_to(self.archive.year_path(day.year)):
                found.append((0, target))
        return [target for _, target in sorted(found, key=lambda pair: pair[0])]

    def _existing_chosen(self, item: QListWidgetItem) -> None:
        self._pick(item.data(Qt.ItemDataRole.UserRole))

    def _pick(self, event: Event | Target, longer: bool = True) -> None:
        """Say in the form that it's an event that's there, or one that was chosen for others."""
        self._filling = True
        if event.start:
            self.start.setDate(to_qdate(event.start))
            self.end.setDate(to_qdate(event.end or event.start))
            self.several.setChecked(bool(event.end and event.end > event.start))
        self.title.setText(event.title)
        self.existing = event
        self.longer.setChecked(longer)
        self._filling = False
        self._form_look()

    @property
    def _base(self) -> Target | None:
        """The event picked, with the dates it has now."""
        if isinstance(self.existing, Target):
            return self.existing
        if self.existing and self.existing.start and self.existing.parsed.sure and self.archive:
            event = self.existing
            return Target(event.path, event.title, event.start, event.parsed.end, self.archive.root)
        return None

    def choose_within(self) -> None:
        """Choose the other suggestions from the event's days too."""
        within = self._within()
        self.group_list.blockSignals(True)
        for group in within:
            self.group_list.item(self.groups.index(group)).setSelected(True)
        self.group_list.blockSignals(False)
        self._group_chosen()

    def _within(self) -> list[Group]:
        """The suggestions from the days the form says that aren't chosen, and have no event yet."""
        if self.is_topic.isChecked() or not self.several.isChecked() or self.existing or not self.group or self.group.duplicates:
            return []
        start, end = from_qdate(self.start.date()), from_qdate(self.end.date())
        free = [g for g in self.groups if g.dated and not g.target and not g.duplicates and g not in self._shown]
        return [g for g in free if g.days and start <= g.days[0] and g.days[1] <= end]

    def _form_look(self) -> None:
        topic = self.is_topic.isChecked()
        self.several.setVisible(not topic)
        self.end.setVisible(not topic and self.several.isChecked())
        self.end.setMinimumDate(self.start.date())
        within = len(self._within())
        self.btn_within.setVisible(within > 0)
        self.btn_within.setText(ntr("+ {n} more from those days", "+ {n} more from those days", within))
        base, days = self._base, self.group.days if self.group else None
        self.longer.setVisible(bool(base and not topic and not base.covers(days)))
        if base and base.start and days:
            wide = days_text(min(base.start, days[0]), max(base.end or base.start, days[1]))
            self.longer.setText(tr("Make it longer: {days}", days=wide))
        name = self.archive.name if self.archive else ""
        self.near_label.setText(tr("Topics of that year in “{archive}”", archive=name) if topic else tr("In “{archive}” around then", archive=name))
        group, target = self.group, self.form_target()
        if target and group and self.archive:
            day = next((m.usable_date.date() for m in group.items if m.usable_date), target.start)
            if target.start and not target.end:
                day = target.start
            suffix = group.items[0].path.suffix.lower() if group.items else ".jpg"
            stem = names.file_stem(target.title, day, 1, limit=names.title_limit(len(str(target.folder))))
            known = tr("Makes a new folder:")
            if target.start and any(e.path != target.folder for e in self.archive.called(target.title, target.start)):
                known = tr("Makes a new folder. To add to the event with this name instead, pick it above:")
            if target.was:
                known = tr("Adds to “{folder}”, which becomes:", folder=target.was.name)
            elif isinstance(self.existing, Target):
                known = tr("Adds to the event you chose for other photos:")
            elif target.folder.is_dir():
                known = tr("Adds to an event that's there already:")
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
        if base := self._base:
            days = self.group.days if self.group else None
            return self._stretched(base, days) if self.longer.isChecked() and not self.longer.isHidden() else base
        assert not isinstance(existing, Target)
        if self.is_topic.isChecked():
            existing = existing or next((e for e in self.archive.topics(start.year) if names.key(e.title) == names.key(title)), None)
            folder = existing.path if existing else self.archive.general_path(start.year) / title
            return Target(folder, title, archive=self.archive.root)
        if existing is None:  # typed, but it's one that's there
            existing = next((e for e in self.archive.between(start, start) if e.start == start and names.key(e.title) == names.key(title)), None)
            if existing and existing.parsed.sure:
                return self._stretched(Target(existing.path, existing.title, start, existing.parsed.end, self.archive.root), (start, end or start))
        folder = existing.path if existing else self.archive.event_path(title, start, end)
        return Target(folder, title, start, end, self.archive.root)

    def set_event(self, also: bool = False) -> None:
        """Put the photos in the event the form says, and go on. It takes the place of the one that was shown.

        With also they go to that one too, and stay in sight, to choose yet another.
        """
        group, target = self.group, self.form_target()
        if not group or not target or group.duplicates or self.task or (also and group.place(target)):
            return
        known = [target, self.existing] if isinstance(self.existing, Target) else [target]
        before = [self.place] if self.place and not also else []

        def same(event: Target) -> bool:
            return any(event.same_event(t) for t in known)

        if self.together:
            group = self._join(self.chosen_groups)
        out = [same(t) or any(t.same_event(b) for b in before) for t in group.targets]
        spot = out.index(True) if True in out else len(out)
        group.targets = [t for t, is_out in zip(group.targets, out) if not is_out]
        group.targets.insert(spot, target)

        # Others for the same event are one with these from now on, unless they go to different ones as well.
        others = [g for g in self.groups if g is not group and any(same(t) for t in g.targets)]
        alike = [g for g in others if Group(targets=[target if same(t) else t for t in g.targets]).same_places(group)]
        apart = [g for g in others if g not in alike]
        for other in apart:
            if target.covers(group.days) and all(t.covers(other.days) for t in other.targets if same(t)):
                target = self._stretched(target, other.days)
        group.targets[spot] = target
        for other in apart:
            other.targets = [target if same(t) else t for t in other.targets]
        if alike:
            group = self._join([group, *alike])
        self.place = group.targets[spot]
        self.picked = self.archive  # the next one is probably for the same
        if also:
            self._refresh_list(select=group)
            return
        row = self.groups.index(group)
        order = [*range(row + 1, len(self.groups)), *range(row)]
        following = next((n for n in order if not self.groups[n].target and not self.groups[n].duplicates), row)
        self._refresh_list(select=following)

    def unset_event(self) -> None:
        for group in self.chosen_groups:
            group.targets = []
        self._refresh_list()

    def show_place(self, target: Target) -> None:
        """Show one of the events the photos go to in the form."""
        self.place = target
        self._refresh_list()

    def remove_place(self, target: Target) -> None:
        for group in self.chosen_groups:
            group.targets = [t for t in group.targets if not t.same_event(target)]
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
        """The moves for the events chosen, for each archive, and what's wrong with them. Reads the events that are there.

        Photos for several events are copied to each, and moved to the last one: by then all the copies are made.
        """
        copy = self.how.currentData() == "copy"
        aside = not copy and self.aside.isChecked()
        by_folder: dict[Path, dict[str, tuple[Target, list[Media]]]] = {root: {} for root in self.archives}
        twins: dict[Path, list[Media]] = {}
        for group in self.groups:
            for target in group.targets:
                assert target.archive
                key = names.key(str(target.was or target.folder))
                by_folder[target.archive].setdefault(key, (target, []))[1].extend(group.items)
            for media in group.items if group.duplicates and aside else []:
                twins.setdefault(self._holder(media).root, []).append(media)
        last = {media: target for events in by_folder.values() for target, items in events.values() for media in items}
        made: list[PlanFor] = []
        spent: dict[int, int] = {}
        for root, archive in self.archives.items():
            events = list(by_folder[root].values())
            if not events and root not in twins:
                continue
            plan = Plan(", ".join(target.title for target, _ in events) or tr("Duplicates"))
            renamed = []
            for target, items in events:
                coming, now = {m.path for m in items}, target.was or target.folder
                there = [now / n for n in list_dir(now)[1] if is_media(n)]
                existing = read_many([p for p in there if p not in coming], archive, stop)
                items = sorted(items, key=grouping.order_key)
                copied = copy or {m for m in items if last[m] is not target}
                moves = plan_event(target.folder, target.title, target.start, target.end, items, existing, copied)
                plan.moves += before_renaming(now, moves)
                plan.corrected += [m for m in items if m.fixed]
                if now != target.folder:
                    renamed.append(Move(now, target.folder, FOLDER))
            folder = archive.aside_folder / f"{datetime.now():%Y-%m-%d}"
            used: set[str] = set()
            for media in twins.get(root, []):
                target_path, number = free_name(folder / media.path.name), 2
                while names.key(target_path.name) in used:
                    target_path = free_name(folder / f"{media.path.stem} ({number}){media.path.suffix}")
                    number += 1
                used.add(names.key(target_path.name))
                plan.moves.append(Move(media.path, target_path))
            plan.moves += renamed
            made.append((archive, plan, check(plan, spent=spent)))
        return made

    def preview(self) -> None:
        if self.task is None:
            self._run(self.make_plans, self._show_plans)

    def _show_plans(self, plans: list[PlanFor]) -> None:
        """Check and apply one archive after the other. Going back leaves that one and the rest for later."""
        self.preview_on_hover.stop()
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
            if outcome.stopped or self._still_needed(done, [later for _, later, _ in plans[number:]]):
                break
        if done:
            self._refresh_list(select=0)
            self.done.emit(total, done)

    def _take_off(self, plan: Plan, outcome: Outcome) -> None:
        """Take what's in its place off the list, but for photos that have others to go to yet."""
        put: set[tuple[Path, Path]] = set()  # the files, and the folders they were put in
        for move in plan.moves:
            there = any(p.exists() for p in plan.places(move.target)) if move.kind == COPY else not move.source.exists()
            if there and move.target not in outcome.missed:
                put.add((move.source, move.target.parent))
        gone = {source for source, _ in put}
        done: set[Media] = set()
        groups: list[Group] = []
        for group in self.groups:
            if not group.targets:
                done.update(m for m in group.items if m.path in gone)  # duplicates, set aside
                groups.append(group)
                continue
            wanted, left = len(group.targets), dict[tuple[Target, ...], list[Media]]()
            for media in group.items:
                left.setdefault(tuple(t for t in group.targets if (media.path, t.was or t.folder) not in put), []).append(media)
            done.update(left.pop((), []))
            for n, (targets, items) in enumerate(left.items()):
                if len(targets) < wanted:
                    for media in items:
                        media.keep_anyway = True  # one of the archives has it now, but it isn't only a duplicate
                if n:  # some of them failed, so these have other places to go to
                    self._now_in(items, None)
                    group = replace(group, folder=None)
                group.items, group.targets = items, list(targets)
                groups.append(group)
        self.groups = groups
        self._forget(done)

    def _still_needed(self, applied: list[Archive], later: list[Plan]) -> bool:
        """Whether one of the plans to come would move a photo that hasn't got to one of the archives before it."""
        leaving = {move.source for plan in later for move in plan.moves}
        roots = {archive.root for archive in applied}
        return any(t.archive in roots for g in self.groups for t in g.targets for m in g.items if m.path in leaving)

    @property
    def unsaved(self) -> bool:
        return any(g.target for g in self.groups)

    def close_work(self) -> None:
        self.preview_on_hover.stop()
        if self.task:
            self.task.stop()
            self.task.wait()
