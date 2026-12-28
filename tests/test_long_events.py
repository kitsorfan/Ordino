"""Events of many days, such as a renovation: their photos come in as many suggestions, or little by little."""

from datetime import date, datetime

import pytest

from ordino import grouping
from ordino.dates import CAMERA, Media
from ordino.moves import History

from .helpers import photo, tree
from .test_window import add, agree, app, apply, choose, event_files, select, wait, window  # noqa: F401

DAYS = (1, 2, 5, 9, 13)


@pytest.fixture
def renovation(window, tmp_path):  # noqa: F811
    """Photos of a kitchen on five days of December, and of a birthday on one of the days between."""
    source = tmp_path / "νέες"
    for day in DAYS:
        for n in (1, 2):
            photo(source / f"K{day:02}_{n}.jpg", f"2026-12-{day:02} 1{n}:00:00")
    photo(source / "B.jpg", "2026-12-07 20:00:00")
    add(window, source)
    page = window.sort_page
    assert len(page.groups) == 6
    return page


def choose_rows(page, *rows):
    page.group_list.setCurrentRow(rows[0])
    for row in rows[1:]:
        page.group_list.item(row).setSelected(True)


def pick(page, text):
    page._existing_chosen(next(page.near.item(n) for n in range(page.near.count()) if text in page.near.item(n).text()))


def test_several_suggestions_become_one_event(window, renovation, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    page = renovation
    choose_rows(page, 0, 1, 2, 4, 5)  # not the birthday
    assert len(page.model.items) == 10 and len(page.groups) == 6  # only shown together so far
    assert (page.start.date().day(), page.end.date().day(), page.several.isChecked()) == (1, 13, True)
    choose(page, "Ανακαίνιση κουζίνας")
    assert sorted(len(g.items) for g in page.groups) == [1, 10]
    assert [m.path.name for m in page.group.items] == ["B.jpg"]  # on to what's left
    apply(window, page)
    files = event_files(window, "2026-12-01_13-Ανακαίνιση κουζίνας")
    assert files[0] == "2026-12-01_Ανακαίνιση_κουζίνας_001.jpg" and files[-1] == "2026-12-13_Ανακαίνιση_κουζίνας_010.jpg"


def test_the_last_day_offers_what_is_between(renovation):
    page = renovation
    assert page.btn_within.isHidden()
    page.title.setText("Ανακαίνιση")
    page.several.setChecked(True)
    page.end.setDate(page.start.date().addDays(8))
    assert not page.btn_within.isHidden() and len(page._within()) == 4  # the 2nd, 5th, 7th and 9th
    page.choose_within()
    assert len(page.chosen_groups) == 5 and page.title.text() == "Ανακαίνιση"
    page.group_list.item(3).setSelected(False)  # the birthday isn't part of it
    assert len(page.chosen_groups) == 4 and page.title.text() == "Ανακαίνιση"
    page.set_event()
    assert page.groups[0].target.folder.name == "2026-12-01_09-Ανακαίνιση" and len(page.groups[0].items) == 8


def test_an_event_just_chosen_is_offered_to_the_next_day(renovation):
    page = renovation
    choose(page, "Ανακαίνιση")
    assert page.group.first.day == 2
    pick(page, "✓")
    assert page.longer.isChecked() and page.form_target().folder.name == "2026-12-01_02-Ανακαίνιση"
    page.set_event()
    assert page.groups[0].target.folder.name == "2026-12-01_02-Ανακαίνιση" and len(page.groups[0].items) == 4
    assert len(page.groups) == 5


def test_photos_that_come_later_make_the_event_longer(window, tmp_path, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    page = window.sort_page
    add(window, photo(tmp_path / "α" / "a.jpg", "2026-12-01 10:00:00").parent)
    choose(page, "Ανακαίνιση")
    apply(window, page)
    before = tree(window.archive.root)
    late = photo(tmp_path / "β" / "b.jpg", "2026-12-20 10:00:00")  # too far to be near it, but for its name
    page.how.setCurrentIndex(page.how.findData("copy"))
    add(window, late)
    page.title.setText("ανακαίνιση")
    page._form_changed()
    assert "pick it above" in page.example.text()
    pick(page, "Ανακαίνιση")
    assert "1–20 December 2026" in page.longer.text() and not page.longer.isHidden()
    page.set_event()
    apply(window, page)
    folder = "2026-12-01_20-Ανακαίνιση"
    assert event_files(window, folder) == ["2026-12-01_Ανακαίνιση_001.jpg", "2026-12-20_Ανακαίνιση_002.jpg"]
    assert not page.items and late.exists()  # the copy is found where its folder is now
    assert not (window.archive.root / "2026" / "12-Δεκέμβριος" / "2026-12-01-Ανακαίνιση").exists()
    history = History(window.archive)
    history.undo(history.next_to_undo())
    assert tree(window.archive.root) == before


def test_typing_an_events_name_and_more_days_makes_it_longer(renovation):
    page = renovation
    page.group_list.setCurrentRow(3)  # the 7th
    page.start.setDate(page.start.date().addDays(1))
    page.several.setChecked(True)
    page.end.setDate(page.start.date().addDays(4))
    page.title.setText("στολισμός")
    page._form_changed()
    target = page.form_target()
    assert (target.was.name, target.folder.name) == ("8-12 Στολισμός", "2026-12-08_12-Στολισμός")


def test_the_event_can_stay_as_it_is(window, tmp_path, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    page = window.sort_page
    add(window, photo(tmp_path / "νέες" / "a.jpg", "2026-12-10 19:00:00").parent)
    pick(page, "Στολισμός")
    assert page.form_target().folder.name == "2026-12-08_10-Στολισμός"
    page.longer.setChecked(False)
    assert page.form_target().folder.name == "8-12 Στολισμός"
    page.set_event()
    apply(window, page)
    assert event_files(window, "8-12 Στολισμός") == ["2026-12-08_Στολισμός_001.jpg", "IMG_1.JPG"]


def test_a_corrected_date_is_remembered_when_the_folder_is_renamed(window, tmp_path, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    page = window.sort_page
    add(window, photo(tmp_path / "νέες" / "a.jpg", "2007-01-01 00:00:00", modified="2026-12-10 19:00:00").parent)
    page.items[0].fixed = datetime(2026, 12, 10, 19)
    page.dates_fixed(list(page.items))
    pick(page, "Στολισμός")
    page.set_event()
    apply(window, page)
    kept = window.archive.corrections._load()
    assert list(kept.values()) == ["2026-12-10T19:00:00"]


def test_photos_moved_into_a_chosen_event_bring_their_day(renovation):
    page = renovation
    choose(page, "Ανακαίνιση")
    select(page, 0, 1)  # those of the 2nd
    page.move_to(page.groups[0])
    assert page.groups[0].target.folder.name == "2026-12-01_02-Ανακαίνιση"
    page.group_list.setCurrentRow(0)
    page.several.setChecked(False)  # only the first day: that's what the user wants, so it stays
    page.set_event()
    page.group_list.setCurrentRow(1)
    select(page, 0)
    page.move_to(page.groups[0])
    assert page.groups[0].target.folder.name == "2026-12-01-Ανακαίνιση"


def test_leaving_photos_out_of_several(renovation):
    page = renovation
    choose_rows(page, 0, 1)
    select(page, 0)
    page.remove_selected()
    assert len(page.chosen_groups) == 2 and len(page.model.items) == 3
    select(page, 0, 1)
    page.new_group()  # one from each day
    assert sorted(len(g.items) for g in page.groups) == [1, 1, 2, 2, 2, 2]


def test_duplicates_are_never_part_of_it(window, tmp_path):  # noqa: F811
    source = tmp_path / "νέες"
    photo(source / "a.jpg", "2026-12-10 18:00:00")
    original = window.archive.root / "2026" / "12-Δεκέμβριος" / "8-12 Στολισμός" / "IMG_1.JPG"
    (source / "again.jpg").write_bytes(original.read_bytes())
    page = window.sort_page
    add(window, source)
    choose_rows(page, 0, 1)
    assert len(page.chosen_groups) == 1 and not page.group.duplicates


def media(name, when):
    from pathlib import Path

    taken = datetime.fromisoformat(when)
    return Media(Path(name), 1, taken, taken, CAMERA)


def test_a_new_photo_between_an_events_days_isnt_taken_for_part_of_it():
    long = grouping.join(grouping.suggest([media("a", "2026-12-01 10:00"), media("b", "2026-12-13 10:00")]))
    assert long.days == (date(2026, 12, 1), date(2026, 12, 13))
    groups = grouping.put_back([long], [media("c", "2026-12-07 10:00"), media("d", "2026-12-13 12:00")])
    assert [[m.path.name for m in g.items] for g in groups] == [["a", "b", "d"], ["c"]]
