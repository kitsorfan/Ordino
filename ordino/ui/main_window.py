"""The main window: the archive on top, and a page for each job."""

from __future__ import annotations

import os
from pathlib import Path

from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QActionGroup
from PySide6.QtWidgets import (
    QButtonGroup,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import APP_NAME, APP_VERSION, i18n, update_install
from ..i18n import N_, tr
from ..library import Archive
from ..moves import History, Outcome
from ..places import Places, color, temp_problem
from ..update_check import Updates
from . import theme as look
from .about import AboutDialog, StagedUpdate, UpdateDialog
from .common import Thumbnails, ask_folder, button, card, open_path
from .dialogs import failures_text, outcome_text
from .history_page import HistoryPage
from .places_bar import FoldersDialog, PlacesBar
from .sort_page import SortPage
from .tidy_page import TidyPage

THEMES = {"system": N_("Like the system"), "light": N_("Light"), "dark": N_("Dark")}


class MainWindow(QMainWindow):
    def __init__(self, settings: QSettings, sources: list[Path] | None = None, unfinished: Path | None = None) -> None:
        """sources are to be sorted right away. unfinished is the file that keeps what isn't applied yet."""
        super().__init__()
        self.settings = settings
        self.places = Places(settings)
        self.archives: dict[Path, Archive] = {}  # the ones that are there
        self.archive: Archive | None = None  # the one shown
        self._shown: dict[QWidget, Path] = {}  # what the pages show, so that switching doesn't lose their work
        self.staged: StagedUpdate | None = None
        self.restart = False  # open again after closing, as for another language
        self.updates = Updates(APP_VERSION, settings, parent=self)
        self.setWindowTitle(APP_NAME)
        self.resize(1320, 840)
        self.setMinimumSize(1020, 640)
        if geometry := settings.value("geometry"):
            self.restoreGeometry(geometry)

        central = QWidget(objectName="central")
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(18, 10, 18, 14)
        layout.setSpacing(10)
        header = QHBoxLayout()
        self.pages = QStackedWidget()
        self.thumbnails = Thumbnails(self)
        self.sort_page = SortPage(self.thumbnails, settings)
        self.tidy_page = TidyPage(self.thumbnails, settings)
        self.history_page = HistoryPage()
        self.thumbnails.changed.connect(self.sort_page.refresh_cover)
        self.tabs = QButtonGroup(self)
        titles = (tr("Sort new photos"), tr("Tidy up"), tr("History"))
        for number, (title, page) in enumerate(zip(titles, (self.sort_page, self.tidy_page, self.history_page))):
            tab = QPushButton(title, objectName="tab")
            tab.setCheckable(True)
            tab.setCursor(Qt.CursorShape.PointingHandCursor)
            self.tabs.addButton(tab, number)
            header.addWidget(tab)
            self.pages.addWidget(page)
        self.tabs.button(0).setChecked(True)
        self.tabs.idClicked.connect(lambda number: self.go_to(self.pages.widget(number)))
        header.addStretch()
        self.btn_update = QPushButton(objectName="updateNotice")
        self.btn_update.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_update.clicked.connect(self.show_update)
        self.btn_update.hide()
        header.addWidget(self.btn_update)
        header.addSpacing(8)
        self.btn_menu = QPushButton("⋯")
        self.btn_menu.setToolTip(tr("Settings"))
        self.btn_menu.setStyleSheet("QPushButton::menu-indicator { width: 0; }")
        self.btn_menu.setMenu(self._build_menu())
        header.addWidget(self.btn_menu)
        layout.addLayout(header)
        self.bar = PlacesBar()
        self.bar.chosen.connect(self.choose_archive)
        self.bar.read_temp.connect(self.sort_page.read_temp)
        self.bar.choose_temp.connect(self.choose_temp)
        self.bar.edit.connect(self.edit_folders)
        layout.addWidget(self.bar)

        self.notice = card()
        notice = QHBoxLayout(self.notice)
        notice.setContentsMargins(14, 8, 8, 8)
        self.notice_text = QLabel(wordWrap=True)
        notice.addWidget(self.notice_text, 1)
        self.btn_failed = button(tr("What failed?"), self._show_failures)
        self.btn_show = button(tr("Open the folder"), lambda: self.archive and open_path(self.archive.root))
        self.btn_undo = button(tr("Undo"), self._undo_last)
        for made in (self.btn_failed, self.btn_show, self.btn_undo, button("✕", self.notice.hide)):
            notice.addWidget(made)
        self.notice.hide()
        layout.addWidget(self.notice)

        self.body = QStackedWidget()
        self.body.addWidget(self.pages)
        self.body.addWidget(self._build_welcome())
        layout.addWidget(self.body, 1)

        self.sort_page.done.connect(self._applied)
        self.sort_page.other_archive.connect(lambda root: self._show_archive(self.archives[root], user_chose=False))
        self.sort_page.temp_chosen.connect(self.choose_temp)
        self.sort_page.came_back.connect(self._came_back)
        self.sort_page.work_file = unfinished
        self.tidy_page.done.connect(lambda outcome: self._applied(outcome, [self.archive]))
        self.tidy_page.sort_these.connect(self._sort_these)
        self.sort_page.binned.connect(self.tidy_page.forget_files)
        self.tidy_page.binned.connect(self.sort_page.forget_files)
        self.history_page.undone.connect(self._undone)
        self.updates.changed.connect(self._show_update_notice)
        self._outcome: Outcome | None = None
        self.open_folders()
        if sources and self.archive:
            QTimer.singleShot(0, lambda: self.sort_page.add(sources))

    # ---------------------------------------------------------------- the archive

    def _build_welcome(self) -> QWidget:
        page = card()
        layout = QVBoxLayout(page)
        layout.addStretch()
        title = QLabel(tr("Where are your photos, and where do they go?"), objectName="dropTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)
        text = QLabel(
            tr("Choose the temp folder, where new photos wait, and one or more archives for them to go to.")
            + "\n"
            + tr("Nothing in them changes until you've seen every change and agreed."),
            objectName="hint",
        )
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(text)
        layout.addSpacing(12)
        layout.addWidget(button(tr("Choose the folders…"), self.edit_folders, primary=True), 0, Qt.AlignmentFlag.AlignCenter)
        layout.addStretch()
        return page

    def open_folders(self) -> None:
        """Show the temp folder and the archives that are set, and one of them."""
        listed = self.places.archives
        self.archives = {
            place.root: Archive(place.root, i18n.language(), place.name, color(number))
            for number, place in enumerate(listed)
            if place.root.is_dir()
        }
        self.bar.show_places(self.places.temp, listed, {p.root for p in listed} - set(self.archives))
        self.sort_page.set_temp(self.places.temp)
        current = Path(str(self.settings.value("archive", "")))
        self.archive = self.archives.get(current) or next(iter(self.archives.values()), None)
        if listed and not self.archives:
            QMessageBox.warning(self, tr("The archive isn't there"), tr("Is its disk connected? {path}", path=listed[0].root))
        self.sort_page.set_archives(self.archives)
        self.sort_page.picked = self.archive
        self.refresh()
        self.body.setCurrentIndex(0 if self.archive else 1)
        self.bar.setVisible(bool(listed))
        for tab in self.tabs.buttons():
            tab.setEnabled(self.archive is not None)
        QTimer.singleShot(0, self.sort_page.bring_back)

    def edit_folders(self) -> None:
        if self.busy:
            return
        if self.sort_page.unsaved:
            question = tr("The events you chose haven't been applied yet, and you may have to choose them again. Go on?")
            if QMessageBox.question(self, tr("Are you sure?"), question) != QMessageBox.StandardButton.Yes:
                return
        if FoldersDialog(self.places, self).exec():
            self.open_folders()

    def choose_temp(self, *_) -> None:
        folder = None if self.busy else ask_folder(self, tr("Where do new photos wait to be sorted?"), str(self.places.temp or ""))
        if not folder:
            return
        if problem := temp_problem(folder, self.places.archives):
            QMessageBox.warning(self, tr("Folders"), problem)
            return
        self.settings.setValue("temp_folder", str(folder))
        self.bar.show_places(folder, self.places.archives, {p.root for p in self.places.archives} - set(self.archives))
        self.bar.show_current(self.archive.root if self.archive else None)
        self.sort_page.set_temp(folder)
        self.sort_page.read_temp()

    def choose_archive(self, root: Path) -> None:
        """The user pressed an archive's button."""
        if root not in self.archives:
            self.bar.show_current(self.archive.root if self.archive else None)
            QMessageBox.warning(self, tr("The archive isn't there"), tr("Is its disk connected? {path}", path=root))
        elif self.busy:
            self.bar.show_current(self.archive.root if self.archive else None)
        else:
            self.settings.setValue("archive", str(root))
            self.notice.hide()
            self._show_archive(self.archives[root])

    def _show_archive(self, archive: Archive, user_chose: bool = True) -> None:
        self.archive = archive
        self.bar.show_current(archive.root)
        self.sort_page.set_archive(archive, user_chose)
        self._shown[self.sort_page] = archive.root
        self._pass_on()

    def _pass_on(self) -> None:
        """Give the page in front the archive that's shown, if it has another."""
        page = self.pages.currentWidget()
        if self.archive and self._shown.get(page) != self.archive.root:
            self._shown[page] = self.archive.root
            page.set_archive(self.archive)

    def refresh(self, changed: list[Archive] | None = None) -> None:
        """Read the archives again after something changed in them."""
        for archive in self.archives.values():
            archive.scan()
        self.thumbnails.forget()
        self._shown = {}
        for page in (self.sort_page, self.tidy_page, self.history_page):
            page.set_archive(self.archive)
            if self.archive:
                self._shown[page] = self.archive.root
        self.bar.show_current(self.archive.root if self.archive else None)
        self.sort_page.forget_targets({archive.root for archive in changed or []})

    @property
    def busy(self) -> bool:
        return any(page.task is not None for page in (self.sort_page, self.tidy_page, self.history_page))

    # ---------------------------------------------------------------- after a batch

    def _applied(self, outcome: Outcome, archives: list[Archive]) -> None:
        self._outcome = outcome
        if len(archives) == 1:  # so that Undo and Open are about it
            self.archive = archives[0]
        self.refresh(archives)
        if self.pages.currentWidget() is self.tidy_page:
            self.tidy_page.scan()
        text = f"{', '.join(a.name for a in archives)}: {outcome_text(outcome)}"
        if len(archives) > 1:
            text += " " + tr("To undo it, choose each archive in History.")
        self.notice_text.setText(text)
        self.btn_failed.setVisible(bool(outcome.failed))
        self.btn_undo.setVisible(outcome.done > 0 and len(archives) == 1)
        self.btn_show.setVisible(len(archives) == 1)
        self.notice.show()

    def _came_back(self, text: str) -> None:
        self.notice_text.setText(text)
        for made in (self.btn_failed, self.btn_undo, self.btn_show):
            made.hide()
        self.notice.setVisible(bool(text))

    def _show_failures(self) -> None:
        if self._outcome:
            box = QMessageBox(QMessageBox.Icon.Warning, APP_NAME, outcome_text(self._outcome), parent=self)
            box.setInformativeText(failures_text(self._outcome)[:3000])
            box.exec()

    def _undo_last(self) -> None:
        batch = History(self.archive).next_to_undo() if self.archive else None
        if batch and not self.busy:
            self.go_to(self.history_page)
            self.history_page.undo_batch(batch)

    def _undone(self, outcome: Outcome) -> None:
        self.refresh([self.archive] if self.archive else [])
        self.notice_text.setText(tr("Undone. The files are back where they were.") if not outcome.failed else tr("Undone, but not all of it."))
        for made in (self.btn_failed, self.btn_undo):
            made.hide()
        self.notice.show()

    def go_to(self, page: QWidget) -> None:
        number = self.pages.indexOf(page)
        self.pages.setCurrentIndex(number)
        self.tabs.button(number).setChecked(True)
        self.bar.set_sorting(page is self.sort_page)
        self._pass_on()

    def _sort_these(self, paths: list[Path]) -> None:
        self.go_to(self.sort_page)
        self.sort_page.how.setCurrentIndex(self.sort_page.how.findData("move"))  # they're in the archive already
        self.sort_page.add(paths)

    # ---------------------------------------------------------------- settings and updates

    def _build_menu(self) -> QMenu:
        menu = QMenu(self)
        languages = menu.addMenu(tr("Language"))
        self._choices(languages, "language", {i18n.SYSTEM: tr("Like the system"), **i18n.LANGUAGES}, self._language_chosen)
        themes = menu.addMenu(tr("Theme"))
        self._choices(themes, "theme", {value: tr(text) for value, text in THEMES.items()}, look.choose_theme)
        menu.addSeparator()
        menu.addAction(tr("Folders…"), self.edit_folders)
        menu.addSeparator()
        checks = menu.addAction(tr("Check for updates automatically"))
        checks.setCheckable(True)
        checks.setChecked(self.updates.enabled)
        checks.toggled.connect(self.updates.set_enabled)
        menu.addAction(tr("Check for updates now"), self._check_now)
        menu.addAction(tr("About {app}", app=APP_NAME), lambda: AboutDialog(self).exec())
        return menu

    def _choices(self, menu: QMenu, key: str, choices: dict[str, str], chosen) -> None:
        group = QActionGroup(menu)
        current = str(self.settings.value(key, "system"))
        for value, text in choices.items():
            action = menu.addAction(text)
            action.setCheckable(True)
            action.setChecked(value == current)
            group.addAction(action)
            action.triggered.connect(lambda _=False, value=value: (self.settings.setValue(key, value), chosen(value)))

    def _language_chosen(self, _value: str) -> None:
        question = tr("Open Ordino again now, in the new language?")
        if QMessageBox.question(self, tr("Language"), question) == QMessageBox.StandardButton.Yes:
            self.restart = True
            if not self.close():
                self.restart = False

    def _check_now(self) -> None:
        def answered() -> None:
            if self.updates.checking:
                return
            self.updates.changed.disconnect(answered)
            if self.updates.error:
                QMessageBox.information(self, APP_NAME, tr("Couldn't check for updates: {error}", error=self.updates.error))
            elif self.updates.release:
                self.show_update()
            else:
                QMessageBox.information(self, APP_NAME, tr("You have the newest version."))

        if not self.updates.checking:
            self.updates.changed.connect(answered)
            self.updates.check()

    def _show_update_notice(self) -> None:
        release = self.updates.release
        self.btn_update.setVisible(release is not None)
        if release:
            self.btn_update.setText(tr("Version {version} is available", version=release.version))

    def show_update(self) -> None:
        if self.updates.release:
            dialog = UpdateDialog(self.updates, update_install.this_install(), self)
            dialog.ready.connect(self._install)
            dialog.exec()

    def _install(self, staged: StagedUpdate) -> None:
        self.staged = staged
        if not self.close():
            self.staged = None

    def finish_update(self) -> str:
        """Install a downloaded update once the window has closed. Gives what went wrong, if something did."""
        if not self.staged:
            return ""
        install, path = self.staged.install, self.staged.path
        try:
            update_install.install_now(install, path)
            update_install.start_detached(update_install.restart_command(install, path, os.environ), os.environ)
        except OSError as exc:
            return tr("The update wasn't installed. {reason}", reason=exc.strerror or str(exc))
        return ""

    def closeEvent(self, event) -> None:
        if not self.sort_page.keep_work():
            question = tr("The events you chose haven't been applied yet. Close anyway?")
            if QMessageBox.question(self, tr("Are you sure?"), question) != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        for page in (self.sort_page, self.tidy_page, self.history_page):
            page.close_work()
        self.thumbnails.close()
        self.settings.setValue("geometry", self.saveGeometry())
        event.accept()
