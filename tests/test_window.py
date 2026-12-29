"""The real window, driven as a user would, on throwaway archives."""

import time
from datetime import date, datetime

import pytest
from PySide6.QtCore import QItemSelectionModel, QSettings, Qt
from PySide6.QtWidgets import QApplication, QMessageBox

from ordino.backfill import DUPLICATES, LOOSE, RENAME
from ordino.ui.dialogs import ApplyDialog, FixDatesDialog
from ordino.ui.main_window import MainWindow
from ordino.ui.theme import apply_theme, theme

from .helpers import photo, tree


@pytest.fixture(scope="session")
def app():
    found = QApplication.instance() or QApplication([])
    apply_theme(found)
    return found


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    for name in ("information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, name, lambda *a, name=name: pytest.fail(f"{name}: {a[-1]}"))
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    root = tmp_path / "Αρχείο"
    photo(root / "2026" / "12-Δεκέμβριος" / "8-12 Στολισμός" / "IMG_1.JPG", "2026-12-08 18:00:00")
    photo(root / "2026" / "Γενικά Θέματα" / "Άσχετες" / "x.jpg", "2026-02-01 10:00:00")
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    settings.setValue("archives", [str(root)])
    made = MainWindow(settings)
    made.show()
    yield made
    made.close()


def wait(ready, seconds=15):
    end = time.monotonic() + seconds
    while not ready():
        assert time.monotonic() < end, "it took too long"
        QApplication.processEvents()
        time.sleep(0.005)


def add(window, *paths):
    window.sort_page.add(list(paths))
    wait(lambda: window.sort_page.task is None)


def choose(page, title, topic=False):
    page.is_topic.setChecked(topic)
    page.title.setText(title)
    page._form_changed()
    page.set_event()


def select(page, *rows):
    model = page.grid.selectionModel()
    model.clearSelection()
    for row in rows:
        model.select(page.model.index(row), QItemSelectionModel.SelectionFlag.Select)


def agree(monkeypatch):
    """Press Apply in the dialog as soon as it opens, and wait for it."""

    def run(dialog):
        assert dialog.btn_apply.isEnabled()
        dialog.start()
        wait(lambda: dialog.outcome is not None)
        return 1

    monkeypatch.setattr(ApplyDialog, "exec", run)


def apply(window, page):
    page.preview()
    wait(lambda: not window.busy)


def event_files(window, name):
    return sorted(p.name for p in (window.archive.root / "2026" / "12-Δεκέμβριος" / name).iterdir())


def test_birthday_photos_from_start_to_undo(window, tmp_path, monkeypatch):
    agree(monkeypatch)
    source = tmp_path / "νέες"
    for n in range(4):
        photo(source / f"IMG_{n}.JPG", f"2026-12-10 1{n}:00:00")
    photo(source / "IMG_9.JPG", "2026-12-15 10:00:00")
    before = tree(tmp_path)
    page = window.sort_page
    add(window, source)
    assert [len(g.items) for g in page.groups] == [4, 1]
    assert any("Στολισμός" in page.near.item(n).text() for n in range(page.near.count()))
    choose(page, "Γενέθλια Οδυσσέα")
    assert page.group is page.groups[1]  # on to the next one
    apply(window, page)
    assert event_files(window, "2026-12-10-Γενέθλια Οδυσσέα") == [f"2026-12-10_Γενέθλια_Οδυσσέα_00{n}.jpg" for n in (1, 2, 3, 4)]
    assert [m.path.name for m in page.items] == ["IMG_9.JPG"]
    assert window.notice.isVisible()
    window._undo_last()
    wait(lambda: not window.busy)
    after = tree(tmp_path)
    after.pop("settings.ini", None), before.pop("settings.ini", None)
    assert after == before
    assert window.history_page.list.topLevelItem(0).text(3) == "Undone"


def test_adding_to_an_event_that_is_there(window, tmp_path, monkeypatch):
    agree(monkeypatch)
    page = window.sort_page
    add(window, photo(tmp_path / "νέες" / "a.jpg", "2026-12-08 19:00:00").parent)
    item = next(page.near.item(n) for n in range(page.near.count()) if "Στολισμός" in page.near.item(n).text())
    page._existing_chosen(item)
    assert page.form_target().folder.name == "8-12 Στολισμός"
    page.set_event()
    apply(window, page)
    assert event_files(window, "8-12 Στολισμός") == ["2026-12-08_Στολισμός_001.jpg", "IMG_1.JPG"]


def test_typing_the_name_of_an_event_that_is_there_finds_it(window, tmp_path):
    add(window, photo(tmp_path / "νέες" / "a.jpg", "2026-12-08 19:00:00").parent)
    window.sort_page.title.setText("στολισμός")
    window.sort_page._form_changed()
    assert window.sort_page.form_target().folder.name == "8-12 Στολισμός"


def test_a_general_topic(window, tmp_path, monkeypatch):
    agree(monkeypatch)
    page = window.sort_page
    add(window, photo(tmp_path / "νέες" / "a.jpg", "2026-12-08 19:00:00").parent)
    choose(page, "Άσχετες", topic=True)
    apply(window, page)
    folder = window.archive.root / "2026" / "Γενικά Θέματα" / "Άσχετες"
    assert sorted(p.name for p in folder.iterdir()) == ["2026-12-08_Άσχετες_001.jpg", "x.jpg"]


def test_a_trip_is_offered_as_a_range(window, tmp_path):
    source = tmp_path / "νέες"
    for day in (27, 28, 29):
        for hour in (0, 7, 14, 21):
            photo(source / f"{day}{hour}.jpg", f"2025-12-{day} {hour:02}:00:00")
    page = window.sort_page
    add(window, source)
    assert len(page.groups) == 1 and page.several.isChecked()
    page.title.setText("Ταξίδι")
    page._form_changed()
    assert page.form_target().folder.name == "2025-12-27_29-Ταξίδι"
    page.several.setChecked(False)
    assert page.form_target().folder.name == "2025-12-27-Ταξίδι"


def test_split_join_new_and_leave_out(window, tmp_path):
    source = tmp_path / "νέες"
    for n in range(6):
        photo(source / f"{n}.jpg", f"2026-12-10 1{n}:00:00")
    page = window.sort_page
    add(window, source)
    select(page, 4)
    page.split_here()
    assert [len(g.items) for g in page.groups] == [4, 2] and page.group is page.groups[1]
    page.join()
    assert [len(g.items) for g in page.groups] == [6]
    select(page, 1, 3)
    page.new_group()
    assert sorted(len(g.items) for g in page.groups) == [2, 4]
    assert [m.path.name for m in page.group.items] == ["1.jpg", "3.jpg"]
    select(page, 0)
    page.move_to(next(g for g in page.groups if g is not page.group))
    assert sorted(len(g.items) for g in page.groups) == [1, 5]
    select(page, 0)
    page.remove_selected()
    assert len(page.items) == 5 and len(list(source.iterdir())) == 6


def test_correcting_a_cameras_clock(window, tmp_path, monkeypatch):
    source = tmp_path / "νέες"
    for n in range(3):
        photo(source / f"good{n}.jpg", f"2026-12-10 18:{n}0:00", "Phone")
        photo(source / f"bad{n}.jpg", f"2007-01-01 00:{n}5:00", "NIKON", modified="2026-12-11 10:00:00")
    page = window.sort_page
    add(window, source)
    assert [(g.dated, len(g.items)) for g in page.groups] == [(True, 3), (False, 3)]
    page.group_list.setCurrentRow(1)
    assert page.start.date().year() == 2026  # not the 2007 that can't be right
    select(page, 0)

    def answer(dialog):
        assert dialog.by_camera.isChecked()
        dialog.when.setDateTime(datetime(2026, 12, 10, 18, 5))
        return 1

    monkeypatch.setattr(FixDatesDialog, "exec", answer)
    page.fix_dates()
    assert [m.path.name for m in page.groups[0].items] == ["good0.jpg", "bad0.jpg", "good1.jpg", "bad1.jpg", "good2.jpg", "bad2.jpg"]


def test_duplicates_are_set_aside(window, tmp_path, monkeypatch):
    agree(monkeypatch)
    source = tmp_path / "νέες"
    photo(source / "new.jpg", "2026-12-10 18:00:00")
    original = window.archive.root / "2026" / "12-Δεκέμβριος" / "8-12 Στολισμός" / "IMG_1.JPG"
    (source / "again.jpg").write_bytes(original.read_bytes())
    page = window.sort_page
    add(window, source)
    assert [g.duplicates for g in page.groups] == [False, True]
    apply(window, page)
    aside = window.archive.root / "Διπλότυπα για έλεγχο"
    assert [p.name for p in aside.rglob("*.jpg")] == ["again.jpg"]
    assert original.exists() and [p.name for p in source.iterdir()] == ["new.jpg"]


def test_a_duplicate_can_be_sorted_anyway(window, tmp_path):
    source = tmp_path / "νέες"
    original = window.archive.root / "2026" / "12-Δεκέμβριος" / "8-12 Στολισμός" / "IMG_1.JPG"
    source.mkdir()
    (source / "again.jpg").write_bytes(original.read_bytes())
    page = window.sort_page
    add(window, source)
    page.include_duplicates()
    assert [g.duplicates for g in page.groups] == [False]
    add(window, photo(tmp_path / "άλλες" / "b.jpg", "2026-12-20 18:00:00"))
    assert not any(g.duplicates for g in page.groups)


def test_copying_keeps_the_originals(window, tmp_path, monkeypatch):
    agree(monkeypatch)
    source = photo(tmp_path / "νέες" / "a.jpg", "2026-12-10 18:00:00")
    page = window.sort_page
    page.how.setCurrentIndex(page.how.findData("copy"))
    add(window, source)
    choose(page, "Χ")
    apply(window, page)
    assert source.exists() and event_files(window, "2026-12-10-Χ") == ["2026-12-10_Χ_001.jpg"]
    assert page.items == []


def test_two_groups_for_one_event_are_numbered_together(window, tmp_path, monkeypatch):
    agree(monkeypatch)
    source = tmp_path / "νέες"
    photo(source / "b.jpg", "2026-12-10 23:00:00")
    photo(source / "a.jpg", "2026-12-10 01:00:00")
    page = window.sort_page
    add(window, source)
    assert len(page.groups) == 2
    choose(page, "Χ")
    choose(page, "Χ")
    apply(window, page)
    assert event_files(window, "2026-12-10-Χ") == ["2026-12-10_Χ_001.jpg", "2026-12-10_Χ_002.jpg"]


def test_tidy_up_a_year(window, monkeypatch):
    agree(monkeypatch)
    month = window.archive.root / "2026" / "12-Δεκέμβριος"
    photo(month / "loose.jpg", "2026-12-20 10:00:00")
    page = window.tidy_page
    window.go_to(page)
    page.years.setCurrentRow(0)
    wait(lambda: page.task is None)
    assert {p.kind for p in page.proposals} == {RENAME, LOOSE}
    section = page.tree.topLevelItem(0)
    page.tree.setCurrentItem(section.child(0))
    assert page.name.text() == "Στολισμός"
    page.name.setText("Στολισμός δέντρου")
    page._edited()
    assert section.child(0).text(1) == "2026-12-08-Στολισμός δέντρου"
    page.rename_files.setChecked(True)
    apply(window, page)
    assert event_files(window, "2026-12-08-Στολισμός δέντρου") == ["2026-12-08_Στολισμός_δέντρου_001.jpg"]
    assert [p.kind for p in page.proposals] == [LOOSE]  # read again by itself

    page.sort_these.emit(page.proposals[0].files)
    wait(lambda: not window.busy)
    assert window.pages.currentWidget() is window.sort_page
    assert [m.path.name for m in window.sort_page.items] == ["loose.jpg"]


def test_photos_from_just_past_midnight_are_no_warning(window):
    root = window.archive.root / "2025" / "8-Αύγουστος"
    photo(root / "2025-08-20-Βόλτα" / "stray.jpg", "2025-05-02 10:00:00")
    photo(root / "2025-08-20-Γενέθλια" / "late.jpg", "2025-09-01 01:15:00")
    window.archive.scan()
    page = window.tidy_page
    page.set_archive(window.archive)
    page.years.setCurrentItem(page.years.findItems("2025", Qt.MatchFlag.MatchExactly)[0])
    wait(lambda: page.task is None)
    stray, late = map(page.tree.topLevelItem(0).child, range(2))
    assert stray.foreground(2).color().name() == theme().warning
    assert late.foreground(2).color().name() == theme().muted
    assert late.text(2) == "Around midnight, 1 September 2025: probably fine"
    assert page.title.text() == "2025: 1 thing to look at"


def test_ticks_decide_what_is_done(window):
    page = window.tidy_page
    page.years.setCurrentRow(0)
    wait(lambda: page.task is None)
    item = page.tree.topLevelItem(0).child(0)
    assert page.btn_apply.isEnabled()
    item.setCheckState(0, Qt.CheckState.Unchecked)
    assert not page.btn_apply.isEnabled()
    page.tick_all(True)
    assert page.btn_apply.isEnabled()
    assert not [p for p in page.proposals if p.kind == DUPLICATES]


def test_an_archive_that_is_gone(app, tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a: said.append(a[-1]))
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    settings.setValue("archives", [str(tmp_path / "gone")])
    window = MainWindow(settings)
    assert window.archive is None and len(said) == 1 and window.body.currentIndex() == 1
    window.close()


def test_the_event_goes_to_its_own_month(window):
    assert window.archive.event_path("Χ", date(2027, 1, 2)).parent.name == "1-Ιανουάριος"
