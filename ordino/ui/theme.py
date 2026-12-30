"""The app's look, in light and dark, and its icon. The same family as Premo's."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTemporaryDir, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QLinearGradient, QPainter, QPalette, QPen, QPixmap, QPolygonF
from PySide6.QtWidgets import QApplication

THEME_SCHEMES = {
    "system": Qt.ColorScheme.Unknown,
    "light": Qt.ColorScheme.Light,
    "dark": Qt.ColorScheme.Dark,
}


@dataclass(frozen=True)
class Theme:
    """The app's colors. There are two, DARK and LIGHT, and the app follows the system's choice."""

    name: str
    bg: str  # the window
    panel: str  # the cards on it
    raised: str  # buttons and fields
    raised_hover: str
    raised_pressed: str
    popup: str  # menus, tooltips and drop-down lists
    track: str  # the empty part of progress bars and the slider
    border: str
    border_hover: str
    row_line: str  # between the queue's rows
    text: str
    muted: str
    disabled: str  # the text of disabled controls
    disabled_bg: str
    disabled_border: str
    box_border: str  # checkboxes and radio buttons
    box_disabled_border: str
    box_disabled_dot: str  # in a disabled radio button that's on
    accent: str
    accent_hover: str
    link: str
    primary_disabled: str  # the Start button while there's nothing to start
    primary_disabled_text: str
    stop: str
    stop_hover: str
    success: str
    danger: str
    warning: str
    drop_border: str
    drop_bg: str
    drop_active_bg: str
    scroll_handle: str
    scroll_handle_hover: str
    slider_handle_border: str


DARK = Theme(
    name="dark",
    bg="#16171b",
    panel="#1f2126",
    raised="#292c33",
    raised_hover="#323640",
    raised_pressed="#262930",
    popup="#292c33",
    track="#30343c",
    border="#353941",
    border_hover="#4a4f5a",
    row_line="#2a2d33",
    text="#e8e9ec",
    muted="#969ca7",
    disabled="#5c616b",
    disabled_bg="#22252a",
    disabled_border="#2c2f35",
    box_border="#5a616d",
    box_disabled_border="#3a3e46",
    box_disabled_dot="#9aa0aa",
    accent="#ec6518",  # a little deeper than the icon's orange, so white text on it stays readable
    accent_hover="#f47c2c",
    link="#ec6518",
    primary_disabled="#45301f",
    primary_disabled_text="#a8978a",
    stop="#c94a44",
    stop_hover="#dc5b55",
    success="#4cc26b",
    danger="#f06b6b",
    warning="#e3b341",
    drop_border="#3b4049",
    drop_bg="#1b1d21",
    drop_active_bg="#2b211b",
    scroll_handle="#3a3e47",
    scroll_handle_hover="#4a4f5a",
    slider_handle_border="#ffffff",
)
LIGHT = Theme(
    name="light",
    bg="#eef0f3",
    panel="#ffffff",
    raised="#f6f7f9",
    raised_hover="#eceef2",
    raised_pressed="#e2e5ea",
    popup="#ffffff",
    track="#e2e5ea",
    border="#d6dae0",
    border_hover="#b3b9c3",
    row_line="#eceef1",
    text="#1d2026",
    muted="#5f6672",
    disabled="#a3a9b3",
    disabled_bg="#f1f2f4",
    disabled_border="#e2e5e9",
    box_border="#9aa1ac",
    box_disabled_border="#d6dae0",
    box_disabled_dot="#ffffff",
    accent="#c2410c",
    accent_hover="#a8360a",
    link="#b4390a",
    primary_disabled="#f3d3bf",
    primary_disabled_text="#fffaf6",
    stop="#d0453f",
    stop_hover="#b93a35",
    success="#1b7f39",
    danger="#c8312f",
    warning="#9a6700",
    drop_border="#c3c9d2",
    drop_bg="#f7f8fa",
    drop_active_bg="#fff1e8",
    scroll_handle="#c7ccd4",
    scroll_handle_hover="#a9b0bb",
    slider_handle_border="#b3b9c3",
)
_theme = DARK  # the one in use: see Appearance


def theme() -> Theme:
    return _theme


def _rotate_about(painter: QPainter, x: float, y: float, degrees: float) -> None:
    painter.translate(x, y)
    painter.rotate(degrees)
    painter.translate(-x, -y)


def render_icon(size: int) -> QImage:
    """The app icon: loose photos falling into a neat, numbered row, on Premo's graphite tile.

    Drawn on a 128-unit grid. Below 32 pixels only one photo falls, so it stays clear.
    """
    image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 128, size / 128)
    orange, white = QColor("#f97316"), QColor("white")

    tile = QRectF(7.68, 7.68, 112.64, 112.64)
    gradient = QLinearGradient(tile.topLeft(), tile.bottomRight())
    gradient.setColorAt(0.0, QColor("#3f3f46"))
    gradient.setColorAt(1.0, QColor("#18181b"))
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(gradient)
    painter.drawRoundedRect(tile, 29.44, 29.44)

    def card(x: float, y: float, width: float, height: float, tilt: float, fill: QColor, ink: QColor) -> None:
        painter.save()
        _rotate_about(painter, x, y, tilt)
        left, top = x - width / 2, y - height / 2
        painter.setBrush(fill)
        painter.drawRoundedRect(QRectF(left, top, width, height), 4.5, 4.5)
        painter.setBrush(ink)
        painter.drawEllipse(QPointF(left + width * 0.3, top + height * 0.3), width * 0.1, width * 0.1)
        hills = [(0.12, 0.84), (0.42, 0.45), (0.58, 0.64), (0.7, 0.52), (0.88, 0.84)]
        painter.drawPolygon(QPolygonF([QPointF(left + width * a, top + height * b) for a, b in hills]))
        painter.restore()

    if size < 32:
        card(64, 42, 40, 34, -12, orange, white)
        for x in (38, 64, 90):
            painter.setBrush(white)
            painter.drawRoundedRect(QRectF(x - 10.5, 72, 21, 28), 4, 4)
    else:
        card(43, 43, 32, 27, -16, QColor(255, 255, 255, 150), QColor("#3f3f46"))
        card(76, 39, 34, 29, 11, orange, white)
        for x in (37, 64, 91):
            card(x, 84, 23, 28, 0, white, orange)
    painter.end()
    return image


def app_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 20, 24, 32, 40, 48, 64, 128, 256):
        icon.addPixmap(QPixmap.fromImage(render_icon(size)))
    return icon


# ---------------------------------------------------------------- theme

_appearance: Appearance | None = None


def _write_style_images(folder: Path, t: Theme) -> dict[str, str]:
    """Write the few images the stylesheet needs; Qt style sheets can only draw images from files."""

    def canvas(size: int) -> tuple[QImage, QPainter]:
        image = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(Qt.GlobalColor.transparent)
        painter = QPainter(image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        return image, painter

    def stroke(color: str, width: float, points: list[tuple[float, float]], scale: int) -> QImage:
        image, painter = canvas(12 * scale)
        pen = QPen(QColor(color), width * scale)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        painter.drawPolyline(QPolygonF([QPointF(x * scale, y * scale) for x, y in points]))
        painter.end()
        return image

    chevron = [(2.5, 4.5), (6.0, 8.0), (9.5, 4.5)]
    tick = [(2.5, 6.5), (5.0, 9.0), (9.5, 3.5)]
    back = [(7.5, 2.5), (4.0, 6.0), (7.5, 9.5)]
    forward = [(4.5, 2.5), (8.0, 6.0), (4.5, 9.5)]
    recipes = {
        "arrow": (t.muted, 1.6, chevron),
        "arrow_disabled": (t.disabled, 1.6, chevron),
        "check": ("#ffffff", 1.9, tick),
        "back": (t.text, 1.6, back),
        "forward": (t.text, 1.6, forward),
    }
    paths = {}
    for name, (color, width, points) in recipes.items():
        stroke(color, width, points, 1).save(str(folder / f"{name}.png"))
        stroke(color, width, points, 2).save(str(folder / f"{name}@2x.png"))  # picked up on high-DPI screens
        paths[name] = (folder / f"{name}.png").as_posix()
    return paths


def build_palette(t: Theme) -> QPalette:
    palette = QPalette()
    roles = {
        QPalette.ColorRole.Window: t.bg,
        QPalette.ColorRole.WindowText: t.text,
        QPalette.ColorRole.Base: t.raised,
        QPalette.ColorRole.AlternateBase: t.panel,
        QPalette.ColorRole.ToolTipBase: t.popup,
        QPalette.ColorRole.ToolTipText: t.text,
        QPalette.ColorRole.Text: t.text,
        QPalette.ColorRole.Button: t.raised,
        QPalette.ColorRole.ButtonText: t.text,
        QPalette.ColorRole.Highlight: t.accent,
        QPalette.ColorRole.HighlightedText: "#ffffff",
        QPalette.ColorRole.PlaceholderText: t.muted,
        QPalette.ColorRole.Link: t.link,
        QPalette.ColorRole.Accent: t.accent,
    }
    for role, color in roles.items():
        palette.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        palette.setColor(QPalette.ColorGroup.Disabled, role, QColor(t.disabled))
    return palette


class Appearance(QObject):
    """Light or dark, as chosen: see THEME_SCHEMES. "System" switches as soon as the system does.

    When the system doesn't say, as on some Linux desktops, "System" is dark.
    """

    changed = Signal()  # after a switch: for text that carries its colors, such as links

    def __init__(self, app: QApplication) -> None:
        super().__init__(app)
        self._app = app
        self._images_dir = QTemporaryDir()  # must outlive the style sheets that point into it
        self._images: dict[str, dict[str, str]] = {}
        self._applied: Theme | None = None
        self.choice = "system"
        hints = app.styleHints()
        self._scheme = hints.colorScheme()  # what Qt reports: the system's, or the one choose() asked it for
        hints.colorSchemeChanged.connect(self._scheme_changed)
        self._apply()

    def choose(self, choice: str) -> None:
        """Use one of THEME_SCHEMES, by its value."""
        self.choice = choice
        # Ask Qt too, where it can (as on Windows), so that the title bar matches. Asking it for
        # Unknown, for "System", brings back the system's own: colorSchemeChanged reports it.
        self._app.styleHints().setColorScheme(THEME_SCHEMES[choice])
        self._apply()

    def _scheme_changed(self, scheme: Qt.ColorScheme) -> None:
        self._scheme = scheme
        self._apply()

    def _apply(self) -> None:
        global _theme
        scheme = self._scheme if self.choice == "system" else THEME_SCHEMES[self.choice]
        new = LIGHT if scheme == Qt.ColorScheme.Light else DARK
        if new is self._applied:
            return
        if new.name not in self._images:
            folder = Path(self._images_dir.path()) / new.name
            folder.mkdir(exist_ok=True)
            self._images[new.name] = _write_style_images(folder, new)
        _theme = self._applied = new
        self._app.setPalette(build_palette(new))
        self._app.setStyleSheet(stylesheet(new, self._images[new.name]))
        self.changed.emit()


def apply_theme(app: QApplication) -> Appearance:
    global _appearance
    app.setStyle("Fusion")
    if sys.platform == "win32":
        app.setFont(QFont("Segoe UI", 10))
    if _appearance is None:
        _appearance = Appearance(app)
    return _appearance


def on_theme_change(slot) -> None:
    """Call slot after every switch between dark and light."""
    if _appearance is not None:
        _appearance.changed.connect(slot)


def choose_theme(choice: str) -> None:
    """Use one of THEME_SCHEMES, by its value."""
    if _appearance is not None:
        _appearance.choose(choice)


def tint(color: str, alpha: float) -> str:
    c = QColor(color)
    return f"rgba({c.red()}, {c.green()}, {c.blue()}, {alpha})"


def stylesheet(t: Theme, images: dict[str, str]) -> str:
    return f"""
QMainWindow, QWidget#central {{ background: {t.bg}; }}
QFrame#card {{ background: {t.panel}; border: 1px solid {t.border}; border-radius: 12px; }}
QFrame#card[active="true"] {{ border: 1px solid {t.accent}; }}
QLabel {{ background: transparent; }}
QScrollArea#settingsScroll, QScrollArea#settingsScroll > QWidget, QWidget#settingsBody {{ background: transparent; }}
QLabel#cardTitle {{ font-size: 13pt; font-weight: 600; }}
QLabel#sectionTitle {{ font-size: 11pt; font-weight: 600; padding-top: 6px; }}
QLabel#sectionTitle:disabled {{ color: {t.disabled}; }}
QLabel#fieldLabel {{ color: {t.muted}; font-weight: 600; }}
QLabel#fieldLabel:disabled, QLabel#hint:disabled {{ color: {t.disabled}; }}
QLabel#hint, QLabel#count {{ color: {t.muted}; font-size: 9pt; }}
QLabel#hint[error="true"] {{ color: {t.danger}; }}
QLabel#valueLabel {{ color: {t.accent}; font-weight: 600; }}
QLabel#valueLabel:disabled {{ color: {t.disabled}; }}
QLabel#statusTitle {{ font-size: 11pt; font-weight: 600; }}
QLabel#archiveName {{ font-size: 14pt; font-weight: 700; }}
QLabel#dropTitle {{ font-size: 16pt; font-weight: 600; }}
QLabel#aboutTitle {{ font-size: 18pt; font-weight: 700; }}
QTextBrowser {{ background: {t.panel}; border: 1px solid {t.border}; border-radius: 8px; padding: 6px 8px; }}

QPushButton {{
    background: {t.raised}; border: 1px solid {t.border}; border-radius: 7px; padding: 6px 14px;
}}
QPushButton:hover {{ background: {t.raised_hover}; border-color: {t.border_hover}; }}
QPushButton:pressed {{ background: {t.raised_pressed}; }}
QPushButton:checked {{ background: {tint(t.accent, 0.18)}; border-color: {t.accent}; }}
QPushButton:disabled {{ color: {t.disabled}; background: {t.disabled_bg}; border-color: {t.disabled_border}; }}
QPushButton#primary {{
    background: {t.accent}; border: none; color: white; font-size: 11pt; font-weight: 600;
    padding: 10px 30px; border-radius: 9px;
}}
QPushButton#primary:hover {{ background: {t.accent_hover}; }}
QPushButton#primary[running="true"] {{ background: {t.stop}; }}
QPushButton#primary[running="true"]:hover {{ background: {t.stop_hover}; }}
QPushButton#primary:disabled {{ background: {t.primary_disabled}; color: {t.primary_disabled_text}; }}
QPushButton#place {{ text-align: left; padding: 5px 8px; font-weight: 600; }}
QPushButton#placeAway {{ padding: 5px 8px; border-color: transparent; background: transparent; color: {t.muted}; }}
QPushButton#placeAway:hover {{ color: {t.text}; background: {t.raised_hover}; }}
QPushButton#kind {{ padding: 3px 11px; font-size: 9pt; font-weight: 600; color: {t.muted}; }}
QPushButton#kind:checked {{ color: {t.text}; }}
QPushButton#nameChip {{
    background: {tint(t.accent, 0.08)}; border: 1px solid {tint(t.accent, 0.30)}; border-radius: 11px; padding: 2px 10px; font-size: 9pt;
}}
QPushButton#nameChip:hover, QPushButton#nameChip:focus {{ background: {tint(t.accent, 0.18)}; border-color: {t.accent}; }}
QPushButton#link {{ background: transparent; border: none; color: {t.link}; font-size: 9pt; padding: 1px 2px; }}
QPushButton#link:hover, QPushButton#link:focus {{ text-decoration: underline; }}
QPushButton#updateNotice {{
    background: {tint(t.accent, 0.14)}; border: 1px solid {tint(t.accent, 0.45)}; border-radius: 10px;
    color: {t.accent_hover}; font-size: 9pt; font-weight: 600; padding: 1px 12px;
}}
QPushButton#updateNotice:hover {{ background: {tint(t.accent, 0.26)}; border-color: {t.accent}; }}
QPushButton#footerButton {{
    background: transparent; border: none; color: {t.muted}; font-size: 9pt; padding: 1px 18px 1px 4px;
}}
QPushButton#footerButton:hover, QPushButton#footerButton:open {{ color: {t.text}; }}
QPushButton#footerButton::menu-indicator {{
    image: url({images["arrow"]}); subcontrol-origin: padding; subcontrol-position: center right;
    width: 12px; height: 12px;
}}

QComboBox, QLineEdit {{
    background: {t.raised}; border: 1px solid {t.border}; border-radius: 7px; padding: 6px 10px;
}}
QComboBox:hover, QLineEdit:hover {{ border-color: {t.border_hover}; }}
QComboBox:focus, QLineEdit:focus {{ border-color: {t.accent}; }}
QComboBox:disabled, QLineEdit:disabled {{ color: {t.disabled}; background: {t.disabled_bg}; border-color: {t.disabled_border}; }}
QComboBox QLineEdit {{ background: transparent; border: none; border-radius: 0; padding: 0; }}
QComboBox QAbstractItemView {{
    background: {t.popup}; border: 1px solid {t.border}; padding: 4px; outline: 0;
    selection-background-color: {t.accent}; selection-color: white;
}}
QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; width: 28px; border: none; }}
QComboBox::down-arrow {{ image: url({images["arrow"]}); width: 12px; height: 12px; }}
QComboBox::down-arrow:disabled {{ image: url({images["arrow_disabled"]}); }}

QTableView {{
    background: transparent; border: none; outline: 0;
    selection-background-color: {tint(t.accent, 0.20)}; selection-color: {t.text};
}}
QTableView::item {{ padding: 0 8px; border-bottom: 1px solid {t.row_line}; }}
QHeaderView::section {{
    background: transparent; color: {t.muted}; border: none; border-bottom: 1px solid {t.border};
    padding: 6px 8px; font-weight: 600;
}}
QTableCornerButton::section {{ background: transparent; border: none; }}

QProgressBar {{ background: {t.track}; border: none; border-radius: 4px; }}
QProgressBar::chunk {{ background: {t.accent}; border-radius: 4px; }}

QSlider::groove:horizontal {{ height: 6px; background: {t.track}; border-radius: 3px; }}
QSlider::sub-page:horizontal {{ background: {t.accent}; border-radius: 3px; }}
QSlider::sub-page:horizontal:disabled {{ background: {t.disabled}; }}
QSlider::handle:horizontal {{
    background: white; border: 1px solid {t.slider_handle_border}; width: 14px; height: 14px; margin: -5px 0;
    border-radius: 8px;
}}
QSlider::handle:horizontal:disabled {{ background: {t.disabled}; border-color: {t.disabled}; }}

QCheckBox, QRadioButton {{ spacing: 9px; background: transparent; }}
QCheckBox:disabled, QRadioButton:disabled {{ color: {t.disabled}; }}
QCheckBox::indicator, QRadioButton::indicator {{
    width: 16px; height: 16px; border: 1px solid {t.box_border}; background: {t.raised};
}}
QCheckBox::indicator {{ border-radius: 4px; }}
QRadioButton::indicator {{ border-radius: 9px; }}
QCheckBox::indicator:hover, QRadioButton::indicator:hover {{ border-color: {t.accent}; }}
QCheckBox::indicator:checked {{ background: {t.accent}; border-color: {t.accent}; image: url({images["check"]}); }}
QRadioButton::indicator:checked {{
    border-color: {t.accent};
    background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
                                stop:0 white, stop:0.36 white, stop:0.46 {t.accent}, stop:1 {t.accent});
}}
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {{
    border-color: {t.box_disabled_border}; background: {t.disabled_bg};
}}
QCheckBox::indicator:checked:disabled {{ background: {t.disabled}; border-color: {t.disabled}; }}
QRadioButton::indicator:checked:disabled {{
    border-color: {t.disabled};
    background: qradialgradient(cx:0.5, cy:0.5, radius:0.5, fx:0.5, fy:0.5,
                                stop:0 {t.box_disabled_dot}, stop:0.36 {t.box_disabled_dot},
                                stop:0.46 {t.disabled}, stop:1 {t.disabled});
}}

QFrame#dropZone {{ border: 2px dashed {t.drop_border}; border-radius: 12px; background: {t.drop_bg}; }}
QFrame#dropZone[active="true"] {{ border-color: {t.accent}; background: {t.drop_active_bg}; }}

QMenu {{ background: {t.popup}; border: 1px solid {t.border}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px 6px 14px; border-radius: 5px; }}
QMenu::item:selected {{ background: {t.accent}; color: white; }}
QMenu::item:disabled {{ color: {t.disabled}; }}
QMenu::separator {{ height: 1px; background: {t.border}; margin: 4px 6px; }}
QToolTip {{ background: {t.popup}; color: {t.text}; border: 1px solid {t.border}; padding: 6px; }}

QListWidget, QListView, QTreeWidget {{
    background: transparent; border: none; outline: 0;
    selection-background-color: {tint(t.accent, 0.20)}; selection-color: {t.text};
}}
QListWidget::item {{ border-radius: 8px; padding: 6px; }}
QListWidget::item:hover, QTreeWidget::item:hover {{ background: {tint(t.accent, 0.08)}; }}
QListWidget::item:selected, QTreeWidget::item:selected {{ background: {tint(t.accent, 0.20)}; color: {t.text}; }}
QTreeWidget::item {{ padding: 5px 4px; }}
QTreeWidget::indicator, QTableView::indicator {{
    width: 15px; height: 15px; border: 1px solid {t.box_border}; border-radius: 4px; background: {t.raised};
}}
QTreeWidget::indicator:checked {{ background: {t.accent}; border-color: {t.accent}; image: url({images["check"]}); }}
QTreeWidget::indicator:disabled {{ border-color: {t.box_disabled_border}; background: {t.disabled_bg}; }}
QDateEdit, QTimeEdit, QDateTimeEdit {{
    background: {t.raised}; border: 1px solid {t.border}; border-radius: 7px; padding: 5px 8px;
}}
QDateEdit:focus, QDateTimeEdit:focus {{ border-color: {t.accent}; }}
QDateEdit:disabled, QDateTimeEdit:disabled {{ color: {t.disabled}; background: {t.disabled_bg}; }}
QDateEdit::drop-down, QDateTimeEdit::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; width: 26px; border: none; }}
QDateEdit::down-arrow, QDateTimeEdit::down-arrow {{ image: url({images["arrow"]}); width: 12px; height: 12px; }}
QCalendarWidget {{ background: {t.popup}; border: 1px solid {t.border_hover}; }}
QCalendarWidget QWidget {{ alternate-background-color: {t.popup}; }}
QCalendarWidget QAbstractItemView {{ background: {t.popup}; }}
QCalendarWidget QAbstractItemView::item {{ padding: 0; border: none; }}
QCalendarWidget QWidget#qt_calendar_navigationbar {{ background: {t.popup}; }}
QCalendarWidget QToolButton {{
    background: transparent; border: none; border-radius: 6px; margin: 4px 1px; padding: 4px 8px; color: {t.text}; font-weight: 600;
}}
QCalendarWidget QToolButton:hover {{ background: {t.raised_hover}; }}
QCalendarWidget QToolButton#qt_calendar_monthbutton {{ padding-right: 20px; }}
QCalendarWidget QToolButton::menu-indicator {{
    image: url({images["arrow"]}); subcontrol-origin: padding; subcontrol-position: center right; right: 5px; width: 12px; height: 12px;
}}
QCalendarWidget QToolButton#qt_calendar_prevmonth {{ qproperty-icon: url({images["back"]}); }}
QCalendarWidget QToolButton#qt_calendar_nextmonth {{ qproperty-icon: url({images["forward"]}); }}
QLabel#calendarNote {{ color: {t.muted}; font-size: 9pt; padding: 6px 10px 8px 10px; }}
QPushButton#tab {{
    background: transparent; border: none; border-bottom: 2px solid transparent; border-radius: 0;
    padding: 8px 14px; color: {t.muted}; font-size: 11pt; font-weight: 600;
}}
QPushButton#tab:hover {{ color: {t.text}; }}
QPushButton#tab:checked {{ color: {t.text}; border-bottom: 2px solid {t.accent}; }}
QLabel#warning {{ color: {t.warning}; font-size: 9pt; }}
QFrame#result {{ background: {t.raised}; border: 1px solid {t.border}; border-radius: 7px; }}
QLabel#resultFolder {{ font-weight: 600; }}
QLabel#tag {{ border-radius: 6px; padding: 1px 7px; font-size: 8pt; font-weight: 600; color: {t.muted}; background: {tint(t.muted, 0.14)}; }}
QLabel#tag[kind="new"] {{ color: {t.success}; background: {tint(t.success, 0.14)}; }}
QLabel#tag[kind="add"] {{ color: {t.text}; background: {tint(t.muted, 0.22)}; }}
QLabel#tag[kind="rename"] {{ color: {t.warning}; background: {tint(t.warning, 0.16)}; }}
QSplitter::handle {{ background: transparent; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t.scroll_handle}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {t.scroll_handle_hover}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {t.scroll_handle}; border-radius: 4px; min-width: 30px; }}
QScrollBar::handle:horizontal:hover {{ background: {t.scroll_handle_hover}; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: none; }}
"""
