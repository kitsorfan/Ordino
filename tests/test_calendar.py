"""The calendar of the date fields, and the events offered from the whole month."""

from datetime import date

from PySide6.QtCore import QDate, QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from ordino.library import Archive

from .helpers import photo
from .test_window import add, app, choose, window  # noqa: F401


def archive_of(root, *folders):
    for folder in folders:
        photo(root / "2026" / folder / "a.jpg", "2026-12-01 10:00:00")
    archive = Archive(root)
    archive.scan()
    return archive


def offered(page):
    return [page.near.item(n).text() for n in range(page.near.count())]


def test_near_has_the_whole_month(tmp_path):
    archive = archive_of(
        tmp_path / "Α",
        "10-Οκτώβριος/2026-10-31-Μακριά",
        "11-Νοέμβριος/2026-11-10_12-02-Ανακαίνιση",
        "11-Νοέμβριος/2026-11-20-Παλιότερα",
        "11-Νοέμβριος/2026-11-28-Λίγο πριν",
        "12-Δεκέμβριος/2026-12-05-Ίδια μέρα",
        "12-Δεκέμβριος/2026-12-31-Παραμονή",
        "12-Δεκέμβριος/Διάφορα",
        "Γενικά Θέματα/Άσχετες",
    )
    found = [e.title for e in archive.near(date(2026, 12, 5))]
    assert found == ["Ίδια μέρα", "Ανακαίνιση", "Λίγο πριν", "Παραμονή", "Διάφορα"]
    assert [e.title for e in archive.near(date(2026, 12, 31))][:2] == ["Παραμονή", "Ίδια μέρα"]
    assert archive.near(date(2027, 2, 28)) == []


def test_an_event_from_the_other_end_of_the_month_is_offered(window, tmp_path):  # noqa: F811
    page = window.sort_page
    add(window, photo(tmp_path / "νέες" / "a.jpg", "2026-12-30 19:00:00").parent)
    assert any("Στολισμός" in text for text in offered(page))  # on the 8th
    page.start.setDate(QDate(2026, 6, 1))
    assert offered(page) == ["Nothing that month yet"]
    assert not page.near.item(0).flags() & Qt.ItemFlag.ItemIsEnabled


def test_the_calendar_marks_the_days_with_events(window, tmp_path):  # noqa: F811
    page = window.sort_page
    photo(tmp_path / "νέες" / "a.jpg", "2026-12-10 19:00:00")
    add(window, photo(tmp_path / "νέες" / "b.jpg", "2026-12-20 19:00:00").parent)
    choose(page, "Γενέθλια")  # not applied yet, but it's chosen
    picker = page.start.picker
    picker.setSelectedDate(page.start.date())
    picker.refresh()
    assert {day.day() for day in picker.marks} == {8, 10}
    assert "Στολισμός" in picker.marks[QDate(2026, 12, 8)][0]
    assert picker.marks[QDate(2026, 12, 10)][0].endswith("✓ Γενέθλια")
    assert picker.note.text().startswith("1 event") or picker.note.text().startswith("2 events")
    picker.setCurrentPage(2026, 6)
    assert picker.marks == {} and picker.note.text().startswith("Nothing this month")


def test_the_calendar_opens_with_room_for_every_day(window, tmp_path):  # noqa: F811
    page = window.sort_page
    add(window, photo(tmp_path / "νέες" / "a.jpg", "2026-12-10 19:00:00").parent)
    page.several.setChecked(True)
    page.end.setDate(QDate(2026, 12, 14))
    picker = page.end.picker
    QTest.mouseClick(page.end, Qt.MouseButton.LeftButton, pos=QPoint(page.end.width() - 10, page.end.height() // 2))
    picker.grab()
    assert len(picker._cells) == 42
    assert min(rect.width() for rect in picker._cells.values()) > picker.fontMetrics().horizontalAdvance("30") + 8
    assert picker.note.isVisible() and picker.height() >= picker.sizeHint().height()
    assert picker._day_at(picker._cells[QDate(2026, 12, 25)].center()) == QDate(2026, 12, 25)
    QTest.mouseClick(picker._days, Qt.MouseButton.LeftButton, pos=picker._cells[QDate(2026, 12, 25)].center())
    assert page.end.date() == QDate(2026, 12, 25) and not picker.isVisible()


def test_scrolling_over_a_date_leaves_it_as_it_is(window, tmp_path):  # noqa: F811
    page = window.sort_page
    add(window, photo(tmp_path / "νέες" / "a.jpg", "2026-12-10 19:00:00").parent)
    page.title.setFocus()
    before, where = page.start.date(), QPointF(5, 5)
    wheel = QWheelEvent(
        where, page.start.mapToGlobal(where), QPoint(), QPoint(0, 120), Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False,
    )  # fmt: skip
    QApplication.sendEvent(page.start, wheel)
    assert page.start.date() == before
