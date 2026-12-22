"""Main window of CAN Battery Monitor."""
from __future__ import annotations

import math
import time
from collections import deque

import config
import recorder
import styles
from app_icon import make_icon
from chart import SCHEMES, BarChart, ChartGroup
from can_adapter import AdapterError, CanAdapter, list_serial_ports
from can_frame import FrameParseError, format_frame, parse_text_frame
from i18n import available_languages, get_language, set_language, tr
from protocols import create_store, protocol_settings

from PySide6.QtCore import QPointF, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QButtonGroup, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QMainWindow, QMessageBox, QPlainTextEdit, QPushButton,
    QScrollArea, QSplitter, QVBoxLayout, QWidget,
)

DEMO_KEY = "__demo__"          # data of the DEMO item in the COM port list
ALL_KEY = 0                    # data of the "All batteries" item (real batteries are 1..99)
NO_VALUE = "--"                # shown when a value is not available

# Kinds of log lines
RX, TX, SYS, ERR, WARN = range(5)
_LOG_COLORS = {
    RX: styles.GREEN,
    TX: styles.BLUE_TX,
    SYS: styles.TEXT_MUTED,
    ERR: styles.RED,
    WARN: styles.AMBER,
}

# Order of the values in the "Pack ..." line and in the extra details line
_SUMMARY_ORDER = ["pack", "delta", "current", "soc", "soh", "temp_avg"]
_DETAILS_ORDER = ["charge_limit", "discharge_limit", "requests", "flags", "modules", "vendor"]


class ChevronComboBox(QComboBox):
    """QComboBox with a drop-down arrow drawn in code."""

    about_to_show = Signal()

    def __init__(self, chevron_color: str = styles.TEXT_LABEL, parent=None) -> None:
        super().__init__(parent)
        self._chevron_color = chevron_color

    def showPopup(self) -> None:
        self.about_to_show.emit()
        super().showPopup()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = QColor(self._chevron_color if self.isEnabled() else styles.TEXT_MUTED)
        pen = QPen(color, 1.7)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        cx = self.width() - 15
        cy = self.height() / 2
        painter.drawPolyline(QPolygonF([
            QPointF(cx - 3.5, cy - 1.5), QPointF(cx, cy + 2.0), QPointF(cx + 3.5, cy - 1.5),
        ]))


class Lamp(QLabel):
    """Round activity lamp: gray (no data), green (value just received), orange (stale)."""

    _COLORS = {"idle": styles.LED_IDLE, "active": styles.LED_ACTIVE, "stale": styles.LED_STALE}

    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(styles.LED_SIZE, styles.LED_SIZE)
        self._state = ""
        self.set_state("idle")

    def set_state(self, state: str) -> None:
        if state != self._state:
            self._state = state
            self.setStyleSheet(styles.led_style(self._COLORS[state]))


class ValueRow(QFrame):
    """Compact row: activity lamp and name on the left, value on the right."""

    def __init__(self, name: str) -> None:
        super().__init__()
        self.setObjectName("row")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(styles.ROW_PAD_H, styles.ROW_PAD_V,
                                  styles.ROW_PAD_H, styles.ROW_PAD_V)
        layout.setSpacing(0)
        self._lamp = Lamp()
        self._name = QLabel(name)
        self._name.setObjectName("rowName")
        self._value = QLabel(NO_VALUE)
        self._value.setObjectName("rowValue")
        self._value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._lamp, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addSpacing(8)
        layout.addWidget(self._name)
        layout.addStretch(1)
        layout.addWidget(self._value)
        self._state = ""

    def set_name(self, name: str) -> None:
        self._name.setText(name)

    def set_lamp(self, state: str) -> None:
        self._lamp.set_state(state)

    def set_value(self, text: str, state: str = "") -> None:
        """state: "" (normal), "warn" (suspicious), "max" (highest) or "min" (lowest)."""
        if self._value.text() != text:
            self._value.setText(text)
        if state != self._state:
            self._state = state
            self._value.setProperty("state", state)
            style = self._value.style()
            style.unpolish(self._value)
            style.polish(self._value)


class TableCell(QFrame):
    """Compact table cell of the "All batteries" view: activity lamp and a value."""

    def __init__(self, min_width: int) -> None:
        super().__init__()
        self.setObjectName("tblCell")
        self.setMinimumWidth(min_width)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(5, 3, 5, 3)
        layout.setSpacing(4)
        self._lamp = Lamp()
        self._value = QLabel(NO_VALUE)
        self._value.setObjectName("tblValue")
        self._value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._lamp, 0, Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._value, 1)
        self._state = ""

    def set_lamp(self, state: str) -> None:
        self._lamp.set_state(state)

    def set_value(self, text: str, state: str = "") -> None:
        """state: "" (normal), "warn" (suspicious), "max" (highest) or "min" (lowest)."""
        if self._value.text() != text:
            self._value.setText(text)
        if state != self._state:
            self._state = state
            self._value.setProperty("state", state)
            style = self._value.style()
            style.unpolish(self._value)
            style.polish(self._value)


# Minimum widths (pixels) of the table columns
COL_NAME, COL_PACK, COL_DELTA, COL_CELL, COL_TEMP = 104, 50, 52, 54, 52


def _number_part(text: str | None) -> str:
    """'52.8 V' -> '52.8' (the table headers already show the units); None -> NO_VALUE."""
    return text.split(" ")[0] if text else NO_VALUE


def _divider() -> QFrame:
    line = QFrame()
    line.setObjectName("divider")
    line.setFixedHeight(1)
    return line


def _clear_layout(layout) -> None:
    """Remove and delete all widgets of a layout."""
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()


def _extreme_states(values: list) -> list[str]:
    """For a list of numbers (None = no value) return "max" / "min" / "" for every item.

    The highest value is marked "max", the lowest "min". Nothing is marked when fewer than two
    values exist or all values are equal.
    """
    valid = [v for v in values if v is not None]
    if len(valid) < 2 or max(valid) == min(valid):
        return [""] * len(values)
    hi, lo = max(valid), min(valid)
    return ["max" if v == hi else "min" if v == lo else "" for v in values]


def _lamp_state(seen: float | None, now: float) -> str:
    """Lamp state from the time (monotonic) when the value was last received."""
    if seen is None:
        return "idle"
    age = now - seen
    if age <= config.INDICATOR_FLASH_S:
        return "active"
    if age >= config.INDICATOR_STALE_TIMEOUT_S:
        return "stale"
    return "idle"


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self._settings = QSettings("DeyeCan", "CANBatteryMonitor")
        saved_language = str(self._settings.value("language", config.DEFAULT_LANGUAGE))
        set_language(saved_language)
        # what "All batteries" shows ("chart" / "table") and the bar color scheme
        self._all_view = str(self._settings.value("all_view", config.CHART_DEFAULT_VIEW))
        if self._all_view not in ("chart", "table"):
            self._all_view = "chart"
        self._chart_scheme = str(self._settings.value("chart_scheme", config.CHART_COLOR_SCHEME))
        if self._chart_scheme not in SCHEMES:
            self._chart_scheme = "coolwarm"

        self.setWindowIcon(make_icon())
        self.resize(*styles.WINDOW_SIZE)

        self._adapter = CanAdapter(self)
        self._protocol_key = config.DEFAULT_PROTOCOL
        self._store = create_store(self._protocol_key)
        self._recorder = recorder.Recorder()
        self._selected: int = ALL_KEY          # ALL_KEY or the number of the shown battery
        self._ov_rows: dict[int, dict] = {}    # widgets of the "All batteries" tables by battery
        self._ov_names: dict[int, list] = {}   # battery name labels of both tables by battery
        self._rx_count = 0
        self._tx_count = 0
        self._warned_high_address = False
        self._status: tuple[str, str | None] = ("disconnected", None)
        self._cell_count = config.CELL_COUNT_DEFAULT
        self._temp_count = config.TEMP_COUNT_DEFAULT
        self._cell_rows: list[ValueRow] = []
        self._temp_rows: list[ValueRow] = []
        self._log_lines: deque[str] = deque(maxlen=config.LOG_FILE_BUFFER_LINES)
        self._formats = self._make_formats()

        self._build_ui()
        self._connect_signals()

        self._refresh_ports()
        self._bitrate_combo.setCurrentIndex(max(0, self._bitrate_combo.findData(
            protocol_settings(self._protocol_key)["can_bitrate_kbps"])))
        self._rebuild_cells()
        self._rebuild_temps()
        self._reset_battery_combo()
        self._apply_protocol_ui()
        self._retranslate()
        self._refresh_counter()
        self._refresh_values()
        self._refresh_indicators()
        self._log(SYS, tr("msg_waiting"))

    # ====================================================================
    # User interface
    # ====================================================================
    @staticmethod
    def _make_formats() -> dict:
        """Text formats (colors) of the log line kinds."""
        formats = {}
        for kind, color in _LOG_COLORS.items():
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            formats[kind] = fmt
        return formats

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        root_layout = QVBoxLayout(root)
        root_layout.setContentsMargins(styles.MARGIN, styles.MARGIN, styles.MARGIN, styles.MARGIN)
        root_layout.setSpacing(0)

        self._splitter = QSplitter(Qt.Orientation.Vertical)
        self._splitter.setChildrenCollapsible(False)
        self._splitter.setHandleWidth(5)
        self._splitter.addWidget(self._build_top())
        self._splitter.addWidget(self._build_log())
        self._splitter.setStretchFactor(0, 1)
        self._splitter.setStretchFactor(1, 0)
        root_layout.addWidget(self._splitter)

        total = styles.WINDOW_SIZE[1] - 2 * styles.MARGIN
        self._splitter.setSizes([total - styles.LOG_INITIAL_HEIGHT, styles.LOG_INITIAL_HEIGHT])

    def _build_top(self) -> QWidget:
        """Upper part (scrollable, so 32 cells and 10 sensors always fit)."""
        content = QWidget()
        content.setObjectName("topContent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 6, styles.GAP_GROUP)
        layout.setSpacing(styles.GAP_GROUP)

        # --- title and language ---
        title_row = QHBoxLayout()
        self._title = QLabel()
        self._title.setObjectName("title")
        self._lang_combo = ChevronComboBox()
        self._lang_combo.setObjectName("inputCombo")
        self._lang_combo.setFixedHeight(styles.SMALL_CONTROL_HEIGHT)
        self._lang_combo.setMinimumWidth(130)
        for code, name in available_languages().items():
            self._lang_combo.addItem(name, code)
        self._lang_combo.setCurrentIndex(max(0, self._lang_combo.findData(get_language())))
        title_row.addWidget(self._title)
        title_row.addStretch(1)
        title_row.addWidget(self._lang_combo)
        layout.addLayout(title_row)

        # --- connection: port, protocol, speed; packet counter ---
        conn_row = QHBoxLayout()
        grid = QGridLayout()
        grid.setHorizontalSpacing(styles.GAP_GROUP)
        grid.setVerticalSpacing(4)

        port_caption_row = QHBoxLayout()
        port_caption_row.setSpacing(6)
        self._port_caption = QLabel()
        self._port_caption.setObjectName("caption")
        self._status_dot = QLabel("●")
        self._status_text = QLabel()
        self._status_text.setObjectName("statusText")
        port_caption_row.addWidget(self._port_caption)
        port_caption_row.addSpacing(8)
        port_caption_row.addWidget(self._status_dot)
        port_caption_row.addWidget(self._status_text)
        port_caption_row.addStretch(1)
        grid.addLayout(port_caption_row, 0, 0, 1, 2)

        self._port_combo = ChevronComboBox()
        self._port_combo.setObjectName("inputCombo")
        self._port_combo.setFixedHeight(styles.CONTROL_HEIGHT)
        self._port_combo.setMinimumWidth(210)
        self._connect_btn = QPushButton()
        self._connect_btn.setObjectName("primary")
        self._connect_btn.setFixedHeight(styles.CONTROL_HEIGHT)
        self._connect_btn.setMinimumWidth(120)
        grid.addWidget(self._port_combo, 1, 0)
        grid.addWidget(self._connect_btn, 1, 1)

        self._protocol_caption = QLabel()
        self._protocol_caption.setObjectName("caption")
        self._bitrate_caption = QLabel()
        self._bitrate_caption.setObjectName("caption")
        grid.addWidget(self._protocol_caption, 2, 0)
        grid.addWidget(self._bitrate_caption, 2, 1)

        self._protocol_combo = ChevronComboBox()
        self._protocol_combo.setObjectName("inputCombo")
        self._protocol_combo.setFixedHeight(styles.CONTROL_HEIGHT)
        self._protocol_combo.setMinimumWidth(210)
        for key, settings in config.PROTOCOLS.items():
            self._protocol_combo.addItem(settings["name"], key)
        self._protocol_combo.setCurrentIndex(self._protocol_combo.findData(self._protocol_key))
        self._bitrate_combo = ChevronComboBox()
        self._bitrate_combo.setObjectName("inputCombo")
        self._bitrate_combo.setFixedHeight(styles.CONTROL_HEIGHT)
        self._bitrate_combo.setMinimumWidth(120)
        for kbps in config.CAN_BITRATES_KBPS:
            self._bitrate_combo.addItem("", kbps)      # texts are set in _retranslate()
        grid.addWidget(self._protocol_combo, 3, 0)
        grid.addWidget(self._bitrate_combo, 3, 1)

        right = QVBoxLayout()
        right.setSpacing(2)
        self._counter_caption = QLabel()
        self._counter_caption.setObjectName("caption")
        self._counter_caption.setAlignment(Qt.AlignmentFlag.AlignRight)
        self._counter = QLabel("0000")
        self._counter.setObjectName("counter")
        self._counter.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._counter.setMinimumWidth(130)
        right.addWidget(self._counter_caption)
        right.addWidget(self._counter)
        right.addStretch(1)

        conn_row.addLayout(grid)
        conn_row.addStretch(1)
        conn_row.addLayout(right)
        layout.addLayout(conn_row)
        layout.addWidget(_divider())

        # --- battery selector, pack line and cell count ---
        header = QHBoxLayout()
        header.setSpacing(styles.GAP_GROUP)
        self._cells_title = QLabel()
        self._cells_title.setObjectName("section")
        self._cells_count_combo = self._make_count_combo(config.CELL_COUNT_MAX, self._cell_count)
        self._pack_lamp = Lamp()
        self._pack_info = QLabel()
        self._pack_info.setObjectName("packInfo")
        self._battery_combo = ChevronComboBox(chevron_color=styles.TEXT)
        self._battery_combo.setObjectName("blueCombo")
        self._battery_combo.setFixedHeight(styles.CONTROL_HEIGHT)
        self._battery_combo.setMinimumWidth(200)
        header.addWidget(self._cells_title)
        header.addWidget(self._cells_count_combo)
        header.addStretch(1)
        header.addWidget(self._pack_lamp, 0, Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self._pack_info)
        # "All batteries" view: chart / table switch and the bar color scheme
        self._view_chart_chip = QPushButton()
        self._view_table_chip = QPushButton()
        self._view_group = QButtonGroup(self)
        self._view_group.setExclusive(True)
        for chip in (self._view_chart_chip, self._view_table_chip):
            chip.setObjectName("chip")
            chip.setCheckable(True)
            chip.setFixedHeight(styles.SMALL_CONTROL_HEIGHT)
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
            self._view_group.addButton(chip)
            header.addWidget(chip)
        (self._view_chart_chip if self._all_view == "chart"
         else self._view_table_chip).setChecked(True)
        self._scheme_combo = ChevronComboBox()
        self._scheme_combo.setObjectName("inputCombo")
        self._scheme_combo.setFixedHeight(styles.SMALL_CONTROL_HEIGHT)
        self._scheme_combo.setMinimumWidth(190)
        for scheme in SCHEMES:
            self._scheme_combo.addItem("", scheme)      # texts are set in _retranslate()
        self._scheme_combo.setCurrentIndex(self._scheme_combo.findData(self._chart_scheme))
        header.addWidget(self._scheme_combo)
        header.addWidget(self._battery_combo)
        layout.addLayout(header)

        self._details_label = QLabel()
        self._details_label.setObjectName("packDetails")
        self._details_label.setWordWrap(True)
        self._details_label.setVisible(False)
        layout.addWidget(self._details_label)

        # --- "All batteries": voltage table (one row per battery) ---
        self._overview_scroll, self._ov_content, self._ov_grid = self._make_table()
        layout.addWidget(self._overview_scroll)
        # --- "All batteries": voltage bar chart ---
        self._volt_chart = BarChart(
            config.CHART_VOLT_STEP_MV,
            fmt_value=lambda v: f"{v / 1000:.3f} V",
            fmt_tick=lambda v: f"{v / 1000:.3f}")
        self._volt_chart.setFixedHeight(config.CHART_VOLT_HEIGHT)
        self._volt_chart.set_scheme(self._chart_scheme)
        layout.addWidget(self._volt_chart)

        # --- cells of one battery (rebuilt when the count changes) ---
        self._cells_box = QWidget()
        self._cells_grid = QGridLayout(self._cells_box)
        self._cells_grid.setContentsMargins(0, 0, 0, 0)
        self._cells_grid.setHorizontalSpacing(styles.COL_GAP)
        self._cells_grid.setVerticalSpacing(styles.ROW_GAP)
        layout.addWidget(self._cells_box)

        # --- temperature sensors of one battery and their count ---
        self._temps_header_box = QWidget()
        temp_header = QHBoxLayout(self._temps_header_box)
        temp_header.setContentsMargins(0, 0, 0, 0)
        temp_header.setSpacing(styles.GAP_GROUP)
        self._temps_title = QLabel()
        self._temps_title.setObjectName("section")
        self._temps_count_combo = self._make_count_combo(config.TEMP_COUNT_MAX, self._temp_count)
        temp_header.addWidget(self._temps_title)
        temp_header.addWidget(self._temps_count_combo)
        temp_header.addStretch(1)
        layout.addWidget(self._temps_header_box)
        # --- "All batteries": temperature table ---
        self._tov_scroll, self._tov_content, self._tov_grid = self._make_table()
        layout.addWidget(self._tov_scroll)
        # --- "All batteries": temperature bar chart ---
        self._temp_chart = BarChart(
            config.CHART_TEMP_STEP_C,
            fmt_value=lambda v: f"{v} \u00B0C",
            fmt_tick=lambda v: str(v))
        self._temp_chart.setFixedHeight(config.CHART_TEMP_HEIGHT)
        self._temp_chart.set_scheme(self._chart_scheme)
        layout.addWidget(self._temp_chart)
        self._temps_box = QWidget()
        self._temps_grid = QGridLayout(self._temps_box)
        self._temps_grid.setContentsMargins(0, 0, 0, 0)
        self._temps_grid.setHorizontalSpacing(styles.COL_GAP)
        self._temps_grid.setVerticalSpacing(styles.ROW_GAP)
        layout.addWidget(self._temps_box)

        # --- command buttons ---
        buttons = QHBoxLayout()
        buttons.setSpacing(styles.COL_GAP)
        self._reset_btn = QPushButton()
        self._reset_btn.setObjectName("primary")
        self._info_btn = QPushButton()
        for button in (self._reset_btn, self._info_btn):
            button.setFixedHeight(styles.CONTROL_HEIGHT)
            buttons.addWidget(button, 1)
        layout.addLayout(buttons)
        layout.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        return scroll

    @staticmethod
    def _make_table() -> tuple:
        """Scrollable grid for an "All batteries" table: returns (scroll area, content, grid)."""
        content = QWidget()
        content.setObjectName("ovContent")
        grid = QGridLayout(content)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(3)
        grid.setVerticalSpacing(3)
        scroll = QScrollArea()
        scroll.setObjectName("overview")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(content)
        return scroll, content, grid

    @staticmethod
    def _make_count_combo(maximum: int, current: int) -> ChevronComboBox:
        """Small drop-down with the numbers 1..maximum."""
        combo = ChevronComboBox()
        combo.setObjectName("inputCombo")
        combo.setFixedHeight(styles.SMALL_CONTROL_HEIGHT)
        combo.setMinimumWidth(72)
        for n in range(1, maximum + 1):
            combo.addItem(str(n), n)
        combo.setCurrentIndex(combo.findData(current))
        combo.setMaxVisibleItems(12)
        return combo

    def _build_log(self) -> QWidget:
        widget = QWidget()
        widget.setMinimumHeight(styles.LOG_MIN_HEIGHT)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, styles.GAP_GROUP, 0, 0)
        layout.setSpacing(6)

        header = QHBoxLayout()
        header.setSpacing(6)
        self._log_title = QLabel()
        self._log_title.setObjectName("section")
        # green "save" buttons first, then the log display switches
        self._save_cells_chip = QPushButton()
        self._record_chip = QPushButton()
        self._save_log_chip = QPushButton()
        self._raw_chip = QPushButton()
        self._scroll_chip = QPushButton()
        self._clear_chip = QPushButton()
        for chip in (self._save_cells_chip, self._record_chip, self._save_log_chip):
            chip.setObjectName("chipGreen")
            chip.setProperty("recording", False)
        for chip in (self._raw_chip, self._scroll_chip, self._clear_chip):
            chip.setObjectName("chip")
        for chip in (self._save_cells_chip, self._record_chip, self._save_log_chip,
                     self._raw_chip, self._scroll_chip, self._clear_chip):
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
        self._raw_chip.setCheckable(True)
        self._scroll_chip.setCheckable(True)
        self._scroll_chip.setChecked(True)
        header.addWidget(self._log_title)
        header.addStretch(1)
        for chip in (self._save_cells_chip, self._record_chip, self._save_log_chip,
                     self._raw_chip, self._scroll_chip, self._clear_chip):
            header.addWidget(chip)
        layout.addLayout(header)

        self._console = QPlainTextEdit()
        self._console.setObjectName("console")
        self._console.setReadOnly(True)
        self._console.setMaximumBlockCount(config.MAX_LOG_LINES)
        self._console.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self._console.document().setDocumentMargin(6)
        self._console.setMinimumHeight(40)
        self._console.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        layout.addWidget(self._console, 1)

        send_row = QHBoxLayout()
        send_row.setSpacing(6)
        self._cmd_input = QLineEdit()
        self._cmd_input.setFixedHeight(styles.CONTROL_HEIGHT - 4)
        self._cmd_send = QPushButton()
        self._cmd_send.setFixedHeight(styles.CONTROL_HEIGHT - 4)
        send_row.addWidget(self._cmd_input, 1)
        send_row.addWidget(self._cmd_send)
        layout.addLayout(send_row)
        return widget

    def _connect_signals(self) -> None:
        self._lang_combo.currentIndexChanged.connect(self._on_language_changed)
        self._connect_btn.clicked.connect(self._on_connect_clicked)
        self._port_combo.about_to_show.connect(self._refresh_ports)
        self._protocol_combo.currentIndexChanged.connect(self._on_protocol_changed)
        self._cells_count_combo.currentIndexChanged.connect(self._on_cell_count_changed)
        self._temps_count_combo.currentIndexChanged.connect(self._on_temp_count_changed)
        self._battery_combo.currentIndexChanged.connect(self._on_battery_changed)
        self._view_chart_chip.toggled.connect(self._on_view_changed)
        self._scheme_combo.currentIndexChanged.connect(self._on_scheme_changed)
        self._reset_btn.clicked.connect(
            lambda: self._send_text(config.CMD_RESET_TEXT, notify=True))
        self._info_btn.clicked.connect(
            lambda: self._send_text(config.CMD_REQUEST_INFO_TEXT, notify=True))
        self._cmd_send.clicked.connect(self._on_manual_send)
        self._cmd_input.returnPressed.connect(self._on_manual_send)
        self._clear_chip.clicked.connect(self._clear_log)
        self._scroll_chip.toggled.connect(self._on_autoscroll_toggled)
        self._raw_chip.toggled.connect(self._adapter.set_raw_debug)
        self._save_cells_chip.clicked.connect(self._on_save_cells)
        self._record_chip.clicked.connect(self._on_toggle_record)
        self._save_log_chip.clicked.connect(self._on_save_log)
        self._console.customContextMenuRequested.connect(self._show_console_menu)

        self._adapter.frames_received.connect(self._on_frames)
        self._adapter.frames_rejected.connect(self._on_rejected)
        self._adapter.link_error.connect(self._on_link_error)
        self._adapter.raw_received.connect(lambda data: self._log_raw("RAW <-", data))
        self._adapter.raw_sent.connect(lambda data: self._log_raw("RAW ->", data))

        # once per second: battery "offline" labels
        self._online_timer = QTimer(self)
        self._online_timer.setInterval(1000)
        self._online_timer.timeout.connect(self._refresh_online_labels)
        self._online_timer.start()
        # activity lamps
        self._lamp_timer = QTimer(self)
        self._lamp_timer.setInterval(config.INDICATOR_REFRESH_MS)
        self._lamp_timer.timeout.connect(self._refresh_indicators)
        self._lamp_timer.start()
        # recording of the values to a file
        self._record_timer = QTimer(self)
        self._record_timer.setInterval(int(config.RECORD_INTERVAL_S * 1000))
        self._record_timer.timeout.connect(self._on_record_tick)

    # ====================================================================
    # Language
    # ====================================================================
    def _on_language_changed(self, index: int) -> None:
        code = self._lang_combo.itemData(index)
        if not code:
            return
        set_language(code)
        try:
            self._settings.setValue("language", code)
        except Exception:
            pass     # the choice is simply not remembered
        self._retranslate()

    def _retranslate(self) -> None:
        """Apply the current language to every text of the window."""
        self.setWindowTitle(f"{tr('app_title')} v{config.VERSION}")
        self._title.setText(tr("app_title"))
        self._lang_combo.setToolTip(tr("language_tip"))
        self._port_caption.setText(tr("com_port"))
        self._protocol_caption.setText(tr("can_protocol"))
        self._bitrate_caption.setText(tr("can_bitrate"))
        self._bitrate_combo.setToolTip(tr("bitrate_tip"))
        for i in range(self._bitrate_combo.count()):
            self._bitrate_combo.setItemText(
                i, tr("bitrate_item", kbps=self._bitrate_combo.itemData(i)))
        self._connect_btn.setText(tr("disconnect") if self._adapter.is_open else tr("connect"))
        self._counter_caption.setText(tr("packets"))
        self._apply_status()

        self._view_chart_chip.setText(tr("view_chart"))
        self._view_table_chip.setText(tr("view_table"))
        self._scheme_combo.setToolTip(tr("chart_scheme_tip"))
        for i in range(self._scheme_combo.count()):
            self._scheme_combo.setItemText(
                i, tr(f"chart_scheme_{self._scheme_combo.itemData(i)}"))
        self._cells_title.setText(tr("battery_cells"))
        self._cells_count_combo.setToolTip(tr("cells_count_tip"))
        self._temps_title.setText(tr("temp_sensors"))
        self._temps_count_combo.setToolTip(tr("temps_count_tip"))
        for i, row in enumerate(self._cell_rows):
            row.set_name(tr("cell", n=i + 1))
        for i, row in enumerate(self._temp_rows):
            row.set_name(tr("temp", n=i + 1))
        self._refresh_online_labels()
        self._reset_btn.setText(tr("btn_reset"))
        self._info_btn.setText(tr("btn_info"))

        self._log_title.setText(tr("log_title"))
        self._save_cells_chip.setText(tr("chip_save_cells"))
        self._record_chip.setText(tr("chip_stop_rec") if self._recorder.active
                                  else tr("chip_start_rec"))
        self._save_log_chip.setText(tr("chip_save_log"))
        self._raw_chip.setText(tr("chip_raw"))
        self._raw_chip.setToolTip(tr("raw_tip"))
        self._scroll_chip.setText(tr("chip_scroll"))
        self._clear_chip.setText(tr("chip_clear"))
        self._cmd_input.setPlaceholderText(tr("cmd_placeholder"))
        self._cmd_send.setText(tr("btn_send"))
        self._rebuild_overview()
        self._refresh_values()

    # ====================================================================
    # Cells and temperatures: counts and rows
    # ====================================================================
    def _on_cell_count_changed(self, index: int) -> None:
        self._cell_count = self._cells_count_combo.itemData(index)
        self._rebuild_cells()
        self._rebuild_overview()
        self._refresh_values()

    def _on_temp_count_changed(self, index: int) -> None:
        self._temp_count = self._temps_count_combo.itemData(index)
        self._rebuild_temps()
        self._rebuild_overview()
        self._refresh_values()

    def _rebuild_cells(self) -> None:
        """Create the cell rows: two columns up to 16 cells, four columns above."""
        _clear_layout(self._cells_grid)
        columns = (config.CELL_COLUMNS_SMALL if self._cell_count <= 16
                   else config.CELL_COLUMNS_LARGE)
        per_column = math.ceil(self._cell_count / columns)
        self._cell_rows = []
        for i in range(self._cell_count):
            row = ValueRow(tr("cell", n=i + 1))
            self._cell_rows.append(row)
            self._cells_grid.addWidget(row, i % per_column, i // per_column)
        for column in range(config.CELL_COLUMNS_LARGE):
            self._cells_grid.setColumnStretch(column, 1 if column < columns else 0)

    def _rebuild_temps(self) -> None:
        """Create the temperature rows in two columns."""
        _clear_layout(self._temps_grid)
        self._temp_rows = []
        for i in range(self._temp_count):
            row = ValueRow(tr("temp", n=i + 1))
            self._temp_rows.append(row)
            self._temps_grid.addWidget(row, i // 2, i % 2)
        self._temps_grid.setColumnStretch(0, 1)
        self._temps_grid.setColumnStretch(1, 1)

    # ====================================================================
    # Protocol selection
    # ====================================================================
    def _on_protocol_changed(self, index: int) -> None:
        key = self._protocol_combo.itemData(index)
        if key is None or key == self._protocol_key:
            return
        self._protocol_key = key
        self._store = create_store(key)
        self._reset_battery_combo()
        # the speed of the protocol becomes the selected speed
        default = protocol_settings(key)["can_bitrate_kbps"]
        self._bitrate_combo.setCurrentIndex(max(0, self._bitrate_combo.findData(default)))
        self._apply_protocol_ui()
        self._refresh_values()

    def _apply_protocol_ui(self) -> None:
        """Show the command buttons only for protocols that support them."""
        supported = protocol_settings(self._protocol_key)["supports_commands"]
        self._reset_btn.setVisible(supported)
        self._info_btn.setVisible(supported)

    # ====================================================================
    # Log
    # ====================================================================
    def _log(self, kind: int, text: str) -> None:
        self._log_many([(kind, text)])

    def _log_many(self, items: list[tuple[int, str]]) -> None:
        if not items:
            return
        doc = self._console.document()
        cursor = QTextCursor(doc)
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.beginEditBlock()
        for kind, text in items:
            if doc.characterCount() > 1:
                cursor.insertBlock()
            cursor.insertText(text, self._formats[kind])
            self._log_lines.append(text)
        cursor.endEditBlock()
        if self._scroll_chip.isChecked():
            bar = self._console.verticalScrollBar()
            bar.setValue(bar.maximum())

    def _log_raw(self, prefix: str, data: bytes) -> None:
        if not self._raw_chip.isChecked():
            return
        items = []
        for i in range(0, len(data), 32):
            chunk = data[i:i + 32]
            items.append((SYS, f"{prefix} {chunk.hex(' ').upper()}"))
        self._log_many(items)

    def _clear_log(self) -> None:
        """Clear the log on the screen and the copy kept for "Save log to file"."""
        self._console.clear()
        self._log_lines.clear()

    def _on_autoscroll_toggled(self, checked: bool) -> None:
        if checked:
            bar = self._console.verticalScrollBar()
            bar.setValue(bar.maximum())

    def _show_console_menu(self, pos) -> None:
        menu = self._console.createStandardContextMenu()
        cursor = self._console.cursorForPosition(pos)
        line_text = cursor.block().text()
        menu.addSeparator()
        copy_line = menu.addAction(tr("ctx_copy_line"))
        copy_line.setEnabled(bool(line_text))
        copy_line.triggered.connect(lambda: QApplication.clipboard().setText(line_text))
        menu.addAction(tr("ctx_clear_log"), self._clear_log)
        menu.exec(self._console.mapToGlobal(pos))

    # ====================================================================
    # Connection
    # ====================================================================
    def _refresh_ports(self) -> None:
        if self._adapter.is_open:
            return
        current = self._port_combo.currentData()
        self._port_combo.blockSignals(True)
        self._port_combo.clear()
        for device, description in list_serial_ports():
            self._port_combo.addItem(device, device)
            index = self._port_combo.count() - 1
            if description:
                self._port_combo.setItemData(index, description, Qt.ItemDataRole.ToolTipRole)
        self._port_combo.addItem(config.DEMO_PORT_LABEL, DEMO_KEY)
        index = self._port_combo.findData(current) if current is not None else -1
        self._port_combo.setCurrentIndex(index if index >= 0 else 0)
        self._port_combo.blockSignals(False)

    def _set_connection_controls(self, connected: bool) -> None:
        """Lock (gray out) the port, protocol and speed lists while connected."""
        self._port_combo.setEnabled(not connected)
        self._protocol_combo.setEnabled(not connected)
        self._bitrate_combo.setEnabled(not connected)
        self._connect_btn.setText(tr("disconnect") if connected else tr("connect"))

    def _on_connect_clicked(self) -> None:
        if self._adapter.is_open:
            self._disconnect("disconnected")
            return

        key = self._port_combo.currentData()
        if key is None:
            self._set_status("error", "status_no_port")
            self._log(ERR, tr("msg_no_port"))
            return
        demo = key == DEMO_KEY
        if demo and self._protocol_key != config.DEMO_PROTOCOL:
            # DEMO emulates Deye HVMU only
            self._protocol_combo.setCurrentIndex(
                self._protocol_combo.findData(config.DEMO_PROTOCOL))
            self._log(WARN, tr("msg_demo_protocol"))
        settings = protocol_settings(self._protocol_key)
        kbps = self._bitrate_combo.currentData()
        try:
            self._adapter.open(str(key), settings["serial_baudrate"], kbps,
                               settings["extended_frames"], demo=demo)
        except AdapterError as exc:
            self._set_status("error")
            self._log(ERR, tr(exc.key, **exc.params))
            return

        self._reset_session_data()
        self._set_connection_controls(True)
        if demo:
            self._set_status("demo")
            self._log(WARN, tr("msg_demo"))
        else:
            self._set_status("connected")
            if config.SEND_INIT_ON_CONNECT:
                self._log(SYS, tr("msg_connected_init", port=key,
                                  baud=settings["serial_baudrate"], kbps=kbps))
            else:
                self._log(SYS, tr("msg_connected", port=key, baud=settings["serial_baudrate"]))

    def _disconnect(self, status: str) -> None:
        self._adapter.close()
        if self._recorder.active:
            self._stop_recording(auto=True)
        self._reset_session_data()
        self._set_connection_controls(False)
        self._set_status(status)
        if status == "disconnected":
            self._log(SYS, tr("msg_disconnected"))

    def _on_link_error(self, key: str, params) -> None:
        if not self._adapter.is_open:
            return
        self._log(ERR, tr(key, **(params or {})))
        self._disconnect("error")

    def _reset_session_data(self) -> None:
        """The list of detected batteries and the values are reset at every (dis)connect."""
        self._store.clear()
        self._rx_count = 0
        self._tx_count = 0
        self._warned_high_address = False
        self._reset_battery_combo()
        self._refresh_counter()
        self._refresh_values()

    def _set_status(self, state: str, text_key: str | None = None) -> None:
        """state: connected / disconnected / demo / error; text_key overrides the default text."""
        self._status = (state, text_key)
        self._apply_status()

    def _apply_status(self) -> None:
        state, text_key = self._status
        colors = {
            "connected": styles.GREEN,
            "disconnected": styles.AMBER,
            "demo": styles.AMBER,
            "error": styles.RED,
        }
        self._status_dot.setStyleSheet(f"color: {colors[state]}; background: transparent;")
        self._status_text.setText(tr(text_key or f"status_{state}"))

    # ====================================================================
    # Receiving frames
    # ====================================================================
    def _on_rejected(self, chunks: list) -> None:
        """Bytes that are not a frame: not decoded, but visible in the log."""
        if not self._adapter.is_open:
            return
        suffix = tr("msg_rejected")
        items = []
        for chunk in chunks:
            for i in range(0, len(chunk), 20):
                items.append((SYS, f"RX? {chunk[i:i + 20].hex(' ').upper()}   {suffix}"))
        self._log_many(items)

    def _on_frames(self, frames: list) -> None:
        if not self._adapter.is_open:
            return
        log_items: list[tuple[int, str]] = []
        selected_touched = False
        list_changed = False

        for frame in frames:
            self._rx_count += 1
            log_items.append((RX, "RX " + format_frame(frame)))
            effect = self._store.process(frame)

            if effect.alarm:
                key, params = effect.alarm
                log_items.append((WARN, tr(key, **params)))
            if effect.battery is None:
                continue
            if effect.is_new:
                list_changed = True
                self._add_battery_item(effect.battery)
                log_items.append((SYS, tr("msg_battery_found", n=effect.battery)))
                if (self._protocol_key == "deye_hvmu" and effect.battery >= 10
                        and not self._warned_high_address):
                    self._warned_high_address = True
                    log_items.append((WARN, tr("msg_high_address")))
            if self._selected in (ALL_KEY, effect.battery):
                selected_touched = True

        self._log_many(log_items)
        self._refresh_counter()
        if list_changed:
            self._battery_combo.setEnabled(True)
        if selected_touched:
            self._refresh_values()

    def _battery_label(self, number: int) -> str:
        if number == ALL_KEY:
            return tr("all_batteries")
        label = tr("battery_item", n=number)
        if not self._store.is_online(number):
            label += f" ({tr('offline')})"
        return label

    def _reset_battery_combo(self) -> None:
        """Only the "All batteries" item, selected; batteries are added when they are found."""
        combo = self._battery_combo
        combo.blockSignals(True)
        combo.clear()
        combo.addItem(tr("all_batteries"), ALL_KEY)
        combo.setCurrentIndex(0)
        combo.blockSignals(False)
        combo.setEnabled(False)
        self._selected = ALL_KEY
        self._apply_view_mode()
        self._rebuild_overview()

    def _add_battery_item(self, number: int) -> None:
        """Add a newly found battery to the list (sorted); the selection does not change."""
        combo = self._battery_combo
        position = combo.count()
        for i in range(combo.count()):
            if combo.itemData(i) > number:
                position = i
                break
        combo.blockSignals(True)
        combo.insertItem(position, self._battery_label(number), number)
        combo.setCurrentIndex(combo.findData(self._selected))
        combo.blockSignals(False)
        combo.setEnabled(True)
        self._rebuild_overview()

    def _on_battery_changed(self, index: int) -> None:
        self._selected = self._battery_combo.itemData(index) if index >= 0 else ALL_KEY
        self._apply_view_mode()
        self._refresh_values()

    def _apply_view_mode(self) -> None:
        """"All batteries": a bar chart or a table (voltages and temperatures);
        one battery: the usual rows."""
        all_mode = self._selected == ALL_KEY
        chart_mode = all_mode and self._all_view == "chart"
        table_mode = all_mode and self._all_view == "table"
        for widget in (self._cells_box, self._temps_box, self._pack_lamp, self._pack_info):
            widget.setVisible(not all_mode)
        self._overview_scroll.setVisible(table_mode)
        self._tov_scroll.setVisible(table_mode)
        self._volt_chart.setVisible(chart_mode)
        self._temp_chart.setVisible(chart_mode)
        self._view_chart_chip.setVisible(all_mode)
        self._view_table_chip.setVisible(all_mode)
        self._scheme_combo.setVisible(chart_mode)
        if all_mode:
            self._details_label.setVisible(False)

    def _on_view_changed(self, chart_checked: bool) -> None:
        """Chart / Table chips of the "All batteries" view."""
        self._all_view = "chart" if chart_checked else "table"
        try:
            self._settings.setValue("all_view", self._all_view)
        except Exception:
            pass
        self._apply_view_mode()
        self._refresh_values()

    def _on_scheme_changed(self, index: int) -> None:
        self._chart_scheme = self._scheme_combo.itemData(index)
        try:
            self._settings.setValue("chart_scheme", self._chart_scheme)
        except Exception:
            pass
        self._volt_chart.set_scheme(self._chart_scheme)
        self._temp_chart.set_scheme(self._chart_scheme)

    def _refresh_charts(self) -> None:
        """Give the bar charts the current values of all batteries."""
        volt, temp = [], []
        for number in self._store.numbers():
            data = self._store.get(number)
            name = tr("battery_item", n=number)
            cells, temps = self._cell_count, self._temp_count
            volt.append(ChartGroup(
                title=tr("chart_title_pack", n=number,
                         pack=data.summary.get("pack") or NO_VALUE),
                name=name, values=list(data.cells_mv[:cells]),
                seen=list(data.cells_seen[:cells]),
                cell_names=[tr("cell", n=i + 1) for i in range(cells)]))
            temp.append(ChartGroup(
                title=tr("chart_title", n=number), name=name,
                values=list(data.temps_c[:temps]), seen=list(data.temps_seen[:temps]),
                cell_names=[tr("temp", n=i + 1) for i in range(temps)]))
        self._volt_chart.set_groups(volt)
        self._temp_chart.set_groups(temp)

    def _refresh_online_labels(self) -> None:
        combo = self._battery_combo
        for i in range(combo.count()):
            label = self._battery_label(combo.itemData(i))
            if combo.itemText(i) != label:
                combo.setItemText(i, label)
        for number, labels in self._ov_names.items():
            offline = not self._store.is_online(number)
            for label in labels:
                if bool(label.property("offline")) != offline:
                    label.setProperty("offline", offline)
                    style = label.style()
                    style.unpolish(label)
                    style.polish(label)

    # ====================================================================
    # "All batteries" table
    # ====================================================================
    def _fill_header(self, grid, heads: list, widths: list) -> None:
        """Clear a table and create its header row."""
        _clear_layout(grid)
        for column, (text, width) in enumerate(zip(heads, widths)):
            label = QLabel(text)
            label.setObjectName("tblHead")
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            grid.addWidget(label, 0, column)
            grid.setColumnMinimumWidth(column, width)
        grid.setColumnStretch(len(heads), 1)

    def _rebuild_overview(self) -> None:
        """Create both tables: a header row and one row per detected battery.

        Voltage table:     battery, Pack V, Delta mV, Cell1 V ... CellN V
        Temperature table: battery, Temp1 ... TempM
        (N and M come from the count lists). Rows are named like the battery list items.
        """
        self._ov_rows = {}
        self._ov_names = {}
        self._fill_header(
            self._ov_grid,
            [tr("tbl_battery"), tr("tbl_pack"), tr("tbl_delta")]
            + [tr("tbl_cell", n=i + 1) for i in range(self._cell_count)],
            [COL_NAME, COL_PACK, COL_DELTA] + [COL_CELL] * self._cell_count)
        self._fill_header(
            self._tov_grid,
            [tr("tbl_battery")] + [tr("tbl_temp", n=i + 1) for i in range(self._temp_count)],
            [COL_NAME] + [COL_TEMP] * self._temp_count)

        for row, number in enumerate(self._store.numbers(), start=1):
            names = []
            for grid in (self._ov_grid, self._tov_grid):
                name = QLabel(tr("battery_item", n=number))
                name.setObjectName("tblName")
                grid.addWidget(name, row, 0)
                names.append(name)
            self._ov_names[number] = names

            pack, delta = TableCell(COL_PACK), TableCell(COL_DELTA)
            cells = [TableCell(COL_CELL) for _ in range(self._cell_count)]
            temps = [TableCell(COL_TEMP) for _ in range(self._temp_count)]
            for column, cell in enumerate([pack, delta] + cells, start=1):
                self._ov_grid.addWidget(cell, row, column)
            for column, cell in enumerate(temps, start=1):
                self._tov_grid.addWidget(cell, row, column)
            self._ov_rows[number] = {"pack": pack, "delta": delta, "cells": cells, "temps": temps}

        self._refresh_overview()
        self._refresh_online_labels()
        # new widgets are hidden until the event loop shows them, so the height is fitted later
        QTimer.singleShot(0, self._fit_overview_height)

    def _fit_overview_height(self) -> None:
        """Make each table as tall as its rows (+ room for the horizontal scroll bar)."""
        for scroll, content in ((self._overview_scroll, self._ov_content),
                                (self._tov_scroll, self._tov_content)):
            content.layout().activate()
            bar = scroll.horizontalScrollBar().sizeHint().height()
            scroll.setFixedHeight(content.sizeHint().height() + bar + 2)

    def _refresh_overview(self) -> None:
        """Fill the tables with the current values; red = highest, blue = lowest in a row."""
        for number, widgets in self._ov_rows.items():
            data = self._store.get(number)
            summary = data.summary if data else {}
            widgets["pack"].set_value(_number_part(summary.get("pack")))
            widgets["delta"].set_value(_number_part(summary.get("delta")))

            cells = [data.cells_mv[i] if data else None for i in range(self._cell_count)]
            for cell, mv, extreme in zip(widgets["cells"], cells, _extreme_states(cells)):
                if mv is None:
                    cell.set_value(NO_VALUE)
                    continue
                suspicious = not (config.CELL_SUSPICIOUS_MIN_MV <= mv
                                  <= config.CELL_SUSPICIOUS_MAX_MV)
                cell.set_value(f"{mv / 1000:.3f}", extreme or ("warn" if suspicious else ""))

            temps = [data.temps_c[i] if data else None for i in range(self._temp_count)]
            for cell, temp, extreme in zip(widgets["temps"], temps, _extreme_states(temps)):
                cell.set_value(NO_VALUE if temp is None else str(temp), extreme)

    # ====================================================================
    # Showing the values
    # ====================================================================
    def _refresh_counter(self) -> None:
        """RX + TX counter: counts up to PACKET_COUNTER_MAX, then starts again from 0."""
        total = (self._rx_count + self._tx_count) % (config.PACKET_COUNTER_MAX + 1)
        self._counter.setText(f"{total:04d}")

    def _refresh_values(self) -> None:
        if self._selected == ALL_KEY:
            self._refresh_overview()
            self._refresh_charts()
            return
        data = self._store.get(self._selected)

        # cells: the highest value is red, the lowest is blue
        cells = [data.cells_mv[i] if data else None for i in range(len(self._cell_rows))]
        extremes = _extreme_states(cells)
        for row, mv, extreme in zip(self._cell_rows, cells, extremes):
            if mv is None:
                row.set_value(NO_VALUE)
                continue
            suspicious = not (config.CELL_SUSPICIOUS_MIN_MV <= mv <= config.CELL_SUSPICIOUS_MAX_MV)
            # highest/lowest colors take priority over the "suspicious" color
            row.set_value(f"{mv / 1000:.3f} V", extreme or ("warn" if suspicious else ""))

        # temperatures: the same rule
        temps = [data.temps_c[i] if data else None for i in range(len(self._temp_rows))]
        extremes = _extreme_states(temps)
        for row, temp, extreme in zip(self._temp_rows, temps, extremes):
            row.set_value(NO_VALUE if temp is None else f"{temp} °C", extreme)

        # pack line (Pack, delta, and for Pylontech current, SOC, SOH ...)
        summary = data.summary if data else {}
        parts = [f"{tr('pack')} {summary.get('pack', NO_VALUE)}"]
        for key in _SUMMARY_ORDER[1:]:
            if key in summary:
                parts.append(f"{tr(key)} {summary[key]}")
        self._pack_info.setText("  ·  ".join(parts))

        # extra details line (limits, flags, vendor ...), hidden when empty
        details = data.details if data else {}
        texts = [f"{tr(key)}: {details[key]}" for key in _DETAILS_ORDER if key in details]
        self._details_label.setText("   ·   ".join(texts))
        self._details_label.setVisible(bool(texts))

    def _refresh_indicators(self) -> None:
        """Redraw the lamps: green flash on a new value, orange when the value is stale."""
        now = time.monotonic()
        if self._selected == ALL_KEY:
            if self._all_view == "chart":
                self._volt_chart.update()      # bar brightness depends on the time
                self._temp_chart.update()
            for number, widgets in self._ov_rows.items():
                data = self._store.get(number)
                if data is None:
                    continue
                widgets["pack"].set_lamp(_lamp_state(data.pack_seen, now))
                widgets["delta"].set_lamp(_lamp_state(data.delta_seen, now))
                for i, cell in enumerate(widgets["cells"]):
                    cell.set_lamp(_lamp_state(data.cells_seen[i], now))
                for i, cell in enumerate(widgets["temps"]):
                    cell.set_lamp(_lamp_state(data.temps_seen[i], now))
            return
        data = self._store.get(self._selected)
        self._pack_lamp.set_state(_lamp_state(data.pack_seen if data else None, now))
        for i, row in enumerate(self._cell_rows):
            row.set_lamp(_lamp_state(data.cells_seen[i] if data else None, now))
        for i, row in enumerate(self._temp_rows):
            row.set_lamp(_lamp_state(data.temps_seen[i] if data else None, now))

    # ====================================================================
    # Saving data
    # ====================================================================
    def _protocol_name(self) -> str:
        return protocol_settings(self._protocol_key)["name"]

    def _notify_saved(self, path) -> None:
        """Pop-up with the full path of a saved file (closes with OK or the window close button)."""
        QMessageBox.information(self, tr("title_saved"), tr("msg_saved", path=str(path)))

    def _notify_save_error(self, exc: Exception) -> None:
        QMessageBox.warning(self, tr("title_save_error"),
                            tr("msg_save_error", path=str(recorder.app_dir() / config.LOG_DIR_NAME),
                               error=str(exc)))

    def _on_save_cells(self) -> None:
        """"Save cell info": all batteries, one file."""
        if not self._store.numbers():
            QMessageBox.information(self, tr("title_no_data"), tr("msg_no_cells_data"))
            return
        try:
            path = recorder.save_cell_info(
                self._store, self._protocol_name(), self._bitrate_combo.currentData(),
                self._cell_count, self._temp_count)
        except OSError as exc:
            self._notify_save_error(exc)
            return
        self._notify_saved(path)

    def _on_save_log(self) -> None:
        """"Save log to file": the whole communication log as a .log text file."""
        try:
            path = recorder.save_log(self._log_lines)
        except OSError as exc:
            self._notify_save_error(exc)
            return
        self._notify_saved(path)

    def _on_toggle_record(self) -> None:
        """"Start save info" / "Stop save info"."""
        if self._recorder.active:
            self._stop_recording(auto=False)
            return
        if not self._adapter.is_open:
            QMessageBox.information(self, tr("title_not_connected"),
                                    tr("msg_rec_need_connection"))
            return
        try:
            path = self._recorder.start(
                self._protocol_name(), self._bitrate_combo.currentData(),
                self._cell_count, self._temp_count, self._store)
        except OSError as exc:
            self._notify_save_error(exc)
            return
        self._record_timer.start()
        self._set_recording_ui(True)
        self._log(SYS, tr("msg_rec_started", sec=config.RECORD_INTERVAL_S, path=str(path)))

    def _stop_recording(self, auto: bool) -> None:
        """Stop the recording, close the file and tell the user where it is."""
        self._record_timer.stop()
        path = self._recorder.stop()
        self._set_recording_ui(False)
        if auto:
            self._log(WARN, tr("msg_rec_auto_stop"))
        if path is not None:
            self._notify_saved(path)

    def _on_record_tick(self) -> None:
        try:
            self._recorder.sample(self._store)
        except OSError as exc:
            self._record_timer.stop()
            self._recorder.stop()
            self._set_recording_ui(False)
            self._notify_save_error(exc)

    def _set_recording_ui(self, recording: bool) -> None:
        """Red "Stop save info" button while recording; the counts cannot change meanwhile."""
        self._record_chip.setText(tr("chip_stop_rec") if recording else tr("chip_start_rec"))
        self._record_chip.setProperty("recording", recording)
        style = self._record_chip.style()
        style.unpolish(self._record_chip)
        style.polish(self._record_chip)
        self._cells_count_combo.setEnabled(not recording)
        self._temps_count_combo.setEnabled(not recording)

    # ====================================================================
    # Transmit
    # ====================================================================
    def _on_manual_send(self) -> None:
        text = self._cmd_input.text().strip()
        if not text:
            return
        self._send_text(text, notify=False)

    def _send_text(self, text: str, notify: bool) -> bool:
        extended = protocol_settings(self._protocol_key)["extended_frames"]
        try:
            frame = parse_text_frame(text, extended=extended)
        except FrameParseError as exc:
            self._log(ERR, tr("msg_frame_error", error=str(exc)))
            return False

        if not self._adapter.is_open:
            message = tr("msg_not_connected")
            self._log(ERR, message)
            if notify:
                QMessageBox.warning(self, tr("title_not_connected"), message)
            return False

        try:
            self._adapter.send(frame)
        except AdapterError as exc:
            self._log(ERR, tr("msg_tx_error", error=tr(exc.key, **exc.params)))
            return False

        self._tx_count += 1
        self._refresh_counter()
        suffix = ("   " + tr("msg_demo_not_sent")) if self._adapter.is_demo else ""
        self._log(TX, "TX " + format_frame(frame) + suffix)
        return True

    # ====================================================================
    def closeEvent(self, event) -> None:
        self._online_timer.stop()
        self._lamp_timer.stop()
        self._record_timer.stop()
        self._recorder.stop()          # the data is already in the file
        self._adapter.close()
        super().closeEvent(event)
