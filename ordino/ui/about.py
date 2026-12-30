"""The About window, and the one that updates the app."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QProgressBar, QTextBrowser, QVBoxLayout, QWidget

from .. import APP_NAME, APP_VERSION, update_install
from ..i18n import N_, tr
from ..update_check import REPO, Updates
from ..update_install import Install, UpdateDownload
from .common import button, hint, open_path, size_text
from .theme import app_icon, theme

HOMEPAGE = f"https://github.com/{REPO}"
AUTHOR_SITE = "www.kitsorfan.com"
INSTALL_HINTS = {
    "setup": N_("Ordino will close, install the new version, and open again."),
    "appimage": N_("The new AppImage will take this one's place, and open."),
    "deb": N_("Ordino will close, and your system will ask for your password to install the new version."),
}


def licenses_folder() -> Path | None:
    """The licenses that go out with a packaged copy."""
    if not getattr(sys, "frozen", False):
        return None
    folder = Path(sys.executable).resolve().parent / "licenses"
    return folder if folder.is_dir() else None


class AboutDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr("About {app}", app=APP_NAME))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 20)
        layout.setSpacing(8)
        icon = QLabel()
        icon.setPixmap(app_icon().pixmap(80, 80))
        layout.addWidget(icon, 0, Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(QLabel(APP_NAME, objectName="aboutTitle"), 0, Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(QLabel(tr("Version {version}", version=APP_VERSION), objectName="hint"), 0, Qt.AlignmentFlag.AlignCenter)
        link = f"<a style='color:{theme().link}' href='{{}}'>{{}}</a>"
        text = QLabel(
            "<p>{}</p><p>{}</p><p>{}</p>".format(
                tr("Sorts photos into events, in a tidy archive."),
                tr("Made by Kitsos Orfanopoulos ({site}). Free, under the MIT License.", site=link.format(f"https://{AUTHOR_SITE}", AUTHOR_SITE)),
                link.format(HOMEPAGE, "GitHub"),
            )
        )
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text.setOpenExternalLinks(True)
        layout.addWidget(text)
        row = QHBoxLayout()
        if folder := licenses_folder():
            row.addWidget(button(tr("Licenses"), lambda: open_path(folder)))
        row.addStretch()
        row.addWidget(button(tr("Close"), self.accept))
        layout.addLayout(row)


@dataclass(frozen=True)
class StagedUpdate:
    """A checked download, to install once the app closes."""

    install: Install
    path: Path


class UpdateDialog(QDialog):
    """What's new in a newer version. Installs it, or leads to its page if this copy can't update itself."""

    ready = Signal(object)  # StagedUpdate

    def __init__(self, updates: Updates, install: Install | None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        assert updates.release is not None
        self.release, self.install = updates.release, install
        self.download: UpdateDownload | None = None
        self.setWindowTitle(tr("Update {app}", app=APP_NAME))
        self.resize(540, 460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.addWidget(QLabel(tr("Version {version} is available", version=self.release.version), objectName="cardTitle"))
        layout.addWidget(hint(tr("You have version {version}.", version=APP_VERSION)))
        notes = QTextBrowser()
        notes.setOpenExternalLinks(True)
        notes.setMarkdown(re.split(r"^## Download", self.release.notes, flags=re.M)[0] or tr("See its page for what's new."))
        layout.addWidget(notes, 1)
        self.status = hint(tr(INSTALL_HINTS[install.kind]) if install else tr("Download it from its page, and install it over this one."))
        layout.addWidget(self.status)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)
        self.progress.hide()
        layout.addWidget(self.progress)
        row = QHBoxLayout()
        self.btn_page = button(tr("Open its page"), self._open_page)
        row.addWidget(self.btn_page)
        row.addStretch()
        self.btn_later = button(tr("Later"), self.reject)
        row.addWidget(self.btn_later)
        self.btn_update = button(tr("Update and restart"), self._start, primary=True)
        self.btn_update.setVisible(install is not None)
        row.addWidget(self.btn_update)
        layout.addLayout(row)

    def _open_page(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        QDesktopServices.openUrl(QUrl(self.release.url))

    def _start(self) -> None:
        assert self.install is not None
        update_install.clean_downloads()
        self.download = UpdateDownload(
            self.release.version, self.install.asset, update_install.download_folder(), f"{APP_NAME}/{APP_VERSION}", self
        )
        self.download.progress.connect(self._on_progress)
        self.download.ready.connect(self._on_ready)
        self.download.failed.connect(self._on_failed)
        self.btn_update.setEnabled(False)
        self.btn_later.setText(tr("Cancel"))
        self.progress.setRange(0, 0)
        self.progress.show()
        self.download.start()

    def _on_progress(self, received: int, total: int) -> None:
        if total > 0:
            self.progress.setRange(0, total)
            self.progress.setValue(received)
            self.status.setText(tr("Downloading: {received} of {total}", received=size_text(received), total=size_text(total)))

    def _drop(self) -> None:
        if self.download:
            self.download.deleteLater()
            self.download = None

    def _on_ready(self, path: Path) -> None:
        assert self.install is not None
        self._drop()
        self.accept()
        self.ready.emit(StagedUpdate(self.install, path))

    def _on_failed(self, reason: str) -> None:
        self._drop()
        self.progress.hide()
        self.status.setText(tr("The update wasn't installed. {reason}", reason=reason))
        self.btn_update.setEnabled(True)
        self.btn_later.setText(tr("Later"))

    def reject(self) -> None:
        if self.download:
            self.download.cancel()
            self._drop()
        super().reject()
