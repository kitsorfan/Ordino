"""Starts the app."""

from __future__ import annotations

import os
import subprocess
import sys
import traceback
from pathlib import Path

from PySide6.QtCore import QLocale, QObject, QSettings, QTranslator
from PySide6.QtWidgets import QApplication, QMessageBox

from . import APP_NAME, APP_VERSION, el, i18n, unfinished, update_install
from .i18n import tr

SETTINGS_ORG, SETTINGS_APP = "kitsorfan", "Ordino"
DESKTOP_ID = "ordino"
APP_ID = "kitsorfan.Ordino"


class QtWords(QTranslator):
    """Qt's own words, such as its standard buttons', in Greek, which Qt has no translation for."""

    def __init__(self, words: dict[tuple[str, str], str], parent: QObject) -> None:
        super().__init__(parent)
        self._words = words

    def translate(self, context: str, source_text: str, disambiguation: str | None = None, n: int = -1) -> str | None:
        return self._words.get((context, source_text))

    def isEmpty(self) -> bool:
        return not self._words


def use_language(app: QApplication, choice: str) -> None:
    language = i18n.resolve(choice)
    i18n.set_language(language)
    QLocale.setDefault(QLocale("el_GR" if language == "el" else "en_GB"))  # days before months, in both
    if language == "el":
        app.installTranslator(QtWords(el.QT_WORDS, app))


def _show_unexpected_error(exc_type, exc, tb) -> None:
    text = "".join(traceback.format_exception(exc_type, exc, tb))
    if sys.stderr:
        sys.stderr.write(text)
    box = QMessageBox(QMessageBox.Icon.Critical, APP_NAME, tr("Something went wrong: {error}", error=exc))
    box.setDetailedText(text)
    box.exec()


def main() -> int:
    if sys.platform == "win32":
        import ctypes

        try:  # its own taskbar button and icon, even when started from python.exe
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
        except (AttributeError, OSError):
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName(SETTINGS_ORG)
    app.setDesktopFileName(DESKTOP_ID)
    if "--self-test" in sys.argv[1:]:
        from .self_test import self_test

        try:
            return self_test(app)
        except Exception:  # an error window would keep an automatic check waiting for ever
            if sys.stderr:
                traceback.print_exc()
            return 1

    settings = QSettings(SETTINGS_ORG, SETTINGS_APP)
    use_language(app, str(settings.value("language", i18n.SYSTEM)))
    from .ui.main_window import MainWindow
    from .ui.theme import app_icon, apply_theme

    apply_theme(app).choose(str(settings.value("theme", "system")))
    app.setWindowIcon(app_icon())
    sys.excepthook = _show_unexpected_error
    update_install.clean_downloads()
    window = MainWindow(settings, [Path(arg) for arg in sys.argv[1:] if not arg.startswith("-")], unfinished.default_file())
    window.show()
    window.updates.start()
    code = app.exec()
    if problem := window.finish_update():
        QMessageBox.warning(None, APP_NAME, problem)
    if window.restart:
        settings.sync()
        command = [os.environ.get("APPIMAGE") or sys.executable]
        if not getattr(sys, "frozen", False):
            command += ["-m", "ordino"]
        subprocess.Popen(command)
    return code
