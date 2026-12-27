"""A temp folder that new photos come from, and several archives for them to go to."""

from datetime import date, datetime
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QMessageBox

from ordino.grouping import event_folder
from ordino.library import Archive
from ordino.places import Place, Places, archive_problem, temp_problem
from ordino.ui import places_bar
from ordino.ui.dialogs import ApplyDialog
from ordino.ui.main_window import MainWindow
from ordino.ui.places_bar import FoldersDialog

from .helpers import photo, tree
from .test_window import agree, app, apply, choose, wait  # noqa: F401


@pytest.fixture
def window(app, tmp_path, monkeypatch):  # noqa: F811
    for name in ("information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, name, lambda *a, name=name: pytest.fail(f"{name}: {a[-1]}"))
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    photo(tmp_path / "old" / "2026" / "12-Δεκέμβριος" / "2026-12-08-Στολισμός" / "2026-12-08_Στολισμός_001.jpg", "2026-12-08 18:00:00")
    photo(tmp_path / "mine" / "2026" / "Selfies" / "a.jpg", "2026-01-02 10:00:00")
    (tmp_path / "new").mkdir()
    for n, when in enumerate(("2026-12-10 10:00:00", "2026-12-12 10:00:00", "2026-12-14 10:00:00")):
        photo(tmp_path / "temp" / f"IMG_{n}.JPG", when)
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    named = [Place(tmp_path / "old", "Παλιά & νέα"), Place(tmp_path / "new", "New family"), Place(tmp_path / "mine", "My own")]
    Places(settings).save(tmp_path / "temp", named)
    made = MainWindow(settings)
    made.show()
    yield made
    made.close()


def read_temp(window):
    window.sort_page.btn_temp.click()
    wait(lambda: window.sort_page.task is None)


def test_the_folders_are_remembered(window, tmp_path):
    assert window.places.temp == tmp_path / "temp"
    assert [a.name for a in window.archives.values()] == ["Παλιά & νέα", "New family", "My own"]
    assert window.bar.buttons[tmp_path / "old"].isChecked()
    assert window.bar.btn_temp.text() == "temp"


def test_one_batch_to_two_archives_and_back(window, tmp_path, monkeypatch):
    agree(monkeypatch)
    before = tree(tmp_path)
    page = window.sort_page
    read_temp(window)
    assert len(page.groups) == 3
    choose(page, "Γιορτή")
    window.bar.buttons[tmp_path / "new"].click()
    assert "New family" in page.btn_set.text()
    choose(page, "Βόλτα")
    assert [g.target.archive.name if g.target else None for g in page.groups] == ["old", "new", None]
    assert window.archive.name == "New family"  # stays for the next one

    page.group_list.setCurrentRow(0)  # looking at an event shows its own archive
    assert window.bar.buttons[tmp_path / "old"].isChecked()
    page.group_list.setCurrentRow(2)  # and the next free one goes back to the one chosen
    assert window.bar.buttons[tmp_path / "new"].isChecked()

    apply(window, page)
    month = Path("2026") / "12-Δεκέμβριος"
    new = next((tmp_path / "new" / "2026").iterdir())  # an empty archive gets the app's own language
    assert (tmp_path / "old" / month / "2026-12-10-Γιορτή" / "2026-12-10_Γιορτή_001.jpg").is_file()
    assert (new / "2026-12-12-Βόλτα" / "2026-12-12_Βόλτα_001.jpg").is_file()
    assert [m.path.name for m in page.items] == ["IMG_2.JPG"]
    assert not window.btn_undo.isVisible() and "New family" in window.notice_text.text()
    for name in ("old", "new"):
        window.bar.buttons[tmp_path / name].click()
        window._undo_last()
        wait(lambda: not window.busy)
    after = tree(tmp_path)
    for listing in (before, after):
        listing.pop("settings.ini", None)
    assert after == before


def test_going_back_from_the_second_archive_keeps_its_events(window, tmp_path, monkeypatch):
    page = window.sort_page
    read_temp(window)
    choose(page, "Γιορτή")
    window.bar.buttons[tmp_path / "new"].click()
    choose(page, "Βόλτα")
    seen = []

    def run(dialog):
        seen.append(dialog.archive.name)
        if len(seen) == 2:
            return 0
        dialog.start()
        wait(lambda: dialog.outcome is not None)
        return 1

    monkeypatch.setattr(ApplyDialog, "exec", run)
    apply(window, page)
    assert seen == ["Παλιά & νέα", "New family"]
    assert [g.target.title if g.target else None for g in page.groups] == ["Βόλτα", None]
    assert (tmp_path / "temp" / "IMG_1.JPG").is_file()


def test_a_duplicate_is_found_in_any_archive(window, tmp_path, monkeypatch):
    agree(monkeypatch)
    original = tmp_path / "mine" / "2026" / "Selfies" / "a.jpg"
    (tmp_path / "temp" / "again.jpg").write_bytes(original.read_bytes())
    page = window.sort_page
    read_temp(window)
    twins = page.groups[-1]
    assert twins.duplicates and twins.items[0].duplicate_of == original
    plans = page.make_plans()
    assert [a.name for a, _, _ in plans] == ["My own"]  # set aside where the other copy is


def test_an_archive_of_topics(window, tmp_path):
    page = window.sort_page
    read_temp(window)
    window.bar.buttons[tmp_path / "mine"].click()
    assert page.is_topic.isChecked()
    assert [page.near.item(n).text() for n in range(page.near.count())] == ["Selfies"]
    page.title.setText("selfies")
    page._form_changed()
    assert page.form_target().folder == tmp_path / "mine" / "2026" / "Selfies"
    page.title.setText("Τοπία")
    page._form_changed()
    assert page.form_target().folder == tmp_path / "mine" / "2026" / "Τοπία"


def test_other_pages_follow_the_archive(window, tmp_path):
    window.go_to(window.tidy_page)
    assert not window.bar.source.isVisible()
    window.bar.buttons[tmp_path / "mine"].click()
    assert window.tidy_page.archive.name == "My own"
    window.go_to(window.history_page)
    assert window.history_page.archive.name == "My own"


def test_folders_that_cant_be_what_they_are_chosen_for(tmp_path):
    archives = [Place(tmp_path / "a", "A")]
    assert archive_problem(tmp_path / "temp", archives, tmp_path / "temp")
    assert archive_problem(tmp_path / "a", archives, None)
    assert archive_problem(tmp_path / "a" / "2026", archives, None)
    assert archive_problem(tmp_path, archives, None)
    assert not archive_problem(tmp_path / "b", archives, tmp_path / "temp")
    assert temp_problem(tmp_path / "a", archives) and temp_problem(tmp_path, archives)
    assert not temp_problem(tmp_path / "temp", archives)


def test_the_folders_window(window, tmp_path, monkeypatch):
    dialog = FoldersDialog(window.places, window)
    dialog.remove(2)
    dialog.fields[1].setText("Νέα")
    monkeypatch.setattr(places_bar, "ask_folder", lambda *a: tmp_path / "friends")
    dialog.pick_archive()
    dialog.fields[-1].setText("Friends")
    dialog.accept()
    assert [p.name for p in window.places.archives] == ["Παλιά & νέα", "Νέα", "Friends"]
    window.open_folders()  # the new one isn't there: it's marked, and the rest work
    assert "⚠" in window.bar.buttons[tmp_path / "friends"].text() and len(window.archives) == 2


def test_years_kept_together_in_one_folder(tmp_path):
    (tmp_path / "1960-2010" / "1993").mkdir(parents=True)
    archive = Archive(tmp_path)
    archive.scan()
    assert archive.event_path("Χ", date(2005, 3, 1)).relative_to(tmp_path).parts[:2] == ("1960-2010", "2005")
    assert archive.year_path(1950) == tmp_path / "1950" and archive.year_path(2011) == tmp_path / "2011"


def test_which_subfolders_are_events(tmp_path):
    def found(path):
        folder = event_folder(tmp_path / path / "a.jpg", tmp_path)
        return folder.relative_to(tmp_path).as_posix() if folder else None

    assert found("Διακοπές στην Ιθάκη") == found("Διακοπές στην Ιθάκη/Βίντεο") == "Διακοπές στην Ιθάκη"
    assert found("2025/2025-01/2025-01-09") == "2025/2025-01/2025-01-09"
    for path in ("", "videos", "DCIM/100CANON", "2025/2025-01", "2025/12-Δεκέμβριος", "WhatsApp Images"):
        assert found(path) is None, path


def test_one_event_per_subfolder(window, tmp_path, monkeypatch):
    agree(monkeypatch)
    trip = tmp_path / "temp" / "Διακοπές στην Ιθάκη"
    for n, when in enumerate(("2024-07-23 10:00:00", "2024-07-26 10:00:00", None)):
        photo(trip / f"{n}.jpg", when)
    photo(tmp_path / "temp" / "2025-01-09" / "x.jpg", None)
    photo(tmp_path / "temp" / "Ποδήλατα" / "y.jpg", None)
    page = window.sort_page
    read_temp(window)
    assert [(g.name, len(g.items)) for g in page.groups] == [("Διακοπές στην Ιθάκη", 3), ("", 1), ("", 1), ("", 1), ("", 1), ("Ποδήλατα", 1)]
    assert page.title.text() == "Διακοπές στην Ιθάκη" and page.several.isChecked() and page.is_event.isChecked()
    assert page.date_note.isVisible()
    page.set_event()
    assert page.group.days == (date(2025, 1, 9), date(2025, 1, 9))
    page.group_list.setCurrentRow(5)
    assert page.date_note.isVisible()  # only the day it was saved is known
    apply(window, page)
    made = tmp_path / "old" / "2024" / "7-Ιούλιος" / "2024-07-23_26-Διακοπές στην Ιθάκη"
    assert sorted(p.name[:10] + p.name[-8:-4] for p in made.iterdir()) == ["2024-07-23_001", "2024-07-26_002", "2024-07-26_003"]
    page.by_folder.setChecked(False)
    assert not any(g.folder for g in page.groups) and not page.groups[-1].dated


def test_correcting_dates_keeps_a_subfolder_together(window, tmp_path):
    for n in range(3):
        photo(tmp_path / "temp" / "Ποδήλατα" / f"{n}.jpg", None)
    page = window.sort_page
    read_temp(window)
    group = next(g for g in page.groups if g.name)
    page.group_list.setCurrentRow(page.groups.index(group))
    group.items[0].fixed = datetime(2024, 9, 1, 12)
    page.dates_fixed([group.items[0]])
    assert len(group.items) == 3 and group.dated and group.days == (date(2024, 9, 1), date(2024, 9, 1))
    page.grid.selectionModel().select(page.model.index(1), page.grid.selectionModel().SelectionFlag.Select)
    page.split_here()
    assert [len(g.items) for g in page.groups if g.name] == [1, 2]


def test_the_freefilesync_warning_can_be_dismissed(window, tmp_path):
    (tmp_path / "sync.ffs_db").write_bytes(b"")
    window.refresh()
    window.go_to(window.tidy_page)
    assert window.tidy_page.sync_hint.isVisible()
    window.tidy_page._hide_sync_hint()
    window.refresh()
    assert not window.tidy_page.sync_hint.isVisible()
