"""Videos that play, without sound, while the mouse is over them."""

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QColor, QMouseEvent
from PySide6.QtWidgets import QApplication

from ordino.self_test import small_video
from ordino.ui import preview as preview_module

from .helpers import photo
from .test_window import add, agree, app, apply, choose, wait, window  # noqa: F401

pytest.importorskip("PySide6.QtMultimedia", exc_type=ImportError)
RED, BLUE = (200, 30, 30), (30, 30, 200)


@pytest.fixture
def page(window, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(preview_module, "REST", 0)
    source = tmp_path / "νέες"
    photo(source / "2026-12-10 100000.jpg", "2026-12-10 10:00:00")
    small_video(source / "2026-12-10 110000.avi", [RED] * 30)
    small_video(source / "2026-12-10 120000.avi", [BLUE] * 30)
    (source / "2026-12-10 130000.mp4").write_bytes(b"not a video")
    add(window, source)
    window.sort_page.preview_on_hover._rest.setInterval(0)
    assert [m.is_video for m in window.sort_page.model.items] == [False, True, True, True]
    return window.sort_page


def move(page, where, buttons=Qt.MouseButton.NoButton):
    """Move the mouse to a photo, by its row, or to a point."""
    if isinstance(where, int):
        where = page.grid.visualRect(page.model.index(where)).center()
    at, over = QPointF(where), page.grid.viewport()
    event = QMouseEvent(QEvent.Type.MouseMove, at, over.mapToGlobal(at), Qt.MouseButton.NoButton, buttons, Qt.KeyboardModifier.NoModifier)
    QApplication.sendEvent(over, event)


def playing(page, row):
    return page.preview_on_hover.of(page.model.items[row].path)


def is_like(pixmap, color):
    seen = pixmap.toImage().pixelColor(pixmap.width() // 2, pixmap.height() // 2)
    return all(abs(a - b) < 40 for a, b in zip(seen.getRgb()[:3], QColor(*color).getRgb()[:3]))


def test_a_video_plays_under_the_mouse(page):
    move(page, 0)
    assert not page.preview_on_hover._rest.isActive()  # that's a photo
    move(page, 1)
    wait(lambda: playing(page, 1))
    assert is_like(playing(page, 1).picture, RED)
    page.grid.grab()
    wait(lambda: playing(page, 1).progress > 0.1)
    move(page, 2)
    assert not playing(page, 1)
    wait(lambda: playing(page, 2))
    assert is_like(playing(page, 2).picture, BLUE)
    QApplication.sendEvent(page.grid.viewport(), QEvent(QEvent.Type.Leave))
    assert page.preview_on_hover.video is None
    for row, color in ((1, RED), (2, BLUE)):  # what it showed last stays
        assert is_like(page.thumbnails.get(page.model.items[row].path), color)


def test_it_has_no_sound(page):
    move(page, 1)
    wait(lambda: playing(page, 1))
    assert playing(page, 1)._player.audioOutput() is None


def test_passing_over_a_video_or_dragging_starts_nothing(page):
    page.preview_on_hover._rest.setInterval(60_000)
    move(page, 1)
    assert page.preview_on_hover._rest.isActive() and page.preview_on_hover.video is None
    move(page, QPoint(page.grid.viewport().width() - 1, page.grid.viewport().height() - 1))
    assert not page.preview_on_hover._rest.isActive()
    move(page, 1, Qt.MouseButton.LeftButton)
    assert not page.preview_on_hover._rest.isActive()


def test_what_is_not_a_video_is_tried_once(page):
    move(page, 3)
    wait(lambda: page.model.items[3].path in page.preview_on_hover._cannot)
    assert page.preview_on_hover.video is None
    move(page, 0)
    move(page, 3)
    assert not page.preview_on_hover._rest.isActive()
    page.grid.grab()


def test_a_video_that_plays_can_be_moved(window, page, monkeypatch):  # noqa: F811
    agree(monkeypatch)
    source = page.model.items[1].path
    choose(page, "Βίντεο")
    page.group_list.setCurrentRow(0)
    move(page, 1)
    wait(lambda: playing(page, 1))
    apply(window, page)
    assert not source.exists() and not page.items
    folder = window.archive.root / "2026" / "12-Δεκέμβριος" / "2026-12-10-Βίντεο"
    assert len(list(folder.iterdir())) == 4


def test_looking_at_it_large_or_closing_the_window_stops_it(window, page):  # noqa: F811
    move(page, 1)
    wait(lambda: playing(page, 1))
    page.view_photo(1)
    assert page.preview_on_hover.video is None
    page.viewer.finish()
    move(page, 2)
    wait(lambda: playing(page, 2))
    window.close()
    assert page.preview_on_hover.video is None
