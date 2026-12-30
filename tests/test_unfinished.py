"""What isn't applied yet is there again when the app opens the next time."""

import json
import shutil
from datetime import datetime, timedelta

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QMessageBox

from ordino import unfinished
from ordino.ui.main_window import MainWindow

from .helpers import photo, tree
from .test_changing_events import MONTH, WEDDING, answer, open_it, wedding  # noqa: F401
from .test_window import add, agree, app, apply, choose, event_files, select, wait, window  # noqa: F401


@pytest.fixture
def desk(app, tmp_path, monkeypatch):  # noqa: F811
    """Opens the app, and closes it, as often as wanted."""
    for name in ("information", "warning", "critical", "question"):
        monkeypatch.setattr(QMessageBox, name, lambda *a, name=name: pytest.fail(f"{name}: {a[-1]}"))
    root = tmp_path / "Αρχείο"
    photo(root / "2026" / "12-Δεκέμβριος" / "8-12 Στολισμός" / "IMG_1.JPG", "2026-12-08 18:00:00")
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.Format.IniFormat)
    settings.setValue("archives", [str(root)])
    for n in range(3):
        photo(tmp_path / "νέες" / f"IMG_{n}.JPG", f"2026-12-10 1{n}:00:00")
    photo(tmp_path / "νέες" / "IMG_8.JPG", "2026-12-15 10:00:00")
    photo(tmp_path / "νέες" / "IMG_9.JPG", "2026-12-20 10:00:00")

    class Desk:
        file, source, now = tmp_path / "kept" / "unfinished.json", tmp_path / "νέες", None

        def open(self):
            self.close()
            self.now = MainWindow(settings, unfinished=self.file)
            self.now.show()
            for _ in range(3):
                QApplication.processEvents()
            wait(lambda: self.now.sort_page.task is None)
            return self.now, self.now.sort_page

        def close(self):
            if self.now:
                assert self.now.close()
            self.now = None

    made = Desk()
    yield made
    if made.now:
        made.now.sort_page.items, made.now.sort_page.groups = [], []
        made.close()


def look(page):
    return [([m.path.name for m in g.items], [(t.folder.name, t.part) for t in g.targets]) for g in page.groups]


def test_events_come_back_and_are_applied(desk, monkeypatch):
    agree(monkeypatch)
    window, page = desk.open()  # noqa: F811
    assert not window.notice.isVisible()
    add(window, desk.source)
    choose(page, "Γενέθλια Οδυσσέα")
    page.group_list.setCurrentRow(0)
    page.give_name([page.model.items[1]], "Η τούρτα")
    select(page, 2)
    page.split_here()  # a suggestion that isn't as the app would make it
    before = look(page)
    assert len(before) == 4
    window, page = desk.open()
    assert look(page) == before and page.group is next(g for g in page.groups if not g.targets)
    assert window.notice.isVisible() and "1 event, 2 files" in window.notice_text.text()
    apply(window, page)
    assert event_files(window, "2026-12-10-Γενέθλια Οδυσσέα") == ["2026-12-10_Γενέθλια_Οδυσσέα_001.jpg", "Η τούρτα.jpg"]
    window, page = desk.open()  # what's left has nothing to keep
    assert not page.items and not desk.file.exists() and not window.notice.isVisible()


def test_only_suggestions_arent_kept(desk):
    window, page = desk.open()  # noqa: F811
    add(window, desk.source)
    desk.close()
    assert not desk.file.exists()


def test_corrected_dates_come_back(desk):
    window, page = desk.open()  # noqa: F811
    add(window, desk.source)
    first = page.items[0]
    first.fixed = first.read_date + timedelta(days=30)
    page.dates_fixed([first])
    window, page = desk.open()
    assert next(m for m in page.items if m.path == first.path).fixed == first.fixed and len(page.groups) == 4
    assert "you were sorting: 5 files" in window.notice_text.text()


def test_its_kept_without_closing_too(desk):
    """The power can go, and the app with it."""
    window, page = desk.open()  # noqa: F811
    add(window, desk.source)
    page._keep_later.setInterval(1)
    choose(page, "Γενέθλια")
    wait(desk.file.exists)
    assert len(unfinished.load(desk.file)["groups"]) == 3
    page.group_list.setCurrentRow(0)
    page.unset_event()
    wait(lambda: not desk.file.exists())


def test_clearing_the_list_forgets_it(desk, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Yes)
    window, page = desk.open()  # noqa: F811
    add(window, desk.source)
    choose(page, "Γενέθλια")
    assert page.keep_work() and desk.file.exists()
    page.clear()
    _, page = desk.open()
    assert not page.items and not desk.file.exists()


def test_another_photo_with_the_same_name_isnt_taken_for_it(desk):
    """A camera's card has a new IMG_0 after the old one was moved away."""
    window, page = desk.open()  # noqa: F811
    add(window, desk.source)
    choose(page, "Γενέθλια")
    desk.close()
    photo(desk.source / "IMG_0.JPG", "2026-12-28 09:00:00")
    (desk.source / "IMG_1.JPG").unlink()
    window, page = desk.open()
    assert look(page)[0] == (["IMG_2.JPG"], [("2026-12-10-Γενέθλια", "")]) and len(page.items) == 3
    assert "2 photos have moved or changed" in window.notice_text.text()


def test_a_disk_that_isnt_connected_loses_nothing(desk, tmp_path):
    window, page = desk.open()  # noqa: F811
    add(window, desk.source)
    choose(page, "Γενέθλια")
    desk.close()
    desk.source.rename(tmp_path / "away")
    window, page = desk.open()
    assert not page.items and "Is their disk connected?" in window.notice_text.text()
    desk.close()
    (tmp_path / "away").rename(desk.source)
    _, page = desk.open()
    assert len(page.items) == 5 and page.groups[0].targets


def test_an_event_whose_folder_has_gone_is_asked_for_again(desk):
    window, page = desk.open()  # noqa: F811
    add(window, desk.source)
    page._existing_chosen(next(page.near.item(n) for n in range(page.near.count()) if "Στολισμός" in page.near.item(n).text()))
    page.set_event()
    folder = window.archive.root / MONTH / "8-12 Στολισμός"
    desk.close()
    folder.rename(folder.with_name("2026-12-08-Στολισμός δέντρου"))
    window, page = desk.open()
    assert len(page.items) == 5 and not any(g.targets for g in page.groups)
    assert "Choose 1 event again" in window.notice_text.text()


def test_a_photo_that_got_to_the_archive_since_is_a_duplicate(desk):
    window, page = desk.open()  # noqa: F811
    add(window, desk.source)
    choose(page, "Γενέθλια")
    there = window.archive.root / MONTH / "2026-12-15-Βόλτα" / "a.jpg"
    desk.close()
    there.parent.mkdir()
    shutil.copy2(desk.source / "IMG_8.JPG", there)
    _, page = desk.open()
    assert [m.path.name for g in page.groups if g.duplicates for m in g.items] == ["IMG_8.JPG"]
    assert sum(len(g.items) for g in page.groups) == len(page.items) == 5


def test_an_opened_event_that_was_changed_comes_back(desk, monkeypatch):
    agree(monkeypatch)
    window, page = desk.open()  # noqa: F811
    open_it(window, "Στολισμός")
    page.title.setText("Στολισμός δέντρου")
    page._form_changed()
    page.set_event()
    before = look(page)
    window, page = desk.open()
    assert look(page) == before and page.items[0].opened and page.changing
    apply(window, page)
    assert event_files(window, "2026-12-08-Στολισμός δέντρου") == ["IMG_1.JPG"]


def test_closing_while_it_comes_back_loses_nothing(desk):
    window, page = desk.open()  # noqa: F811
    add(window, desk.source)
    choose(page, "Γενέθλια")
    desk.close()
    kept = desk.file.read_bytes()
    window = MainWindow(page.settings, unfinished=desk.file)
    window.sort_page.bring_back()
    assert window.sort_page.task is not None
    window.close()
    assert desk.file.read_bytes() == kept


def test_photos_given_at_the_start_come_after_it(desk, tmp_path):
    window, page = desk.open()  # noqa: F811
    add(window, desk.source)
    choose(page, "Γενέθλια")
    desk.close()
    more = photo(tmp_path / "άλλες" / "x.jpg", "2026-12-25 10:00:00")
    desk.now = MainWindow(page.settings, [more], desk.file)
    page = desk.now.sort_page
    wait(lambda: page.task is None and len(page.items) == 6)
    assert page.groups[0].targets


def test_it_asks_before_closing_when_it_cant_be_kept(desk, tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(QMessageBox, "question", lambda *a: asked.append(a[-1]) or QMessageBox.StandardButton.No)
    window, page = desk.open()  # noqa: F811
    add(window, desk.source)
    choose(page, "Γενέθλια")
    page.work_file = tmp_path / "settings.ini" / "x.json"  # a folder can't be there
    window.settings.sync()
    assert not window.close() and len(asked) == 1
    page.work_file = desk.file


@pytest.mark.parametrize("text", ["", "{", "[]", '{"version": 99, "files": [1]}', '{"version": 1}'])
def test_a_file_that_makes_no_sense_is_ignored(desk, text):
    desk.file.parent.mkdir()
    desk.file.write_text(text, encoding="utf-8")
    window, page = desk.open()  # noqa: F811
    assert not page.items and not window.notice.isVisible()


def test_an_event_outside_its_archive_isnt_believed(desk, tmp_path):
    window, page = desk.open()  # noqa: F811
    add(window, desk.source)
    choose(page, "Γενέθλια")
    root = window.archive.root
    desk.close()
    data = json.loads(desk.file.read_text(encoding="utf-8"))
    data["groups"][0]["targets"][0]["folder"] = str(tmp_path / "elsewhere")
    work = unfinished.bring_back(data, {root: None})
    assert work.undecided == 1 and not any(g.targets for g in work.groups)


def test_everything_about_the_photos_is_kept(tmp_path, wedding, window):  # noqa: F811
    page = open_it(window, "Γάμος")
    page.give_name([page.items[0]], "Το φιλί")
    page.items[1].called = ""  # a number, whatever it's called now
    page.items[1].fixed = datetime(2026, 12, 21, 9)
    page._redated.add(page.items[1])
    file = tmp_path / "kept.json"
    before = tree(window.archive.root)
    unfinished.save(file, page.items, page.groups, page._redated)
    work = unfinished.bring_back(unfinished.load(file), window.archives)
    assert [(m.path, m.called, m.fixed, m.source, m.opened, m.keep_anyway) for m in work.items] == [
        (m.path, m.called, m.fixed, "manual" if m.fixed else m.source, m.opened, m.keep_anyway) for m in page.items
    ]
    assert [m.path for m in work.redated] == [page.items[1].path]
    assert [(g.targets, g.dated, g.name, g.named_days, g.folder) for g in work.groups] == [
        (g.targets, g.dated, g.name, g.named_days, g.folder) for g in page.groups
    ]
    assert tree(window.archive.root) == before and WEDDING in str(page.items[0].path)
