"""Головне вікно CAN Battery Monitor."""
from __future__ import annotations

import config
import styles
from battery_protocol import BatteryStore
from can_adapter import AdapterError, CanAdapter, list_serial_ports
from can_frame import FrameParseError, format_frame, parse_text_frame

from PySide6.QtCore import QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import (
    QApplication, QComboBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
    QSplitter, QVBoxLayout, QWidget,
)

DEMO_KEY = "__demo__"

# Види рядків журналу
RX, TX, SYS, ERR, WARN = range(5)
_LOG_COLORS = {
    RX: styles.GREEN,
    TX: styles.BLUE_TX,
    SYS: styles.TEXT_MUTED,
    ERR: styles.RED,
    WARN: styles.AMBER,
}


class ChevronComboBox(QComboBox):
    """QComboBox зі стрілкою розкриття, намальованою програмно."""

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


class ValueRow(QFrame):
    """Компактний рядок: назва зліва, значення справа."""

    def __init__(self, name: str) -> None:
        super().__init__()
        self.setObjectName("row")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(styles.ROW_PAD_H, styles.ROW_PAD_V,
                                  styles.ROW_PAD_H, styles.ROW_PAD_V)
        layout.setSpacing(0)
        self._name = QLabel(name)
        self._name.setObjectName("rowName")
        self._value = QLabel("---")
        self._value.setObjectName("rowValue")
        self._value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        layout.addWidget(self._name)
        layout.addStretch(1)
        layout.addWidget(self._value)
        self._warn = False

    def set_value(self, text: str, warn: bool = False) -> None:
        if self._value.text() != text:
            self._value.setText(text)
        if warn != self._warn:
            self._warn = warn
            self._value.setProperty("state", "warn" if warn else "")
            style = self._value.style()
            style.unpolish(self._value)
            style.polish(self._value)


def _divider() -> QFrame:
    line = QFrame()
    line.setObjectName("divider")
    line.setFixedHeight(1)
    return line


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"CAN Battery Monitor v{config.VERSION}")
        self.resize(*styles.WINDOW_SIZE)

        self._adapter = CanAdapter(self)
        self._store = BatteryStore()
        self._selected: int | None = None
        self._rx_count = 0
        self._tx_count = 0
        self._warned_high_address = False
        self._formats = self._make_formats()

        self._build_ui()
        self._connect_signals()

        self._refresh_ports()
        self._set_status("disconnected")
        self._refresh_counter()
        self._refresh_values()
        self._log(SYS, "Waiting for data... (оберіть COM-порт і натисніть Connect)")

    # ====================================================================
    # Побудова інтерфейсу
    # ====================================================================
    @staticmethod
    def _make_formats() -> dict:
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
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, 0, 0, styles.GAP_GROUP)
        layout.setSpacing(styles.GAP_GROUP)

        # --- заголовок і статус ---
        title_row = QHBoxLayout()
        title = QLabel("CAN Battery Monitor")
        title.setObjectName("title")
        self._status_dot = QLabel("\u25CF")
        self._status_text = QLabel()
        self._status_text.setObjectName("statusText")
        title_row.addWidget(title)
        title_row.addStretch(1)
        title_row.addWidget(self._status_dot)
        title_row.addWidget(self._status_text)
        layout.addLayout(title_row)

        # --- підключення і лічильник ---
        conn_row = QHBoxLayout()
        left = QVBoxLayout()
        left.setSpacing(4)
        caption = QLabel("COM PORT")
        caption.setObjectName("caption")
        controls = QHBoxLayout()
        controls.setSpacing(styles.GAP_GROUP)
        self._port_combo = ChevronComboBox()
        self._port_combo.setObjectName("inputCombo")
        self._port_combo.setFixedHeight(styles.CONTROL_HEIGHT)
        self._port_combo.setMinimumWidth(210)
        self._connect_btn = QPushButton("Connect")
        self._connect_btn.setObjectName("primary")
        self._connect_btn.setFixedHeight(styles.CONTROL_HEIGHT)
        self._connect_btn.setMinimumWidth(92)
        controls.addWidget(self._port_combo)
        controls.addWidget(self._connect_btn)
        left.addWidget(caption)
        left.addLayout(controls)

        right = QVBoxLayout()
        right.setSpacing(2)
        counter_caption = QLabel("PACKETS RX + TX")
        counter_caption.setObjectName("caption")
        counter_caption.setAlignment(Qt.AlignmentFlag.AlignRight)
        self._counter = QLabel("0000")
        self._counter.setObjectName("counter")
        self._counter.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self._counter.setMinimumWidth(130)
        right.addWidget(counter_caption)
        right.addWidget(self._counter)
        right.addStretch(1)

        conn_row.addLayout(left)
        conn_row.addStretch(1)
        conn_row.addLayout(right)
        layout.addLayout(conn_row)
        layout.addWidget(_divider())

        # --- вибір акумулятора ---
        header = QHBoxLayout()
        header.setSpacing(styles.GAP_GROUP)
        cells_title = QLabel("Battery cells")
        cells_title.setObjectName("section")
        self._pack_info = QLabel("Pack ---")
        self._pack_info.setObjectName("packInfo")
        self._battery_combo = ChevronComboBox(chevron_color=styles.TEXT)
        self._battery_combo.setObjectName("blueCombo")
        self._battery_combo.setFixedHeight(styles.CONTROL_HEIGHT)
        self._battery_combo.setMinimumWidth(150)
        self._battery_combo.setPlaceholderText("No batteries")
        self._battery_combo.setEnabled(False)
        header.addWidget(cells_title)
        header.addStretch(1)
        header.addWidget(self._pack_info)
        header.addWidget(self._battery_combo)
        layout.addLayout(header)

        # --- 16 комірок: два стовпчики, лівий 1..8, правий 9..16 ---
        per_column = config.CELL_COUNT // 2
        cells_grid = QGridLayout()
        cells_grid.setHorizontalSpacing(styles.COL_GAP)
        cells_grid.setVerticalSpacing(styles.ROW_GAP)
        self._cell_rows: list[ValueRow] = []
        for i in range(config.CELL_COUNT):
            row = ValueRow(f"Cell {i + 1}")
            self._cell_rows.append(row)
            cells_grid.addWidget(row, i % per_column, i // per_column)
        cells_grid.setColumnStretch(0, 1)
        cells_grid.setColumnStretch(1, 1)
        layout.addLayout(cells_grid)

        # --- температурні датчики: два стовпчики ---
        temp_title = QLabel("Temperature sensors")
        temp_title.setObjectName("section")
        layout.addWidget(temp_title)
        temp_grid = QGridLayout()
        temp_grid.setHorizontalSpacing(styles.COL_GAP)
        temp_grid.setVerticalSpacing(styles.ROW_GAP)
        self._temp_rows: list[ValueRow] = []
        for i in range(config.TEMP_COUNT):
            row = ValueRow(f"Temp {i + 1}")
            self._temp_rows.append(row)
            temp_grid.addWidget(row, i // 2, i % 2)
        temp_grid.setColumnStretch(0, 1)
        temp_grid.setColumnStretch(1, 1)
        layout.addLayout(temp_grid)

        # --- кнопки команд ---
        buttons = QHBoxLayout()
        buttons.setSpacing(styles.COL_GAP)
        self._reset_btn = QPushButton("Send Reset")
        self._reset_btn.setObjectName("primary")
        self._info_btn = QPushButton("Request Info")
        for button in (self._reset_btn, self._info_btn):
            button.setFixedHeight(styles.CONTROL_HEIGHT)
            buttons.addWidget(button, 1)
        layout.addLayout(buttons)
        layout.addStretch(1)
        return widget

    def _build_log(self) -> QWidget:
        widget = QWidget()
        widget.setMinimumHeight(styles.LOG_MIN_HEIGHT)
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(0, styles.GAP_GROUP, 0, 0)
        layout.setSpacing(6)

        header = QHBoxLayout()
        header.setSpacing(6)
        log_title = QLabel("Communication log")
        log_title.setObjectName("section")
        self._raw_chip = QPushButton("Raw hex")
        self._scroll_chip = QPushButton("Auto-scroll")
        self._clear_chip = QPushButton("Clear")
        for chip in (self._raw_chip, self._scroll_chip, self._clear_chip):
            chip.setObjectName("chip")
            chip.setCursor(Qt.CursorShape.PointingHandCursor)
        self._raw_chip.setCheckable(True)
        self._raw_chip.setToolTip("Показувати сирі байти, що йдуть через COM-порт (для діагностики протоколу)")
        self._scroll_chip.setCheckable(True)
        self._scroll_chip.setChecked(True)
        header.addWidget(log_title)
        header.addStretch(1)
        header.addWidget(self._raw_chip)
        header.addWidget(self._scroll_chip)
        header.addWidget(self._clear_chip)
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
        self._cmd_input.setPlaceholderText(
            "Кадр у форматі журналу: 0x501FF80x;8;0x00;0x0B;0xB8;0x01;0x00;0x00;0x00;0x00;"
        )
        self._cmd_input.setFixedHeight(styles.CONTROL_HEIGHT - 4)
        self._cmd_send = QPushButton("Send")
        self._cmd_send.setFixedHeight(styles.CONTROL_HEIGHT - 4)
        send_row.addWidget(self._cmd_input, 1)
        send_row.addWidget(self._cmd_send)
        layout.addLayout(send_row)
        return widget

    def _connect_signals(self) -> None:
        self._connect_btn.clicked.connect(self._on_connect_clicked)
        self._port_combo.about_to_show.connect(self._refresh_ports)
        self._battery_combo.currentIndexChanged.connect(self._on_battery_changed)
        self._reset_btn.clicked.connect(
            lambda: self._send_text(config.CMD_RESET_TEXT, notify=True))
        self._info_btn.clicked.connect(
            lambda: self._send_text(config.CMD_REQUEST_INFO_TEXT, notify=True))
        self._cmd_send.clicked.connect(self._on_manual_send)
        self._cmd_input.returnPressed.connect(self._on_manual_send)
        self._clear_chip.clicked.connect(self._console.clear)
        self._scroll_chip.toggled.connect(self._on_autoscroll_toggled)
        self._raw_chip.toggled.connect(self._adapter.set_raw_debug)
        self._console.customContextMenuRequested.connect(self._show_console_menu)

        self._adapter.frames_received.connect(self._on_frames)
        self._adapter.frames_rejected.connect(self._on_rejected)
        self._adapter.link_error.connect(self._on_link_error)
        self._adapter.raw_received.connect(lambda data: self._log_raw("RAW <-", data))
        self._adapter.raw_sent.connect(lambda data: self._log_raw("RAW ->", data))

        self._online_timer = QTimer(self)
        self._online_timer.setInterval(1000)
        self._online_timer.timeout.connect(self._refresh_online_labels)
        self._online_timer.start()

    # ====================================================================
    # Журнал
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

    def _on_autoscroll_toggled(self, checked: bool) -> None:
        if checked:
            bar = self._console.verticalScrollBar()
            bar.setValue(bar.maximum())

    def _show_console_menu(self, pos) -> None:
        menu = self._console.createStandardContextMenu()
        cursor = self._console.cursorForPosition(pos)
        line_text = cursor.block().text()
        menu.addSeparator()
        copy_line = menu.addAction("Copy line")
        copy_line.setEnabled(bool(line_text))
        copy_line.triggered.connect(lambda: QApplication.clipboard().setText(line_text))
        menu.addAction("Clear log", self._console.clear)
        menu.exec(self._console.mapToGlobal(pos))

    # ====================================================================
    # Підключення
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

    def _on_connect_clicked(self) -> None:
        if self._adapter.is_open:
            self._disconnect("disconnected")
            return

        key = self._port_combo.currentData()
        if key is None:
            self._set_status("error", "No port")
            self._log(ERR, "COM-порт не вибрано")
            return
        demo = key == DEMO_KEY
        try:
            self._adapter.open(str(key), demo=demo)
        except AdapterError as exc:
            self._set_status("error")
            self._log(ERR, str(exc))
            return

        self._reset_session_data()
        self._connect_btn.setText("Disconnect")
        self._port_combo.setEnabled(False)
        if demo:
            self._set_status("demo")
            self._log(WARN, "ДЕМО-РЕЖИМ: дані згенеровано емуляцією, це не показники реального пристрою")
        else:
            self._set_status("connected")
            if config.SEND_INIT_ON_CONNECT:
                self._log(SYS, f"Connected to {key} @ {config.SERIAL_BAUDRATE} baud, "
                               f"CAN {config.CAN_BITRATE // 1000} kbit/s")
            else:
                self._log(SYS, f"Connected to {key} @ {config.SERIAL_BAUDRATE} baud 8N1")

    def _disconnect(self, status: str) -> None:
        self._adapter.close()
        self._reset_session_data()
        self._connect_btn.setText("Connect")
        self._port_combo.setEnabled(True)
        self._set_status(status)
        if status == "disconnected":
            self._log(SYS, "Disconnected")

    def _on_link_error(self, message: str) -> None:
        if not self._adapter.is_open:
            return
        self._log(ERR, message)
        self._disconnect("error")

    def _reset_session_data(self) -> None:
        """Список виявлених акумуляторів і значення скидаються при кожному (від)підключенні."""
        self._store.clear()
        self._selected = None
        self._rx_count = 0
        self._tx_count = 0
        self._warned_high_address = False
        self._battery_combo.blockSignals(True)
        self._battery_combo.clear()
        self._battery_combo.blockSignals(False)
        self._battery_combo.setEnabled(False)
        self._refresh_counter()
        self._refresh_values()

    def _set_status(self, state: str, text: str | None = None) -> None:
        mapping = {
            "connected": (styles.GREEN, "Connected"),
            "disconnected": (styles.AMBER, "Disconnected"),
            "demo": (styles.AMBER, "Demo (emulation)"),
            "error": (styles.RED, "Error"),
        }
        color, default_text = mapping[state]
        self._status_dot.setStyleSheet(f"color: {color}; background: transparent;")
        self._status_text.setText(text or default_text)

    # ====================================================================
    # Приймання кадрів
    # ====================================================================
    def _on_rejected(self, chunks: list) -> None:
        """Байти, які не вдалося розпізнати як кадр: не розшифровуються, але видно в журналі."""
        if not self._adapter.is_open:
            return
        items = []
        for chunk in chunks:
            for i in range(0, len(chunk), 20):
                items.append((SYS, f"RX? {chunk[i:i + 20].hex(' ').upper()}   [не розпізнано, пропущено]"))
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
                log_items.append((WARN, effect.alarm))
            if effect.battery is None:
                continue
            if effect.is_new:
                list_changed = True
                self._add_battery_item(effect.battery)
                log_items.append((SYS, f"Виявлено акумулятор №{effect.battery}"))
                if effect.battery >= 10 and not self._warned_high_address:
                    self._warned_high_address = True
                    log_items.append((WARN,
                        "Адреси >= 10 читаються як hex (0x0A = 10). Чи це hex, чи BCD, "
                        "не підтверджено [НЕВІДОМО]"))
            if effect.battery == self._selected:
                selected_touched = True

        self._log_many(log_items)
        self._refresh_counter()
        if list_changed:
            self._battery_combo.setEnabled(True)
        if selected_touched or (list_changed and self._selected is not None):
            self._refresh_values()

    def _add_battery_item(self, number: int) -> None:
        combo = self._battery_combo
        keep = self._selected
        position = combo.count()
        for i in range(combo.count()):
            if combo.itemData(i) > number:
                position = i
                break
        combo.blockSignals(True)
        combo.insertItem(position, f"Battery №{number}", number)
        if keep is None:
            combo.setCurrentIndex(position if combo.count() == 1 else 0)
            self._selected = combo.currentData()
        else:
            idx = combo.findData(keep)
            if idx >= 0:
                combo.setCurrentIndex(idx)
        combo.blockSignals(False)
        if keep is None:
            self._refresh_values()

    def _on_battery_changed(self, index: int) -> None:
        self._selected = self._battery_combo.itemData(index) if index >= 0 else None
        self._refresh_values()

    def _refresh_online_labels(self) -> None:
        combo = self._battery_combo
        for i in range(combo.count()):
            number = combo.itemData(i)
            label = f"Battery №{number}"
            if not self._store.is_online(number):
                label += " (offline)"
            if combo.itemText(i) != label:
                combo.setItemText(i, label)

    # ====================================================================
    # Відображення значень
    # ====================================================================
    def _refresh_counter(self) -> None:
        self._counter.setText(f"{self._rx_count + self._tx_count:04d}")

    def _refresh_values(self) -> None:
        data = self._store.get(self._selected) if self._selected is not None else None

        for i, row in enumerate(self._cell_rows):
            mv = data.cells_mv[i] if data else None
            if mv is None or mv == 0:
                row.set_value("---")
            else:
                suspicious = not (config.CELL_SUSPICIOUS_MIN_MV <= mv <= config.CELL_SUSPICIOUS_MAX_MV)
                row.set_value(f"{mv / 1000:.3f} V", warn=suspicious)

        for i, row in enumerate(self._temp_rows):
            temp = data.temp_c(i) if data else None
            row.set_value("---" if temp is None else f"{temp} \u00B0C")

        parts = []
        if data and data.pack_dv is not None:
            parts.append(f"Pack {data.pack_dv / 10:.1f} V")
        else:
            parts.append("Pack ---")
        if data and data.delta_mv is not None:
            parts.append(f"\u0394 {data.delta_mv} mV")
        self._pack_info.setText("  \u00B7  ".join(parts))

    # ====================================================================
    # Передавання
    # ====================================================================
    def _on_manual_send(self) -> None:
        text = self._cmd_input.text().strip()
        if not text:
            return
        self._send_text(text, notify=False)

    def _send_text(self, text: str, notify: bool) -> bool:
        try:
            frame = parse_text_frame(text, extended=config.FRAMES_ARE_EXTENDED)
        except FrameParseError as exc:
            self._log(ERR, f"Помилка формату кадру: {exc}")
            return False

        if not self._adapter.is_open:
            message = "COM-порт не підключено. Підключіться і повторіть відправлення."
            self._log(ERR, message)
            if notify:
                QMessageBox.warning(self, "Не підключено", message)
            return False

        try:
            self._adapter.send(frame)
        except AdapterError as exc:
            self._log(ERR, f"TX помилка: {exc}")
            return False

        self._tx_count += 1
        self._refresh_counter()
        suffix = "   [demo: нікуди не надіслано]" if self._adapter.is_demo else ""
        self._log(TX, "TX " + format_frame(frame) + suffix)
        return True

    # ====================================================================
    def closeEvent(self, event) -> None:
        self._online_timer.stop()
        self._adapter.close()
        super().closeEvent(event)
