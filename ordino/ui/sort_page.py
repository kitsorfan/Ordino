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
    QButtonGroup,
    QCheckBox,
    QComboBox,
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
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QVBoxLayout,
    QWidget,
)

from .. import dates, grouping, names, trash, unfinished
from ..backfill import read_many
from ..dates import MEDIA_TYPES, Media, is_media
from ..dupes import mark_duplicates, still_there
from ..grouping import Group, Target
from ..i18n import N_, ntr, tr
from ..library import Archive, Event, list_dir, subfolders, walk_media
from ..moves import FOLDER, History, Move, Outcome, Plan, before_renaming, check, day_in_name, exists, plan_event, set_aside
from .calendar import DateField, Days
from .common import Flow, Task, Thumbnails, button, card, days_text, files_text, from_qdate, hint, open_path, to_qdate, when_text
from .dialogs import ApplyDialog, FixDatesDialog
from .event_form import ADD, NEW, RENAME, SAME, EventList, NameChips, NameField, ResultBox
from .naming import EventPicker, NameDialog, PartField
from .place_list import PlaceList
from .preview import HoverPreview
from .theme import theme
from .viewer import Action, Files, Viewer, bin_action, put_in_bin, say_not_binned, view_folder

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

ONE_DAY, OF_SEVERAL = "ddd d MMM yyyy", "d MMM yyyy"  # how the form's dates are written: two have to fit in one line
PlanFor = tuple[Archive, Plan, list[tuple[str, Path]]]
LISTED = 50  # events with the name typed, at most
CHIPS = 3  # names to offer for a new event, at most
KEEP_AFTER = 2000  # milliseconds after a change, to write down what isn't applied yet


def open_tip() -> str:
    return tr("Change an event that's in the archive already: its name and dates, its photos' names, its subfolders, or what's in it.")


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

    def renamed(self) -> None:
        """Some of them have another name to show."""
        if self.items:
            self.dataChanged.emit(self.index(0), self.index(len(self.items) - 1))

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
            if media.called:
                lines.append(tr("You call it “{name}”.", name=media.called))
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
        painter.setPen(QColor(look.text if media.given_name else look.warning if media.doubtful else look.muted))
        text = media.given_name or (f"{media.taken:%d/%m/%y  %H:%M}" if media.taken else media.path.name)
        if media.duplicate_of:
            text = f"= {media.duplicate_of.name}"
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
    came_back = Signal(str)  # what to say of the work that was left unfinished
    binned = Signal(object)  # set[Path]: these went to the recycle bin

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
        self.existing: Event | Target | None = None  # the event picked from the list, if the form is still about it
        self._as_picked: tuple[str, date, date | None] | None = None  # what the form said of it then
        self._own_days: tuple[date, date | None] = (date.today(), None)  # what the form says when it isn't about an event picked
        self._borrowed: tuple[str, date, date | None] | None = None  # the name and the days of the one picked last
        self._part_open = False  # whether the user wants to say a subfolder
        self._parts: dict[Path, list[str]] = {}  # the subfolders of events, as they were read
        self._redated: set[Media] = set()  # photos in the archive whose dates were corrected just now
        self._gone: set[Path] = set()  # files that went to the recycle bin, whose duplicates haven't been looked at since
        self.place: Target | None = None  # which of the events chosen for the group was shown last: another can replace it
        self._shown: set[Group] = set()  # what the form was filled for
        self._given = ""  # the name it was filled with, to know one that was typed
        self.viewer: Viewer | None = None
        self._filling = False
        self.work_file: Path | None = None  # where to keep what isn't applied yet
        self._ours = False  # whether that file is about what's in the list
        self._keep_later = QTimer(self)
        self._keep_later.setSingleShot(True)
        self._keep_later.setInterval(KEEP_AFTER)
        self._keep_later.timeout.connect(self.keep_work)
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
        row.addWidget(button(tr("Open an event…"), self.choose_event, open_tip()))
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

        bar = QHBoxLayout()
        top = Flow(spacing=10)
        bar.addLayout(top, 1)
        top.addWidget(button(tr("Add a folder…"), self.choose_folder))
        top.addWidget(button(tr("Add photos…"), self.choose_files))
        self.btn_open_event = button(tr("Open an event…"), self.choose_event, open_tip())
        top.addWidget(self.btn_open_event)
        apart = QWidget()
        row = QHBoxLayout(apart)
        row.setContentsMargins(12, 0, 12, 0)
        row.addWidget(QLabel(tr("New event when nothing was taken for"), objectName="hint"))
        self.gap = QComboBox()
        for hours, text in GAPS:
            self.gap.addItem(tr(text), hours)
        self.gap.setCurrentIndex(max(0, self.gap.findData(self.settings.value("gap_hours", 8, type=int))))
        self.gap.activated.connect(self._gap_chosen)
        row.addWidget(self.gap)
        top.addWidget(apart)
        self.by_folder = QCheckBox(tr("One event per subfolder"))
        self.by_folder.setToolTip(tr("Photos in a subfolder with a name, such as “Trip to Crete”, are suggested as one event with that name."))
        self.by_folder.setChecked(self.settings.value("by_folder", True, type=bool))
        self.by_folder.toggled.connect(self._by_folder_chosen)
        top.addWidget(self.by_folder)
        self.busy = QProgressBar()
        self.busy.setTextVisible(False)
        self.busy.setFixedSize(160, 8)
        self.busy.hide()
        bar.addWidget(self.busy)
        bar.addWidget(button(tr("Clear the list"), self.clear, tr("Empties this list. The files stay where they are.")), 0, Qt.AlignmentFlag.AlignTop)
        layout.addLayout(bar)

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
        self.btn_name = button(tr("Name…"), self.name_photos, tr("Give the selected photo a name of its own, to find it by, instead of a number. (F2)"))
        head.addWidget(self.btn_name)
        self.btn_view = button(tr("View large"), self.view_photo, tr("Or double-click a photo, or press Space. ← and → go to the others."))
        head.addWidget(self.btn_view)
        middle_layout.addLayout(head)
        tools = Flow()
        self.btn_new = button(tr("New event"), self.new_group, tr("Make an event of the selected photos."))
        self.btn_split = button(tr("Split here"), self.split_here, tr("The selected photo and all after it become another event."))
        self.btn_join = button("", self.join)
        self.btn_part = button(tr("Subfolder…"), self.choose_part, tr("Put the selected photos in a subfolder of their event, such as “Preparation”."))
        self.btn_dates = button(tr("Correct dates…"), self.fix_dates, tr("For the selected photos, or for a camera whose clock was wrong."))
        self.btn_include = button(tr("Sort them anyway"), self.include_duplicates, tr("Treat the selected duplicates like the other photos."))
        self.btn_copy = button(tr("See the other copy"), self.view_copy, tr("Shows it large, with the other photos of the event it's in."))
        self.btn_remove = button(tr("Leave out"), self.remove_selected, tr("Take the selected photos off this list. The files stay where they are."))
        self.btn_bin = button(
            tr("To the recycle bin"),
            self.bin_selected,
            tr("Take the selected photos out of their folder. You can put them back from the recycle bin. (Shift+Delete)"),
        )
        self.tools = (
            self.btn_new, self.btn_split, self.btn_join, self.btn_part, self.btn_dates,
            self.btn_copy, self.btn_include, self.btn_remove, self.btn_bin,
        )  # fmt: skip
        for made in self.tools:
            tools.addWidget(made)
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
        keys = {Qt.Key.Key_Delete: self.remove_selected, "Shift+Delete": self.bin_selected, Qt.Key.Key_F2: self.name_photos}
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

        row = QHBoxLayout()
        row.setSpacing(4)
        question = QLabel(tr("Which event is it?"), objectName="sectionTitle")
        question.setIndent(0)
        row.addWidget(question, 1)
        self.is_event, self.is_topic = QPushButton(tr("Event"), objectName="kind"), QPushButton(tr("Topic"), objectName="kind")
        self.is_topic.setToolTip(tr("For photos that aren't from one event, such as funny pictures or screenshots."))
        kinds = QButtonGroup(self)
        for made in (self.is_event, self.is_topic):
            made.setCheckable(True)
            made.setCursor(Qt.CursorShape.PointingHandCursor)
            kinds.addButton(made)
            row.addWidget(made)
        self.is_event.setChecked(True)
        self.is_event.toggled.connect(self._form_changed)
        layout.addLayout(row)
        self.title = NameField()
        self.title.setPlaceholderText(tr("Find an event, or name a new one"))
        self.title.setAccessibleName(tr("Name"))
        self.title.setClearButtonEnabled(True)
        self.title.setMaxLength(150)
        self.title.textEdited.connect(self._form_changed)
        self.title.returnPressed.connect(self._agree)
        layout.addWidget(self.title)
        self.chips = NameChips()
        self.chips.chosen.connect(self._name_chosen)
        layout.addWidget(self.chips)

        row = QHBoxLayout()
        row.addWidget(QLabel(tr("Date"), objectName="fieldLabel"))
        row.addStretch()
        self.several = QCheckBox(tr("Several days"))
        self.several.setToolTip(tr("Off: only the first day goes in the names. On: each photo's name has its own day."))
        self.several.toggled.connect(self._form_changed)
        row.addWidget(self.several)
        layout.addLayout(row)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.start, self.end, self.dash = DateField(ONE_DAY), DateField(OF_SEVERAL), QLabel("–")
        for field in (self.start, self.end):
            field.picker.archive = lambda: self.archive
            field.picker.others = self._ready_days
            field.picker.span = self._form_days
            field.dateChanged.connect(self._form_changed)
        row.addWidget(self.start, 1)
        row.addWidget(self.dash)
        row.addWidget(self.end, 1)
        layout.addLayout(row)
        self.date_note = QLabel(objectName="warning", wordWrap=True)
        self.date_note.hide()
        layout.addWidget(self.date_note)
        self.btn_within = button("", self.choose_within, tr("Choose the other suggested events from those days as well, to make one event of them all."))
        layout.addWidget(self.btn_within)

        self.near_label = QLabel(objectName="fieldLabel", wordWrap=True)
        layout.addWidget(self.near_label)
        self.near = EventList()
        self.near.picked.connect(self._existing_chosen)
        self.near.agreed.connect(self._agree)
        self.near.itemDoubleClicked.connect(self._view_event)
        self.near.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.near.customContextMenuRequested.connect(self._near_menu)
        self.title.down.connect(self.near.enter)
        layout.addWidget(self.near, 1)

        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 10, 0)
        layout.setSpacing(8)
        outer.addLayout(layout)
        self.longer = QCheckBox()
        self.longer.setToolTip(tr("The event gets these photos' days as well, and its folder is renamed to match. Off: its folder's name stays as it is."))
        self.longer.toggled.connect(lambda _: self._filling or self._form_look())
        layout.addWidget(self.longer)
        self.change = QCheckBox(tr("Change this event"))
        self.change.setToolTip(
            tr("What you say here is for the event itself: its folder is renamed, and its photos too. Off: another name makes a new event.")
        )
        self.change.toggled.connect(self._change_toggled)
        layout.addWidget(self.change)
        self.part_row = QWidget()
        row = QHBoxLayout(self.part_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel(tr("Subfolder"), objectName="fieldLabel"))
        self.part = PartField()
        self.part.setToolTip(tr("For a part of the event, such as its preparation. It has no dates of its own, and doesn't change the event's."))
        self.part.editTextChanged.connect(lambda _: self._filling or self._form_look())
        self.part.lineEdit().returnPressed.connect(self._agree)
        row.addWidget(self.part, 1)
        layout.addWidget(self.part_row)
        self.result = ResultBox()
        self.result.link.setToolTip(self.part.toolTip())
        self.result.subfolder.connect(self._say_part)
        layout.addWidget(self.result)
        row = Flow(fill=True)
        self.btn_unset = button(tr("Not yet"), self.unset_event, tr("Leave these photos where they are for now."))
        self.btn_set = button("", self.set_event)
        self.btn_set.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.btn_also = button("", lambda: self.set_event(also=True))
        for made in (self.btn_unset, self.btn_set, self.btn_also):
            made.setMinimumHeight(38)
            row.addWidget(made)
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
        without = set(self.archives) - set(archives)
        self.archives = archives
        if freed := [m for m in self.items if m.duplicate_of and any(m.duplicate_of.is_relative_to(root) for root in without)]:
            self._not_duplicates(freed)
        self.forget_targets({t.archive for g in self.groups for t in g.targets} - set(archives))

    def forget_targets(self, roots) -> None:
        """Ask again about the events for these archives: their folders may be others now.

        Photos that go to others too are asked about from the start, or they'd leave with a copy missing.
        """
        had = bool(self.items)
        for group in self.groups:
            if any(target.archive in roots for target in group.targets):
                group.targets = []
        self._forget({m for m in self.items if m.opened and any(m.path.is_relative_to(root) for root in roots)})  # they're home
        if had:
            self._gather_duplicates()  # the events that have the others may be called something else now
            self._refresh_list()

    def set_archive(self, archive: Archive | None, user_chose: bool = True) -> None:
        changed = archive is not self.archive
        said = self.form_target() if changed and user_chose and self.existing and self.archive and self.archive.root in self.archives else None
        self.archive = archive
        self._parts = {}
        if user_chose:
            self.picked = archive
        group = self.group if user_chose else None
        here = [t for t in group.targets if archive and t.archive == archive.root] if group and changed else []
        if archive and group and not here and (changed or not group.targets):
            self._filling = True
            topic = self._probably_topic(group)
            self.is_topic.setChecked(topic)
            self.is_event.setChecked(not topic)
            self._filling = False
        if here and group:  # they go to an event of this archive already
            self.place = here[0]
            self._fill_form(group)
        else:
            self._leave_existing()
            if said and said.start:  # the same event to begin with, and with the days it gets in the other archive
                self._filling = True
                self._say_days(said.start, said.end)
                self._borrowed = self._said()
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
        settled = {m.path for g in self.groups if g.targets for m in g.items}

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
            mark_duplicates(before + new, *archives, stop=stop, settled=settled)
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
        dates.doubt_together([m for m in self.items if not m.opened])
        sortable = [m for m in new if not m.duplicate_of]
        self.groups = [g for g in self.groups if not g.duplicates]
        self.groups = grouping.put_back(self.groups, sortable, self.gap_time, self.by_folder.isChecked())
        for group in self.groups:  # a duplicate found just now of one that was in a group already
            group.items = [m for m in group.items if not m.duplicate_of]
        self._gather_duplicates()
        self._refresh_list(select=0)

    def choose_event(self) -> None:
        if self.archive and not self.task:
            dialog = EventPicker(self.archive, self)
            if dialog.exec() and dialog.chosen:
                self.open_event(dialog.chosen)

    def open_event(self, event: Event) -> None:
        """Bring in the photos of an event that's in the archive, to change it: each of its subfolders is a group."""
        archive = self.archive
        if not archive or self.task:
            return
        known = {m.path for m in self.items}

        def work(stop, progress):
            return read_many([p for p in walk_media(event.path) if p not in known], archive, stop, progress)

        self._run(work, lambda found: self._opened(archive, event, found))

    def _opened(self, archive: Archive, event: Event, found: list[Media]) -> None:
        there = next((t for g in self.groups for t in g.targets if t.now == event.path), None)  # it's chosen for others
        if not found:
            if there:
                self._refresh_list(select=next(g for g in self.groups if any(t.same_event(there) for t in g.targets)))
            else:
                QMessageBox.information(self, tr("Nothing to open"), tr("There are no photos or videos in that event."))
            return
        dates.doubt_together(found)
        folders: dict[str, list[Media]] = {}
        for media in found:
            media.opened = media.keep_anyway = True
            part = media.path.parent.relative_to(event.path).as_posix()
            folders.setdefault("" if part == "." else part, []).append(media)
        self.items += found
        if there is None:
            there = Target(event.path, event.title, archive=archive.root)
            if not archive.is_topic(event):
                days = Group(found).days or (date(event.year, event.month or 1, 1),) * 2
                start, end = (event.start, event.parsed.end) if event.start else days
                there = replace(there, start=start, end=end if end and end > start else None)
        first = None
        for part, items in sorted(folders.items()):
            group = Group(items, dated=any(m.usable_date for m in items), targets=[replace(there, part=part)])
            group.sort()
            self.groups.append(group)
            if alike := [g for g in self.groups if g is not group and g.same_places(group)]:
                group = self._join([*alike, group])
            first = first or group
        self._reorder()
        self._refresh_list(select=first)

    def _gather_duplicates(self) -> None:
        """Group the duplicates by the event that has the other copies, and last those that are only among the new ones."""
        self.groups = [g for g in self.groups if g.items and not g.duplicates]
        folders: dict[Path, list[Media]] = {}
        for media in self.items:
            if media.duplicate_of:
                folders.setdefault(media.duplicate_of.parent, []).append(media)
        made: dict[Path | None, Group] = {}
        for folder, items in folders.items():
            archive = self._archive_with(folder)
            event = archive.event_of(folder) if archive else None
            holder = event.path if event else folder if archive else None
            group = made.setdefault(holder, Group(dated=False, duplicates=True, holder=holder))
            group.items += items
            if event:
                group.name = event.title
                group.named_days = (event.start, event.end) if event.start and event.end else None
            elif archive:
                group.name = archive.relative(folder) if folder != archive.root else ""
        for group in made.values():
            group.sort()
        self.groups += sorted(made.values(), key=lambda g: (g.holder is None, g.named_days or (date.max, date.max), g.name))

    def _archive_with(self, path: Path) -> Archive | None:
        """The archive a file or folder is in."""
        return next((archive for root, archive in self.archives.items() if path.is_relative_to(root)), None)

    def _not_duplicates(self, items: list[Media]) -> None:
        """Suggest events for these after all."""
        for media in items:
            media.duplicate_of = None
        self.groups = grouping.put_back([g for g in self.groups if not g.duplicates], items, self.gap_time, self.by_folder.isChecked())
        self._gather_duplicates()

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
        if self.unsaved and not self._sure(tr("The events you chose haven't been applied yet. Clear the list anyway?")):
            return
        self.items, self.groups, self._redated = [], [], set()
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
            if group is self.together:
                return tr("Duplicates")
            archive = self._archive_with(group.holder) if group.holder else None
            return tr("Already in “{archive}”", archive=archive.name) if archive else tr("Twice among the new photos")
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
            item = QListWidgetItem()
            self._describe(item, group)
            item.setIcon(self._cover(group))
            self.group_list.addItem(item)
        self.stack.setCurrentIndex(1 if self.items else 0)
        if self.groups:
            self.group_list.setCurrentRow(max(0, min(min(chosen), len(self.groups) - 1)))
            for row in chosen if len(chosen) > 1 else []:
                self.group_list.item(row).setSelected(True)
        self.group_list.blockSignals(False)
        self._group_chosen()
        self._keep_soon()

    def _describe(self, item: QListWidgetItem, group: Group) -> None:
        second = files_text(len(group.items))
        ready = self._ready_to_apply(group)
        if group.duplicates:
            second += f" · {days_text(*group.named_days)}" if group.named_days else ""
        elif group.targets:
            titles = ", ".join(dict.fromkeys(t.name for t in group.targets))
            where = ", ".join(dict.fromkeys(a.name for a in self._archives_of(group)))
            second = f"✓ {titles} · {second}\n→ {where}" if ready else f"{titles} · {second}\n{tr('No changes yet')}"
        elif doubtful := sum(m.doubtful for m in group.items):
            second += " · " + ntr("{n} to check", "{n} to check", doubtful) if group.dated else ""
        title = self._group_title(group)
        if group.name and not group.target:
            title, second = group.name, f"{title}\n{second}"
        item.setText(f"{title}\n{second}")
        item.setToolTip(item.text())
        item.setData(Qt.ItemDataRole.ForegroundRole, QBrush(QColor(theme().success)) if ready else None)

    def _ready_to_apply(self, group: Group) -> bool:
        """Whether something is to be done for it. An event that was only opened is as it was."""
        if len(group.targets) != 1:
            return bool(group.targets)
        target = group.targets[0]
        return target.was is not None or any(
            not m.opened or m.called is not None or m in self._redated or m.path.parent != target.inside for m in group.items
        )

    @staticmethod
    def _opened_group(group: Group) -> bool:
        """Whether all of it is in the archive already."""
        return bool(group.items) and all(m.opened for m in group.items)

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
        if any(g.duplicates for g in chosen) and not all(g.duplicates for g in chosen):  # those never join the others
            self.group_list.blockSignals(True)
            for group in (g for g in chosen if g.duplicates):
                self.group_list.item(self.groups.index(group)).setSelected(False)
            self.group_list.blockSignals(False)
            chosen = [g for g in chosen if not g.duplicates]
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
        self.btn_part.setEnabled(free and not twins and not several and bool(group and group.targets))
        self.btn_name.setEnabled(free and not twins and chosen > 0)
        self.btn_open_event.setEnabled(self.task is None)
        self.btn_dates.setEnabled(free and not twins)
        for made in (self.btn_include, self.btn_copy):
            made.setVisible(twins)
            made.setEnabled(free)
        self.by_folder.setEnabled(self.task is None)
        self.gap.setEnabled(self.task is None)
        for made in (self.btn_new, self.btn_split, self.btn_join, self.btn_part, self.btn_dates, self.btn_name):
            made.setVisible(not twins)
        for made in (self.btn_remove, self.btn_bin):
            made.setEnabled(free and chosen > 0)
        self.btn_set.setEnabled(free and not twins and bool(names.clean(self.title.text())))
        self.btn_unset.setVisible(bool(group and group.targets))
        opened = bool(group and self._opened_group(group))
        self.btn_unset.setText(tr("Close") if opened else tr("Not yet"))
        self.btn_unset.setToolTip(tr("Leave it as it is in the archive.") if opened else tr("Leave these photos where they are for now."))
        ready = [g for g in self.groups if self._ready_to_apply(g)]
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
        there = bool(target and group and group.place(target))  # it can't go there twice
        possible = bool(group and not group.duplicates and (new or not self._opened_group(group)))
        self.btn_also.setVisible(possible and not there and bool(group and group.targets or len(self.archives) > 1))
        to = tr("To “{archive}”", archive=archive.name)
        tip = tr("Put these photos in this event of “{archive}”. Nothing moves until you check and apply.", archive=archive.name)
        also, also_tip = tr("Here and elsewhere…"), tr("Put these photos in this event, and then choose another one for them too. Each gets a copy.")
        if self.place:
            also, also_tip = tr("Also to “{archive}”", archive=archive.name), tr("Put a copy of these photos in this event too.")
            if self._elsewhere:
                to = tr("Instead of “{archive}”", archive=self._archive_of(self.place).name)
            if new:
                tip = tr("Put these photos in this event, and not in “{event}” any more.", event=self.place.name)
            elif self.changing:
                to = tr("Change this event")
                tip = tr("Its folder and its photos get their new names when you check and apply.")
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
        if all(g.duplicates for g in groups):
            return Group([m for g in groups for m in g.items], dated=False, duplicates=True)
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
        there = target.now
        event = archive.event_at(there)
        if event is None:
            return replace(target, folder=archive.event_path(target.title, start, end), start=start, end=end)
        if not target.was and not (event.start and event.parsed.sure):  # its folder doesn't say when it was
            return replace(target, start=start, end=end)
        return replace(target, folder=archive.renamed_path(there, target.title, start, end), start=start, end=end, was=there)

    def _change_event(self, before: Target, now: Target) -> None:
        """An event got another name or other dates: all the groups that go to it have to say the same."""
        for group in self.groups:
            group.targets = [replace(now, part=t.part) if t.same_event(before) else t for t in group.targets]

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
            media.keep_anyway = True
        self._not_duplicates(chosen)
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

    def bin_selected(self) -> None:
        """Put the photos selected in the recycle bin. It asks first if they're several, as some may be out of sight."""
        chosen, row, shown = [m.path for m in self.selected()], self._first_selected(), self._shown
        if not chosen or self.task:
            return
        if len(chosen) > 1 and not self._sure(tr("Put {files} in the recycle bin?", files=files_text(len(chosen)))):
            return

        def then(done: trash.Binned) -> None:
            if done.gone:
                self._binned(done.gone)
            if done.gone and self._shown & shown:  # go on from there, and not from the top: → is for the one that took its place
                before = self.model.index(min(row, len(self.model.items)) - 1)
                self.grid.selectionModel().setCurrentIndex(before, QItemSelectionModel.SelectionFlag.NoUpdate)
                self.grid.scrollTo(self.model.index(min(row, len(self.model.items) - 1)))
            if done.failed:
                say_not_binned(self, done.failed)

        self._run(lambda stop, progress: trash.put_all(chosen, stop, progress), then)

    def _binned(self, gone: set[Path]) -> None:
        self.forget_files(gone)
        self.binned.emit(gone)

    def forget_files(self, gone: set[Path]) -> None:
        """These went to the recycle bin. The folder of an event that has none left goes too, unless others are for it."""
        ours = {m for m in self.items if m.path in gone}
        changed = bool(ours)
        self._forget(ours)
        wanted = {folder for group in self.groups for target in group.targets for folder in (target.now, target.inside)}
        for archive in self.archives.values():
            if History(archive).clean_up({path.parent for path in gone}, wanted):
                archive.scan()
                changed = True
        self._parts = {}
        self._gone |= gone
        if changed:  # or else the name being typed would be lost for nothing
            self._refresh_list()
        self._look_for_others()

    def _look_for_others(self) -> None:
        """A duplicate of a file that went to the recycle bin may be the only one left: then it's a new photo again."""
        if self.task or self.viewer:  # it's done after that, as it changes the list
            return
        gone, self._gone = self._gone, set()
        if any(m.duplicate_of in gone for m in self.items):
            self._run(lambda stop, _: self._look_again(stop), self._found_others)

    def _found_others(self, lost: list[Media]) -> None:
        self._not_duplicates([m for m in lost if not m.duplicate_of])
        self._refresh_list()
        self._look_for_others()

    def fix_dates(self) -> None:
        group = self.group
        if not group:
            return
        chosen = self.selected() or list(group.items)
        sure = [g.first for g in self.groups if g.first and g is not group and not g.duplicates]
        alike = [m for m in self.items if not m.duplicate_of and m.opened == chosen[0].opened]  # its clock may have been right before
        dialog = FixDatesDialog(chosen[0], chosen, alike, sure[-1] if sure else None, self)
        if dialog.exec():
            self.dates_fixed(dialog.apply())

    def dates_fixed(self, changed: list[Media]) -> None:
        self.groups = [g for g in self.groups if not g.duplicates]
        self._redated.update(m for m in changed if m.opened)  # they stay in their event, in their new order
        for group in self.groups:
            group.sort()
        self.groups = grouping.put_back(self.groups, [m for m in changed if not m.opened], self.gap_time, self.by_folder.isChecked())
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
        if other := media.duplicate_of:
            menu.addAction(tr("Open the other copy's folder"), lambda: open_path(other.parent))
        menu.addSeparator()
        for made in (self.btn_name, *self.tools):
            if made is not self.btn_join and made.isVisibleTo(self):
                action = menu.addAction(made.text(), made.click)
                action.setEnabled(made.isEnabled())
        others = [g for g in self.groups if g is not self.group and not g.duplicates]
        if others and self.group and not self.group.duplicates:
            to = menu.addMenu(tr("Move to"))
            for other in others:
                text = other.target.name if other.target else self._group_title(other)
                to.addAction(text, lambda other=other: self.move_to(other))
        menu.exec(self.grid.viewport().mapToGlobal(where))

    # ---------------------------------------------------------------- names of their own, and subfolders

    def name_photos(self) -> None:
        """Ask what to call the photos selected."""
        chosen = self.selected()
        if chosen and self.btn_name.isEnabled():
            self._ask_name(chosen)

    def _ask_name(self, chosen: list[Media]) -> None:
        first = chosen[0]
        field = QLineEdit(first.given_name)
        if not first.given_name and first.opened and first.called is None and not names.NUMBERED.match(first.path.stem):
            field.setText(first.path.stem)
        field.setMaxLength(150)
        field.setPlaceholderText(tr("Such as: The first dance"))

        def about(text: str) -> str:
            name = names.given_name(text, first.path.suffix)
            if not name:
                return tr("Without a name, it gets a number like the others.")
            also = f", {name} 2{chosen[1].path.suffix.lower()}…" if len(chosen) > 1 else ""
            return tr("It will be called: {name}", name=f"{name}{first.path.suffix.lower()}{also}")

        question = ntr("What is this photo called?", "What are these photos called?", len(chosen))
        dialog = NameDialog(tr("Name a photo"), question, field, about, self.window())
        if dialog.exec():
            self.give_name(chosen, dialog.text)

    def give_name(self, chosen: list[Media], text: str) -> None:
        """Call the photos that, or number them if it's empty. Their files get the name when it's applied."""
        for media in chosen:
            stem, name = media.path.stem, names.given_name(text, media.path.suffix)
            as_it_is = name == stem or (not name and names.NUMBERED.match(stem)) if media.opened else not name
            media.called = None if as_it_is else name
        self.model.renamed()
        for row, group in enumerate(self.groups):
            self._describe(self.group_list.item(row), group)
        self._form_look()
        self._keep_soon()

    def _parts_of(self, target: Target) -> list[str]:
        """The subfolders an event has, and those chosen for it just now."""
        if target.now not in self._parts:
            self._parts[target.now] = subfolders(target.now)
        chosen = [t.part for g in self.groups for t in g.targets if t.part and t.same_event(target)]
        return sorted({names.key(part): part for part in (*chosen, *self._parts[target.now])}.values(), key=grouping.natural_key)

    def _part(self, target: Target, text: str) -> str:
        """The subfolder of the event a text means: the one that's there, however it's typed, or a new one."""
        wanted = names.key(text.strip())
        return next((part for part in self._parts_of(target) if names.key(part) == wanted), None) or names.part_name(text)

    def choose_part(self) -> None:
        """Ask which subfolder of their event the photos selected go in, or all of them if none is."""
        group = self.group
        target = self.place or (group.target if group else None)
        if not group or not target or not self.btn_part.isEnabled():
            return
        chosen = self.selected() or list(group.items)
        field = PartField()
        field.offer(self._parts_of(target))
        field.setEditText(target.part)

        def about(text: str) -> str:
            part = self._part(target, text)
            return tr("They go to: {folder}", folder=f"{target.folder.name}/{part}/" if part else f"{target.folder.name}/")

        question = ntr("Which subfolder of “{event}” is it for?", "Which subfolder of “{event}” are these for?", len(chosen), event=target.title)
        dialog = NameDialog(tr("Subfolder"), question, field, about, self.window())
        if dialog.exec():
            self.put_in_part(chosen, dialog.text)

    def put_in_part(self, chosen: list[Media], text: str) -> None:
        """Put photos in a subfolder of the events they go to, or out of it if there's no text."""
        group = self.group
        if not group or not group.targets or self.together:
            return
        made = Group(chosen, dated=any(m.usable_date for m in chosen))
        for target in group.targets:
            there = replace(target, part=self._part(target, text))
            if not made.place(there):
                made.targets.append(there)
        if made.same_places(group):
            return
        self._take_out(chosen)
        self._now_in(chosen, None)
        self.groups.append(made)
        if alike := [g for g in self.groups if g is not made and g.same_places(made)]:
            made = self._join([*alike, made])
        self._reorder()
        self._refresh_list(select=group if group in self.groups else made)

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
            Action(tr("Name…"), tr("Give it a name of its own. (N)"), Qt.Key.Key_N, self._name_viewed, lambda _: self.btn_name.isVisibleTo(self)),
            Action(tr("Leave out"), tr("Take it off this list. The file stays where it is. (Delete)"), Qt.Key.Key_Delete, self._leave_out_viewed),
            bin_action(self._bin_viewed),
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

    def _name_viewed(self, row: int) -> tuple[list[Path], int]:
        self._ask_name([self.model.items[row]])
        return self._paths(), row

    def _leave_out_viewed(self, row: int) -> Files | None:
        shown = self._shown
        self._only(row)
        self.remove_selected()
        return self._left(row, shown)

    def _bin_viewed(self, row: int) -> Files | None:
        shown, path = self._shown, self.model.items[row].path
        if put_in_bin(self, path):
            self._binned({path})
        return self._left(row, shown)

    def _left(self, row: int, shown: set[Group]) -> Files | None:
        """The photos to go on with, once one has gone from the event that was shown."""
        if not self.items or not self._shown & shown:
            return None  # that was the last one of the event
        return self._paths(), min(row, len(self.model.items) - 1)

    def _viewed(self, row: int) -> None:
        """Select the photo seen last, unless it's one of several that were selected before."""
        self.viewer = None
        if 0 <= row < len(self.model.items):
            if not self.grid.selectionModel().isSelected(self.model.index(row)):
                self._only(row)
            self.grid.scrollTo(self.model.index(row))
        self._look_for_others()

    def view_copy(self) -> None:
        """Show the other copy of the duplicate selected, or of the first one, among the photos of its event."""
        media = next(iter(self.selected() or self.model.items), None)
        if not media or not media.duplicate_of or self.task:
            return
        self.preview_on_hover.stop()
        other = media.duplicate_of
        archive = self._archive_with(other)
        event = archive.event_of(other.parent) if archive else None
        view_folder(self, self.thumbnails, event.path if event else other.parent, self._binned, None if event else [other], other)

    def _view_event(self, item: QListWidgetItem) -> None:
        if isinstance(event := item.data(Qt.ItemDataRole.UserRole), Event):
            view_folder(self, self.thumbnails, event.path, self._binned)

    def _near_menu(self, where) -> None:
        item = self.near.itemAt(where)
        event = item.data(Qt.ItemDataRole.UserRole) if item else None
        if isinstance(event, Event):
            menu = QMenu(self)
            menu.addAction(tr("See its photos"), lambda: view_folder(self, self.thumbnails, event.path, self._binned))
            menu.addAction(tr("Open it, to change it"), lambda: self.open_event(event)).setEnabled(self.task is None)
            menu.addAction(tr("Open the folder"), lambda: open_path(event.path))
            menu.exec(self.near.viewport().mapToGlobal(where))

    # ---------------------------------------------------------------- the event's form

    @property
    def changing(self) -> bool:
        """Whether the form is for what the event picked becomes, and not only for where photos go."""
        return self.existing is not None and self.change.isChecked()

    def _agree(self) -> None:
        """Enter does what the button in colour does."""
        self.set_event(also=self._elsewhere)

    def _name_chosen(self, name: str) -> None:
        self.title.setText(name)
        self.title.setFocus()
        self._form_changed()

    def _say_part(self) -> None:
        self._part_open = True
        self._form_look()
        self.part.setFocus()

    def _leave_existing(self) -> None:
        """The form isn't about an event that's there any more."""
        self.existing = None
        before, self._filling = self._filling, True
        self.change.setChecked(False)
        self._filling = before

    def _said(self) -> tuple[str, date, date | None]:
        """The name and the days in the form."""
        start = from_qdate(self.start.date())
        end = from_qdate(self.end.date()) if self.several.isChecked() else None
        return names.clean(self.title.text()), start, end if end and end > start else None

    def _say_days(self, start: date, end: date | None) -> None:
        self.start.setDate(to_qdate(start))
        self.end.setDate(to_qdate(end or start))
        self.several.setChecked(bool(end and end > start))

    def _give_days_back(self) -> None:
        """Another name is another event: the days of the one picked before aren't its own, unless the user said them."""
        if not self._borrowed:
            return
        (name, start, end), (title, first, last) = self._borrowed, self._said()
        if names.key(title) == names.key(name):
            return
        self._borrowed = None
        if first == start and last in (end, None):
            before, self._filling = self._filling, True
            own, until = self._own_days
            self._say_days(own, until if last or not end else None)
            self._filling = before

    def _probably_topic(self, group: Group) -> bool:
        """An archive without months is one of topics, and so is a subfolder with photos from several months."""
        long = group.folder and group.days and (group.days[1] - group.days[0]).days > 60
        return bool(long or (self.archive and self.archive.by_topic))

    def _fill_form(self, group: Group, keep: bool = False) -> None:
        """Describe group's event. With keep, it's what was chosen before and more, so what was typed stays."""
        keep = keep and self.title.text() != self._given
        typed = (self.title.text(), self.existing, from_qdate(self.end.date()) if self.several.isChecked() else None) if keep else None
        changed = self._said() if typed and self.changing else None
        self._filling = True
        self._leave_existing()
        self._borrowed = None
        if not typed:
            self.part.setEditText(self.place.part if self.place else "")
            self._part_open = False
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
        self._own_days = (days[0], days[1] if days[1] > days[0] else None)
        target = self.place
        self.place_list.show_places([(t, self._archive_of(t)) for t in group.targets], explain=not self._opened_group(group))
        if not typed:
            self._given = target.title if target else "" if group.duplicates else group.name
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
        if typed and typed[1] and not (isinstance(typed[1], Target) and any(t.same_event(typed[1]) for g in self._shown for t in g.targets)):
            self._pick(typed[1])
            if changed:
                _, first, last = changed
                if group.days:
                    first, last = min(first, group.days[0]), max(last or first, group.days[1])
                self._change_to(typed[0], first, last)
        elif target and self.archive and names.key(self.title.text()) == names.key(target.title):
            self._show_target(target, group)

    def _show_target(self, target: Target, group: Group) -> None:
        """Say which event it is that's chosen for group already, and what's to change in it."""
        assert self.archive is not None
        whole = replace(target, part="")
        event = self.archive.event_at(target.now)
        if event is None:
            if any(t.same_event(target) for g in self.groups if g not in self._shown for t in g.targets):
                self._pick(whole)  # others go to it too, in its subfolders: another name could be for them all
            return
        self._pick(event, longer=target.was is not None or target.covers(group.days))
        if target.was and self.form_target() != target:  # it isn't only longer: it's what the user made of it
            self._change_to(target.title, target.start, target.end)
        elif self._opened_group(group):  # that's what it was opened for
            self._change_to(target.title, target.start or from_qdate(self.start.date()), target.end)

    def _change_to(self, title: str, start: date | None, end: date | None) -> None:
        """The form for what the event picked becomes, with these in it."""
        self._filling = True
        self.change.setChecked(True)
        self.title.setText(title)
        if start:
            self._say_days(start, end)
        self._filling = False
        self._form_look()

    def _change_toggled(self, on: bool) -> None:
        if self._filling or not self.existing:
            return
        if on:
            base, days = self._base, self.group.days if self.group else None
            if base and base.start and self.longer.isChecked() and not self.longer.isHidden():
                base = self._stretched(base, days)
                self._filling = True
                self._say_days(base.start or self._said()[1], base.end)
                self._filling = False
            self._form_look()
            self.title.setFocus()
            self.title.selectAll()
        else:
            self._pick(self.existing, longer=self.longer.isChecked())

    def _form_changed(self, *_) -> None:
        if self._filling:
            return
        if not self.changing:
            self._leave_existing()
            self._give_days_back()
        self._show_near()
        self._form_look()

    @property
    def _typed(self) -> str:
        """The name the user is looking for, or giving a new event. One that was suggested isn't."""
        text = self.title.text()
        return "" if text == self._given or self.existing else names.clean(text)

    def _show_near(self) -> None:
        """List the events there are around then, or those with the name typed if there are any."""
        self.near.clear()
        if not self.archive:
            return
        day = from_qdate(self.start.date())
        topic, typed = self.is_topic.isChecked(), self._typed
        if topic:
            events = self.archive.topics(day.year)
        else:  # first those with the name it has, as the photos of a long event come in little by little
            events = list(dict.fromkeys([*self.archive.called(self.title.text(), day), *self.archive.near(day)]))
        ready = {target.now: target for target in self._ready_near(day, topic)}
        around = {names.loose_key(said.title) for said in (*events, *ready.values())}
        if typed:
            sure = topic or self.group is None or self.group.dated  # if not, the day is only a guess
            alike = [e for e in events if names.has_words(e.title, typed)] if topic else self.archive.like(typed, day, 90 if sure else None)
            chosen = {there: target for there, target in ready.items() if names.has_words(target.title, typed)}
            if alike or chosen:
                events, ready = alike[:LISTED], chosen
            else:
                typed = ""
        if typed:
            self.near_label.setText(tr("In “{archive}”, with that name", archive=self.archive.name))
        else:
            text = tr("Topics of that year in “{archive}”", archive=self.archive.name) if topic else tr("In “{archive}” around then", archive=self.archive.name)
            self.near_label.setText(text)
        self._offer_names(day, topic, around)
        twins = {g.holder: len(g.items) for g in self.groups if g.duplicates}
        chosen = {e.path for e in events if e.path in ready and not ready[e.path].was}  # as they are in the archive
        for target in (t for there, t in ready.items() if there not in chosen):
            when = "" if topic or not target.start else f"{days_text(target.start, target.end)} · "
            item = QListWidgetItem(f"✓ {when}{target.title}")
            item.setData(Qt.ItemDataRole.UserRole, target)
            item.setToolTip(tr("You chose this event for other photos just now."))
            item.setForeground(QColor(theme().success))
            self.near.addItem(item)
        for event in (e for e in events if e.path in chosen or e.path not in ready):
            text = event.title if topic or not event.start else f"{days_text(event.start, event.parsed.end)} · {event.title}"
            item = QListWidgetItem(f"✓ {text}" if event.path in chosen else text)
            item.setData(Qt.ItemDataRole.UserRole, event)
            item.setToolTip(self.archive.relative(event.path) + "\n" + tr("Double-click to see its photos."))
            if n := twins.get(event.path):  # then the new ones from around then are probably for it too
                item.setText(f"{item.text()}\n" + ntr("{n} duplicate", "{n} duplicates", n))
                already = ntr("{n} of the new photos is in it already.", "{n} of the new photos are in it already.", n)
                item.setToolTip(f"{already}\n{item.toolTip()}")
            if event.path in chosen:
                item.setToolTip(tr("You chose this event for other photos just now.") + "\n" + item.toolTip())
                item.setForeground(QColor(theme().success))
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
        self._mark_near()

    def _mark_near(self) -> None:
        """Keep the event picked marked in the list, and in sight."""
        for row in range(self.near.count()) if self.existing else ():
            said = self.near.item(row).data(Qt.ItemDataRole.UserRole)
            if said is self.existing or (isinstance(said, Target) and isinstance(self.existing, Target) and said.same_event(self.existing)):
                self.near.setCurrentRow(row)
                self.near.scrollToItem(self.near.item(row))
                return
        self.near.setCurrentRow(-1)

    def _offer_names(self, day: date, topic: bool, around: set[str]) -> None:
        """Names to give a new event with one click: those of the same days of other years, or that were used before and
        have the words typed. One that's listed already, by its key in around, is there to be picked instead."""
        archive, group, typed = self.archive, self.group, self._typed
        found: list[tuple[str, str]] = []
        sure = topic or bool(group and group.dated) or day != self._own_days[0]
        if not archive or not group or group.duplicates or self.existing or (self.title.text() and not typed):
            pass
        elif typed:
            used = [name for name in (archive.topic_titles() if topic else archive.titles()) if names.has_words(name, typed)]
            used.sort(key=lambda name: not names.loose_key(name).startswith(names.loose_key(typed)))
            around = around | {names.loose_key(typed)}
            found = [(name, tr("You've used this name before.")) for name in used]
        elif topic:
            found = [(name, tr("A topic of other years.")) for name in archive.topic_titles()]
        elif sure:
            for name, events in archive.yearly(day).items():
                when = [days_text(e.start, e.end) for e in events if e.start]
                found.append((name, tr("What it was called in other years:") + "\n" + "\n".join(when[:5])))
        self.chips.offer([(name, tip) for name, tip in found if names.loose_key(name) not in around][:CHIPS])

    def _form_days(self) -> tuple[date, date] | None:
        """The days the form says, if they're several."""
        if self.is_topic.isChecked() or not self.several.isChecked():
            return None
        return from_qdate(self.start.date()), from_qdate(self.end.date())

    def _ready(self) -> list[Target]:
        """The events of this archive that are chosen for other groups, but not applied yet."""
        ready: list[Target] = []
        for target in (t for g in self.groups if g not in self._shown and self._ready_to_apply(g) for t in g.targets):
            if self.archive and target.archive == self.archive.root and not any(t.same_event(target) for t in ready):
                ready.append(replace(target, part=""))
        return ready

    def _ready_days(self) -> list[Days]:
        """The same for the calendar, but for those it knows of from the archive."""
        there = {e.path for e in self.archive.events} if self.archive else set()
        return [(t.start, t.end or t.start, f"✓ {t.title}") for t in self._ready() if t.start and t.now not in there]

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
        if not self._borrowed:
            self._own_days = self._said()[1:]
        sure = self.group is None or self.group.dated  # a date that can't be right mustn't go in the event's name
        self._pick(item.data(Qt.ItemDataRole.UserRole), longer=sure)

    def _pick(self, event: Event | Target, longer: bool = True) -> None:
        """Say in the form that it's an event that's there, or one that was chosen for others."""
        self._filling = True
        self._leave_existing()
        if event.start:
            self._say_days(event.start, event.end)
        self.title.setText(event.title)
        self.title.setCursorPosition(0)  # a long name is read from its start
        self.existing = event
        self._as_picked = self._said()
        if event.start:
            self._borrowed = self._as_picked
        self.longer.setChecked(longer)
        self._filling = False
        self._mark_near()
        self._offer_names(from_qdate(self.start.date()), self.is_topic.isChecked(), set())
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
        several = not topic and self.several.isChecked()
        self.several.setVisible(not topic)
        for made in (self.end, self.dash):
            made.setVisible(several)
        if self.start.displayFormat() != (wanted := OF_SEVERAL if several else ONE_DAY):
            self.start.setDisplayFormat(wanted)
        self.end.setMinimumDate(self.start.date())
        within = len(self._within())
        self.btn_within.setVisible(within > 0)
        self.btn_within.setText(ntr("+ {n} more from those days", "+ {n} more from those days", within))
        base, group = self._base, self.group
        days = group.days if group else None
        self.change.setVisible(self.existing is not None)
        in_part = bool(self.part.currentText().strip())  # what's in a subfolder has no say in the event's dates
        self.longer.setVisible(bool(base and not topic and not in_part and not self.changing and not base.covers(days)))
        if base and base.start and days:
            wide = days_text(min(base.start, days[0]), max(base.end or base.start, days[1]))
            self.longer.setText(tr("Make it longer: {days}", days=wide))
        target = self.form_target()
        self.part.offer(self._parts_of(target) if target else [])
        self._part_open = self._part_open or in_part
        self.part_row.setVisible(self._part_open and not (group and group.duplicates))
        self.result.link.setVisible(not self._part_open)
        if group and group.duplicates:
            self.result.say(tr("These are there already. To put them in an event as well, press “Sort them anyway”."))
        elif target and group:
            self._show_result(target, group)
        else:
            self.result.say(tr("Pick an event, or type a name for a new one."))
        self._refresh_buttons()

    def _show_result(self, target: Target, group: Group) -> None:
        """Say what comes of putting group in target."""
        assert self.archive is not None
        shown = next((m for m in group.items if not m.given_name), group.items[0])
        folder = target.folder / target.part
        day = day_in_name([shown], None, target.start, target.end, bool(target.part))
        stem = shown.given_name or names.file_stem(target.file_title, day, 1, limit=names.title_limit(len(str(folder))))
        kind, tag, note = NEW, tr("New topic") if target.start is None else tr("New event"), ""
        if target.start and any(e.path != target.folder for e in self.archive.called(target.title, target.start)):
            note = tr("To add to the event with this name instead, pick it above.")
        if all(m.opened and m.path.parent == target.inside for m in group.items):
            kind, tag, note = (RENAME, tr("Renames the event"), "") if target.was else (SAME, tr("No changes yet"), "")
        elif target.was:
            kind, tag, note = RENAME, tr("Adds to the event, and renames it"), ""
        elif isinstance(self.existing, Target):
            kind, tag, note = ADD, tr("Adds to the event you just chose"), ""
        elif target.folder.is_dir():
            kind, tag = ADD, tr("Adds to the event")
            if target.part and not target.inside.is_dir():
                kind, tag = NEW, tr("New subfolder in the event")
        name = f"{target.folder.name}/{target.part}" if target.part else target.folder.name
        relative = self.archive.relative(folder)
        above = [self.archive.name, *self.archive.relative(target.folder).split("/")[:-1]]
        place = tr("It's called “{folder}” now", folder=target.was.name) if target.was else " / ".join(above)
        self.result.show_folder(kind, tag, name, place, note, f"{self.archive.name} / {relative}/\n{stem}{shown.path.suffix.lower()}")

    def form_target(self) -> Target | None:
        """The event the form describes now, and the subfolder of it."""
        target = self._form_event()
        return replace(target, part=self._part(target, self.part.currentText())) if target else None

    def _changed(self, title: str, start: date | None, end: date | None) -> Target:
        """What the event picked becomes with that name and those dates. Without a start it's a topic."""
        assert self.archive is not None and self.existing is not None
        there = self.existing.path if isinstance(self.existing, Event) else self.existing.now
        event = self.archive.event_at(there)
        topic = event is not None and self.archive.is_topic(event)
        if start is None:
            folder = (there.parent if topic else self.archive.general_path(self._said()[1].year)) / title
        elif event is None or topic:
            folder = self.archive.event_path(title, start, end)
        else:
            folder = self.archive.renamed_path(there, title, start, end)
        was = there if event and str(folder) != str(there) else None
        return Target(folder, title, start, end, self.archive.root, was)

    def _form_event(self) -> Target | None:
        title, start, end = self._said()
        if not title or not self.archive:
            return None
        existing = self.existing
        was_topic = isinstance(existing, Target) and existing.start is None or isinstance(existing, Event) and self.archive.is_topic(existing)
        if self.changing and (self._said() != self._as_picked or was_topic != self.is_topic.isChecked()):
            return self._changed(title, None if self.is_topic.isChecked() else start, end)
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
        changing = self.changing  # then its dates are what the user says, whatever goes in it

        def same(event: Target) -> bool:
            return any(event.same_event(t) for t in known)

        def now(event: Target) -> Target:
            """The same subfolder of the event, as it is from now on."""
            return replace(target, part=event.part) if same(event) else event

        if self.together:
            group = self._join(self.chosen_groups)
        out = [now(t).same_place(target) or any(t.same_place(b) for b in before) for t in group.targets]
        spot = out.index(True) if True in out else len(out)
        group.targets = [now(t) for t, is_out in zip(group.targets, out) if not is_out]
        group.targets.insert(spot, target)

        # Others for the same event are one with these from now on, unless they go to different ones as well.
        others = [g for g in self.groups if g is not group and any(same(t) for t in g.targets)]
        alike = [g for g in others if Group(targets=[now(t) for t in g.targets]).same_places(group)]
        apart = [g for g in others if g not in alike]
        for other in apart:
            theirs = [t for t in other.targets if same(t) and not t.part]
            if theirs and not changing and target.covers(group.days) and all(t.covers(other.days) for t in theirs):
                target = replace(self._stretched(replace(target, part=""), other.days), part=target.part)
        group.targets = [now(t) for t in group.targets]
        for other in others:
            other.targets = [now(t) for t in other.targets]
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
        chosen = self.chosen_groups
        for group in chosen:
            group.targets = []
        self._forget({m for g in chosen for m in g.items if m.opened})  # they stay in the event they're in
        self._refresh_list()

    def show_place(self, target: Target) -> None:
        """Show one of the events the photos go to in the form."""
        self.place = target
        self._refresh_list()

    def remove_place(self, target: Target) -> None:
        for group in self.chosen_groups:
            group.targets = [t for t in group.targets if not t.same_place(target)]
        self._refresh_list()

    # ---------------------------------------------------------------- applying

    def _how_chosen(self) -> None:
        self.settings.setValue("how", self.how.currentData())
        self._refresh_buttons()

    def _holder(self, media: Media) -> Archive:
        """The archive a duplicate is in already, or the chosen one if it's only among the new files."""
        assert self.archive is not None
        return (self._archive_with(media.duplicate_of) if media.duplicate_of else None) or self.picked or self.archive

    def _look_again(self, stop) -> list[Media]:
        """The duplicates whose other copy isn't where it was, though its archive is there. If it was only moved, or
        there's yet another one, they're duplicates of that now. If not, they aren't any more: they may be the only one left.
        """

        def is_there(archive: Archive | None) -> bool:
            return archive is None or archive.root.is_dir()

        twins = [m for g in self.groups if g.duplicates for m in g.items]
        lost = [m for m in twins if m.duplicate_of and not still_there(m) and is_there(self._archive_with(m.duplicate_of))]
        if lost:
            mark_duplicates(lost, *self.archives.values(), stop=stop)
        return lost

    def make_plans(self, stop=lambda: False, progress=None) -> list[PlanFor]:
        """The moves for the events chosen, for each archive, and what's wrong with them. Reads the events that are there.

        Photos for several events are copied to each, and moved to the last one: by then all the copies are made.
        Those of an event that was opened stay in it, if it's still one of theirs, and the others get a copy.
        Duplicates are set aside in the archive that has the other copy, in a folder called what its event is.
        """
        copy = self.how.currentData() == "copy"
        aside = not copy and self.aside.isChecked()
        # An archive with photos that go to others comes after those: its folders may get new names.
        giving = {root for root in self.archives if any(m.opened and m.path.is_relative_to(root) for m in self.items)}
        roots = sorted(self.archives, key=lambda root: root in giving)
        wanted: dict[Path, dict[str, dict[str, tuple[Target, list[Media]]]]] = {root: {} for root in roots}  # by event, and subfolder
        home: dict[Media, Target] = {}  # where the file itself goes, or stays
        leaving: set[Path] = set()
        twins: dict[Path, list[tuple[Path, Path]]] = {}
        today = f"{datetime.now():%Y-%m-%d}"
        for group in self.groups:
            targets = sorted(group.targets, key=lambda target: roots.index(self._archive_of(target).root))
            for target in targets:
                parts = wanted[self._archive_of(target).root].setdefault(names.key(str(target.now)), {})
                parts.setdefault(names.key(target.part), (target, []))[1].extend(group.items)
            for media in group.items if targets else []:
                stays = next((t for t in targets if t.inside == media.path.parent), None)
                home[media] = stays or targets[-1]
                if not stays and not (copy and not media.opened):
                    leaving.add(media.path)
            for media in group.items if group.duplicates and aside else []:
                if still_there(media):
                    archive = self._holder(media)
                    folder = archive.aside_folder / today / (group.holder.name if group.holder else "")
                    twins.setdefault(archive.root, []).append((media.path, folder / media.path.name))
        made: list[PlanFor] = []
        spent: dict[int, int] = {}
        for root in roots:
            archive, events = self.archives[root], list(wanted[root].values())
            if not events and root not in twins:
                continue
            titles = dict.fromkeys(target.name for parts in events for target, _ in parts.values())
            plan = Plan(", ".join(titles) or tr("Duplicates"))
            renamed = []
            for parts in events:
                event = next(iter(parts.values()))[0]
                before = archive.event_at(event.now)
                if event.was:  # then the photos that are in it have to follow, wherever they are in it
                    for part in ("", *subfolders(event.was)):
                        parts.setdefault(names.key(part), (replace(event, part=part), []))
                    if str(event.was) != str(event.folder):
                        renamed.append(Move(event.was, event.folder, FOLDER))
                for target, items in parts.values():
                    here, coming = target.inside, {m.path for m in items}
                    there = [here / n for n in list_dir(here)[1] if is_media(n)]
                    existing = read_many([p for p in there if p not in coming and p not in leaving], archive, stop)
                    existing += [m for m in items if m.path.parent == here]
                    new = sorted((m for m in items if m.path.parent != here), key=grouping.order_key)
                    copied = {m for m in new if not home[m].same_place(target) or (copy and not m.opened)}
                    moves = plan_event(
                        target.folder / target.part,
                        target.file_title,
                        target.start,
                        target.end,
                        new,
                        existing,
                        copied,
                        was_title=before.title if before and not target.part else "",
                        part=bool(target.part),
                    )
                    plan.moves += before_renaming(here, moves)
                    plan.corrected += [m for m in items if m.fixed]
            plan.moves += set_aside(twins.get(root, []))
            plan.moves += renamed
            if plan.moves or not self._redated.isdisjoint(plan.corrected):
                made.append((archive, plan, check(plan, spent=spent)))
        return made

    def preview(self) -> None:
        if self.task is None:
            self._run(lambda stop, progress: (self._look_again(stop), self.make_plans(stop, progress)), lambda made: self._show_plans(*made))

    def _show_plans(self, lost: list[Media], plans: list[PlanFor]) -> None:
        """Check and apply one archive after the other. Going back leaves that one and the rest for later."""
        self.preview_on_hover.stop()
        for archive, plan, _ in plans:
            if not plan.moves:  # only dates were corrected, and no name depends on them
                History(archive).remember_dates(plan)
                self._redated.difference_update(plan.corrected)
        if lost:
            new = [m for m in lost if not m.duplicate_of]
            self._not_duplicates(new)
            self._refresh_list()
        if lost and new:
            text = ntr(
                "The other copy of {n} photo isn't there any more, so it's with the new photos now.",
                "The other copies of {n} photos aren't there any more, so they're with the new photos now.",
                len(new),
            )
            QMessageBox.information(self, tr("Not duplicates any more"), text)
            if not any(plan.moves for _, plan, _ in plans):
                return
        if not any(plan.moves for _, plan, _ in plans):
            text = tr("The archive remembers the corrected dates.") + " " if plans else ""
            QMessageBox.information(self, tr("Nothing to rename"), text + tr("Every file has the right name and place already."))
            self._refresh_list()
            return
        plans = [made for made in plans if made[1].moves]
        total, done = Outcome(), []
        for number, (archive, plan, problems) in enumerate(plans, 1):
            step = tr("{n} of {total}", n=number, total=len(plans)) if len(plans) > 1 else ""
            dialog = ApplyDialog(archive, plan, problems, self, step)
            if not dialog.exec() or not dialog.outcome:
                break
            outcome = dialog.outcome
            self._take_off(archive, plan, outcome)
            total.done += outcome.done
            total.failed += outcome.failed
            total.stopped = outcome.stopped
            done.append(archive)
            if outcome.stopped or self._still_needed(done, [later for _, later, _ in plans[number:]]):
                break
        if done:
            self._refresh_list(select=0)
            self.done.emit(total, done)

    def _take_off(self, archive: Archive, plan: Plan, outcome: Outcome) -> None:
        """Take what's in its place off the list, but for photos that have others to go to yet."""
        put = {(move.source, move.target.parent) for move in plan.moves if move.target in outcome.reached}  # the files, and their folders
        gone, planned = {source for source, _ in put}, {move.source for move in plan.moves}

        def is_in(media: Media, target: Target) -> bool:
            right = target.archive == archive.root and media.path not in planned and media.path.parent == target.inside
            return right or (media.path, target.inside) in put

        done: set[Media] = set()
        groups: list[Group] = []
        for group in self.groups:
            if not group.targets:
                done.update(m for m in group.items if m.path in gone)  # duplicates, set aside
                groups.append(group)
                continue
            wanted, left = len(group.targets), dict[tuple[Target, ...], list[Media]]()
            for media in group.items:
                left.setdefault(tuple(t for t in group.targets if not is_in(media, t)), []).append(media)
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
        now = {move.source: move.target for move in plan.moves if move.target in outcome.reached}
        for media in self.items:
            if other := media.duplicate_of:
                media.duplicate_of = next((p for p in plan.places(now.get(other, other)) if exists(p)), other)

    def _still_needed(self, applied: list[Archive], later: list[Plan]) -> bool:
        """Whether one of the plans to come would move a photo that hasn't got to one of the archives before it."""
        leaving = {move.source for plan in later for move in plan.moves}
        roots = {archive.root for archive in applied}
        return any(t.archive in roots for g in self.groups for t in g.targets for m in g.items if m.path in leaving)

    @property
    def unsaved(self) -> bool:
        return any(self._ready_to_apply(g) for g in self.groups) or any(m.called is not None for m in self.items)

    # ---------------------------------------------------------------- what isn't applied yet, for the next time

    def _keep_soon(self) -> None:
        if self.work_file:
            self._keep_later.start()

    def keep_work(self) -> bool:
        """Write down the events that were chosen and the dates that were corrected. Gives whether they're safe."""
        self._keep_later.stop()
        if not self.unsaved and not any(m.fixed for m in self.items if not m.opened):
            if self._ours and self.work_file:
                self._ours = False
                self.work_file.unlink(missing_ok=True)
            return True
        if not self.work_file:
            return False
        try:
            unfinished.save(self.work_file, self.items, self.groups, self._redated)
        except OSError:
            return False
        self._ours = True
        return True

    def bring_back(self) -> None:
        """Go on from where the user was when the app was closed."""
        data = unfinished.load(self.work_file) if self.work_file else None
        if not data or self.items or self.task or not self.archive:
            return
        archives = dict(self.archives)

        def work(stop, progress):
            found = unfinished.bring_back(data, archives, stop, progress)
            settled = {m.path for g in found.groups if g.targets for m in g.items}
            mark_duplicates(found.items, *archives.values(), stop=stop, settled=settled)
            return found

        self._run(work, self._brought_back)

    def _brought_back(self, found: unfinished.Work) -> None:
        if not found.items:
            self.came_back.emit(tr("The photos you were sorting aren't there now. Is their disk connected?") if found.lost else "")
            return
        self.items, self.groups, self._redated, self._ours = found.items, found.groups, found.redated, True
        dates.doubt_together([m for m in self.items if not m.opened])
        placed = {m for g in self.groups for m in g.items}
        for group in self.groups:
            group.items = [m for m in group.items if not m.duplicate_of]
        rest = [m for m in self.items if m not in placed and not m.duplicate_of]  # they were duplicates then
        self.groups = grouping.put_back(self.groups, rest, self.gap_time, self.by_folder.isChecked())
        self._gather_duplicates()
        self._refresh_list(select=next((g for g in self.groups if not g.targets), 0))
        if ready := [g for g in self.groups if self._ready_to_apply(g)]:
            events, files = ntr("{n} event", "{n} events", len(ready)), files_text(sum(len(g.items) for g in ready))
            text = tr("Here's what you hadn't applied yet: {events}, {files}.", events=events, files=files)
        else:
            text = tr("Here are the photos you were sorting: {files}.", files=files_text(len(self.items)))
        if found.lost:
            text += " " + ntr("{n} photo has moved or changed since, and was left out.", "{n} photos have moved or changed since, and were left out.", found.lost)
        if found.undecided:
            text += " " + ntr("Choose {n} event again: its folder isn't there now.", "Choose {n} events again: their folders aren't there now.", found.undecided)
        self.came_back.emit(text)

    def close_work(self) -> None:
        self._keep_later.stop()
        self.preview_on_hover.stop()
        if self.task:
            self.task.stop()
            self.task.wait()
