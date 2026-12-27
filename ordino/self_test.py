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
    results["HEIC"] = dates.HEIC
    results["HTTPS"] = QSslSocket.supportsSsl()
    if update_signing.UPDATE_KEYS and getattr(sys, "frozen", False):
        results["update signatures"] = update_signing.available()
    if sys.stdout:
        print(f"{APP_NAME} {APP_VERSION}: " + "; ".join(f"{name}: {'OK' if ok else 'FAILED'}" for name, ok in results.items()), flush=True)
    return 0 if all(results.values()) else 1
