"""The form that says which event it is: the search in it, the days it gives, the names it offers, and what it says comes of it."""

from datetime import date

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from ordino.library import Archive
from ordino.ui.event_form import ADD, NEW, RENAME, SAME

from .helpers import photo
from .test_changing_events import open_it
from .test_long_events import pick
from .test_window import add, app, choose, window  # noqa: F401


def event(root, name, taken=None):
    """An event of the archive, with a photo in it."""
    year, month = name[:4], name[5:7]
    folder = root / year / {"01": "1-Ιανουάριος", "08": "8-Αύγουστος", "12": "12-Δεκέμβριος"}[month] / name
    photo(folder / "a.jpg", f"{taken or name[:10]} 18:00:00")
    return folder


def app_events():
    for _ in range(3):
        QApplication.processEvents()


def listed(page):
    return [page.near.item(n).text() for n in range(page.near.count())]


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


# ---------------------------------------------------------------- looking for an event


def test_typing_lists_the_events_with_that_name(trip):
    everything = listed(trip)
    assert len(everything) == 2 and "around then" in trip.near_label.text()
    type_in(trip, "ιθακη σαβ")  # without accents, in any order
    assert listed(trip) == ["12–14 December 2026 · Σαββατοκύριακο στην Ιθάκη"] and "with that name" in trip.near_label.text()
    type_in(trip, "Βόλτα")  # there's none, so what was on around then stays in sight
    assert listed(trip) == everything and "around then" in trip.near_label.text()
    type_in(trip, "")
    assert listed(trip) == everything


def test_the_event_picked_stays_in_sight(trip):
    pick(trip, "Ιθάκη")
    row = trip.near.currentRow()
    assert "Ιθάκη" in trip.near.item(row).text() and trip.near.item(row).isSelected()
    spot = trip.near.visualItemRect(trip.near.item(row))
    assert spot.top() >= 0 and spot.bottom() <= trip.near.viewport().height()
    trip.set_event()
    trip.group_list.setCurrentRow(0)
    assert "Ιθάκη" in trip.near.currentItem().text()  # also when it's looked at again
    type_in(trip, "Βόλτα")
    assert trip.near.currentItem() is None


def test_an_event_of_long_ago_is_only_found_for_photos_without_a_date(window, tmp_path):  # noqa: F811
    event(window.archive.root, "2024-08-05-Καλοκαίρι")
    window.refresh()
    source = tmp_path / "νέες"
    photo(source / "a.jpg", "2026-12-08 18:00:00")
    photo(source / "b.jpg")
    add(window, source)
    page = window.sort_page
    type_in(page, "Καλοκαίρι")
    assert not any("Καλοκαίρι" in text for text in listed(page))  # these photos can't be from it
    page.group_list.setCurrentRow(1)
    type_in(page, "Καλοκαίρι")
    assert listed(page) == ["5 August 2024 · Καλοκαίρι"]


def test_choosing_with_the_keys(trip):
    type_in(trip, "ιθάκη")
    QTest.keyClick(trip.title, Qt.Key.Key_Down)
    assert trip.existing and trip.title.text() == "Σαββατοκύριακο στην Ιθάκη"
    QTest.keyClick(trip.near, Qt.Key.Key_Return)
    assert trip.groups[0].target.title == "Σαββατοκύριακο στην Ιθάκη"


# ---------------------------------------------------------------- names of other years


@pytest.fixture
def years(tmp_path):
    root = tmp_path / "Χρονιές"
    for name in (
        "2023-12-11-Γενέθλια Οδυσσέα",
        "2024-12-08-Γενέθλια Οδυσσέα",
        "2024-12-10-Αγώνας",
        "2025-12-13-Γενέθλια Οδυσσεα",  # its accent was forgotten once
        "2025-12-31_2026-01-02-Πρωτοχρονιά 2026",
        "2025-08-01_12-20-Ανακαίνιση",  # goes on for months
        "2026-12-09-Στολισμός",
    ):
        event(root, name)
    archive = Archive(root)
    archive.scan()
    return archive


def test_what_the_events_around_then_were_called(years):
    found = years.yearly(date(2026, 12, 10))
    assert list(found) == ["Γενέθλια Οδυσσεα", "Αγώνας"]  # that of most years first, as it was written last
    assert [e.year for e in found["Γενέθλια Οδυσσεα"]] == [2025, 2024, 2023]
    assert years.yearly(date(2026, 6, 10)) == {}


def test_new_year_is_near_the_end_of_december(years):
    assert list(years.yearly(date(2026, 12, 30))) == ["Πρωτοχρονιά 2027"]  # with its own year
    assert list(years.yearly(date(2028, 1, 3))) == ["Πρωτοχρονιά 2028"]
    assert "Πρωτοχρονιά 2025" in years.yearly(date(2025, 1, 1))  # photos of an earlier year come later


def test_the_29th_of_february(tmp_path):
    archive = Archive(tmp_path)
    (tmp_path / "2023" / "2-Φεβρουάριος" / "2023-02-28-Απόκριες").mkdir(parents=True)
    archive.scan()
    assert list(archive.yearly(date(2024, 2, 29))) == ["Απόκριες"]


@pytest.fixture
def birthday(window, tmp_path):  # noqa: F811
    root = window.archive.root
    for name in ("2024-12-11-Γενέθλια Οδυσσέα", "2025-12-09-Γενέθλια Οδυσσέα", "2025-12-08-Στολισμός", "2025-08-15-Γενέθλια Πηνελόπης"):
        event(root, name)
    window.refresh()
    add(window, photo(tmp_path / "νέες" / "a.jpg", "2026-12-10 18:00:00").parent)
    return window.sort_page


def test_a_name_of_other_years_with_one_click(birthday):
    page = birthday
    assert [name for name, _ in page.chips.names] == ["Γενέθλια Οδυσσέα"]  # there's one called Στολισμός this year already
    assert "9 December 2025\n11 December 2024" in page.chips.buttons[0].toolTip() and page.chips.isVisible()
    page.chips.buttons[0].click()
    assert page.form_target().folder.name == "2026-12-10-Γενέθλια Οδυσσέα" and page.form_target().was is None
    assert not page.chips.names and page.btn_set.isEnabled()


def test_typing_offers_the_names_used_before(birthday):
    page = birthday
    type_in(page, "γενεθ")
    assert [name for name, _ in page.chips.names] == ["Γενέθλια Οδυσσέα", "Γενέθλια Πηνελόπης"]
    type_in(page, "Γενέθλια Πηνελόπης")
    assert not page.chips.names  # that's it already
    pick(page, "Στολισμός")
    assert not page.chips.names and not page.chips.isVisible()


def test_names_that_dont_fit_are_left_out(birthday):
    chips = birthday.chips
    chips.offer([("Ένα όνομα τόσο μεγάλο που δεν χωράει με τίποτα σε μία μόνο γραμμή της φόρμας", ""), ("Βόλτα", "")])
    assert chips.buttons[0].text().endswith("…") and chips.buttons[0].width() <= chips.width()
    assert not chips.buttons[1].isVisible()


def test_topics_of_other_years(window, tmp_path):  # noqa: F811
    photo(window.archive.root / "2025" / "Γενικά Θέματα" / "Αστεία" / "a.jpg", "2025-02-01 10:00:00")
    window.refresh()
    add(window, photo(tmp_path / "νέες" / "a.jpg", "2026-12-10 18:00:00").parent)
    page = window.sort_page
    page.is_topic.setChecked(True)
    assert listed(page) == ["Άσχετες"] and [name for name, _ in page.chips.names] == ["Αστεία"]


# ---------------------------------------------------------------- what comes of it


def test_what_the_form_says_comes_of_it(trip):
    result = trip.result
    assert "Pick an event" in result.text() and not result.head.isVisible()
    type_in(trip, "Γενέθλια")
    assert (result.tag.property("kind"), result.folder.text()) == (NEW, "2026-12-10-Γενέθλια")
    assert result.toolTip().endswith("2026/12-Δεκέμβριος/2026-12-10-Γενέθλια/\n2026-12-10_Γενέθλια_001.jpg")
    pick(trip, "Ιθάκη")
    assert result.tag.property("kind") == RENAME and "2026-12-12_14-Σαββατοκύριακο στην Ιθάκη" in result.place.full
    trip.longer.setChecked(False)
    assert result.tag.property("kind") == ADD


def test_an_opened_event_says_that_nothing_changes(window):  # noqa: F811
    page = open_it(window, "Στολισμός")
    assert page.result.tag.property("kind") == SAME and not page.btn_also.isVisible()


def test_a_subfolder_is_asked_for_only_when_its_wanted(trip):
    type_in(trip, "Γενέθλια")
    assert trip.result.link.isVisible() and not trip.part_row.isVisible()
    trip.result.link.click()
    assert trip.part_row.isVisible() and not trip.result.link.isVisible()
    trip.part.setEditText("Τούρτα")
    trip.part.setEditText("")
    assert trip.part_row.isVisible()  # it mustn't go away while it's typed
    trip.part.setEditText("Τούρτα")
    trip.set_event()
    trip.group_list.setCurrentRow(0)
    assert trip.part_row.isVisible() and trip.result.folder.text() == "2026-12-10-Γενέθλια/Τούρτα"


def test_long_names_dont_widen_the_form(trip):
    form = trip.result.parentWidget()
    type_in(trip, "Γενέθλια")
    before = form.minimumSizeHint().width()
    type_in(trip, "Γενέθλια" * 15)
    trip.chips.offer([("Γενέθλια " * 15, "")])
    assert form.minimumSizeHint().width() == before


def test_the_buttons_fill_their_rows(window, tmp_path):  # noqa: F811
    from ordino.places import Place, Places

    second = tmp_path / "Όμιλος"
    second.mkdir()
    Places(window.settings).save(None, [Place(window.archive.root, "Οικογένεια"), Place(second, "Ο όμιλος της κωπηλασίας")])
    window.open_folders()
    add(window, photo(tmp_path / "νέες" / "a.jpg", "2026-12-10 18:00:00").parent)
    page = window.sort_page
    type_in(page, "Γενέθλια")
    page.btn_also.click()
    assert not page.btn_also.isVisible()  # it's there already
    window.bar.buttons[second].click()
    app_events()
    shown = [made for made in (page.btn_unset, page.btn_set, page.btn_also) if made.isVisible()]
    assert len(shown) == 3
    rows = {}
    for made in shown:
        rows.setdefault(made.geometry().center().y(), []).append(made.geometry())
    for row in rows.values():
        assert row[0].left() == page.result.geometry().left() and abs(row[-1].right() - page.result.geometry().right()) <= len(row)


@pytest.mark.parametrize("height", [840, 700, 640])
def test_nothing_in_the_form_is_squeezed(window, tmp_path, height):  # noqa: F811
    """It scrolls instead."""
    from ordino.places import Place, Places

    second = tmp_path / "Όμιλος"
    second.mkdir()
    Places(window.settings).save(None, [Place(window.archive.root, "Οικογένεια"), Place(second, "Όμιλος")])
    window.open_folders()
    window.resize(1320, height)
    add(window, photo(tmp_path / "νέες" / "a.jpg", "2026-12-10 18:00:00").parent)
    page = window.sort_page
    type_in(page, "Γενέθλια")
    page.part.setEditText("Τούρτα")
    page.btn_also.click()
    app_events()
    hint = page.place_list.more
    assert hint.isVisibleTo(page) and hint.height() >= hint.heightForWidth(hint.width())
    assert page.near.height() >= page.near.minimumHeight()
