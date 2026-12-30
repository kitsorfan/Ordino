"""The form that says which event it is: the days it gives a new one."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from .helpers import photo
from .test_long_events import pick
from .test_window import add, app, window  # noqa: F401


def event(root, name, taken=None):
    """An event of the archive, with a photo in it."""
    year, month = name[:4], name[5:7]
    folder = root / year / {"01": "1-Ιανουάριος", "08": "8-Αύγουστος", "12": "12-Δεκέμβριος"}[month] / name
    photo(folder / "a.jpg", f"{taken or name[:10]} 18:00:00")
    return folder


def type_in(page, text):
    page.title.setFocus()
    page.title.selectAll()
    QTest.keyClick(page.title, Qt.Key.Key_Delete)
    page.title.insert(text)
    page.title.textEdited.emit(page.title.text())


@pytest.fixture
def trip(window, tmp_path):  # noqa: F811
    """A photo from the 10th, and an event of the archive from the 12th to the 14th."""
    event(window.archive.root, "2026-12-12_14-Σαββατοκύριακο στην Ιθάκη")
    window.refresh()
    add(window, photo(tmp_path / "νέες" / "a.jpg", "2026-12-10 18:00:00").parent)
    return window.sort_page


# ---------------------------------------------------------------- the days of a new event


def test_a_new_name_brings_back_the_photos_own_days(trip):
    pick(trip, "Ιθάκη")
    assert trip.form_target().folder.name == "2026-12-10_14-Σαββατοκύριακο στην Ιθάκη"
    type_in(trip, "Γενέθλια")
    assert trip.existing is None and trip.form_target().folder.name == "2026-12-10-Γενέθλια"
    assert not trip.several.isChecked()


def test_days_the_user_said_stay(trip):
    trip.start.setDate(trip.start.date().addDays(1))  # the 11th, before looking at another event
    pick(trip, "Ιθάκη")
    type_in(trip, "Γενέθλια")
    assert trip.form_target().folder.name == "2026-12-11-Γενέθλια"
    pick(trip, "Ιθάκη")
    trip.end.setDate(trip.end.date().addDays(1))  # and after
    type_in(trip, "Γιορτή")
    assert trip.form_target().folder.name == "2026-12-12_15-Γιορτή"


def test_unticking_several_days_doesnt_keep_the_other_events_first_day(trip):
    pick(trip, "Ιθάκη")
    trip.several.setChecked(False)
    type_in(trip, "Γενέθλια")
    assert trip.form_target().folder.name == "2026-12-10-Γενέθλια"


def test_an_event_that_changes_its_name_keeps_its_days(trip):
    pick(trip, "Ιθάκη")
    trip.longer.setChecked(False)
    trip.change.setChecked(True)
    type_in(trip, "Εκδρομή")
    assert trip.form_target().folder.name == "2026-12-12_14-Εκδρομή" and trip.form_target().was


def test_another_archive_gets_the_events_days_or_the_photos_own(window, tmp_path):  # noqa: F811
    from ordino.places import Place, Places

    first, second = window.archive.root, tmp_path / "Όμιλος"
    event(first, "2026-12-12_14-Σαββατοκύριακο στην Ιθάκη")
    second.mkdir()
    Places(window.settings).save(None, [Place(first, "Οικογένεια"), Place(second, "Όμιλος")])
    window.open_folders()
    add(window, photo(tmp_path / "νέες" / "a.jpg", "2026-12-10 18:00:00").parent)
    page = window.sort_page
    pick(page, "Ιθάκη")
    page.btn_also.click()
    window.bar.buttons[second].click()
    assert page.form_target().folder.name == "2026-12-10_14-Σαββατοκύριακο στην Ιθάκη"  # the same event, with this day in it
    type_in(page, "Κωπηλασία")
    assert page.form_target().folder.name == "2026-12-10-Κωπηλασία"


def test_a_date_that_cant_be_right_doesnt_make_an_event_longer(window, tmp_path):  # noqa: F811
    source = tmp_path / "νέες"
    photo(source / "a.jpg", "2026-12-08 18:00:00")
    photo(source / "b.jpg", "2007-01-01 00:00:00", modified="2026-12-08 19:00:00")
    add(window, source)
    page = window.sort_page
    page.group_list.setCurrentRow(1)
    assert not page.group.dated
    pick(page, "Στολισμός")
    assert not page.longer.isChecked() and page.form_target().folder.name == "8-12 Στολισμός"
