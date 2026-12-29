"""Events that are in the archive already and turn out to be something else, their subfolders, and photos with names of their own."""

from datetime import date, datetime
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from ordino import moves, names
from ordino.dates import read_media
from ordino.library import Archive
from ordino.moves import FOLDER, History, Move, Plan, check, plan_event
from ordino.ui.dialogs import FixDatesDialog
from ordino.ui.naming import EventPicker, NameDialog

from .helpers import photo, tree
from .test_long_events import choose_rows, pick
from .test_window import add, agree, app, apply, choose, event_files, select, wait, window  # noqa: F401

MONTH = Path("2026") / "12-Δεκέμβριος"
WEDDING = "2026-12-20-Γάμος"


@pytest.fixture
def wedding(window, monkeypatch):  # noqa: F811
    """An event that this app named, with four photos, and one of them in a subfolder."""
    agree(monkeypatch)
    folder = window.archive.root / MONTH / WEDDING
    for n in (1, 2, 3):
        photo(folder / f"2026-12-20_Γάμος_00{n}.jpg", f"2026-12-20 1{n}:00:00")
    photo(folder / "Προετοιμασία" / "2026-12-19_Προετοιμασία_001.jpg", "2026-12-19 09:00:00")
    window.refresh()
    return folder


def files(window, name=""):  # noqa: F811
    root = window.archive.root / MONTH / name
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


def open_it(window, title):  # noqa: F811
    page = window.sort_page
    page.open_event(next(e for e in window.archive.events if e.title == title))
    wait(lambda: page.task is None)
    return page


def undo(window):  # noqa: F811
    window._undo_last()
    wait(lambda: not window.busy)


def answer(monkeypatch, text):
    """Type that in the dialog that asks for a name, and press OK."""
    seen = []

    def run(dialog):
        dialog.line.setText(text)
        seen.append(dialog.said.text())
        return 1

    monkeypatch.setattr(NameDialog, "exec", run)
    return seen


# ---------------------------------------------------------------- changing an event


def test_new_photos_show_that_the_event_was_another(window, wedding, tmp_path):  # noqa: F811
    before = tree(window.archive.root)
    page = window.sort_page
    add(window, photo(tmp_path / "νέες" / "a.jpg", "2026-12-20 11:30:00"))
    pick(page, "Γάμος")
    assert page.change.isVisible() and not page.change.isChecked()
    page.change.setChecked(True)
    page.title.setText("Γάμος και βάφτιση")
    page._form_changed()
    assert page.existing and "becomes" in page.example.text()  # it's still about that event
    page.set_event()
    apply(window, page)
    assert not wedding.exists()
    assert files(window, "2026-12-20-Γάμος και βάφτιση") == [
        *(f"2026-12-20_Γάμος_και_βάφτιση_00{n}.jpg" for n in (1, 2, 3, 4)),
        "Προετοιμασία/2026-12-19_Προετοιμασία_001.jpg",
    ]
    second = window.archive.root / MONTH / "2026-12-20-Γάμος και βάφτιση" / "2026-12-20_Γάμος_και_βάφτιση_002.jpg"
    assert read_media(second).taken == datetime(2026, 12, 20, 11, 30)
    undo(window)
    assert tree(window.archive.root) == before and (tmp_path / "νέες" / "a.jpg").exists()


def test_without_the_tick_another_name_is_a_new_event(window, wedding, tmp_path):  # noqa: F811
    page = window.sort_page
    add(window, photo(tmp_path / "νέες" / "a.jpg", "2026-12-20 11:30:00"))
    pick(page, "Γάμος")
    page.title.setText("Βάφτιση")
    page._form_changed()
    assert page.existing is None and not page.change.isVisible()
    assert page.form_target().was is None and page.form_target().folder.name == "2026-12-20-Βάφτιση"


def test_unticking_brings_back_what_it_was(window, wedding, tmp_path):  # noqa: F811
    page = window.sort_page
    add(window, photo(tmp_path / "νέες" / "a.jpg", "2026-12-20 11:30:00"))
    pick(page, "Γάμος")
    page.change.setChecked(True)
    page.title.setText("Άλλο")
    page._form_changed()
    page.change.setChecked(False)
    assert page.title.text() == "Γάμος" and page.form_target().folder == wedding and page.form_target().was is None


def test_an_event_opened_and_renamed_without_anything_new(window, wedding):  # noqa: F811
    before = tree(window.archive.root)
    page = open_it(window, "Γάμος")
    assert [(g.target.part, len(g.items)) for g in page.groups] == [("Προετοιμασία", 1), ("", 3)]
    assert not page.unsaved and not page.btn_apply.isEnabled() and "No changes yet" in page.group_list.item(1).text()
    page.group_list.setCurrentRow(1)
    assert page.change.isChecked() and page.title.text() == "Γάμος" and page.btn_unset.text() == "Close"
    page.title.setText("Γάμος Πηνελόπης")
    page.start.setDate(page.start.date().addDays(1))
    page._form_changed()
    page.set_event()
    assert page.unsaved and {g.target.folder.name for g in page.groups} == {"2026-12-21-Γάμος Πηνελόπης"}  # its subfolder too
    apply(window, page)
    assert files(window, "2026-12-21-Γάμος Πηνελόπης") == [
        *(f"2026-12-21_Γάμος_Πηνελόπης_00{n}.jpg" for n in (1, 2, 3)),
        "Προετοιμασία/2026-12-19_Προετοιμασία_001.jpg",
    ]
    assert not page.items and not page.groups  # none of them is left in the list
    undo(window)
    assert tree(window.archive.root) == before


def test_what_was_changed_is_shown_again(window, wedding):  # noqa: F811
    page = open_it(window, "Γάμος")
    page.group_list.setCurrentRow(1)
    page.title.setText("Γάμος Πηνελόπης")
    page._form_changed()
    page.set_event()
    page.group_list.setCurrentRow(0)
    assert page.title.text() == "Γάμος Πηνελόπης" and page.change.isChecked() and page.part.currentText() == "Προετοιμασία"
    assert page.form_target() == page.groups[0].target
    page.title.setText("Γάμος")  # and it can go back to what it was
    page._form_changed()
    page.set_event()
    assert not page.unsaved and all(g.target.was is None for g in page.groups)


def test_an_event_is_listed_once(window, wedding, tmp_path):  # noqa: F811
    def listed():
        texts = [page.near.item(row).text() for row in range(page.near.count())]
        return [text for text in texts if "Γάμος" in text or "Βάφτιση" in text]

    page = open_it(window, "Γάμος")
    assert len(page.groups) == 2  # with its subfolder
    choose_rows(page, 0)
    assert listed() == ["20 December 2026 · Γάμος"]  # opened, but nobody chose it for anything

    add(window, photo(tmp_path / "a.jpg", "2026-12-22 11:30:00"), photo(tmp_path / "b.jpg", "2026-12-24 11:30:00"))
    choose_rows(page, 2)
    pick(page, "Γάμος")
    page.longer.setChecked(False)
    page.set_event()
    assert [len(g.targets) for g in page.groups] == [1, 1, 0]  # one with those that were opened
    choose_rows(page, 2)
    assert listed() == ["✓ 20 December 2026 · Γάμος"]

    choose_rows(page, 1)
    page.change.setChecked(True)
    page.title.setText("Βάφτιση")
    page.set_event()
    choose_rows(page, 2)
    assert len(listed()) == 1 and listed()[0].startswith("✓") and listed()[0].endswith("Βάφτιση")


def test_closing_an_opened_event_leaves_it(window, wedding):  # noqa: F811
    before = tree(window.archive.root)
    page = open_it(window, "Γάμος")
    page.group_list.setCurrentRow(1)
    page.btn_unset.click()
    assert [g.target.part for g in page.groups] == ["Προετοιμασία"]
    page.btn_unset.click()
    assert not page.items and tree(window.archive.root) == before


def test_some_photos_were_from_another_event(window, wedding):  # noqa: F811
    """They're taken out into one of their own, and those that stay keep their numbers."""
    before = tree(window.archive.root)
    page = open_it(window, "Γάμος")
    page.group_list.setCurrentRow(1)
    select(page, 1)
    page.new_group()
    assert not page.group.targets and not page.change.isVisible()
    choose(page, "Βόλτα")
    apply(window, page)
    assert files(window, "2026-12-20-Βόλτα") == ["2026-12-20_Βόλτα_001.jpg"]
    assert files(window, WEDDING) == ["2026-12-20_Γάμος_001.jpg", "2026-12-20_Γάμος_003.jpg", "Προετοιμασία/2026-12-19_Προετοιμασία_001.jpg"]
    undo(window)
    assert tree(window.archive.root) == before


def test_photos_leave_an_event_that_gets_another_name(window, wedding):  # noqa: F811
    before = tree(window.archive.root)
    page = open_it(window, "Γάμος")
    page.group_list.setCurrentRow(1)
    page.title.setText("Γιορτή")
    page._form_changed()
    page.set_event()
    page.group_list.setCurrentRow(1)
    select(page, 0)
    page.new_group()
    choose(page, "Βόλτα")
    apply(window, page)
    assert files(window, "2026-12-20-Βόλτα") == ["2026-12-20_Βόλτα_001.jpg"]
    assert files(window, "2026-12-20-Γιορτή")[:2] == ["2026-12-20_Γιορτή_002.jpg", "2026-12-20_Γιορτή_003.jpg"]
    undo(window)
    assert tree(window.archive.root) == before


def test_copying_is_only_for_the_new_photos(window, wedding, tmp_path):  # noqa: F811
    page = window.sort_page
    page.how.setCurrentIndex(page.how.findData("copy"))
    new = photo(tmp_path / "νέες" / "a.jpg", "2026-12-10 11:30:00")
    add(window, new)
    choose(page, "Βόλτα")
    open_it(window, "Γάμος")
    page.group_list.setCurrentRow([bool(g.target.part) for g in page.groups].index(False, 1))
    select(page, 0)
    page.move_to(page.groups[0])
    apply(window, page)
    assert new.exists() and len(files(window)) == 6  # with the one that was there from the start
    assert len(files(window, "2026-12-10_20-Βόλτα")) == 2


def test_an_opened_events_photos_are_never_duplicates(window, wedding, tmp_path):  # noqa: F811
    twin = wedding.parent / "2026-12-22-Άλλο" / "2026-12-22_Άλλο_001.jpg"
    twin.parent.mkdir()
    twin.write_bytes((wedding / "2026-12-20_Γάμος_001.jpg").read_bytes())
    window.refresh()
    page = open_it(window, "Γάμος")
    add(window, photo(tmp_path / "νέες" / "a.jpg", "2026-12-28 10:00:00"))
    assert not any(g.duplicates for g in page.groups)


def test_an_event_named_by_hand_keeps_its_files_names(window, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    page = open_it(window, "Στολισμός")
    assert page.form_target().folder.name == "8-12 Στολισμός"  # nothing changes until something is said
    page.title.setText("Στολισμός δέντρου")
    page._form_changed()
    page.set_event()
    apply(window, page)
    assert event_files(window, "2026-12-08-Στολισμός δέντρου") == ["IMG_1.JPG"]


def test_a_topic_becomes_an_event_and_another_gets_a_new_name(window, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    page = open_it(window, "Άσχετες")
    assert page.is_topic.isChecked() and page.change.isChecked()
    page.title.setText("Αστείες")
    page._form_changed()
    assert window.archive.relative(page.form_target().folder) == "2026/Γενικά Θέματα/Αστείες"
    page.is_event.setChecked(True)
    assert window.archive.relative(page.form_target().folder).endswith("2026-02-01-Αστείες")
    page.set_event()
    apply(window, page)
    assert (window.archive.root / "2026" / "2-Φεβρουάριος" / "2026-02-01-Αστείες" / "x.jpg").is_file()


def test_only_the_capitals_of_an_event_change(window, wedding):  # noqa: F811
    before = tree(window.archive.root)
    page = open_it(window, "Γάμος")
    page.group_list.setCurrentRow(1)
    page.title.setText("ΓΆΜΟΣ")
    page._form_changed()
    page.set_event()
    apply(window, page)
    assert not window.btn_failed.isVisible()
    assert "2026-12-20-ΓΆΜΟΣ" in [p.name for p in wedding.parent.iterdir()]
    undo(window)
    assert tree(window.archive.root) == before


def test_a_name_that_another_event_has_is_caught(window, wedding):  # noqa: F811
    photo(wedding.parent / "2026-12-20-Βόλτα" / "a.jpg", "2026-12-20 10:00:00")
    window.refresh()
    page = open_it(window, "Γάμος")
    page.group_list.setCurrentRow(1)
    page.title.setText("Βόλτα")
    page._form_changed()
    page.set_event()
    ((_, _, problems),) = page.make_plans()
    assert moves.TAKEN in {code for code, _ in problems}


def test_a_new_event_with_the_name_another_gets_is_caught(tmp_path):
    a, was, now = tmp_path / "a.jpg", tmp_path / "Α", tmp_path / "Β"
    a.write_bytes(b"a")
    was.mkdir()
    assert [code for code, _ in check(Plan("x", [Move(a, now / "Μέρος" / "a.jpg"), Move(was, now, FOLDER)]))] == [moves.TWICE]


def test_correcting_a_date_in_an_opened_event(window, wedding, monkeypatch):  # noqa: F811
    said = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a: said.append(a[-1]))
    page = open_it(window, "Γάμος")
    page.group_list.setCurrentRow(1)
    select(page, 0)

    def later(dialog):
        dialog.all_equal.setChecked(True)
        dialog.when.setDateTime(datetime(2026, 12, 20, 11, 15))
        return 1

    monkeypatch.setattr(FixDatesDialog, "exec", later)
    page.fix_dates()
    assert [len(g.items) for g in page.groups] == [1, 3]  # it stays in its event
    apply(window, page)  # no name depends on that
    assert len(said) == 1 and list(window.archive.corrections._load().values()) == ["2026-12-20T11:15:00"]
    select(page, 0)
    monkeypatch.setattr(FixDatesDialog, "exec", lambda dialog: (dialog.all_equal.setChecked(True), dialog.when.setDateTime(datetime(2026, 12, 20, 23)), 1)[-1])
    first = page.selected()[0].path.read_bytes()
    page.fix_dates()
    apply(window, page)
    assert (wedding / "2026-12-20_Γάμος_003.jpg").read_bytes() == first  # now it's the last
    assert not page.items and not window.btn_failed.isVisible()


def test_finding_an_event(app, window, wedding):  # noqa: F811
    picker = EventPicker(window.archive, window)
    assert [picker.list.item(n).data(Qt.ItemDataRole.UserRole).title for n in range(picker.list.count())] == ["Γάμος", "Στολισμός", "Άσχετες"]
    picker.search.setText("στολισμος")  # without its accent
    assert picker.chosen.title == "Στολισμός" and picker.btn_open.isEnabled()
    picker.search.setText("20 december")
    assert picker.chosen.title == "Γάμος"
    picker.search.setText("xyz")
    assert picker.chosen is None and not picker.btn_open.isEnabled()
    picker.deleteLater()


# ---------------------------------------------------------------- subfolders


def test_a_subfolder_has_no_say_in_the_events_dates(window, wedding, tmp_path):  # noqa: F811
    before = tree(window.archive.root)
    page = window.sort_page
    source = tmp_path / "νέες"
    photo(source / "a.jpg", "2026-12-02 11:30:00")
    photo(source / "b.jpg", "2026-12-02 11:40:00")
    add(window, source)
    page.title.setText("Γάμος")
    page._form_changed()
    pick(page, "Γάμος")
    assert page.longer.isVisible()
    page.part.setEditText("προετοιμασία")
    assert not page.longer.isVisible() and [page.part.itemText(n) for n in range(page.part.count())] == ["Προετοιμασία"]
    assert page.form_target().inside == wedding / "Προετοιμασία"  # the one that's there
    page.part.setEditText("Μπάτσελορ")
    assert "Makes a subfolder" in page.example.text() and "Μπάτσελορ/\n2026-12-02_Μπάτσελορ_001.jpg" in page.example.text()
    page.set_event()
    apply(window, page)
    assert files(window, WEDDING)[3:] == [
        "Μπάτσελορ/2026-12-02_Μπάτσελορ_001.jpg",
        "Μπάτσελορ/2026-12-02_Μπάτσελορ_002.jpg",
        "Προετοιμασία/2026-12-19_Προετοιμασία_001.jpg",
    ]
    undo(window)
    assert tree(window.archive.root) == before


def test_a_new_event_with_subfolders(window, tmp_path, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    page = window.sort_page
    source = tmp_path / "νέες"
    for n in range(5):
        photo(source / f"{n}.jpg", f"2026-12-20 1{n}:00:00")
    add(window, source)
    assert not page.btn_part.isEnabled()  # it has no event yet
    choose(page, "Γάμος")
    page.group_list.setCurrentRow(0)
    seen = answer(monkeypatch, "Προετοιμασία")
    select(page, 0, 1)
    page.btn_part.click()
    assert seen == ["They go to: 2026-12-20-Γάμος/Προετοιμασία/"]
    assert [(g.target.name, len(g.items)) for g in page.groups] == [("Γάμος / Προετοιμασία", 2), ("Γάμος", 3)]
    page.group_list.setCurrentRow(1)
    select(page, 2)
    page.btn_part.click()  # one more for the same
    assert [len(g.items) for g in page.groups] == [3, 2]
    page.group_list.setCurrentRow(0)
    select(page, 2)
    answer(monkeypatch, "")  # and out of it again
    page.btn_part.click()
    assert [len(g.items) for g in page.groups] == [2, 3]

    page.group_list.setCurrentRow(1)  # the event's new name is for its subfolder too
    assert page.change.isVisible()
    page.change.setChecked(True)
    page.title.setText("Γάμος Πηνελόπης")
    page._form_changed()
    page.set_event()
    apply(window, page)
    assert files(window, "2026-12-20-Γάμος Πηνελόπης") == [
        *(f"2026-12-20_Γάμος_Πηνελόπης_00{n}.jpg" for n in (1, 2, 3)),
        *(f"Προετοιμασία/2026-12-20_Προετοιμασία_00{n}.jpg" for n in (1, 2)),
    ]


def test_a_subfolder_gets_another_name(window, wedding):  # noqa: F811
    page = open_it(window, "Γάμος")
    page.group_list.setCurrentRow(0)
    page.part.setEditText("Στο σπίτι")
    page.set_event()
    apply(window, page)
    assert files(window, WEDDING)[3:] == ["Στο σπίτι/2026-12-19_Στο_σπίτι_001.jpg"]
    assert not (wedding / "Προετοιμασία").exists()


def test_two_suggestions_for_two_subfolders_of_one_event(window, tmp_path, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    page = window.sort_page
    source = tmp_path / "νέες"
    for day in (18, 19, 20):
        photo(source / f"{day}.jpg", f"2026-12-{day} 10:00:00")
    add(window, source)
    page.group_list.setCurrentRow(2)
    choose(page, "Γάμος")
    for row, part in ((0, "Προετοιμασία"), (1, "Μπάτσελορ")):
        page.group_list.setCurrentRow(row)
        pick(page, "✓")
        page.part.setEditText(part)
        page.set_event()
    assert len(page.groups) == 3 and {g.target.folder.name for g in page.groups} == {WEDDING}
    apply(window, page)
    assert files(window, WEDDING) == [
        "2026-12-20_Γάμος_001.jpg",
        "Μπάτσελορ/2026-12-19_Μπάτσελορ_001.jpg",
        "Προετοιμασία/2026-12-18_Προετοιμασία_001.jpg",
    ]


@pytest.mark.parametrize(
    ("typed", "name"),
    [(" Προετοιμασία ", "Προετοιμασία"), ("a/b", "a/b"), ("..", ""), ("../../x", "x"), ("C:\\x", "C/x"), ("/", ""), ("τι; <1>", "τι; 1")],
)
def test_a_subfolder_is_always_inside_the_event(typed, name):
    assert names.part_name(typed) == name


# ---------------------------------------------------------------- photos with names of their own


def test_a_new_photo_with_a_name(window, tmp_path, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    page = window.sort_page
    source = tmp_path / "νέες"
    for n in range(4):
        photo(source / f"IMG_{n}.JPG", f"2026-12-20 1{n}:00:00")
    (source / "IMG_1.JPG.xmp").write_text("edits")
    add(window, source)
    choose(page, "Γάμος")
    page.group_list.setCurrentRow(0)
    seen = answer(monkeypatch, "Ο πρώτος χορός: 1.jpg")
    select(page, 1)
    page.grid.setFocus()
    QTest.keyClick(page.grid, Qt.Key.Key_F2)
    assert seen == ["It will be called: Ο πρώτος χορός. 1.jpg"] and [m.path.name for m in page.selected()] == ["IMG_1.JPG"]
    apply(window, page)
    assert files(window, WEDDING) == [*(f"2026-12-20_Γάμος_00{n}.jpg" for n in (1, 2, 3)), "Ο πρώτος χορός. 1.jpg", "Ο πρώτος χορός. 1.jpg.xmp"]


def test_naming_one_photo_of_an_event_leaves_the_others(window, wedding):  # noqa: F811
    before = tree(window.archive.root)
    page = open_it(window, "Γάμος")
    page.group_list.setCurrentRow(1)
    page.give_name([page.model.items[1]], "Το φιλί")
    assert page.unsaved and "✓" in page.group_list.item(1).text() and "✓" not in page.group_list.item(0).text()
    ((_, plan, _),) = page.make_plans()
    assert [(m.source.name, m.target.name) for m in plan.moves] == [("2026-12-20_Γάμος_002.jpg", "Το φιλί.jpg")]
    apply(window, page)
    assert files(window, WEDDING)[2] == "Προετοιμασία/2026-12-19_Προετοιμασία_001.jpg" and files(window, WEDDING)[3] == "Το φιλί.jpg"
    assert not page.items
    undo(window)
    assert tree(window.archive.root) == before


def test_a_name_stays_when_more_photos_come(window, wedding, tmp_path):  # noqa: F811
    page = open_it(window, "Γάμος")
    page.group_list.setCurrentRow(1)
    page.give_name([page.model.items[1]], "Το φιλί")
    apply(window, page)
    kiss = (wedding / "Το φιλί.jpg").read_bytes()
    add(window, photo(tmp_path / "νέες" / "a.jpg", "2026-12-20 11:30:00"))
    pick(page, "Γάμος")
    page.set_event()
    apply(window, page)
    assert [f for f in files(window, WEDDING) if "/" not in f] == [*(f"2026-12-20_Γάμος_00{n}.jpg" for n in (1, 2, 3)), "Το φιλί.jpg"]
    assert (wedding / "Το φιλί.jpg").read_bytes() == kiss
    assert read_media(wedding / "2026-12-20_Γάμος_002.jpg").taken.minute == 30

    open_it(window, "Γάμος")  # the name goes along to a subfolder, and into an event with another name
    page.group_list.setCurrentRow(1)
    row = [m.given_name for m in page.model.items].index("Το φιλί")
    select(page, row)
    page.put_in_part(page.selected(), "Τελετή")
    page.group_list.setCurrentRow([g.target.part for g in page.groups].index(""))
    page.title.setText("Γάμος Πηνελόπης")
    page._form_changed()
    page.set_event()
    apply(window, page)
    assert (wedding.parent / "2026-12-20-Γάμος Πηνελόπης" / "Τελετή" / "Το φιλί.jpg").read_bytes() == kiss


def test_a_name_is_taken_back(window, wedding):  # noqa: F811
    page = open_it(window, "Γάμος")
    page.group_list.setCurrentRow(1)
    second = page.model.items[1]
    page.give_name([second], "Το φιλί")
    page.give_name([second], "")
    assert second.called is None and not page.unsaved
    page.give_name([second], "Το φιλί")
    apply(window, page)
    open_it(window, "Γάμος")
    page.group_list.setCurrentRow(1)
    page.give_name([next(m for m in page.model.items if m.given_name)], "")
    apply(window, page)
    assert [f for f in files(window, WEDDING) if "/" not in f] == [f"2026-12-20_Γάμος_00{n}.jpg" for n in (1, 2, 3)]


def test_naming_while_looking_at_it_large(window, wedding, monkeypatch):  # noqa: F811
    page = open_it(window, "Γάμος")
    page.group_list.setCurrentRow(1)
    page.view_photo(0)
    answer(monkeypatch, "Η είσοδος")
    QTest.keyClick(page.viewer, Qt.Key.Key_Right)
    QTest.keyClick(page.viewer, Qt.Key.Key_N)
    assert page.model.items[1].called == "Η είσοδος" and "Η είσοδος" in page.viewer.said.text()
    page.viewer.grab()
    QTest.keyClick(page.viewer, Qt.Key.Key_Escape)
    page.grid.grab()
    page.clear()


def test_the_same_name_for_several(tmp_path):
    archive = Archive(tmp_path / "Α")
    folder = archive.root / "Χ"
    there = read_media(photo(folder / "Χορός 2.jpg", "2026-12-20 09:00:00"))
    new = [read_media(photo(tmp_path / "ν" / f"{n}.jpg", f"2026-12-20 1{n}:00:00")) for n in range(3)]
    raw = tmp_path / "ν" / "1.cr2"
    raw.write_bytes(b"raw")
    new.append(read_media(raw))
    new[-1].fixed = datetime(2026, 12, 20, 11)
    for media in new[:2]:
        media.called = "χορός"
    planned = plan_event(folder, "Χ", date(2026, 12, 20), None, new, [there])
    assert {m.source.name: m.target.name for m in planned} == {
        "0.jpg": "χορός.jpg",
        "1.jpg": "χορός 3.jpg",
        "1.cr2": "χορός 3.cr2",  # the same shot
        "2.jpg": "2026-12-20_Χ_001.jpg",
    }


def test_the_capitals_of_a_name_can_change(window, wedding):  # noqa: F811
    page = open_it(window, "Γάμος")
    page.group_list.setCurrentRow(1)
    page.give_name([page.model.items[0]], "the kiss")
    apply(window, page)
    open_it(window, "Γάμος")
    page.group_list.setCurrentRow(1)
    page.give_name([next(m for m in page.model.items if m.given_name)], "The Kiss")
    apply(window, page)
    assert "The Kiss.jpg" in files(window, WEDDING) and not window.btn_failed.isVisible()


@pytest.mark.parametrize("stem", ["Ο χορός", "3 generations", "Cake 2", "20 χρόνια μαζί"])
def test_names_from_a_person(stem):
    assert names.looks_given(stem)


@pytest.mark.parametrize(
    "stem", ["IMG_1234", "DSC01234", "P1010001", "20260115_101112_HDR", "Image (3)", "WhatsApp Image 2026-01-15 at 10.11.12", "2026-12-10_Χ_001"]
)
def test_names_from_a_camera_or_the_app(stem):
    assert not names.looks_given(stem)


def test_opened_photos_go_to_another_archive_before_theirs_changes(tmp_path):
    """Its folder gets another name, so what's copied from it has to go first."""
    from PySide6.QtCore import QSettings

    from ordino.places import Place, Places
    from ordino.ui.main_window import MainWindow

    mine, other = tmp_path / "mine", tmp_path / "other"
    photo(mine / MONTH / WEDDING / "2026-12-20_Γάμος_001.jpg", "2026-12-20 10:00:00")
    other.mkdir()
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    Places(settings).save(None, [Place(mine, "Mine"), Place(other, "Other")])
    window = MainWindow(settings)  # noqa: F811
    page = open_it(window, "Γάμος")
    page.title.setText("Γάμος Πηνελόπης")
    page._form_changed()
    page.set_event()
    page.group_list.setCurrentRow(0)
    window.bar.buttons[other].click()
    page.title.setText("Γάμος Πηνελόπης")
    page._form_changed()
    page.set_event(also=True)
    plans = page.make_plans()
    assert [(a.name, [m.kind for m in plan.moves], problems) for a, plan, problems in plans] == [
        ("Other", ["copy"], []),
        ("Mine", ["move", "folder"], []),
    ]
    for archive, plan, _ in plans:
        assert History(archive).apply(plan).failed == []
    assert len(tree(mine)) == len(tree(other)) == 1
    page.items, page.groups = [], []
    window.close()


def test_several_suggestions_and_a_subfolder(window, wedding, tmp_path):  # noqa: F811
    """What was typed stays when more are chosen."""
    page = window.sort_page
    source = tmp_path / "νέες"
    for day in (22, 24):
        photo(source / f"{day}.jpg", f"2026-12-{day} 10:00:00")
    add(window, source)
    page.group_list.setCurrentRow(0)
    pick(page, "Γάμος")
    page.change.setChecked(True)
    page.title.setText("Γάμος Πηνελόπης")
    page._form_changed()
    page.part.setEditText("Μετά")
    choose_rows(page, 0, 1)
    assert (page.title.text(), page.part.currentText(), page.changing) == ("Γάμος Πηνελόπης", "Μετά", True)
