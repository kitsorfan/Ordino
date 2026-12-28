"""Proves a packaged copy works: sorts two photos in a temporary archive, through the real window, and undoes it."""

from __future__ import annotations

import sys
import tempfile
import time
from datetime import date
from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtNetwork import QSslSocket
from PySide6.QtWidgets import QApplication

from . import APP_NAME, APP_VERSION, dates, update_signing


def wait_until(app: QApplication, ready, seconds: float = 20) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        if ready():
            return True
        time.sleep(0.01)
    return False


def small_video(path: Path, colors: list[tuple[int, int, int]], rate: int = 10, size: tuple[int, int] = (64, 48)) -> Path:
    """An AVI of one JPEG after the other, each of one color: it needs no encoder to make."""
    import io
    import struct

    from PIL import Image

    def chunk(name: bytes, data: bytes) -> bytes:
        return name + struct.pack("<I", len(data)) + data + b"\0" * (len(data) % 2)

    def many(name: bytes, *chunks: bytes) -> bytes:
        return chunk(b"LIST", name + b"".join(chunks))

    frames, index, offset = [], [], 4
    for color in colors:
        data = io.BytesIO()
        Image.new("RGB", size, color).save(data, "JPEG")
        frames.append(chunk(b"00dc", data.getvalue()))
        index.append(struct.pack("<4sIII", b"00dc", 16, offset, len(data.getvalue())))
        offset += len(frames[-1])
    width, height = size
    head = struct.pack("<14I", 1_000_000 // rate, 0, 0, 16, len(colors), 0, 1, 1 << 16, width, height, 0, 0, 0, 0)
    stream = struct.pack("<4s4sIHHIIIIIIII4H", b"vids", b"MJPG", 0, 0, 0, 0, 1, rate, 0, len(colors), 1 << 16, 0, 0, 0, 0, width, height)
    look = struct.pack("<IiiHH4sIiiII", 40, width, height, 1, 24, b"MJPG", width * height * 3, 0, 0, 0, 0)
    header = many(b"hdrl", chunk(b"avih", head), many(b"strl", chunk(b"strh", stream), chunk(b"strf", look)))
    path.write_bytes(chunk(b"RIFF", b"AVI " + header + many(b"movi", *frames) + chunk(b"idx1", b"".join(index))))
    return path


def plays_videos(app: QApplication, folder: Path) -> bool:
    from .ui.preview import SilentVideo

    try:
        video = SilentVideo(small_video(folder / "video.avi", [(200, 40, 40)] * 20), 64)
    except ImportError:
        return False
    seen = wait_until(app, lambda: video.picture is not None)
    video.close()
    return seen


def self_test(app: QApplication) -> int:
    from PIL import Image

    from .moves import History
    from .ui.main_window import MainWindow
    from .ui.theme import apply_theme

    apply_theme(app)
    results: dict[str, bool] = {}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:  # a virus scanner may still be reading it
        root, source = Path(folder) / "archive", Path(folder) / "new"
        root.mkdir()
        source.mkdir()
        for number in (1, 2):
            exif = Image.Exif()
            exif.get_ifd(0x8769)[0x9003] = f"2026:12:10 18:0{number}:00"
            Image.new("RGB", (64, 48), (number * 90, 90, 90)).save(source / f"IMG_{number}.jpg", exif=exif)
        settings = QSettings(str(Path(folder) / "settings.ini"), QSettings.Format.IniFormat)
        settings.setValue("archives", [str(root)])
        window = MainWindow(settings)
        window.show()
        page = window.sort_page
        page.add([source])
        results["reading"] = wait_until(app, lambda: page.task is None) and len(page.groups) == 1
        if results["reading"]:
            page.title.setText("Test")
            page._form_changed()
            page.set_event()
            _, plan, problems = page.make_plans()[0]
            assert window.archive is not None
            history = History(window.archive)
            outcome = history.apply(plan)
            made = window.archive.event_path("Test", date(2026, 12, 10)) / "2026-12-10_Test_001.jpg"
            results["sorting"] = not problems and outcome.done == 2 and made.is_file()
            batch = history.next_to_undo()
            results["undoing"] = batch is not None and not history.undo(batch).failed and len(list(source.iterdir())) == 2
            page.unset_event()
            for group in page.groups:
                group.target = None
        window.close()
        results["videos"] = plays_videos(app, Path(folder))
    results["HEIC"] = dates.HEIC
    results["HTTPS"] = QSslSocket.supportsSsl()
    if update_signing.UPDATE_KEYS and getattr(sys, "frozen", False):
        results["update signatures"] = update_signing.available()
    if sys.stdout:
        print(f"{APP_NAME} {APP_VERSION}: " + "; ".join(f"{name}: {'OK' if ok else 'FAILED'}" for name, ok in results.items()), flush=True)
    return 0 if all(results.values()) else 1
