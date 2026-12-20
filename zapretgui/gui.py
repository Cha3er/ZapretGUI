"""ZapretGUI — Windows 11 style (Qt6 / PySide6) front-end for Zapret service.bat."""
from __future__ import annotations

import os
import queue
import threading
from string import Template

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPropertyAnimation,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QFontDatabase,
    QIcon,
    QPainter,
    QPixmap,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QButtonGroup,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStatusBar,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from . import winutil
from .strategy_args import (
    YOUTUBE_WS_MODES,
    extract_winws_args,
    game_filter_status_text,
    list_strategies,
    read_game_filter,
    read_youtube_ws,
    validate_port_range,
    write_game_filter,
    write_youtube_ws,
    youtube_ws_status_text,
)
from .tester import run_combined_test
from .zapret import (
    apply_hosts_update,
    backup_lists,
    check_for_updates,
    check_updates_enabled,
    clear_discord_cache,
    find_zapret,
    fix_conflicts,
    install_service,
    ipset_count,
    ipset_set_mode,
    ipset_status,
    is_zapret_dir,
    list_fakes,
    remove_services,
    replace_active_fake,
    restart_service,
    run_diagnostics,
    service_status,
    set_check_updates,
    tcp_enable,
    tcp_timestamps_enabled,
    update_hosts_check,
    update_ipset_list,
)
from .updater import (
    bundled_zapret_dir,
    check_app_update,
    install_bundled_zapret,
    prepare_app_update,
)
from .version import APP_TITLE, APP_VERSION

# APP_TITLE lives in version.py; keep the local name for existing code.

# --------------------------------------------------------------------------- #
# Theme
# --------------------------------------------------------------------------- #
LIGHT = {
    "bg_window": "#F3F3F3",
    "bg_content": "#F9F9F9",
    "bg_card": "#FFFFFF",
    "border": "#E4E4E4",
    "border_strong": "#D6D6D6",
    "text": "#1B1B1B",
    "text_secondary": "#5C5C5C",
    "text_tertiary": "#8A8A8A",
    "text_disabled": "#A6A6A6",
    "hover": "#EAEAEA",
    "btn_bg": "#FFFFFF",
    "btn_hover": "#F7F7F7",
    "btn_pressed": "#EFEFEF",
    "btn_disabled": "#F5F5F5",
    "nav_bg": "#F3F3F3",
    "nav_selected": "#FFFFFF",
    "accent_bg": "#0067C0",
    "accent_hover": "#1A7BD1",
    "accent_pressed": "#00559E",
    "accent_text": "#0067C0",
    "accent_soft": "#E8F2FC",
    "success": "#0F7B0F",
    "success_soft": "#E7F4E7",
    "warning": "#9D5D00",
    "warning_soft": "#FDF3E0",
    "danger": "#C42B1C",
    "danger_soft": "#FDE7E9",
    "input_bg": "#FFFFFF",
    "table_alt": "#FAFAFA",
    "scroll": "#C9C9C9",
    "track": "#D9D9D9",
    "track_disabled": "#E6E6E6",
    "dot_ok": "#0F7B0F",
    "dot_warn": "#9D5D00",
    "dot_err": "#C42B1C",
    "dot_idle": "#9A9A9A",
}

DARK = {
    "bg_window": "#1C1C1C",
    "bg_content": "#202020",
    "bg_card": "#2B2B2B",
    "border": "#383838",
    "border_strong": "#464646",
    "text": "#FFFFFF",
    "text_secondary": "#C9C9C9",
    "text_tertiary": "#9E9E9E",
    "text_disabled": "#6E6E6E",
    "hover": "#333333",
    "btn_bg": "#2D2D2D",
    "btn_hover": "#383838",
    "btn_pressed": "#303030",
    "btn_disabled": "#2A2A2A",
    "nav_bg": "#272727",
    "nav_selected": "#343434",
    "accent_bg": "#0F6CBD",
    "accent_hover": "#1A7FD4",
    "accent_pressed": "#0C5A9E",
    "accent_text": "#6CC7FF",
    "accent_soft": "#1B3A52",
    "success": "#6CCB5F",
    "success_soft": "#1E3A1E",
    "warning": "#FCE100",
    "warning_soft": "#3D3212",
    "danger": "#FF99A4",
    "danger_soft": "#442726",
    "input_bg": "#2D2D2D",
    "table_alt": "#2F2F2F",
    "scroll": "#5A5A5A",
    "track": "#4A4A4A",
    "track_disabled": "#3A3A3A",
    "dot_ok": "#6CCB5F",
    "dot_warn": "#FCE100",
    "dot_err": "#FF99A4",
    "dot_idle": "#8A8A8A",
}

CURRENT = dict(LIGHT)


def _system_is_dark() -> bool:
    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        )
        value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
        return int(value) == 0
    except Exception:
        return False


DARK_MODE = _system_is_dark()


QSS_TEMPLATE = Template(
    """
* {
    font-family: "Segoe UI Variable Text", "Segoe UI", sans-serif;
    font-size: 10pt;
}
QWidget { color: $text; }
QMainWindow, #root { background: $bg_window; }
#sidebar { background: $nav_bg; border-right: 1px solid $border; }
#content { background: $bg_content; }
QScrollArea#pageScroll { border: none; background: transparent; }
QScrollArea#pageScroll > QWidget > QWidget { background: transparent; }

QLabel { background: transparent; }
QLabel[role="h1"] { font-size: 21pt; font-weight: 600; }
QLabel[role="h2"] { font-size: 11.5pt; font-weight: 600; }
QLabel[role="sub"] { color: $text_secondary; font-size: 9.5pt; }
QLabel[role="caption"] { color: $text_tertiary; font-size: 9pt; }
QLabel[role="value"] { font-size: 10.5pt; font-weight: 600; }
QLabel[role="hero"] { font-size: 19pt; font-weight: 600; }
QLabel[role="brand"] { font-size: 12pt; font-weight: 600; }
QLabel[role="badge"] {
    border-radius: 9px; padding: 2px 9px;
    color: $text_secondary; background: $hover;
}
QLabel[role="badge"][state="ok"] { color: $success; background: $success_soft; }
QLabel[role="badge"][state="warn"] { color: $warning; background: $warning_soft; }
QLabel[role="badge"][state="err"] { color: $danger; background: $danger_soft; }

QFrame[role="card"], QFrame[role="tile"], QFrame[role="toolbar"] {
    background: $bg_card;
    border: 1px solid $border;
    border-radius: 8px;
}
QFrame[role="hline"] { background: $border; border: none; min-height: 1px; max-height: 1px; }
QFrame[role="vline"] { background: $border; border: none; min-width: 1px; max-width: 1px; }

QPushButton {
    background: $btn_bg;
    border: 1px solid $border_strong;
    border-radius: 5px;
    padding: 6px 14px;
    min-height: 20px;
    color: $text;
}
QPushButton:hover { background: $btn_hover; }
QPushButton:pressed { background: $btn_pressed; }
QPushButton:focus { border-color: $accent_bg; }
QPushButton:disabled { color: $text_disabled; background: $btn_disabled; border-color: $border; }

QPushButton[role="primary"] {
    background: $accent_bg; border-color: $accent_bg;
    color: #FFFFFF; font-weight: 600;
}
QPushButton[role="primary"]:hover { background: $accent_hover; border-color: $accent_hover; }
QPushButton[role="primary"]:pressed { background: $accent_pressed; border-color: $accent_pressed; }
QPushButton[role="primary"]:disabled {
    background: $btn_disabled; border-color: $border; color: $text_disabled;
}
QPushButton[role="danger"] { color: $danger; border-color: $border_strong; }
QPushButton[role="danger"]:hover { background: $danger_soft; border-color: $danger; }
QPushButton[role="ghost"] {
    background: transparent; border-color: transparent;
    color: $text_secondary; text-align: left;
}
QPushButton[role="ghost"]:hover { background: $hover; color: $text; }
QPushButton[role="ghost"]:pressed { background: $btn_pressed; }

QPushButton[role="nav"] {
    background: transparent;
    border: 0 solid transparent;
    border-left: 3px solid transparent;
    border-radius: 6px;
    text-align: left;
    padding: 8px 12px;
    min-height: 22px;
    color: $text;
    font-weight: 400;
}
QPushButton[role="nav"]:hover { background: $hover; }
QPushButton[role="nav"]:checked {
    background: $nav_selected;
    border-left-color: $accent_bg;
    font-weight: 600;
}

QPushButton[role="segment"] {
    background: transparent;
    border: 1px solid $border_strong;
    border-radius: 0;
    padding: 6px 12px;
    color: $text_secondary;
}
QPushButton[role="segment"][seg="first"] {
    border-top-left-radius: 5px; border-bottom-left-radius: 5px;
}
QPushButton[role="segment"][seg="last"] {
    border-top-right-radius: 5px; border-bottom-right-radius: 5px;
}
QPushButton[role="segment"][seg="middle"],
QPushButton[role="segment"][seg="last"] { border-left: none; }
QPushButton[role="segment"]:hover { background: $hover; }
QPushButton[role="segment"]:checked {
    background: $accent_soft;
    color: $accent_text;
    border: 1px solid $accent_bg;
    font-weight: 600;
}

QLineEdit {
    background: $input_bg;
    border: 1px solid $border_strong;
    border-radius: 5px;
    padding: 6px 9px;
    selection-background-color: $accent_bg;
    selection-color: #FFFFFF;
}
QLineEdit:focus { border-color: $accent_bg; }
QLineEdit:disabled { color: $text_disabled; background: $btn_disabled; }

QListWidget {
    background: $input_bg;
    border: 1px solid $border;
    border-radius: 6px;
    padding: 4px;
}
QListWidget::item { padding: 6px 8px; border-radius: 4px; color: $text; }
QListWidget::item:hover { background: $hover; }
QListWidget::item:selected { background: $accent_soft; color: $text; }

QTableWidget {
    background: $bg_card;
    border: 1px solid $border;
    border-radius: 8px;
    gridline-color: transparent;
    alternate-background-color: $table_alt;
    selection-background-color: $accent_soft;
    selection-color: $text;
}
QTableWidget::item { padding: 4px 8px; border: none; }
QTableWidget::item:selected { background: $accent_soft; color: $text; }
QHeaderView::section {
    background: $bg_card;
    color: $text_secondary;
    border: none;
    border-bottom: 1px solid $border;
    padding: 7px 8px;
    font-weight: 600;
}
QTableCornerButton::section { background: $bg_card; border: none; }

QPlainTextEdit, QTextBrowser {
    background: $input_bg;
    border: 1px solid $border;
    border-radius: 6px;
    padding: 6px;
    selection-background-color: $accent_bg;
    selection-color: #FFFFFF;
}

QProgressBar {
    background: $track;
    border: none;
    border-radius: 4px;
    min-height: 8px;
    max-height: 8px;
}
QProgressBar::chunk { background: $accent_bg; border-radius: 4px; }

QScrollBar:vertical { background: transparent; width: 10px; margin: 2px 2px 2px 0; }
QScrollBar::handle:vertical { background: $scroll; min-height: 28px; border-radius: 4px; }
QScrollBar::handle:vertical:hover { background: $text_tertiary; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 0 2px 2px 2px; }
QScrollBar::handle:horizontal { background: $scroll; min-width: 28px; border-radius: 4px; }
QScrollBar::handle:horizontal:hover { background: $text_tertiary; }
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal { width: 0; }
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal { background: transparent; }

QStatusBar { background: $bg_window; border-top: 1px solid $border; color: $text_secondary; }
QStatusBar::item { border: none; }

QToolTip { background: #2B2B2B; color: #FFFFFF; border: none; padding: 6px 8px; }
"""
)


def build_qss(theme: dict) -> str:
    return QSS_TEMPLATE.substitute(theme)


def apply_theme(app: QApplication, dark: bool | None = None) -> None:
    global DARK_MODE, CURRENT
    if dark is None:
        dark = DARK_MODE
    DARK_MODE = bool(dark)
    CURRENT = dict(DARK if DARK_MODE else LIGHT)
    app.setStyleSheet(build_qss(CURRENT))


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #
_ICON_FAMILY: str | None = None


def _icon_family() -> str:
    global _ICON_FAMILY
    if _ICON_FAMILY is None:
        try:
            families = set(QFontDatabase.families())
        except Exception:
            families = set()
        _ICON_FAMILY = next(
            (f for f in ("Segoe Fluent Icons", "Segoe MDL2 Assets") if f in families), ""
        )
    return _ICON_FAMILY


def _glyph_pixmap(glyph: str, color: str, size: int = 16) -> QPixmap:
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(2.0)
    family = _icon_family()
    if family and glyph:
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = QFont(family)
        f.setPixelSize(size)
        p.setFont(f)
        p.setPen(QColor(color))
        p.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter, glyph)
        p.end()
    return pm


def _glyph_icon(glyph: str, color: str, size: int = 16) -> QIcon:
    icon = QIcon()
    icon.addPixmap(_glyph_pixmap(glyph, color, size))
    return icon


def _mono_font(size: int = 9) -> QFont:
    try:
        families = set(QFontDatabase.families())
    except Exception:
        families = set()
    for name in ("Cascadia Mono", "Consolas", "Courier New"):
        if name in families:
            return QFont(name, size)
    return QFont("monospace", size)


GLYPH_HOME = "\uE80F"
GLYPH_SERVICE = "\uE90F"
GLYPH_PLAY = "\uE768"
GLYPH_SETTINGS = "\uE713"
GLYPH_DOWNLOAD = "\uE896"
GLYPH_DIAG = "\uE9D9"
GLYPH_PAGE = "\uE7C3"
GLYPH_TIP = "\uE82F"
GLYPH_REFRESH = "\uE72C"
GLYPH_FOLDER = "\uE8B7"
GLYPH_CHECK = "\uE73E"
GLYPH_DELETE = "\uE74D"
GLYPH_THEME = "\uE706"
GLYPH_OPEN = "\uE8E5"

ICON_MUTED = "#8A8A8A"
ICON_RED = "#D9534F"


def _app_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#0067C0"))
    p.drawRoundedRect(QRectF(2, 2, 60, 60), 14, 14)
    f = QFont("Segoe UI")
    f.setPixelSize(32)
    f.setBold(True)
    p.setFont(f)
    p.setPen(QColor("#FFFFFF"))
    p.drawText(QRectF(2, 1, 60, 60), Qt.AlignmentFlag.AlignCenter, "Z")
    p.end()
    return QIcon(pm)


class Dot(QWidget):
    """Small coloured status dot painted with the active theme."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._state = "idle"
        self.setFixedSize(12, 12)

    def set_state(self, state: str) -> None:
        self._state = state if state in ("ok", "warn", "err", "idle") else "idle"
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 (Qt naming)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(CURRENT.get("dot_" + self._state, CURRENT["dot_idle"])))
        p.drawEllipse(QRectF(1, 1, 10, 10))
        p.end()


class Badge(QLabel):
    """Pill label whose colour depends on the leading glyph."""

    def __init__(self, text: str = "", parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setProperty("role", "badge")
        self.setVisible(bool(text))

    def setText(self, text: str) -> None:  # noqa: N802
        super().setText(text)
        if text.startswith("▲"):
            state = "warn"
        elif text.startswith("●"):
            state = "ok"
        elif text.startswith("○"):
            state = "err"
        else:
            state = ""
        self.setProperty("state", state)
        self.setVisible(bool(text))
        self.style().unpolish(self)
        self.style().polish(self)


class ToggleSwitch(QAbstractButton):
    """iOS/Windows-11 style toggle switch."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(42, 22)
        self._offset = 0.0
        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.toggled.connect(self._animate)

    def get_offset(self) -> float:
        return self._offset

    def set_offset(self, value: float) -> None:
        self._offset = float(value)
        self.update()

    offset = Property(float, get_offset, set_offset)

    def _animate(self, checked: bool) -> None:
        target = 1.0 if checked else 0.0
        self._anim.stop()
        if not self.isVisible():
            self.set_offset(target)
            return
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(target)
        self._anim.start()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(42, 22)

    def paintEvent(self, event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        if not self.isEnabled():
            track = QColor(CURRENT["track_disabled"])
        elif self.isChecked():
            track = QColor(CURRENT["accent_bg"])
        else:
            track = QColor(CURRENT["track"])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(0, 0, w, h), h / 2, h / 2)
        d = h - 6
        x = 3 + self._offset * (w - d - 6)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(x, 3, d, d))
        p.end()


class NavBar(QWidget):
    """Vertical navigation with Fluent-style selection."""

    currentRowChanged = Signal(int)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(2)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._items: list[tuple[QPushButton, str]] = []

    def addItem(self, text: str, glyph: str = "") -> None:  # noqa: N802
        button = QPushButton(text)
        button.setCheckable(True)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setProperty("role", "nav")
        button.setIconSize(QSize(18, 18))
        button.setMinimumHeight(40)
        button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        index = len(self._items)
        button.clicked.connect(lambda _=False, i=index: self.setCurrentRow(i))
        self._group.addButton(button, index)
        self._lay.addWidget(button)
        self._items.append((button, glyph))
        if index == 0:
            button.setChecked(True)
        self.refresh_icons()

    def count(self) -> int:
        return len(self._items)

    def currentRow(self) -> int:  # noqa: N802
        for i, (button, _) in enumerate(self._items):
            if button.isChecked():
                return i
        return -1

    def setCurrentRow(self, row: int) -> None:  # noqa: N802
        if 0 <= row < len(self._items):
            self._items[row][0].setChecked(True)
            self.currentRowChanged.emit(row)

    def refresh_icons(self) -> None:
        for button, glyph in self._items:
            if not glyph:
                continue
            icon = QIcon()
            icon.addPixmap(
                _glyph_pixmap(glyph, CURRENT["text_secondary"], 18),
                QIcon.Mode.Normal,
                QIcon.State.Off,
            )
            icon.addPixmap(
                _glyph_pixmap(glyph, CURRENT["accent_text"], 18),
                QIcon.Mode.Normal,
                QIcon.State.On,
            )
            icon.addPixmap(
                _glyph_pixmap(glyph, CURRENT["text"], 18),
                QIcon.Mode.Active,
                QIcon.State.Off,
            )
            icon.addPixmap(
                _glyph_pixmap(glyph, CURRENT["accent_text"], 18),
                QIcon.Mode.Active,
                QIcon.State.On,
            )
            button.setIcon(icon)


class SegmentedControl(QWidget):
    """Joined row of checkable buttons."""

    def __init__(self, options: list[str], parent: QWidget | None = None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: list[QPushButton] = []
        for i, text in enumerate(options):
            button = QPushButton(text)
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setProperty("role", "segment")
            if i == 0:
                button.setProperty("seg", "first")
            elif i == len(options) - 1:
                button.setProperty("seg", "last")
            else:
                button.setProperty("seg", "middle")
            button.setMinimumHeight(30)
            self.group.addButton(button, i)
            lay.addWidget(button)
            self.buttons.append(button)
        if self.buttons:
            self.buttons[0].setChecked(True)

    def currentIndex(self) -> int:  # noqa: N802
        for i, button in enumerate(self.buttons):
            if button.isChecked():
                return i
        return -1

    def setCurrentIndex(self, index: int) -> None:  # noqa: N802
        if 0 <= index < len(self.buttons):
            self.buttons[index].setChecked(True)


NAV_ITEMS = [
    ("Состояние", GLYPH_HOME),
    ("Сервис", GLYPH_SERVICE),
    ("Тесты", GLYPH_PLAY),
    ("Настройки", GLYPH_SETTINGS),
    ("Обновления", GLYPH_DOWNLOAD),
    ("Диагностика", GLYPH_DIAG),
    ("Логи", GLYPH_PAGE),
    ("Подсказки", GLYPH_TIP),
]

START_TYPE_TEXT = {
    "AUTO_START": "Автоматически",
    "DEMAND_START": "Вручную",
    "DISABLED": "Отключена",
    "SYSTEM_START": "При загрузке",
    "BOOT_START": "Загрузка",
}

SERVICE_STATE_TEXT = {
    "RUNNING": "Работает",
    "STOPPED": "Остановлена",
    "START_PENDING": "Запускается",
    "STOP_PENDING": "Останавливается",
    "PAUSED": "Приостановлена",
    "CONTINUE_PENDING": "Продолжается",
    "PAUSE_PENDING": "Приостанавливается",
    "UNKNOWN": "Неизвестно",
}

HELP_HTML = """
<h2>ZapretGUI</h2>
<p>Графическое приложение в стиле Windows&nbsp;11 для управления
<b>Zapret</b> (Flowseal zapret-discord-youtube, v2.0.0, движок
<code>winws2.exe</code> + Lua). Консоль не нужна.</p>

<h3>Сервис</h3>
<ul>
<li><b>Установить службу</b> — выбор стратегии, аргументы <code>winws2.exe</code>
извлекаются тем же кодом, что и в <code>service.bat</code> (включая
<code>--chdir</code>, <code>--lua-init</code> и YouTube WS).</li>
<li><b>Перезапустить</b>, <b>запустить без службы</b>, <b>остановить winws2</b>,
<b>удалить службы</b> (zapret, winws/winws2, WinDivert, конфликты).</li>
<li>Живой статус службы, драйверов и процесса <code>winws2.exe</code>.</li>
</ul>

<h3>Тесты «какая стратегия лучше» — как в service.bat, плюс YouTube</h3>
<ul>
<li>Режимы включаются переключателями: <b>Standard</b> (HTTP/TLS + ping, как
<b>[1]</b> в service) и <b>DPI checkers</b> (TCP 16–20 freeze, как <b>[2]</b>).
Можно оставить только один — поведение и победитель категории совпадают с service.</li>
<li><b>Победители категорий считаются по правилам service</b>: Standard — максимум
HTTP OK, при равенстве максимум Ping OK; DPI — максимум OK-проверок;
при полном равенстве выигрывает первая по порядку списка.</li>
<li>Дополнительно Standard включает <b>YouTube real-transfer</b> (реальное видео
~6&nbsp;МБ с <code>googlevideo</code>, страница watch ~1.5&nbsp;МБ, обложка, TLS до CDN).
Итоговый балл (колонка «Итог»): 30% standard + 35% DPI + 35% YouTube (успешные проверки
+ скорость видео от 800&nbsp;КБ/с и страницы от 400&nbsp;КБ/с, выше порога скорость не
влияет) минус штраф за ошибки. В режиме «только DPI» итог = доля OK-проверок.</li>
<li>Показываются <b>Итог</b>, а также <b>Standard (как в service)</b>,
<b>DPI (как в service)</b> и <b>YouTube</b>; если топ-2 расходятся меньше чем на 0.02
балла, выводится предупреждение «почти равны — проверьте YouTube вручную».</li>
<li><b>Переключиться на лучшую</b> или <b>Найти лучшую и переключиться</b>.
Если стратегия не поднялась за 5 с, выполняется один повторный запуск.</li>
<li>Для теста служба <code>zapret</code> временно удаляется (как в оригинале)
и восстанавливается; IPSet и <code>winws2</code> тоже восстанавливаются.</li>
</ul>

<h3>Настройки</h3>
<ul>
<li><b>Game Filter</b>: выкл / TCP+UDP / только TCP / только UDP + диапазоны портов.</li>
<li><b>YouTube WS</b>: выкл / ws-fake / ws-disorder / ws-disorder2 (Lua-обход
WebSocket googlevideo).</li>
<li><b>IPSet Filter</b>: <code>loaded</code> / <code>none</code> / <code>any</code> (с бэкапом).</li>
<li><b>Авто-проверка обновлений</b>, <b>TCP timestamps</b>, замена активных fakes
(<code>ACTIVE_DISCORD_UDP.bin</code>, <code>ACTIVE_GAME_UDP.bin</code>).</li>
</ul>

<h3>Zapret и обновления</h3>
<ul>
<li><b>Zapret скачивается автоматически</b> с официальных релизов Flowseal в папку
программы <code>zapret&#92;</code> (zip распаковывается сам, путь указывать не нужно).</li>
<li><b>Обновление самого ZapretGUI</b>: при запуске приложение проверяет GitHub-релизы,
уведомляет о новой версии и по кнопке скачивает обновление, закрывается, заменяет файлы
(папку <code>zapret&#92;</code> не трогает) и перезапускается.</li>
<li>Обновление списка IPSet, проверка и применение <code>hosts</code> с бэкапом.</li>
<li>Проверка версии Zapret по GitHub: индикатор «▲ Обновление», предложение скачать и
обновить Zapret в папку программы.</li>
<li>Диагностика окружения (BFE, прокси, TCP timestamps, Adguard, Killer, Intel, Check Point,
SmartByte, кириллица в пути, OneDrive, WinDivert, VPN, secure DNS, hosts, конфликты).</li>
</ul>

<p><i>Для служб, WinDivert, hosts и тестов нужны права администратора.
Приложение само перезапускается с повышением прав (UAC).</i></p>
"""


class ZapretGUI(QMainWindow):
    def __init__(self, zapret_dir: str | None = None):
        super().__init__()
        self.zapret_dir = zapret_dir or find_zapret() or ""
        self.q: queue.Queue = queue.Queue()
        self.cancel_event = threading.Event()
        self.busy = False
        self._bg_active = 0
        self._test_active = False
        self.last_best = None
        self._mono = _mono_font(9)
        self._explicit_zapret_dir = bool(zapret_dir and os.path.isdir(zapret_dir))
        self._app_update_info: dict | None = None
        self._app_update_prompted: str | None = None
        self._zapret_update_prompted: str | None = None
        self._bundled_install_started = False
        self._bundled_install_running = False
        self._zapret_update_version: str | None = None
        self._app_update_version: str | None = None

        self.setWindowTitle(APP_TITLE)
        self.setWindowIcon(_app_icon())
        self.resize(1240, 820)
        self.setMinimumSize(980, 640)

        self._build()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._drain_queue)
        self._timer.start(150)
        QTimer.singleShot(250, self.refresh_status)
        QTimer.singleShot(400, self._auto_check_updates)
        QTimer.singleShot(650, self._auto_check_app_update)
        QTimer.singleShot(900, self._auto_install_bundled)
        QTimer.singleShot(800, self._status_timer_start)

        self._log("ZapretGUI запущен. Zapret: " + (self.zapret_dir or "не найден"))
        self._log("Права администратора: " + ("есть" if winutil.is_admin() else "НЕТ"))
        self._update_admin_label()
        self._update_theme_button()
        self.reload_strategies()
        self.reload_fakes()

    # ------------------------------------------------------------------ #
    def _status_timer_start(self):
        self._status_timer = QTimer(self)
        self._status_timer.timeout.connect(self.refresh_status)
        self._status_timer.start(5000)

    # ------------------------------------------------------------------ #
    # layout helpers
    # ------------------------------------------------------------------ #
    def _card(self, margins=(14, 12, 14, 12), spacing: int = 10):
        frame = QFrame()
        frame.setProperty("role", "card")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(*margins)
        lay.setSpacing(spacing)
        return frame, lay

    def _tile(self, caption: str):
        frame = QFrame()
        frame.setProperty("role", "tile")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(2)
        cap = QLabel(caption)
        cap.setProperty("role", "caption")
        cap.setWordWrap(True)
        lay.addWidget(cap)
        value = QLabel("—")
        value.setProperty("role", "value")
        value.setWordWrap(True)
        value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lay.addWidget(value)
        return frame, value

    def _header(self, title: str, subtitle: str) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        t = QLabel(title)
        t.setProperty("role", "h1")
        lay.addWidget(t)
        s = QLabel(subtitle)
        s.setProperty("role", "sub")
        s.setWordWrap(True)
        lay.addWidget(s)
        return w

    def _hline(self) -> QFrame:
        line = QFrame()
        line.setProperty("role", "hline")
        return line

    def _vline(self) -> QFrame:
        line = QFrame()
        line.setProperty("role", "vline")
        return line

    def _stat_block(self, layout: QHBoxLayout, caption: str) -> QLabel:
        col = QVBoxLayout()
        col.setSpacing(2)
        cap = QLabel(caption)
        cap.setProperty("role", "caption")
        col.addWidget(cap)
        value = QLabel("—")
        value.setProperty("role", "value")
        value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        col.addWidget(value)
        layout.addLayout(col)
        return value

    def _scroll_page(self, inner: QWidget) -> QScrollArea:
        area = QScrollArea()
        area.setObjectName("pageScroll")
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setWidget(inner)
        return area

    # ------------------------------------------------------------------ #
    def _build(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # ---------------- sidebar ---------------- #
        sidebar = QWidget()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(252)
        side = QVBoxLayout(sidebar)
        side.setContentsMargins(12, 16, 12, 12)
        side.setSpacing(6)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        logo = QLabel("Z")
        logo.setFixedSize(34, 34)
        logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo.setStyleSheet(
            "background: #0067C0; color: #FFFFFF; border-radius: 9px;"
            "font-size: 16pt; font-weight: 700;"
        )
        brand_row.addWidget(logo)
        brand_col = QVBoxLayout()
        brand_col.setSpacing(0)
        brand = QLabel("ZapretGUI")
        brand.setProperty("role", "brand")
        brand_col.addWidget(brand)
        sub = QLabel("Windows 11 · Qt 6")
        sub.setProperty("role", "caption")
        brand_col.addWidget(sub)
        brand_row.addLayout(brand_col)
        brand_row.addStretch(1)
        side.addLayout(brand_row)
        side.addSpacing(10)

        self.nav = NavBar()
        for text, glyph in NAV_ITEMS:
            self.nav.addItem(text, glyph)
        self.nav.currentRowChanged.connect(self._on_nav)
        side.addWidget(self.nav)
        side.addStretch(1)

        side.addWidget(self._hline())
        side.addSpacing(4)
        self.theme_btn = QPushButton("Тёмная тема")
        self.theme_btn.setProperty("role", "ghost")
        self.theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.theme_btn.setIconSize(QSize(16, 16))
        self.theme_btn.setMinimumHeight(34)
        self.theme_btn.clicked.connect(self._toggle_theme)
        side.addWidget(self.theme_btn)

        self.admin_label = QLabel("")
        self.admin_label.setProperty("role", "caption")
        self.admin_label.setContentsMargins(6, 4, 6, 0)
        side.addWidget(self.admin_label)

        outer.addWidget(sidebar)

        # ---------------- content ---------------- #
        content = QWidget()
        content.setObjectName("content")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(22, 16, 22, 12)
        content_layout.setSpacing(12)

        toolbar = QFrame()
        toolbar.setProperty("role", "toolbar")
        tb = QHBoxLayout(toolbar)
        tb.setContentsMargins(12, 8, 12, 8)
        tb.setSpacing(8)
        cap = QLabel("Папка Zapret")
        cap.setProperty("role", "caption")
        tb.addWidget(cap)
        self.path_edit = QLineEdit(self.zapret_dir)
        self.path_edit.setPlaceholderText("Путь к распакованному Zapret (service.bat, bin\\winws2.exe)")
        self.path_edit.returnPressed.connect(lambda: self._set_zapret_dir(self.path_edit.text()))
        tb.addWidget(self.path_edit, 1)

        browse = QPushButton("…")
        browse.setFixedWidth(38)
        browse.setToolTip("Выбрать папку Zapret")
        browse.clicked.connect(self._browse_zapret)
        tb.addWidget(browse)

        apply_btn = QPushButton("Применить")
        apply_btn.clicked.connect(lambda: self._set_zapret_dir(self.path_edit.text()))
        tb.addWidget(apply_btn)

        open_btn = QPushButton("Открыть")
        open_btn.setIcon(_glyph_icon(GLYPH_FOLDER, ICON_MUTED, 16))
        open_btn.clicked.connect(self._open_zapret_folder)
        tb.addWidget(open_btn)

        refresh_btn = QPushButton("Обновить")
        refresh_btn.setProperty("role", "primary")
        refresh_btn.setIcon(_glyph_icon(GLYPH_REFRESH, "#FFFFFF", 16))
        refresh_btn.clicked.connect(self.refresh_status)
        tb.addWidget(refresh_btn)

        content_layout.addWidget(toolbar)

        self.stack = QStackedWidget()
        content_layout.addWidget(self.stack, 1)

        self.page_status = self._page_status()
        self.page_service = self._page_service()
        self.page_tests = self._page_tests()
        self.page_settings = self._page_settings()
        self.page_updates = self._page_updates()
        self.page_diag = self._page_diag()
        self.page_logs = self._page_logs()
        self.page_help = self._page_help()
        for page in [
            self.page_status,
            self.page_service,
            self.page_tests,
            self.page_settings,
            self.page_updates,
            self.page_diag,
            self.page_logs,
            self.page_help,
        ]:
            self.stack.addWidget(page)

        outer.addWidget(content, 1)

        # ---------------- status bar ---------------- #
        self.setStatusBar(QStatusBar())
        self.statusBar().showMessage("Готово")
        self.update_badge = Badge("")
        self.statusBar().addPermanentWidget(self.update_badge)

    def _on_nav(self, row: int):
        self.stack.setCurrentIndex(row)

    # ------------------------------------------------------------------ #
    # pages
    # ------------------------------------------------------------------ #
    def _page_status(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        lay.addWidget(
            self._header(
                "Состояние",
                "Служба, драйверы и фильтры Zapret. Статус обновляется автоматически.",
            )
        )

        self.status_labels = {}

        hero = QFrame()
        hero.setProperty("role", "card")
        hl = QHBoxLayout(hero)
        hl.setContentsMargins(18, 14, 18, 14)
        hl.setSpacing(22)

        left = QVBoxLayout()
        left.setSpacing(2)
        cap = QLabel("СЛУЖБА ZAPRET")
        cap.setProperty("role", "caption")
        left.addWidget(cap)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.dot_service = Dot()
        row.addWidget(self.dot_service, 0, Qt.AlignmentFlag.AlignVCenter)
        service_value = QLabel("—")
        service_value.setProperty("role", "hero")
        service_value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        row.addWidget(service_value)
        self.status_labels["service"] = service_value
        left.addLayout(row)
        note = QLabel("Автообновление каждые 5 секунд")
        note.setProperty("role", "caption")
        left.addWidget(note)
        left.addStretch(1)
        hl.addLayout(left)

        hl.addWidget(self._vline())

        mid = QHBoxLayout()
        mid.setSpacing(28)
        self.status_labels["installed_from"] = self._stat_block(mid, "Стратегия")
        self.status_labels["version"] = self._stat_block(mid, "Версия Zapret")
        mid_wrap = QVBoxLayout()
        mid_wrap.setSpacing(0)
        mid_wrap.addLayout(mid)
        mid_wrap.addStretch(1)
        hl.addLayout(mid_wrap)
        hl.addStretch(1)

        acts = QVBoxLayout()
        acts.setSpacing(6)
        b = QPushButton("Перезапустить службу")
        b.setProperty("role", "primary")
        b.setIcon(_glyph_icon(GLYPH_REFRESH, "#FFFFFF", 16))
        b.clicked.connect(self._restart_service)
        acts.addWidget(b)
        b = QPushButton("Обновить статус")
        b.clicked.connect(self.refresh_status)
        acts.addWidget(b)
        b = QPushButton("Включить TCP timestamps")
        b.clicked.connect(self._tcp_enable)
        acts.addWidget(b)
        b = QPushButton("Проверить обновления")
        b.setIcon(_glyph_icon(GLYPH_DOWNLOAD, ICON_MUTED, 16))
        b.clicked.connect(lambda: self._check_updates())
        acts.addWidget(b)
        acts.addStretch(1)
        hl.addLayout(acts)
        lay.addWidget(hero)

        grid = QWidget()
        gl = QHBoxLayout(grid)
        gl.setContentsMargins(0, 0, 0, 0)
        gl.setSpacing(10)

        tiles = [
            ("Тип запуска", "start_type"),
            ("WinDivert", "windivert"),
            ("winws2.exe", "winws"),
            ("WinDivert64.sys", "windivert_sys"),
        ]
        for caption, key in tiles:
            frame, value = self._tile(caption)
            self.status_labels[key] = value
            gl.addWidget(frame, 1)
        lay.addWidget(grid)

        grid2 = QWidget()
        gl2 = QHBoxLayout(grid2)
        gl2.setContentsMargins(0, 0, 0, 0)
        gl2.setSpacing(10)
        tiles2 = [
            ("Game Filter", "game_filter"),
            ("IPSet Filter", "ipset"),
            ("Авто-проверка обновлений", "auto_update"),
            ("TCP timestamps", "tcp_ts"),
        ]
        for caption, key in tiles2:
            frame, value = self._tile(caption)
            self.status_labels[key] = value
            gl2.addWidget(frame, 1)
        lay.addWidget(grid2)

        grid3 = QWidget()
        gl3 = QHBoxLayout(grid3)
        gl3.setContentsMargins(0, 0, 0, 0)
        gl3.setSpacing(10)
        for caption, key in [("YouTube WS", "youtube_ws"), ("Движок", "engine")]:
            frame, value = self._tile(caption)
            self.status_labels[key] = value
            gl3.addWidget(frame, 1)
        lay.addWidget(grid3)
        lay.addStretch(1)

        return self._scroll_page(inner)

    def _page_service(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        lay.addWidget(
            self._header(
                "Сервис",
                "Установка, удаление и перезапуск службы. Аргументы winws2 берутся из выбранной стратегии.",
            )
        )

        top = QHBoxLayout()
        top.setSpacing(12)

        left_card, left_lay = self._card()
        head = QHBoxLayout()
        title = QLabel("Стратегии")
        title.setProperty("role", "h2")
        head.addWidget(title)
        head.addStretch(1)
        self.strategy_count = QLabel("")
        self.strategy_count.setProperty("role", "caption")
        head.addWidget(self.strategy_count)
        left_lay.addLayout(head)

        self.strategy_filter = QLineEdit()
        self.strategy_filter.setPlaceholderText("Поиск стратегии…")
        self.strategy_filter.setClearButtonEnabled(True)
        self.strategy_filter.textChanged.connect(self._filter_strategies)
        left_lay.addWidget(self.strategy_filter)

        self.strategy_list = QListWidget()
        self.strategy_list.setMinimumHeight(240)
        self.strategy_list.currentItemChanged.connect(lambda *_: self._show_strategy_args())
        left_lay.addWidget(self.strategy_list, 1)
        top.addWidget(left_card, 3)

        right_card, right_lay = self._card()
        title = QLabel("Действия")
        title.setProperty("role", "h2")
        right_lay.addWidget(title)

        b = QPushButton("Установить службу")
        b.setProperty("role", "primary")
        b.setIcon(_glyph_icon(GLYPH_PLAY, "#FFFFFF", 16))
        b.clicked.connect(self._install_service)
        right_lay.addWidget(b)

        b = QPushButton("Перезапустить")
        b.setIcon(_glyph_icon(GLYPH_REFRESH, ICON_MUTED, 16))
        b.clicked.connect(self._restart_service)
        right_lay.addWidget(b)

        b = QPushButton("Запустить без службы")
        b.clicked.connect(self._run_standalone)
        right_lay.addWidget(b)

        b = QPushButton("Остановить winws2")
        b.clicked.connect(self._stop_winws)
        right_lay.addWidget(b)

        right_lay.addWidget(self._hline())

        b = QPushButton("Показать аргументы winws2")
        b.clicked.connect(self._show_strategy_args)
        right_lay.addWidget(b)

        b = QPushButton("Обновить список")
        b.clicked.connect(self.reload_strategies)
        right_lay.addWidget(b)

        right_lay.addWidget(self._hline())

        b = QPushButton("Удалить службы")
        b.setProperty("role", "danger")
        b.setIcon(_glyph_icon(GLYPH_DELETE, ICON_RED, 16))
        b.clicked.connect(self._remove_services)
        right_lay.addWidget(b)
        right_lay.addStretch(1)
        top.addWidget(right_card, 2)
        lay.addLayout(top, 1)

        args_card, args_lay = self._card()
        title = QLabel("Финальные аргументы winws2.exe")
        title.setProperty("role", "h2")
        args_lay.addWidget(title)
        hint = QLabel("Именно эти аргументы будут переданы службе при установке.")
        hint.setProperty("role", "caption")
        args_lay.addWidget(hint)
        self.args_view = QPlainTextEdit()
        self.args_view.setReadOnly(True)
        self.args_view.setFont(self._mono)
        self.args_view.setMaximumHeight(120)
        self.args_view.setPlaceholderText("Выберите стратегию слева…")
        args_lay.addWidget(self.args_view)
        lay.addWidget(args_card)

        return self._scroll_page(inner)

    def _page_tests(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        lay.addWidget(
            self._header(
                "Тесты",
                "Standard (HTTP/ping + YouTube) и DPI checkers (TCP 16–20 freeze). Можно включить только один режим — как [1]/[2] в service.bat.",
            )
        )

        opts_card, opts = self._card()
        row = QHBoxLayout()
        row.setSpacing(14)
        cap = QLabel("Режимы")
        cap.setProperty("role", "caption")
        row.addWidget(cap)

        self.mode_standard = ToggleSwitch()
        self.mode_standard.setChecked(True)
        row.addWidget(self.mode_standard)
        row.addWidget(QLabel("Standard (HTTP/ping + YouTube)"))
        self.mode_dpi = ToggleSwitch()
        self.mode_dpi.setChecked(True)
        row.addWidget(self.mode_dpi)
        row.addWidget(QLabel("DPI (TCP 16–20 freeze)"))
        row.addStretch(1)
        opts.addLayout(row)

        opts.addWidget(self._hline())

        sel = QHBoxLayout()
        title = QLabel("Стратегии")
        title.setProperty("role", "h2")
        sel.addWidget(title)
        hint = QLabel("Ctrl+клик для выбора; пусто = все")
        hint.setProperty("role", "caption")
        sel.addWidget(hint)
        sel.addStretch(1)
        b = QPushButton("Выбрать все")
        b.setProperty("role", "ghost")
        b.clicked.connect(lambda: self.test_list.selectAll())
        sel.addWidget(b)
        b = QPushButton("Снять выбор")
        b.setProperty("role", "ghost")
        b.clicked.connect(lambda: self.test_list.clearSelection())
        sel.addWidget(b)
        opts.addLayout(sel)

        self.test_list = QListWidget()
        self.test_list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.test_list.setMaximumHeight(160)
        self.test_list.setMinimumHeight(80)
        opts.addWidget(self.test_list)
        lay.addWidget(opts_card)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.btn_test = QPushButton("Запустить тест")
        self.btn_test.setToolTip("Запустить выбранные режимы в одном прогоне")
        self.btn_test.setProperty("role", "primary")
        self.btn_test.setIcon(_glyph_icon(GLYPH_PLAY, "#FFFFFF", 16))
        self.btn_test.clicked.connect(self._run_tests)
        actions.addWidget(self.btn_test)

        self.btn_find_switch = QPushButton("Найти лучшую")
        self.btn_find_switch.setToolTip("Найти лучшую стратегию и переключиться на неё")
        self.btn_find_switch.setIcon(_glyph_icon(GLYPH_CHECK, ICON_MUTED, 16))
        self.btn_find_switch.clicked.connect(self._find_best_and_switch)
        actions.addWidget(self.btn_find_switch)

        self.btn_cancel = QPushButton("Отмена")
        self.btn_cancel.clicked.connect(self._cancel_tests)
        self.btn_cancel.setEnabled(False)
        actions.addWidget(self.btn_cancel)

        actions.addStretch(1)
        b = QPushButton("Папка результатов")
        b.setIcon(_glyph_icon(GLYPH_FOLDER, ICON_MUTED, 16))
        b.clicked.connect(self._open_results_dir)
        actions.addWidget(b)
        lay.addLayout(actions)

        prog_row = QHBoxLayout()
        prog_row.setSpacing(10)
        self.test_progress = QProgressBar()
        self.test_progress.setRange(0, 100)
        self.test_progress.setTextVisible(False)
        prog_row.addWidget(self.test_progress, 1)
        self.test_status = QLabel("Готово")
        self.test_status.setProperty("role", "caption")
        self.test_status.setMinimumWidth(280)
        prog_row.addWidget(self.test_status)
        lay.addLayout(prog_row)

        self.results_table = QTableWidget(0, 9)
        self.results_table.setHorizontalHeaderLabels(
            [
                "Стратегия",
                "HTTP OK/ERR",
                "Ping OK/F",
                "DPI OK",
                "DPI F",
                "BLOCK",
                "YouTube",
                "YT КБ/с",
                "Итог",
            ]
        )
        self.results_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.Stretch
        )
        for col in range(1, 9):
            self.results_table.horizontalHeader().setSectionResizeMode(
                col, QHeaderView.ResizeMode.ResizeToContents
            )
        self.results_table.verticalHeader().setVisible(False)
        self.results_table.verticalHeader().setDefaultSectionSize(30)
        self.results_table.setAlternatingRowColors(True)
        self.results_table.setShowGrid(False)
        self.results_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.results_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        lay.addWidget(self.results_table, 1)

        bottom = QHBoxLayout()
        self.best_label = QLabel("")
        self.best_label.setProperty("role", "value")
        self.best_label.setWordWrap(True)
        bottom.addWidget(self.best_label, 1)
        self.btn_switch_best = QPushButton("Переключиться на лучшую")
        self.btn_switch_best.setProperty("role", "primary")
        self.btn_switch_best.setEnabled(False)
        self.btn_switch_best.clicked.connect(lambda: self._switch_to_best())
        bottom.addWidget(self.btn_switch_best)
        lay.addLayout(bottom)
        return w

    def _page_settings(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        lay.addWidget(
            self._header(
                "Настройки",
                "Фильтры, fakes и служебные параметры Zapret. После изменений перезапустите службу.",
            )
        )

        gf_card, gf = self._card()
        title = QLabel("Game Filter")
        title.setProperty("role", "h2")
        gf.addWidget(title)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(QLabel("Режим:"))
        self.gf_seg = SegmentedControl(["Выкл", "TCP+UDP", "только TCP", "только UDP"])
        (
            self.gf_disabled,
            self.gf_all,
            self.gf_tcp,
            self.gf_udp,
        ) = self.gf_seg.buttons
        self.gf_group = self.gf_seg.group
        row.addWidget(self.gf_seg)
        row.addStretch(1)
        gf.addLayout(row)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        row2.addWidget(QLabel("TCP:"))
        self.gf_tcp_range = QLineEdit("1024-65535")
        self.gf_tcp_range.setMaximumWidth(150)
        row2.addWidget(self.gf_tcp_range)
        row2.addSpacing(8)
        row2.addWidget(QLabel("UDP:"))
        self.gf_udp_range = QLineEdit("1024-65535")
        self.gf_udp_range.setMaximumWidth(150)
        row2.addWidget(self.gf_udp_range)
        row2.addStretch(1)
        b = QPushButton("Применить")
        b.setProperty("role", "primary")
        b.setIcon(_glyph_icon(GLYPH_CHECK, "#FFFFFF", 16))
        b.clicked.connect(self._apply_game_filter)
        row2.addWidget(b)
        gf.addLayout(row2)

        hint = QLabel("Диапазоны вида 1024-65535 или 1024-1934,1936-65535.")
        hint.setProperty("role", "caption")
        hint.setWordWrap(True)
        gf.addWidget(hint)
        lay.addWidget(gf_card)

        ip_card, ip = self._card()
        title = QLabel("IPSet Filter")
        title.setProperty("role", "h2")
        ip.addWidget(title)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(QLabel("Режим:"))
        self.ip_seg = SegmentedControl(["loaded", "none", "any"])
        self.ip_loaded, self.ip_none, self.ip_any = self.ip_seg.buttons
        row.addWidget(self.ip_seg)
        row.addSpacing(8)
        self.ipset_info = QLabel("")
        self.ipset_info.setProperty("role", "caption")
        row.addWidget(self.ipset_info)
        row.addStretch(1)
        b = QPushButton("Применить")
        b.setProperty("role", "primary")
        b.setIcon(_glyph_icon(GLYPH_CHECK, "#FFFFFF", 16))
        b.clicked.connect(self._apply_ipset)
        row.addWidget(b)
        ip.addLayout(row)
        lay.addWidget(ip_card)

        yt_card, yt = self._card()
        title = QLabel("YouTube WS")
        title.setProperty("role", "h2")
        yt.addWidget(title)
        row = QHBoxLayout()
        row.setSpacing(10)
        row.addWidget(QLabel("Режим:"))
        self.yt_seg = SegmentedControl(
            ["Выкл", "ws-fake", "ws-disorder", "ws-disorder2"]
        )
        (
            self.yt_disabled,
            self.yt_fake,
            self.yt_disorder,
            self.yt_disorder2,
        ) = self.yt_seg.buttons
        row.addWidget(self.yt_seg)
        row.addStretch(1)
        b = QPushButton("Применить")
        b.setProperty("role", "primary")
        b.setIcon(_glyph_icon(GLYPH_CHECK, "#FFFFFF", 16))
        b.clicked.connect(self._apply_youtube_ws)
        row.addWidget(b)
        yt.addLayout(row)
        self.yt_status = QLabel("")
        self.yt_status.setProperty("role", "caption")
        self.yt_status.setWordWrap(True)
        yt.addWidget(self.yt_status)
        hint = QLabel(
            "Lua-обход WebSocket googlevideo (--wf-tcp-empty, wssize). "
            "Применяется после перезапуска службы."
        )
        hint.setProperty("role", "caption")
        hint.setWordWrap(True)
        yt.addWidget(hint)
        lay.addWidget(yt_card)

        bottom = QHBoxLayout()
        bottom.setSpacing(12)

        misc_card, misc = self._card()
        title = QLabel("Прочее")
        title.setProperty("role", "h2")
        misc.addWidget(title)
        row = QHBoxLayout()
        row.addWidget(QLabel("Авто-проверка обновлений"))
        row.addStretch(1)
        self.auto_update = ToggleSwitch()
        self.auto_update.toggled.connect(self._apply_auto_update)
        row.addWidget(self.auto_update)
        misc.addLayout(row)
        misc.addWidget(self._hline())
        b = QPushButton("Включить TCP timestamps")
        b.clicked.connect(self._tcp_enable)
        misc.addWidget(b)
        b = QPushButton("Перезапустить службу")
        b.clicked.connect(self._restart_service)
        misc.addWidget(b)
        b = QPushButton("Открыть папку Zapret")
        b.clicked.connect(self._open_zapret_folder)
        misc.addWidget(b)
        hint = QLabel("check_updates.enabled и netsh timestamps=enabled.")
        hint.setProperty("role", "caption")
        hint.setWordWrap(True)
        misc.addWidget(hint)
        misc.addStretch(1)
        bottom.addWidget(misc_card, 1)

        fk_card, fk = self._card()
        title = QLabel("Активные fakes")
        title.setProperty("role", "h2")
        fk.addWidget(title)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.fake_seg = SegmentedControl(["Discord UDP", "GameFilter UDP"])
        self.fake_discord, self.fake_game = self.fake_seg.buttons
        row.addWidget(self.fake_seg)
        row.addStretch(1)
        fk.addLayout(row)
        self.fake_current = QLabel("")
        self.fake_current.setProperty("role", "caption")
        self.fake_current.setWordWrap(True)
        fk.addWidget(self.fake_current)
        self.fake_list = QListWidget()
        self.fake_list.setMaximumHeight(150)
        fk.addWidget(self.fake_list)
        row2 = QHBoxLayout()
        b = QPushButton("Заменить выбранным")
        b.setProperty("role", "primary")
        b.clicked.connect(self._apply_fake)
        row2.addWidget(b)
        b = QPushButton("Обновить")
        b.clicked.connect(self.reload_fakes)
        row2.addWidget(b)
        row2.addStretch(1)
        fk.addLayout(row2)
        bottom.addWidget(fk_card, 1)

        lay.addLayout(bottom)
        lay.addStretch(1)
        return self._scroll_page(inner)

    def _page_updates(self) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        lay.addWidget(
            self._header(
                "Обновления",
                "Версия Zapret, список IPSet, hosts и резервные копии.",
            )
        )

        app_card, app = self._card()
        title = QLabel("Приложение ZapretGUI")
        title.setProperty("role", "h2")
        app.addWidget(title)
        self.app_version_label = QLabel(f"Установлена версия: {APP_VERSION}")
        self.app_version_label.setProperty("role", "caption")
        app.addWidget(self.app_version_label)
        self.app_update_info_label = QLabel(
            "Обновления приложения проверяются на GitHub автоматически при запуске."
        )
        self.app_update_info_label.setProperty("role", "caption")
        self.app_update_info_label.setWordWrap(True)
        app.addWidget(self.app_update_info_label)
        row = QHBoxLayout()
        b = QPushButton("Проверить обновления приложения")
        b.clicked.connect(lambda: self._check_app_update(False))
        row.addWidget(b)
        self.btn_app_update = QPushButton("Обновить приложение")
        self.btn_app_update.setProperty("role", "primary")
        self.btn_app_update.setIcon(_glyph_icon(GLYPH_DOWNLOAD, "#FFFFFF", 16))
        self.btn_app_update.setEnabled(False)
        self.btn_app_update.clicked.connect(lambda: self._install_app_update())
        row.addWidget(self.btn_app_update)
        row.addStretch(1)
        app.addLayout(row)
        lay.addWidget(app_card)

        ver_card, ver = self._card()
        title = QLabel("Версия Zapret")
        title.setProperty("role", "h2")
        ver.addWidget(title)
        self.update_info = QPlainTextEdit()
        self.update_info.setReadOnly(True)
        self.update_info.setPlaceholderText(
            "Нажмите «Проверить обновления», чтобы сравнить локальную версию с GitHub."
        )
        self.update_info.setMaximumHeight(140)
        ver.addWidget(self.update_info)
        row = QHBoxLayout()
        b = QPushButton("Проверить обновления")
        b.setProperty("role", "primary")
        b.setIcon(_glyph_icon(GLYPH_DOWNLOAD, "#FFFFFF", 16))
        b.clicked.connect(lambda: self._check_updates())
        row.addWidget(b)
        b = QPushButton("Скачать / обновить Zapret")
        b.setToolTip(
            "Скачать последний релиз Zapret с GitHub в папку программы и "
            "использовать его (настройки и списки сохраняются)."
        )
        b.clicked.connect(self._download_bundled_zapret_clicked)
        row.addWidget(b)
        b = QPushButton("Страница релизов")
        b.setIcon(_glyph_icon(GLYPH_OPEN, ICON_MUTED, 16))
        b.clicked.connect(self._open_releases)
        row.addWidget(b)
        b = QPushButton("Скачать последнюю")
        b.clicked.connect(self._open_download)
        row.addWidget(b)
        row.addStretch(1)
        ver.addLayout(row)
        self.update_status = QLabel("")
        self.update_status.setProperty("role", "caption")
        ver.addWidget(self.update_status)
        lay.addWidget(ver_card)

        lists_card, lists = self._card()
        title = QLabel("Списки и hosts")
        title.setProperty("role", "h2")
        lists.addWidget(title)
        hint = QLabel(
            f"Zapret хранится в папке программы: {bundled_zapret_dir()}. "
            "IPSet скачивается в lists\\ipset-all.txt с бэкапом; hosts проверяется "
            "и применяется с резервной копией."
        )
        hint.setProperty("role", "caption")
        hint.setWordWrap(True)
        lists.addWidget(hint)
        row = QHBoxLayout()
        b = QPushButton("Обновить список IPSet")
        b.clicked.connect(self._update_ipset)
        row.addWidget(b)
        b = QPushButton("Проверить hosts")
        b.clicked.connect(self._update_hosts_check)
        row.addWidget(b)
        b = QPushButton("Применить hosts")
        b.clicked.connect(self._apply_hosts)
        row.addWidget(b)
        row.addStretch(1)
        lists.addLayout(row)
        lay.addWidget(lists_card)

        backup_card, backup = self._card()
        title = QLabel("Резервная копия")
        title.setProperty("role", "h2")
        backup.addWidget(title)
        hint = QLabel("Сохранить текущие списки Zapret в выбранную папку.")
        hint.setProperty("role", "caption")
        backup.addWidget(hint)
        b = QPushButton("Бэкап списков Zapret")
        b.clicked.connect(self._backup_lists)
        backup.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(backup_card)
        lay.addStretch(1)
        return self._scroll_page(inner)

    def _page_diag(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        lay.addWidget(
            self._header(
                "Диагностика",
                "Проверка окружения и конфликтов, очистка кэша Discord, TCP timestamps.",
            )
        )

        actions_card, actions = self._card(margins=(12, 10, 12, 10))
        row = QHBoxLayout()
        b = QPushButton("Запустить диагностику")
        b.setProperty("role", "primary")
        b.setIcon(_glyph_icon(GLYPH_DIAG, "#FFFFFF", 16))
        b.clicked.connect(self._run_diagnostics)
        row.addWidget(b)
        b = QPushButton("Убрать конфликты")
        b.clicked.connect(self._fix_conflicts)
        row.addWidget(b)
        b = QPushButton("Очистить кэш Discord")
        b.clicked.connect(self._clear_discord)
        row.addWidget(b)
        b = QPushButton("TCP timestamps")
        b.clicked.connect(self._tcp_enable)
        row.addWidget(b)
        row.addStretch(1)
        actions.addLayout(row)
        lay.addWidget(actions_card)

        self.diag_table = QTableWidget(0, 3)
        self.diag_table.setHorizontalHeaderLabels(["Проверка", "Статус", "Сообщение"])
        self.diag_table.horizontalHeader().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self.diag_table.horizontalHeader().setSectionResizeMode(
            1, QHeaderView.ResizeMode.ResizeToContents
        )
        self.diag_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Stretch
        )
        self.diag_table.verticalHeader().setVisible(False)
        self.diag_table.verticalHeader().setDefaultSectionSize(30)
        self.diag_table.setAlternatingRowColors(True)
        self.diag_table.setShowGrid(False)
        self.diag_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.diag_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        lay.addWidget(self.diag_table, 1)
        return w

    def _page_logs(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        lay.addWidget(
            self._header("Логи", "Все действия приложения и вывод фоновых операций.")
        )
        row = QHBoxLayout()
        b = QPushButton("Очистить")
        b.clicked.connect(lambda: self.log_view.clear())
        row.addWidget(b)
        b = QPushButton("Сохранить в файл")
        b.clicked.connect(self._save_log)
        row.addWidget(b)
        b = QPushButton("Папка результатов")
        b.setIcon(_glyph_icon(GLYPH_FOLDER, ICON_MUTED, 16))
        b.clicked.connect(self._open_results_dir)
        row.addWidget(b)
        row.addStretch(1)
        lay.addLayout(row)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setFont(self._mono)
        lay.addWidget(self.log_view, 1)
        return w

    def _page_help(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(12)
        lay.addWidget(self._header("Подсказки", "Что умеет приложение и как им пользоваться."))
        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)
        browser.setHtml(HELP_HTML)
        lay.addWidget(browser, 1)
        return w

    # ================================================================== #
    # theme
    # ================================================================== #
    def _toggle_theme(self):
        app = QApplication.instance()
        if app is None:
            return
        apply_theme(app, dark=not DARK_MODE)
        self.nav.refresh_icons()
        self._update_theme_button()
        self._update_admin_label()
        for widget in self.findChildren(Dot):
            widget.update()
        for widget in self.findChildren(ToggleSwitch):
            widget.update()

    def _update_theme_button(self):
        self.theme_btn.setText("Светлая тема" if DARK_MODE else "Тёмная тема")
        self.theme_btn.setIcon(_glyph_icon(GLYPH_THEME, ICON_MUTED, 16))

    def _update_admin_label(self):
        is_admin = winutil.is_admin()
        color = CURRENT["dot_ok"] if is_admin else CURRENT["dot_err"]
        self.admin_label.setText(
            f'<span style="color:{color}">●</span>&nbsp;&nbsp;Администратор: '
            + ("да" if is_admin else "нет")
        )

    # ================================================================== #
    # zapret dir
    # ================================================================== #
    def _set_zapret_dir(self, path: str):
        path = path.strip().strip('"')
        self.zapret_dir = path
        self.path_edit.setText(path)
        self._log("Папка Zapret: " + path)
        self.reload_strategies()
        self.reload_fakes()
        self.refresh_status()

    def _browse_zapret(self):
        directory = QFileDialog.getExistingDirectory(self, "Выберите папку Zapret")
        if directory:
            self._set_zapret_dir(directory)

    def _open_zapret_folder(self):
        if self.zapret_dir and os.path.isdir(self.zapret_dir):
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.zapret_dir))

    def _open_results_dir(self):
        directory = os.path.join(self.zapret_dir, "utils", "test results")
        os.makedirs(directory, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(directory))

    def _open_releases(self):
        QDesktopServices.openUrl(
            QUrl("https://github.com/Flowseal/zapret-discord-youtube/releases")
        )

    def _open_download(self):
        QDesktopServices.openUrl(
            QUrl("https://github.com/Flowseal/zapret-discord-youtube/releases/latest")
        )

    def _save_log(self):
        path, _ = QFileDialog.getSaveFileName(
            self, "Сохранить лог", "zapretgui-log.txt", "Текстовые файлы (*.txt)"
        )
        if not path:
            return
        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(self.log_view.toPlainText())
            self._log("Лог сохранён: " + path)
        except Exception as exc:  # pragma: no cover - UI feedback
            QMessageBox.critical(self, APP_TITLE, "Не удалось сохранить лог: " + str(exc))

    # ================================================================== #
    # status
    # ================================================================== #
    def refresh_status(self):
        if not self.zapret_dir:
            return

        def work():
            st = service_status(self.zapret_dir)
            return (
                st,
                game_filter_status_text(self.zapret_dir),
                youtube_ws_status_text(self.zapret_dir),
                ipset_status(self.zapret_dir),
                ipset_count(self.zapret_dir),
                check_updates_enabled(self.zapret_dir),
                tcp_timestamps_enabled(),
            )

        self._run_bg("статус", work, self._apply_status)

    def _apply_status(self, data):
        st, gf, yt, ip, ipc, au, ts = data
        labels = self.status_labels
        installed = bool(st["zapret_installed"])
        state = str(st["zapret_state"] or "").upper()
        state_text = SERVICE_STATE_TEXT.get(
            state, state.title() if state else "Неизвестно"
        )

        if not installed:
            self.dot_service.set_state("idle")
            labels["service"].setText("Не установлена")
        else:
            labels["service"].setText(state_text)
            if state == "RUNNING":
                self.dot_service.set_state("ok")
            elif state in ("START_PENDING", "STOP_PENDING"):
                self.dot_service.set_state("warn")
            elif state == "STOPPED":
                self.dot_service.set_state("err")
            else:
                self.dot_service.set_state("warn")

        labels["installed_from"].setText(str(st["installed_from"] or "—"))
        start_type = str(st["start_type"] or "").upper()
        labels["start_type"].setText(
            START_TYPE_TEXT.get(start_type, st["start_type"] or "—")
        )
        windivert = st["windivert_state"]
        if not st.get("windivert_installed"):
            windivert_text = "не установлен"
        else:
            windivert_text = SERVICE_STATE_TEXT.get(
                str(windivert or "").upper(), str(windivert or "неизвестно").lower()
            )
            if st["windivert14_state"] and st["windivert14_state"] != "UNKNOWN":
                windivert_text += (
                    " (+WinDivert14 "
                    + SERVICE_STATE_TEXT.get(
                        str(st["windivert14_state"]).upper(),
                        str(st["windivert14_state"]).lower(),
                    )
                    + ")"
                )
        labels["windivert"].setText(windivert_text)
        labels["winws"].setText("запущен" if st["winws_running"] else "не запущен")
        labels["windivert_sys"].setText(
            "найден" if st["windivert_sys_present"] else "НЕ найден"
        )
        labels["version"].setText(str(st["version"] or "—"))
        labels["game_filter"].setText(gf)
        labels["youtube_ws"].setText(yt)
        labels["engine"].setText(str(st.get("engine") or "winws2.exe"))
        labels["ipset"].setText(
            f"loaded · {ipc} стр." if ip == "loaded" else ip
        )
        labels["auto_update"].setText("вкл" if au else "выкл")
        labels["tcp_ts"].setText("вкл" if ts else "выкл")

        self._update_admin_label()

        self.ip_loaded.setChecked(ip == "loaded")
        self.ip_none.setChecked(ip == "none")
        self.ip_any.setChecked(ip == "any")
        self.ipset_info.setText(f"строк: {ipc}")
        self.auto_update.blockSignals(True)
        self.auto_update.setChecked(au)
        self.auto_update.blockSignals(False)
        self._reload_game_filter()
        self._reload_youtube_ws()

    def _reload_game_filter(self):
        if not self.zapret_dir:
            return
        if self.gf_tcp_range.hasFocus() or self.gf_udp_range.hasFocus():
            return
        g = read_game_filter(self.zapret_dir)
        self.gf_disabled.setChecked(g["mode"] == "disabled")
        self.gf_all.setChecked(g["mode"] == "all")
        self.gf_tcp.setChecked(g["mode"] == "tcp")
        self.gf_udp.setChecked(g["mode"] == "udp")
        self.gf_tcp_range.setText(g["tcp"])
        self.gf_udp_range.setText(g["udp"])

    def _reload_youtube_ws(self):
        if not self.zapret_dir:
            return
        mode = read_youtube_ws(self.zapret_dir)
        idx = YOUTUBE_WS_MODES.index(mode) if mode in YOUTUBE_WS_MODES else 0
        self.yt_seg.setCurrentIndex(idx)
        self.yt_status.setText(
            "Текущий режим: " + ("выключен" if mode == "disabled" else mode)
        )

    # ================================================================== #
    # service
    # ================================================================== #
    def reload_strategies(self):
        self.strategy_list.clear()
        self.test_list.clear()
        if not self.zapret_dir:
            self.strategy_count.setText("")
            return
        names = list_strategies(self.zapret_dir)
        for name in names:
            self.strategy_list.addItem(name)
            self.test_list.addItem(name)
        self.strategy_count.setText(f"{len(names)} шт.")
        if self.strategy_list.count():
            self.strategy_list.setCurrentRow(0)
            self._show_strategy_args()
        if hasattr(self, "strategy_filter"):
            self._filter_strategies(self.strategy_filter.text())

    def _filter_strategies(self, text: str):
        needle = text.strip().lower()
        for i in range(self.strategy_list.count()):
            item = self.strategy_list.item(i)
            item.setHidden(bool(needle) and needle not in item.text().lower())
        current = self.strategy_list.currentItem()
        if current is not None and current.isHidden():
            for i in range(self.strategy_list.count()):
                if not self.strategy_list.item(i).isHidden():
                    self.strategy_list.setCurrentRow(i)
                    break

    def _selected_strategy(self, lst: QListWidget) -> str | None:
        item = lst.currentItem()
        return item.text() if item else None

    def _show_strategy_args(self):
        name = self._selected_strategy(self.strategy_list)
        if not name or not self.zapret_dir:
            return
        args = extract_winws_args(
            self.zapret_dir, os.path.join(self.zapret_dir, name)
        )
        self.args_view.setPlainText(args or "(не удалось извлечь аргументы)")

    def _install_service(self):
        name = self._selected_strategy(self.strategy_list)
        if not name:
            QMessageBox.warning(self, APP_TITLE, "Выберите стратегию")
            return
        if not winutil.is_admin():
            QMessageBox.warning(self, APP_TITLE, "Нужны права администратора")
            return

        def work():
            return install_service(self.zapret_dir, name)

        def done(res):
            self._log(f"Установка службы: {res}")
            if res.get("ok"):
                QMessageBox.information(
                    self,
                    APP_TITLE,
                    f"Служба установлена и запущена.\nСтратегия: {name}",
                )
            else:
                QMessageBox.critical(
                    self, APP_TITLE, "Ошибка установки: " + str(res.get("error"))
                )
            self.refresh_status()

        self._run_bg("установка службы", work, done)

    def _remove_services(self):
        if (
            QMessageBox.question(
                self,
                APP_TITLE,
                "Удалить службы zapret/WinDivert и остановить winws2?",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return

        def work():
            return remove_services(also_conflicts=True)

        def done(res):
            self._log("Удаление служб: " + str(res))
            self.refresh_status()

        self._run_bg("удаление служб", work, done)

    def _restart_service(self):
        def work():
            return restart_service(self.zapret_dir)

        def done(res):
            self._log("Перезапуск службы: " + str(res))
            self.refresh_status()

        self._run_bg("перезапуск", work, done)

    def _run_standalone(self):
        name = self._selected_strategy(self.strategy_list)
        if not name:
            return
        path = os.path.join(self.zapret_dir, name)
        proc = winutil.popen_detached(
            ["cmd.exe", "/c", path],
            cwd=self.zapret_dir,
            env={**os.environ, "NO_UPDATE_CHECK": "1"},
        )
        self._log(f"Запуск без службы: {name} (pid={proc.pid if proc else '?'})")
        QTimer.singleShot(800, self.refresh_status)

    def _stop_winws(self):
        for exe in ("winws.exe", "winws2.exe"):
            winutil.kill_process(exe)
        self._log("winws/winws2 остановлены")
        QTimer.singleShot(300, self.refresh_status)

    def _tcp_enable(self):
        ok = tcp_enable()
        self._log("TCP timestamps: " + ("включены" if ok else "не удалось включить"))
        QTimer.singleShot(300, self.refresh_status)

    # ================================================================== #
    # settings
    # ================================================================== #
    def _apply_game_filter(self):
        if not self.zapret_dir:
            return
        if self.gf_all.isChecked():
            mode = "all"
        elif self.gf_tcp.isChecked():
            mode = "tcp"
        elif self.gf_udp.isChecked():
            mode = "udp"
        else:
            mode = "disabled"
        tcp = self.gf_tcp_range.text().strip() or "1024-65535"
        udp = self.gf_udp_range.text().strip() or "1024-65535"
        if mode != "disabled":
            if not validate_port_range(tcp):
                QMessageBox.critical(
                    self,
                    APP_TITLE,
                    "Неверный TCP диапазон (пример: 1024-1934,1936-65535)",
                )
                return
            if not validate_port_range(udp):
                QMessageBox.critical(self, APP_TITLE, "Неверный UDP диапазон")
                return
        ok = write_game_filter(self.zapret_dir, mode, tcp, udp)
        self._log(
            f"Game Filter -> {mode} tcp={tcp} udp={udp}: "
            f"{'ok' if ok else 'ошибка'}; перезапустите службу."
        )
        QTimer.singleShot(200, self.refresh_status)

    def _apply_youtube_ws(self):
        if not self.zapret_dir:
            return
        idx = self.yt_seg.currentIndex()
        mode = YOUTUBE_WS_MODES[idx] if 0 <= idx < len(YOUTUBE_WS_MODES) else "disabled"
        ok = write_youtube_ws(self.zapret_dir, mode)
        self._log(
            f"YouTube WS -> {mode}: {'ok' if ok else 'ошибка'}; "
            "перезапустите службу."
        )
        self._reload_youtube_ws()
        QTimer.singleShot(200, self.refresh_status)

    def _apply_ipset(self):
        if self.ip_none.isChecked():
            target = "none"
        elif self.ip_any.isChecked():
            target = "any"
        else:
            target = "loaded"
        res = ipset_set_mode(self.zapret_dir, target)
        self._log("IPSet -> " + target + ": " + str(res))
        QTimer.singleShot(200, self.refresh_status)

    def _apply_auto_update(self, checked: bool):
        ok = set_check_updates(self.zapret_dir, checked)
        self._log(
            "Авто-проверка обновлений: "
            + ("вкл" if checked else "выкл")
            + ("" if ok else " (ошибка)")
        )

    def reload_fakes(self):
        self.fake_list.clear()
        if not self.zapret_dir:
            return
        info = list_fakes(self.zapret_dir)
        for name in info["fakes"]:
            self.fake_list.addItem(name)
        self.fake_current.setText(
            f"Discord: {info['current_discord'] or '—'}    "
            f"Game: {info['current_game'] or '—'}"
        )

    def _apply_fake(self):
        item = self.fake_list.currentItem()
        if not item:
            QMessageBox.warning(self, APP_TITLE, "Выберите fake-файл")
            return
        ftype = "discord" if self.fake_discord.isChecked() else "game"
        res = replace_active_fake(self.zapret_dir, ftype, item.text())
        self._log("Замена fake: " + str(res))
        self.reload_fakes()
        self._log("Перезапустите службу.")

    # ================================================================== #
    # updates
    # ================================================================== #
    def _auto_check_updates(self):
        if self.zapret_dir and check_updates_enabled(self.zapret_dir):
            self._check_updates(silent=True)

    def _refresh_update_badge(self):
        parts = []
        if self._app_update_version:
            parts.append(f"ZapretGUI {self._app_update_version}")
        if self._zapret_update_version:
            parts.append(f"Zapret {self._zapret_update_version}")
        if parts:
            self.update_badge.setText("▲ Обновление: " + " · ".join(parts))
        elif getattr(self, "_updates_ok", False):
            self.update_badge.setText("● Актуальная версия")

    def _check_updates(self, silent: bool = False):
        def work():
            return check_for_updates(self.zapret_dir)

        def done(res):
            self._set_update_text(res)
            if res.get("update_available"):
                self._zapret_update_version = res.get("remote")
                self._updates_ok = True
                self._refresh_update_badge()
                if silent and res.get("remote") != self._zapret_update_prompted:
                    self._zapret_update_prompted = res.get("remote")
                    ans = QMessageBox.question(
                        self,
                        APP_TITLE,
                        f"Доступна новая версия Zapret {res.get('remote')} "
                        f"(установлена {res.get('local')}).\n\n"
                        "Скачать и обновить Zapret в папке программы сейчас?",
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.Yes,
                    )
                    if ans == QMessageBox.StandardButton.Yes:
                        self._start_bundled_zapret_install(True)
            elif res.get("ok"):
                self._zapret_update_version = None
                self._updates_ok = True
                self._refresh_update_badge()
                if not silent:
                    QMessageBox.information(
                        self,
                        APP_TITLE,
                        f"Установлена последняя версия Zapret: {res['local']}",
                    )
            else:
                if not self._app_update_version and not self._zapret_update_version:
                    self.update_badge.setText("○ Не удалось проверить обновления")
                if not silent:
                    QMessageBox.warning(
                        self, APP_TITLE, res.get("error") or "не удалось проверить"
                    )

        self._run_bg("проверка обновлений", work, done)

    def _set_update_text(self, res):
        lines = [
            f"Локальная версия:    {res.get('local')}",
            f"Версия на GitHub:    {res.get('remote') or 'неизвестно'}",
            f"Доступно обновление: {'ДА' if res.get('update_available') else 'нет'}",
            f"Страница релиза:     {res.get('release_url') or res.get('download_url') or ''}",
        ]
        if not res.get("ok"):
            lines.append("Ошибка: " + str(res.get("error")))
        lines += [
            "",
            "Нажмите «Скачать / обновить Zapret», чтобы скачать последний релиз "
            "в папку программы (настройки, списки и результаты сохраняются).",
        ]
        self.update_info.setPlainText("\n".join(lines))

    # ---- application self-update (GitHub Releases) ---- #
    def _auto_check_app_update(self):
        self._check_app_update(silent=True)

    def _check_app_update(self, silent: bool = False):
        def work():
            return check_app_update()

        def done(res):
            self._apply_app_update_info(res, notify=not silent)

        self._run_bg("проверка обновлений приложения", work, done)

    def _apply_app_update_info(self, res, notify: bool = True):
        self._app_update_info = res
        local = res.get("local") or APP_VERSION
        if not res.get("ok"):
            self.app_update_info_label.setText(
                f"Установлена версия: {local}\n"
                f"{res.get('error') or 'не удалось проверить обновления приложения'}"
            )
            self.btn_app_update.setEnabled(False)
            if notify:
                QMessageBox.warning(
                    self,
                    APP_TITLE,
                    res.get("error") or "не удалось проверить обновления приложения",
                )
            return
        self.app_version_label.setText(f"Установлена версия: {local}")
        if res.get("update_available"):
            self._app_update_version = res.get("remote")
            self._updates_ok = True
            self._refresh_update_badge()
            asset = res.get("asset") or {}
            self.app_update_info_label.setText(
                f"Доступна новая версия: {res.get('remote')} (установлена {local}).\n"
                f"Файл обновления: {asset.get('name') or '—'}\n"
                f"Релиз: {res.get('release_url') or ''}"
            )
            self.btn_app_update.setEnabled(bool(asset))
            if res.get("remote") != self._app_update_prompted:
                self._app_update_prompted = res.get("remote")
                ans = QMessageBox.question(
                    self,
                    APP_TITLE,
                    f"Доступна новая версия ZapretGUI {res.get('remote')} "
                    f"(установлена {local}).\n\n"
                    "Обновить приложение сейчас? Оно скачает обновление, закроется, "
                    "установит его и перезапустится.",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.Yes,
                )
                if ans == QMessageBox.StandardButton.Yes:
                    self._install_app_update(res)
        else:
            self._app_update_version = None
            self._updates_ok = True
            self._refresh_update_badge()
            self.app_update_info_label.setText(
                f"Установлена последняя версия: {local}."
            )
            self.btn_app_update.setEnabled(False)
            if notify:
                QMessageBox.information(
                    self, APP_TITLE, f"Установлена последняя версия ZapretGUI: {local}"
                )

    def _install_app_update(self, info: dict | None = None):
        info = info or self._app_update_info
        if not info or not info.get("update_available"):
            QMessageBox.information(
                self, APP_TITLE, "Обновление не требуется или ещё не проверено."
            )
            return
        if self.busy:
            QMessageBox.information(
                self, APP_TITLE, "Дождитесь завершения текущей операции"
            )
            return

        def work():
            last = [-1]

            def prog(done_b, total_b):
                pct = int(done_b * 100 / total_b) if total_b else -1
                if pct == last[0]:
                    return
                last[0] = pct
                self.q.put(("app_update_progress", done_b, total_b))

            def status(text):
                self.q.put(("app_update_status", text))

            return prepare_app_update(info, progress=prog, status=status)

        def done(res):
            if not res.get("ok"):
                msg = str(res.get("error") or "неизвестная ошибка")
                self._log("Ошибка обновления ZapretGUI: " + msg)
                QMessageBox.critical(
                    self, APP_TITLE, "Не удалось установить обновление:\n" + msg
                )
                return
            msg = (
                "Обновление загружено. ZapretGUI закроется, обновит файлы и "
                "перезапустится…"
            )
            self._log(msg + f" Лог: {res.get('log')}")
            self.app_update_info_label.setText(msg)
            self.statusBar().showMessage("Установка обновления…")
            QTimer.singleShot(500, lambda: QApplication.instance().quit())

        self._run_bg("обновление ZapretGUI", work, done)

    # ---- bundled Zapret auto-install ---- #
    def _auto_install_bundled(self):
        if self._explicit_zapret_dir or self._bundled_install_started:
            return
        b = bundled_zapret_dir()
        if is_zapret_dir(b):
            if not self.zapret_dir:
                self._set_zapret_dir(b)
            return
        # Startup update checks are background jobs too; wait for them to
        # release `busy` instead of silently skipping the auto-install.
        if self.busy:
            QTimer.singleShot(500, self._auto_install_bundled)
            return
        self._bundled_install_started = True
        self._log(
            "Zapret не найден в папке программы — скачиваю последнюю версию автоматически…"
        )
        self.statusBar().showMessage("Скачивание Zapret…")
        self._start_bundled_zapret_install(False)

    def _download_bundled_zapret_clicked(self):
        dest = bundled_zapret_dir()
        question = (
            "Скачать последнюю версию Zapret с GitHub в папку программы?\n\n"
            f"{dest}\n\n"
            "Настройки, списки и результаты тестов сохранятся. Если служба zapret "
            "запущена из этой папки, она будет кратковременно остановлена и "
            "перезапущена."
        )
        ans = QMessageBox.question(
            self,
            APP_TITLE,
            question,
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if ans == QMessageBox.StandardButton.Yes:
            self._start_bundled_zapret_install(True)

    def _start_bundled_zapret_install(self, user_initiated: bool):
        if self._bundled_install_running:
            return
        if self.busy:
            if user_initiated:
                QMessageBox.information(
                    self, APP_TITLE, "Дождитесь завершения текущей операции"
                )
            return
        self._bundled_install_running = True
        dest = bundled_zapret_dir()

        def work():
            last = [-1]

            def prog(done_b, total_b):
                pct = int(done_b * 100 / total_b) if total_b else -1
                if pct == last[0]:
                    return
                last[0] = pct
                self.q.put(("zapret_install_progress", done_b, total_b))

            def status(text):
                self.q.put(("zapret_install_status", text))

            return install_bundled_zapret(dest, progress=prog, status=status)

        def done(res):
            self._bundled_install_running = False
            if not res.get("ok"):
                msg = str(res.get("error") or "неизвестная ошибка")
                self._log("Не удалось скачать Zapret: " + msg)
                self.update_status.setText("Zapret не установлен: " + msg)
                if user_initiated or not self.zapret_dir:
                    QMessageBox.warning(
                        self, APP_TITLE, "Не удалось скачать Zapret:\n" + msg
                    )
                else:
                    self.statusBar().showMessage(
                        "Не удалось скачать Zapret: " + msg, 8000
                    )
                return
            self._log(
                f"Zapret {res.get('version')} установлен в {res.get('path')}"
            )
            if res.get("service_stopped") and not res.get("service_restarted"):
                self._log(
                    "Служба zapret была остановлена для обновления и не "
                    "перезапустилась — перезапустите её вручную."
                )
            self.update_status.setText(
                f"Zapret {res.get('version')} установлен в {res.get('path')}"
            )
            self.statusBar().showMessage(
                f"Zapret {res.get('version')} установлен", 5000
            )
            if (
                user_initiated
                or not self._explicit_zapret_dir
                or not self.zapret_dir
            ):
                self._set_zapret_dir(res["path"])
            if user_initiated:
                QMessageBox.information(
                    self,
                    APP_TITLE,
                    f"Zapret {res.get('version')} установлен в:\n{res.get('path')}",
                )

        self._run_bg("установка Zapret", work, done)

    def _update_ipset(self):
        def work():
            return update_ipset_list(self.zapret_dir)

        def done(res):
            self.update_status.setText("IPSet: " + str(res))
            self._log("Обновление IPSet: " + str(res))
            QTimer.singleShot(200, self.refresh_status)

        self._run_bg("обновление IPSet", work, done)

    def _update_hosts_check(self):
        def work():
            return update_hosts_check(self.zapret_dir)

        def done(res):
            self._log("Hosts check: " + str(res))
            self.update_status.setText(
                "hosts: "
                + ("нужно обновление" if res.get("needs_update") else "актуален")
                + ("" if res.get("ok") else " (ошибка)")
            )
            if res.get("ok") and res.get("needs_update"):
                if (
                    QMessageBox.question(
                        self,
                        APP_TITLE,
                        "hosts-файл нужно обновить. Открыть редактор + скачанный файл?",
                    )
                    == QMessageBox.StandardButton.Yes
                ):
                    tmp = res.get("temp")
                    if tmp:
                        QDesktopServices.openUrl(QUrl.fromLocalFile(tmp))
                    if res.get("hosts_file"):
                        QDesktopServices.openUrl(
                            QUrl.fromLocalFile(os.path.dirname(res["hosts_file"]))
                        )

        self._run_bg("проверка hosts", work, done)

    def _apply_hosts(self):
        if (
            QMessageBox.question(
                self,
                APP_TITLE,
                "Скачать и ДОБАВИТЬ недостающие строки в hosts?\n(бэкап будет создан)",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return

        def work():
            return apply_hosts_update(self.zapret_dir)

        def done(res):
            self._log("Применение hosts: " + str(res))
            self.update_status.setText(
                "hosts применён" if res.get("ok") else "ошибка hosts"
            )

        self._run_bg("применение hosts", work, done)

    def _backup_lists(self):
        directory = QFileDialog.getExistingDirectory(
            self, "Куда сохранить бэкап списков?"
        )
        if not directory:
            return
        res = backup_lists(
            self.zapret_dir, os.path.join(directory, "zapret-lists-backup")
        )
        self._log("Бэкап списков: " + str(res))

    # ================================================================== #
    # diagnostics
    # ================================================================== #
    def _run_diagnostics(self):
        def work():
            return run_diagnostics(self.zapret_dir)

        def done(checks):
            self.diag_table.setRowCount(0)
            for check in checks:
                row = self.diag_table.rowCount()
                self.diag_table.insertRow(row)
                self.diag_table.setItem(row, 0, QTableWidgetItem(check["name"]))
                self.diag_table.setItem(
                    row, 1, QTableWidgetItem(check["status"].upper())
                )
                self.diag_table.setItem(row, 2, QTableWidgetItem(check["message"]))
            self._log(f"Диагностика завершена: {len(checks)} проверок")

        self._run_bg("диагностика", work, done)

    def _fix_conflicts(self):
        def work():
            return fix_conflicts()

        def done(dl):
            self._log("Устранение конфликтов: " + str(dl))
            self._run_diagnostics()

        self._run_bg("устранение конфликтов", work, done)

    def _clear_discord(self):
        def work():
            return clear_discord_cache()

        def done(dl):
            self._log("Очистка кэша Discord: " + str(dl))

        self._run_bg("очистка Discord", work, done)

    # ================================================================== #
    # tests
    # ================================================================== #
    def _cancel_tests(self):
        self.cancel_event.set()
        self.test_status.setText("Отмена…")

    def _run_tests(self, find_switch: bool = False):
        if self.busy:
            QMessageBox.information(
                self, APP_TITLE, "Дождитесь завершения текущей операции"
            )
            return
        if not winutil.is_admin():
            QMessageBox.warning(
                self, APP_TITLE, "Тесты требуют прав администратора"
            )
            return
        modes = []
        if self.mode_standard.isChecked():
            modes.append("standard")
        if self.mode_dpi.isChecked():
            modes.append("dpi")
        if not modes:
            QMessageBox.warning(
                self, APP_TITLE, "Выберите хотя бы один режим теста"
            )
            return
        strategies = [it.text() for it in self.test_list.selectedItems()] or None

        self.cancel_event.clear()
        self._test_active = True
        self._refresh_busy()
        self.btn_cancel.setEnabled(True)
        self.btn_test.setEnabled(False)
        self.btn_find_switch.setEnabled(False)
        self.test_progress.setValue(0)
        self.results_table.setRowCount(0)
        self.best_label.setText("")

        def work():
            return self._test_worker(modes, strategies, find_switch)

        self._run_bg("тест", work, self._test_done, track_busy=False)

    def _test_worker(self, modes, strategies, find_switch):
        zapret_dir = self.zapret_dir
        st = service_status(zapret_dir)
        was_installed = st["zapret_installed"]
        was_strategy = st["installed_from"]
        removed = False
        if was_installed:
            self.q.put(
                ("log", "Служба zapret установлена — временно удаляю для теста…")
            )
            remove_services(also_conflicts=True)
            removed = True
            import time

            time.sleep(0.6)

        def progress(event, data):
            self.q.put(("test_progress", event, data))

        report = run_combined_test(
            zapret_dir,
            strategies=strategies,
            modes=tuple(modes),
            progress=progress,
            cancel=self.cancel_event,
            require_no_service=False,
        )
        return {
            "report": report,
            "was_installed": was_installed and removed,
            "was_strategy": was_strategy,
            "find_switch": find_switch,
        }

    def _test_done(self, result):
        self._test_active = False
        self._refresh_busy()
        self.btn_cancel.setEnabled(False)
        self.btn_test.setEnabled(True)
        self.btn_find_switch.setEnabled(True)
        report = result["report"]
        if not report.ok and report.error:
            self.test_status.setText("Ошибка: " + report.error)
            self._log("Тест: " + report.error)
        else:
            self.test_status.setText(f"Готово за {report.duration_sec} с")

        self.results_table.setRowCount(0)
        for res in sorted(
            report.results, key=lambda r: r.combined_score, reverse=True
        ):
            row = self.results_table.rowCount()
            self.results_table.insertRow(row)
            if not res.started:
                values = [
                    res.name,
                    "-",
                    "-",
                    "-",
                    "-",
                    "-",
                    "-",
                    "-",
                    "не запустился",
                ]
            else:
                values = [
                    res.name,
                    f"{res.std_ok}/{res.std_err}",
                    f"{res.ping_ok}/{res.ping_fail}",
                    str(res.dpi_ok) if res.dpi_total_checks else "—",
                    str(res.dpi_fail) if res.dpi_total_checks else "—",
                    str(res.dpi_blocked) if res.dpi_total_checks else "—",
                    f"{res.yt_ok}/{res.yt_total}" if res.yt_total else "—",
                    f"{(res.yt_video_kbps or res.yt_page_kbps):.0f}"
                    if (res.yt_video_kbps or res.yt_page_kbps) > 0
                    else "—",
                    f"{res.combined_score:.3f}",
                ]
            for col, value in enumerate(values):
                self.results_table.setItem(row, col, QTableWidgetItem(value))

        best = report.best_combined
        self.last_best = best
        modes = tuple(getattr(report, "modes", ()) or ())
        has_std = "standard" in modes
        has_dpi = "dpi" in modes
        parts = []
        if best:
            if has_std and has_dpi:
                parts.append(f"Итог (Standard + DPI + YouTube): {best}")
            elif has_std:
                parts.append(f"Итог (Standard + YouTube): {best}")
            else:
                parts.append(f"Лучшая DPI (как в service): {best}")
        if getattr(report, "best_standard", None):
            parts.append(f"Standard (как в service): {report.best_standard}")
        if getattr(report, "best_dpi", None) and has_std:
            parts.append(f"DPI (как в service): {report.best_dpi}")
        if getattr(report, "best_youtube", None):
            parts.append(f"YouTube: {report.best_youtube}")
        self.best_label.setText("    ".join(parts))
        if (
            getattr(report, "close_call", False)
            and report.runner_up
            and best
        ):
            warn = (
                f"⚠ {best} и {report.runner_up} почти равны "
                f"(разрыв {report.margin:.3f} — в пределах погрешности). "
                "Проверьте воспроизведение YouTube вручную."
            )
            self.best_label.setText(self.best_label.text() + "\n" + warn)
            self._log("Тест: " + warn)
        self.btn_switch_best.setEnabled(bool(best))
        if report.results_file:
            self._log("Результаты сохранены: " + report.results_file)

        if result.get("was_installed"):
            self._restore_service(result.get("was_strategy"))
        if result.get("find_switch") and best:
            self._switch_to_best(best)

    def _restore_service(self, strategy):
        if not strategy:
            self._log(
                "Служба была удалена для теста; переустановите стратегию вручную."
            )
            return
        name = strategy + ".bat" if not strategy.endswith(".bat") else strategy
        if os.path.exists(os.path.join(self.zapret_dir, name)):
            res = install_service(self.zapret_dir, name)
            self._log(
                f"Восстановление службы '{name}': {res.get('ok')}"
            )
            QTimer.singleShot(200, self.refresh_status)

    def _switch_to_best(self, best=None):
        best = best or self.last_best
        if not best:
            return
        name = best if best.endswith(".bat") else best + ".bat"
        if not os.path.exists(os.path.join(self.zapret_dir, name)):
            QMessageBox.critical(
                self, APP_TITLE, f"Файл стратегии не найден: {name}"
            )
            return
        if not winutil.is_admin():
            QMessageBox.warning(self, APP_TITLE, "Нужны права администратора")
            return

        def work():
            return install_service(self.zapret_dir, name)

        def done(res):
            self._log(f"Переключение на лучшую стратегию '{name}': {res}")
            if res.get("ok"):
                QMessageBox.information(
                    self, APP_TITLE, f"Переключено на: {name}"
                )
            else:
                QMessageBox.critical(
                    self,
                    APP_TITLE,
                    "Не удалось переключить: " + str(res.get("error")),
                )
            QTimer.singleShot(200, self.refresh_status)

        self._run_bg("переключение", work, done)

    def _find_best_and_switch(self):
        self._run_tests(find_switch=True)

    def _handle_test_progress(self, event, data):
        total = data.get("total") or 1
        if event == "strategy_start":
            index = data.get("index", 0)
            self.test_progress.setValue(int((index - 1) / total * 100))
            self.test_status.setText(f"[{index}/{total}] {data.get('name')}")
        elif event == "mode":
            self.test_status.setText(f"{data.get('name')} — {data.get('mode')}")
        elif event == "dpi_targets":
            self._log(f"DPI целей: {data.get('count')}")
        elif event == "youtube_probes":
            if data.get("has_video"):
                detail = (
                    f"видео 6 МБ + страница + обложка + CDN "
                    f"({data.get('kinds') or ''})"
                )
            else:
                detail = (
                    "видео НЕ проверяется: "
                    + (data.get("note") or "не удалось получить ссылку")
                )
            self._log(f"YouTube проверок: {data.get('count')} ({detail})")
        elif event == "phase":
            msg = data.get("message", "")
            self.test_status.setText(msg)
            if "повторный запуск" in msg or "ссылка на видео" in msg:
                self._log(msg)
        elif event == "mode_done":
            mode = data.get("mode")
            name = data.get("name", "")
            fails = data.get("failures") or []
            if mode == "standard":
                line = (f"{name}: Standard HTTP OK {data.get('ok', 0)}, "
                        f"ERR {data.get('err', 0)}, ping OK {data.get('ping_ok', 0)}, "
                        f"fail {data.get('ping_fail', 0)}")
            elif mode == "dpi":
                line = (f"{name}: DPI OK {data.get('ok', 0)}, FAIL {data.get('fail', 0)}, "
                        f"BLOCK {data.get('blocked', 0)}, UNSUP {data.get('unsupported', 0)}")
            elif mode == "youtube":
                line = (f"{name}: YouTube {data.get('ok', 0)}/{data.get('total', 0)}, "
                        f"{data.get('kbps', 0)} КБ/с")
            else:
                line = f"{name}: {mode}"
            if fails:
                line += " | " + "; ".join(str(f) for f in fails)
            self._log(line)
        elif event == "cancelled":
            self.test_status.setText("Отменено")
        elif event == "finished":
            self.test_progress.setValue(100)

    # ================================================================== #
    # threading
    # ================================================================== #
    def _refresh_busy(self):
        self.busy = bool(self._bg_active > 0 or self._test_active)

    def _run_bg(self, label, work, done, track_busy: bool = True):
        def runner():
            try:
                res = work()
                self.q.put(("done", label, done, res))
            except Exception as exc:  # pragma: no cover - UI feedback
                self.q.put(("error", label, done, exc))

        if track_busy:
            self._bg_active += 1
            self._refresh_busy()
        self.statusBar().showMessage(label + "…")
        threading.Thread(target=runner, daemon=True).start()

    def _drain_queue(self):
        try:
            while True:
                item = self.q.get_nowait()
                kind = item[0]
                if kind == "test_progress":
                    self._handle_test_progress(item[1], item[2])
                elif kind == "zapret_install_status":
                    self.update_status.setText(str(item[1]))
                    self.statusBar().showMessage(str(item[1]))
                elif kind == "zapret_install_progress":
                    done_b, total_b = item[1], item[2]
                    if total_b:
                        text = (
                            "Скачивание Zapret… "
                            f"{min(100, int(done_b * 100 / total_b))}% "
                            f"({done_b / 1048576:.1f} / {total_b / 1048576:.1f} МБ)"
                        )
                    else:
                        text = f"Скачивание Zapret… {done_b / 1048576:.1f} МБ"
                    self.update_status.setText(text)
                    self.statusBar().showMessage(text)
                elif kind == "app_update_status":
                    self.app_update_info_label.setText(str(item[1]))
                    self.statusBar().showMessage(str(item[1]))
                elif kind == "app_update_progress":
                    done_b, total_b = item[1], item[2]
                    if total_b:
                        text = (
                            "Скачивание обновления ZapretGUI… "
                            f"{min(100, int(done_b * 100 / total_b))}% "
                            f"({done_b / 1048576:.1f} / {total_b / 1048576:.1f} МБ)"
                        )
                    else:
                        text = f"Скачивание обновления ZapretGUI… {done_b / 1048576:.1f} МБ"
                    self.app_update_info_label.setText(text)
                    self.statusBar().showMessage(text)
                elif kind == "done":
                    _, label, done, res = item
                    if label != "тест":
                        self._bg_active = max(0, self._bg_active - 1)
                        self._refresh_busy()
                    self.statusBar().showMessage("Готово")
                    try:
                        done(res)
                    except Exception as exc:
                        self._log("Ошибка обработки: " + str(exc))
                elif kind == "error":
                    _, label, done, err = item
                    if label == "тест":
                        self._test_active = False
                        self.btn_cancel.setEnabled(False)
                        self.btn_test.setEnabled(True)
                        self.btn_find_switch.setEnabled(True)
                    else:
                        self._bg_active = max(0, self._bg_active - 1)
                    self._refresh_busy()
                    self.statusBar().showMessage("Ошибка")
                    self._log(f"[{label}] ошибка: {err}")
                    QMessageBox.critical(self, APP_TITLE, f"{label}: {err}")
                elif kind == "log":
                    self._log(item[1])
        except queue.Empty:
            pass

    def _log(self, msg: str):
        self.log_view.appendPlainText(str(msg))


def _apply_windows11(app: QApplication):
    # native Windows 11 Fluent style; fall back gracefully
    for name in ("windows11", "windowsvista", "Fusion", "Windows"):
        if app.setStyle(name) is not None:
            break
    app.setApplicationName(APP_TITLE)
    app.setOrganizationName(APP_TITLE)
    apply_theme(app)


def run(zapret_dir: str | None = None) -> int:
    app = QApplication.instance() or QApplication([])
    _apply_windows11(app)
    win = ZapretGUI(zapret_dir)
    win.show()
    return app.exec()
