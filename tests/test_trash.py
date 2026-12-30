"""Putting useless photos in the recycle bin."""

import os
import threading
import time

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from ordino import trash
from ordino.backfill import DUPLICATES, LOOSE, RENAME
from ordino.ui import viewer as viewer_module
from ordino.ui.tidy_page import PROPOSAL

from .helpers import photo, tree
from .test_changing_events import MONTH, WEDDING, files, open_it, undo, wedding  # noqa: F401
from .test_duplicates import again, there  # noqa: F401
from .test_window import add, agree, app, apply, choose, select, wait, window  # noqa: F401

SHIFT = Qt.KeyboardModifier.ShiftModifier


def names_in(folder):
    return sorted(p.name for p in folder.iterdir())


@pytest.fixture
def page(window, tmp_path):  # noqa: F811
    for n in range(4):
        photo(tmp_path / "νέες" / f"{n}.jpg", f"2026-12-10 1{n}:00:00")
    photo(tmp_path / "νέες" / "άλλη.jpg", "2026-12-15 10:00:00")
    add(window, tmp_path / "νέες")
    window.sort_page.group_list.setCurrentRow(0)
    return window.sort_page


def shown(page):
    return [m.path.name for m in page.model.items]


def bin_it(page):
    page.grid.setFocus()
    QTest.keyClick(page.grid, Qt.Key.Key_Delete, SHIFT)
    wait(lambda: page.task is None)


def say(monkeypatch, name, answer=None):
    """What that kind of message says, each time."""
    said = []
    monkeypatch.setattr(QMessageBox, name, lambda *a: said.append(a[-1]) or answer)
    return said


# ---------------------------------------------------------------- the files


def test_what_belongs_to_a_photo_goes_along(tmp_path, recycle_bin):
    for name in ("a.jpg", "a.xmp", "a.jpg.xmp", "b.jpg", "b.xmp", "b.jpg.xmp", "b.cr2", "c.jpg", "c.xmp"):
        (tmp_path / name).write_text(name)
    done = trash.put_all([tmp_path / "a.jpg", tmp_path / "b.jpg"])
    assert done.gone == {tmp_path / "a.jpg", tmp_path / "b.jpg"} and not done.failed
    assert names_in(recycle_bin) == ["a.jpg", "a.jpg.xmp", "a.xmp", "b.jpg", "b.jpg.xmp"]
    trash.put_all([tmp_path / "b.cr2"])  # now nothing else needs the edits
    assert names_in(tmp_path) == ["c.jpg", "c.xmp"]


def test_edits_stay_with_a_photo_that_stays(tmp_path, monkeypatch):
    for name in ("a.jpg", "a.xmp"):
        (tmp_path / name).write_text(name)
    monkeypatch.setattr(trash, "_to_bin", lambda path: False)
    assert trash.put_all([tmp_path / "a.jpg"]).failed == [tmp_path / "a.jpg"]
    assert names_in(tmp_path) == ["a.jpg", "a.xmp"]


@pytest.mark.skipif(os.name != "nt", reason="only Windows keeps a file that's open where it is")
def test_a_photo_that_is_being_read(tmp_path, recycle_bin):
    path = tmp_path / "a.jpg"
    path.write_text("a")
    opened = threading.Event()

    def read():
        with open(path, "rb"):
            opened.set()
            time.sleep(0.2)

    reader = threading.Thread(target=read)
    reader.start()
    opened.wait()
    assert trash.put(path) and names_in(recycle_bin) == ["a.jpg"]
    reader.join()


# ---------------------------------------------------------------- among the new photos


def test_one_photo_goes_without_a_question(page, recycle_bin, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *a: pytest.fail("it asked"))
    select(page, 1)
    bin_it(page)
    assert names_in(recycle_bin) == ["1.jpg"] and shown(page) == ["0.jpg", "2.jpg", "3.jpg"]
    assert "1.jpg" not in names_in(tmp_path / "νέες") and len(page.items) == 4
    bin_it(page)  # none is chosen now
    assert len(page.items) == 4
    for left in (["0.jpg", "3.jpg"], ["0.jpg"]):  # and → chooses the one that took its place
        QTest.keyClick(page.grid, Qt.Key.Key_Right)
        bin_it(page)
        assert shown(page) == left


def test_going_on_after_the_first_one(page):
    select(page, 0)
    bin_it(page)
    QTest.keyClick(page.grid, Qt.Key.Key_Right)
    assert [m.path.name for m in page.selected()] == ["1.jpg"]


def test_it_asks_about_several(page, recycle_bin, monkeypatch):
    asked = say(monkeypatch, "question", QMessageBox.StandardButton.No)
    select(page, 0, 1, 3)
    page.btn_bin.click()
    assert page.task is None and len(asked) == 1 and "3 files" in asked[0] and names_in(recycle_bin) == []
    say(monkeypatch, "question", QMessageBox.StandardButton.Yes)
    page.btn_bin.click()
    wait(lambda: page.task is None)
    assert names_in(recycle_bin) == ["0.jpg", "1.jpg", "3.jpg"] and shown(page) == ["2.jpg"]


def test_delete_alone_only_leaves_it_out(page, recycle_bin, tmp_path):
    select(page, 0)
    page.grid.setFocus()
    QTest.keyClick(page.grid, Qt.Key.Key_Delete)
    page.view_photo(0)
    QTest.keyClick(page.viewer, Qt.Key.Key_Delete)
    assert shown(page) == ["2.jpg", "3.jpg"]
    assert names_in(recycle_bin) == [] and len(names_in(tmp_path / "νέες")) == 5


def test_one_that_cannot_go_there_stays(page, monkeypatch):
    warned = say(monkeypatch, "warning")
    real = trash._to_bin
    monkeypatch.setattr(trash, "_to_bin", lambda path: path.name != "1.jpg" and real(path))
    select(page, 0, 1)
    bin_it(page)
    assert shown(page) == ["1.jpg", "2.jpg", "3.jpg"] and page.model.items[0].path.exists()
    assert len(warned) == 1 and "1 file couldn't" in warned[0] and "1.jpg" in warned[0]
    page.view_photo(0)
    QTest.keyClick(page.viewer, Qt.Key.Key_Delete, SHIFT)
    assert len(warned) == 2 and page.viewer.path.name == "1.jpg" and page.model.items[0].path.exists()


def test_going_through_them_large(page, recycle_bin):
    page.view_photo(1)
    QTest.keyClick(page.viewer, Qt.Key.Key_Delete, SHIFT)
    assert page.viewer.path.name == "2.jpg" and page.viewer.count.text() == "2 of 3"
    QTest.keyClick(page.viewer, Qt.Key.Key_End)
    QTest.keyClick(page.viewer, Qt.Key.Key_Delete, SHIFT)
    assert page.viewer.path.name == "2.jpg" and names_in(recycle_bin) == ["1.jpg", "3.jpg"]
    for _ in range(2):
        QTest.keyClick(page.viewer, Qt.Key.Key_Delete, SHIFT)
    assert page.viewer is None and shown(page) == ["άλλη.jpg"]
    assert not page.selected()  # one more press isn't for the next event's first photo


def test_the_rest_is_sorted_and_undone(window, page, recycle_bin, tmp_path, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    choose(page, "Γενέθλια")
    page.group_list.setCurrentRow(0)
    select(page, 1)
    bin_it(page)
    before = tree(tmp_path / "νέες")
    apply(window, page)
    assert files(window, "2026-12-10-Γενέθλια") == [f"2026-12-10_Γενέθλια_00{n}.jpg" for n in (1, 2, 3)]
    undo(window)
    assert tree(tmp_path / "νέες") == before


def test_a_copy_of_it_is_a_new_photo_again(window, page, tmp_path):  # noqa: F811
    first = page.items[0].path
    copies = [again(first, tmp_path / "κινητό" / name) for name in ("x (1).jpg", "x (2).jpg")]
    add(window, tmp_path / "κινητό")
    assert [m.path for g in page.groups if g.duplicates for m in g.items] == copies
    page.group_list.setCurrentRow(0)
    page.view_photo(0)
    QTest.keyClick(page.viewer, Qt.Key.Key_Delete, SHIFT)
    assert page.task is None and page.viewer.path.name == "1.jpg"  # not while the list is looked through
    QTest.keyClick(page.viewer, Qt.Key.Key_Escape)
    wait(lambda: page.task is None)
    assert [(m.path, m.duplicate_of) for m in page.items if m.path in copies] == [(copies[0], None), (copies[1], copies[0])]
    assert sum(len(g.items) for g in page.groups) == len(page.items) == 6


def test_duplicates_can_go_there_too(window, there, recycle_bin, tmp_path):  # noqa: F811
    page = window.sort_page
    add(window, again(there, tmp_path / "νέες" / "again.jpg"))
    select(page, 0)
    assert page.btn_bin.isVisibleTo(page) and page.btn_bin.isEnabled()
    bin_it(page)
    assert names_in(recycle_bin) == ["again.jpg"] and there.exists() and not page.items


# ---------------------------------------------------------------- in an archive


def test_from_an_event_that_was_opened(window, wedding, recycle_bin):  # noqa: F811
    page = open_it(window, "Γάμος")
    page.group_list.setCurrentRow(next(n for n, g in enumerate(page.groups) if not g.target.part))
    select(page, 1)
    bin_it(page)
    assert names_in(recycle_bin) == ["2026-12-20_Γάμος_002.jpg"]
    assert not any(page._ready_to_apply(g) for g in page.groups)  # the others keep their numbers
    page.group_list.setCurrentRow(next(n for n, g in enumerate(page.groups) if g.target.part))
    select(page, 0)
    bin_it(page)
    assert not (wedding / "Προετοιμασία").exists()
    assert files(window, WEDDING) == ["2026-12-20_Γάμος_001.jpg", "2026-12-20_Γάμος_003.jpg"]


def test_an_event_with_none_left_goes_too(window, wedding, recycle_bin):  # noqa: F811
    page = open_it(window, "Γάμος")
    for _ in range(2):
        select(page, *range(len(page.model.items)))
        bin_it(page)
    assert not page.items and len(names_in(recycle_bin)) == 4
    assert not wedding.exists() and "Γάμος" not in [e.title for e in window.archive.events]
    assert (window.archive.root / MONTH / "8-12 Στολισμός" / "IMG_1.JPG").exists()


def test_an_event_that_others_go_to_stays(window, wedding, tmp_path):  # noqa: F811
    page = open_it(window, "Γάμος")
    add(window, photo(tmp_path / "νέες" / "a.jpg", "2026-12-20 20:00:00"))
    assert next(g for g in page.groups if "a.jpg" in [m.path.name for m in g.items]).target.folder == wedding
    for path in [m.path for m in page.items if m.opened]:
        assert trash.put(path)
        page._binned({path})
    assert wedding.is_dir() and [m.path.name for m in page.items] == ["a.jpg"]
    apply(window, page)
    assert files(window, WEDDING) == ["2026-12-20_Γάμος_001.jpg"]


def test_from_an_event_that_is_only_looked_at(page, wedding, recycle_bin):  # noqa: F811
    seen = viewer_module.view_folder(page, page.thumbnails, wedding, page._binned)
    QTest.keyClick(seen, Qt.Key.Key_Delete)  # that's for the list of new photos
    assert len(seen.paths) == 4
    QTest.keyClick(seen, Qt.Key.Key_End)
    QTest.keyClick(seen, Qt.Key.Key_Delete, SHIFT)
    assert names_in(recycle_bin) == ["2026-12-19_Προετοιμασία_001.jpg"]
    assert seen.path.name == "2026-12-20_Γάμος_003.jpg" and seen.count.text() == "3 of 3"
    QTest.keyClick(seen, Qt.Key.Key_Escape)
    assert len(page.items) == 5


def test_what_is_typed_stays_while_looking_at_an_event(window, page, wedding):  # noqa: F811
    page.group_list.setCurrentRow(0)
    page.title.setText("Κάτι άλλο")
    page._form_changed()
    seen = viewer_module.view_folder(page, page.thumbnails, wedding, page._binned)
    QTest.keyClick(seen, Qt.Key.Key_Delete, SHIFT)
    assert page.title.text() == "Κάτι άλλο" and len(files(window, WEDDING)) == 3


def test_from_tidy_up(window, there, recycle_bin):  # noqa: F811
    root = window.archive.root
    loose = [photo(root / MONTH / f"{n}.jpg", f"2026-12-0{n} 10:00:00") for n in (1, 2)]
    copy = again(there, root / MONTH / "2026-12-09-Βόλτα" / "a.jpg")
    window.refresh()
    window.go_to(window.tidy_page)
    page = window.tidy_page
    page.years.setCurrentRow(0)
    wait(lambda: page.task is None and page.proposals)

    def row(kind):
        for section in map(page.tree.topLevelItem, range(page.tree.topLevelItemCount())):
            for item in map(section.child, range(section.childCount())):
                if item.data(0, PROPOSAL).kind == kind:
                    return item

    page.tree.setCurrentItem(row(RENAME))
    page.name.setText("Δέντρο")
    page._edited()
    page.tree.setCurrentItem(row(LOOSE))
    page.view_photos()
    seen = window.findChildren(viewer_module.Viewer)[-1]
    QTest.keyClick(seen, Qt.Key.Key_Delete, SHIFT)
    assert names_in(recycle_bin) == ["1.jpg"] and page.current.files == loose[1:]
    QTest.keyClick(seen, Qt.Key.Key_Delete, SHIFT)
    assert row(LOOSE) is None and row(DUPLICATES)
    assert row(RENAME).data(0, PROPOSAL).title == "Δέντρο"  # what was typed is there yet
    trash.put(copy)
    page._binned({copy})
    assert row(DUPLICATES) is None and there.exists() and not copy.parent.exists()
    assert "Βόλτα" not in [e.title for e in window.archive.events]


def test_one_page_knows_what_the_other_put_there(window, wedding):  # noqa: F811
    page = open_it(window, "Γάμος")
    path = page.items[0].path
    trash.put(path)
    window.tidy_page._binned({path})
    assert path not in [m.path for m in page.items] and len(page.items) == 3
