"""Seeing one photo large."""

import pytest
from PIL import Image
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from ordino.ui import viewer as viewer_module
from ordino.ui.common import load_image

from .helpers import photo
from .test_window import add, app, select, wait, window  # noqa: F401


@pytest.fixture
def page(window, tmp_path):  # noqa: F811
    source = tmp_path / "νέες"
    for n in range(5):
        photo(source / f"{n}.jpg", f"2026-12-10 1{n}:00:00")
    (source / "5.jpg").write_bytes(b"not a photo")
    (source / "6.mp4").write_bytes(b"not a video")
    add(window, source)
    window.sort_page.group_list.setCurrentRow(0)
    return window.sort_page


def press(page, *keys):
    for key in keys:
        QTest.keyClick(page.viewer, key)


def test_going_through_the_photos(page):
    select(page, 1)
    page.view_photo()
    seen = page.viewer
    assert seen.path.name == "1.jpg" and seen.size() == page.window().size() and "10 December 2026, 11:00" in seen.said.text()
    wait(lambda: seen._kept.get(seen.path))
    press(page, Qt.Key.Key_Right, Qt.Key.Key_Right)
    assert seen.path.name == "3.jpg" and seen.count.text() == "4 of 5"
    press(page, Qt.Key.Key_End, Qt.Key.Key_Right)
    assert seen.path.name == "4.jpg" and not seen.btn_after.isEnabled()
    wait(lambda: seen._kept.get(seen.path))
    press(page, Qt.Key.Key_Escape)
    assert page.viewer is None and [m.path.name for m in page.selected()] == ["4.jpg"]


def test_splitting_and_leaving_out_while_looking(page):
    page.view_photo(0)
    press(page, Qt.Key.Key_S)  # there's nothing before it to split from
    assert len(page.model.items) == 5
    press(page, Qt.Key.Key_Right, Qt.Key.Key_Delete)
    assert page.viewer.path.name == "2.jpg" and len(page.model.items) == 4
    press(page, Qt.Key.Key_Right, Qt.Key.Key_S)
    assert [m.path.name for m in page.model.items] == ["3.jpg", "4.jpg"] and page.viewer.path.name == "3.jpg"
    press(page, Qt.Key.Key_Delete, Qt.Key.Key_Delete)
    assert page.viewer is None  # that event has none left


def test_the_grids_keys_are_only_for_the_grid(page):
    select(page, 0)
    page.title.setFocus()
    page.title.setText("Χ")
    page._form_changed()
    QTest.keyClick(page.title, Qt.Key.Key_Return)
    assert page.viewer is None and page.groups[0].target
    page.group_list.setCurrentRow(0)
    select(page, 0)
    page.group_list.setFocus()
    QTest.keyClick(page.group_list, Qt.Key.Key_Delete)
    assert len(page.model.items) == 5
    page.grid.setFocus()
    QTest.keyClick(page.grid, Qt.Key.Key_Space)
    assert page.viewer.path.name == "0.jpg"
    press(page, Qt.Key.Key_Space)
    QTest.keyClick(page.grid, Qt.Key.Key_Delete)
    assert len(page.model.items) == 4


def test_what_cannot_be_shown(page, monkeypatch):
    opened = []
    monkeypatch.setattr(viewer_module, "open_path", opened.append)
    page.group_list.setCurrentRow(1)
    page.view_photo(0)
    seen = page.viewer
    assert seen.path.name == "5.jpg"
    wait(lambda: seen.path in seen._kept)
    assert seen._kept[seen.path] is None
    seen.grab()
    press(page, Qt.Key.Key_Right)
    assert seen.is_video
    seen.grab()
    press(page, Qt.Key.Key_Enter, Qt.Key.Key_Space)
    assert [p.name for p in opened] == ["6.mp4"] and page.viewer is None


def test_an_events_photos_in_the_archive(window, page):  # noqa: F811
    item = next(page.near.item(n) for n in range(page.near.count()) if "Στολισμός" in page.near.item(n).text())
    page._view_event(item)
    seen = window.findChildren(viewer_module.Viewer)
    assert [v.path.name for v in seen] == ["IMG_1.JPG"]
    seen[0].finish()


def test_closing_the_window_while_looking(window, page):  # noqa: F811
    page.view_photo(0)
    window.close()


def test_a_photo_taken_upright(tmp_path):
    path = tmp_path / "a.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6
    Image.new("RGB", (4000, 3000), (9, 9, 9)).save(path, exif=exif)
    image = load_image(path, 1200, 800)
    assert (image.width(), image.height()) == (600, 800)
