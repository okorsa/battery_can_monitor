"""Модуль зв'язку з USB-CAN адаптером.

GUI не формує низькорівневих команд: він передає CanFrame в CanAdapter.send(),
а кодек (adapter_codec.py) перетворює його в байти протоколу адаптера.
Читання COM-порту виконується в окремому потоці (QThread); результати
передаються в GUI сигналами Qt, тож інтерфейс не блокується.
"""
from __future__ import annotations

import re
import threading

import serial
from serial.tools import list_ports
from PySide6.QtCore import QObject, QThread, Signal

import config
from adapter_codec import AdapterCodec, make_codec
from can_frame import CanFrame
from demo_source import DemoThread


class AdapterError(Exception):
    """Помилка зв'язку з адаптером (текст призначений для користувача)."""


def _natural_key(name: str):
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", name)]


def list_serial_ports() -> list[tuple[str, str]]:
    """Повертає [(ім'я порту, опис)] у природному порядку (COM3 < COM10)."""
    ports = [(p.device, p.description or "") for p in list_ports.comports()]
    ports.sort(key=lambda item: _natural_key(item[0]))
    return ports


class _SerialReader(QThread):
    frames = Signal(list)
    rejected = Signal(list)          # list[bytes]: байти, які не розпізнано як кадр
    raw = Signal(bytes)
    failed = Signal(str)

    def __init__(self, ser: serial.Serial, codec: AdapterCodec,
                 raw_flag: threading.Event, parent=None) -> None:
        super().__init__(parent)
        self._ser = ser
        self._codec = codec
        self._raw_flag = raw_flag

    def run(self) -> None:
        try:
            while not self.isInterruptionRequested():
                waiting = self._ser.in_waiting
                data = self._ser.read(waiting if waiting else 1)
                if not data:
                    continue
                if self._raw_flag.is_set():
                    self.raw.emit(bytes(data))
                frames = self._codec.feed(data)
                if frames:
                    self.frames.emit(frames)
                rejected = self._codec.take_rejected()
                if rejected:
                    self.rejected.emit(rejected)
                self.msleep(5)   # об'єднує кадри в пачки, не навантажуючи GUI
        except (serial.SerialException, OSError) as exc:
            if not self.isInterruptionRequested():
                self.failed.emit(f"Помилка читання COM-порту: {exc}")


class CanAdapter(QObject):
    frames_received = Signal(list)   # list[CanFrame]
    frames_rejected = Signal(list)   # list[bytes]: нерозпізнані байти (показуються в журналі)
    raw_received = Signal(bytes)     # сирі байти з порту (лише при увімкненому Raw)
    raw_sent = Signal(bytes)         # сирі байти, надіслані в порт
    link_error = Signal(str)         # аварійний розрив зв'язку

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._ser: serial.Serial | None = None
        self._codec: AdapterCodec | None = None
        self._thread: QThread | None = None
        self._demo = False
        self._lock = threading.Lock()
        self._raw_flag = threading.Event()

    # --- стан --------------------------------------------------------------
    @property
    def is_open(self) -> bool:
        return self._thread is not None

    @property
    def is_demo(self) -> bool:
        return self._demo

    @property
    def codec_name(self) -> str:
        return self._codec.name if self._codec else ""

    def set_raw_debug(self, enabled: bool) -> None:
        if enabled:
            self._raw_flag.set()
        else:
            self._raw_flag.clear()

    # --- відкриття / закриття ---------------------------------------------
    def open(self, port: str, demo: bool = False) -> None:
        if self.is_open:
            raise AdapterError("Порт уже відкрито")

        if demo:
            thread: QThread = DemoThread(self)
            self._demo = True
        else:
            # Порт відкривається так само, як у діагностичному скрипті can_probe.py:
            # 8N1, без керування потоком, DTR/RTS задаються ДО відкриття.
            try:
                ser = serial.Serial()
                ser.port = port
                ser.baudrate = config.SERIAL_BAUDRATE
                ser.bytesize = serial.EIGHTBITS
                ser.parity = serial.PARITY_NONE
                ser.stopbits = serial.STOPBITS_ONE
                ser.timeout = config.SERIAL_TIMEOUT_S
                ser.write_timeout = 1.0
                ser.xonxoff = False
                ser.rtscts = False
                ser.dsrdtr = False
                ser.dtr = config.SERIAL_DTR
                ser.rts = config.SERIAL_RTS
                ser.open()
            except (serial.SerialException, ValueError, OSError) as exc:
                raise AdapterError(f"Не вдалося відкрити {port}: {exc}") from exc

            codec = make_codec(config.CAN_BITRATE, config.FRAMES_ARE_EXTENDED)
            try:
                if config.SEND_INIT_ON_CONNECT:     # за замовчуванням вимкнено, див. config.py
                    ser.reset_input_buffer()
                    init = codec.init_command()
                    if init:
                        ser.write(init)
                        ser.flush()
                        self.raw_sent.emit(init)
            except (serial.SerialException, OSError) as exc:
                try:
                    ser.close()
                except Exception:
                    pass
                raise AdapterError(f"Помилка ініціалізації адаптера: {exc}") from exc

            self._ser = ser
            self._codec = codec
            self._demo = False
            thread = _SerialReader(ser, codec, self._raw_flag, self)
            thread.raw.connect(self.raw_received)
            thread.rejected.connect(self.frames_rejected)

        thread.frames.connect(self.frames_received)
        thread.failed.connect(self.link_error)
        self._thread = thread
        thread.start()

    def close(self) -> None:
        thread, ser = self._thread, self._ser
        self._thread = None
        self._ser = None
        self._codec = None
        self._demo = False
        if thread is not None:
            thread.requestInterruption()
            thread.wait(2000)
            thread.deleteLater()
        if ser is not None:
            with self._lock:
                try:
                    ser.close()
                except Exception:
                    pass

    # --- передавання -------------------------------------------------------
    def send(self, frame: CanFrame) -> None:
        """Надсилає кадр. Кидає AdapterError, якщо передавання не вдалося."""
        if not self.is_open:
            raise AdapterError("COM-порт не підключено")
        if self._demo:
            return   # в емуляції кадр нікуди не йде
        ser, codec = self._ser, self._codec
        if ser is None or codec is None:
            raise AdapterError("COM-порт не підключено")
        try:
            payload = codec.encode_frame(frame)
        except ValueError as exc:
            raise AdapterError(f"Кадр не можна закодувати: {exc}") from exc
        with self._lock:
            try:
                ser.write(payload)
                ser.flush()
            except (serial.SerialException, OSError) as exc:
                raise AdapterError(f"Помилка передавання: {exc}") from exc
        self.raw_sent.emit(payload)
