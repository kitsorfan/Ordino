"""The date fields, and the calendar that opens from them: it shows which days have events already."""

from __future__ import annotations

from calendar import monthrange
from datetime import date
from typing import Callable, Iterable

from PySide6.QtCore import QDate, QEvent, QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QTextCharFormat
from PySide6.QtWidgets import QCalendarWidget, QDateEdit, QLabel, QSizePolicy, QTableView, QToolTip, QWidget

from ..i18n import ntr, tr
from ..library import Archive
from .common import days_text, to_qdate
from .theme import theme

Days = tuple[date, date, str]  # an event's first and last day, and its name
DOTS = 3  # at most, for a day with many events


class Calendar(QCalendarWidget):
    """A month at a time. The days with events have a dot for each, and give their names when pointed at."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.archive: Callable[[], Archive | None] = lambda: None  # whose events to show
        self.others: Callable[[], Iterable[Days]] = lambda: ()  # events that aren't in it yet
        self.span: Callable[[], tuple[date, date] | None] = lambda: None  # the days to show as one stretch
        self.marks: dict[QDate, list[str]] = {}
        self._cells: dict[QDate, QRect] = {}
        self._pointed: QDate | None = None
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setVerticalHeaderFormat(QCalendarWidget.VerticalHeaderFormat.NoVerticalHeader)
        self.note = QLabel(objectName="calendarNote")
        self.note.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)  # a long name mustn't widen it
        self.note.hide()
        self.layout().addWidget(self.note)
        self.layout().setContentsMargins(1, 1, 1, 1)  # its border
        self._days = self.findChild(QTableView).viewport()
        self._days.setMouseTracking(True)
        self._days.installEventFilter(self)
        self.currentPageChanged.connect(lambda *_: self.refresh())

    def sizeHint(self) -> QSize:
        text = self.fontMetrics()
        side = max(round(text.height() * 2.1), text.horizontalAdvance("30") + 14)
        note = self.note.sizeHint().height() if self.archive() else 0  # it's asked before the note is shown
        return QSize(side * 7 + 20, side * 8 + 16 + note)

    minimumSizeHint = sizeHint

    def showEvent(self, event) -> None:
        self.refresh()
        super().showEvent(event)

    def refresh(self) -> None:
        """Look again at what's in the month that's shown."""
        plain, muted = QTextCharFormat(), QTextCharFormat()
        muted.setForeground(QColor(theme().muted))
        self.setHeaderTextFormat(muted)
        for day in (Qt.DayOfWeek.Saturday, Qt.DayOfWeek.Sunday):  # they're red otherwise
            self.setWeekdayTextFormat(day, plain)
        year, month = self.yearShown(), self.monthShown()
        first, last = date(year, month, 1), date(year, month, monthrange(year, month)[1])
        archive = self.archive()
        events = [(e.start, e.end, e.title) for e in archive.between(first, last)] if archive else []
        events += [days for days in self.others() if days[0] <= last and days[1] >= first]
        self.marks, self._cells, self._pointed = {}, {}, None
        for start, end, title in events:
            for number in range(max(start, first).day, min(end, last).day + 1):
                self.marks.setdefault(QDate(year, month, number), []).append(f"{days_text(start, end)} · {title}")
        self.note.setVisible(archive is not None)
        if archive:
            total = len(events) + len(archive.undated(year, month))
            count = ntr("{n} event this month in “{archive}”", "{n} events this month in “{archive}”", total, archive=archive.name)
            self.note.setText(count if total else tr("Nothing this month in “{archive}” yet", archive=archive.name))
        self.updateCells()

    def paintCell(self, painter: QPainter, rect: QRect, day: QDate) -> None:
        self._cells[day] = QRect(rect)
        look = theme()
        this_month = (day.year(), day.month()) == (self.yearShown(), self.monthShown())
        allowed = self.minimumDate() <= day <= self.maximumDate()
        chosen = day == self.selectedDate()
        span = self.span()
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        cell = QRectF(rect).adjusted(1.5, 1.5, -1.5, -1.5)
        if span and to_qdate(span[0]) <= day <= to_qdate(span[1]) and span[0] < span[1]:
            shade = QColor(look.accent)
            shade.setAlphaF(0.20)
            painter.fillRect(QRectF(rect).adjusted(0, 1.5, 0, -1.5), shade)
        if chosen:
            painter.setBrush(QColor(look.accent))
            painter.drawRoundedRect(cell, 7, 7)
        elif day == self._pointed and allowed:
            painter.setBrush(QColor(look.raised_hover))
            painter.drawRoundedRect(cell, 7, 7)
        elif day == QDate.currentDate():
            painter.setPen(QPen(QColor(look.border_hover), 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRoundedRect(cell, 7, 7)
        painter.setPen(QColor("white" if chosen else look.text if this_month and allowed else look.disabled))
        marks = self.marks.get(day, [])
        if marks:
            font = painter.font()
            font.setBold(True)
            painter.setFont(font)
        painter.drawText(rect.adjusted(0, 0, 0, -4), Qt.AlignmentFlag.AlignCenter, str(day.day()))
        if marks:
            archive = self.archive()
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor("white" if chosen else archive and archive.color or look.accent))
            dots = min(DOTS, len(marks))
            for number in range(dots):
                x = rect.left() + rect.width() / 2 + (number - (dots - 1) / 2) * 7
                painter.drawEllipse(QRectF(x - 2.25, rect.bottom() - 9, 4.5, 4.5))
        painter.restore()

    def _day_at(self, where: QPoint) -> QDate | None:
        return next((day for day, rect in self._cells.items() if rect.contains(where)), None)

    def eventFilter(self, watched, event) -> bool:
        if watched is getattr(self, "_days", None):
            kind = event.type()
            if kind == QEvent.Type.ToolTip:
                names = self.marks.get(self._day_at(event.pos()) or QDate(), [])
                QToolTip.showText(event.globalPos(), "\n".join(names), self._days)
                return True
            if kind in (QEvent.Type.MouseMove, QEvent.Type.Leave):
                pointed = self._day_at(event.position().toPoint()) if kind == QEvent.Type.MouseMove else None
                if pointed != self._pointed:
                    self._pointed = pointed
                    self._days.update()
            elif kind == QEvent.Type.Resize:
                self._cells.clear()
        return super().eventFilter(watched, event)


class DateField(QDateEdit):
    """A day, to type or to choose from a Calendar."""

    def __init__(self, shown_as: str) -> None:
        super().__init__()
        self.setDisplayFormat(shown_as)
        self.setCalendarPopup(True)
        self.picker = Calendar(self)
        self.setCalendarWidget(self.picker)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, event) -> None:
        """Scrolling the form mustn't change a date on the way."""
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()
