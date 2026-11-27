"""Link with the USB-CAN adapter.

The GUI does not build low-level commands: it passes a CanFrame to CanAdapter.send(), and the
codec (adapter_codec.py) turns it into adapter bytes. The COM port is read in a separate
thread (QThread); results reach the GUI through Qt signals, so the interface never blocks.
DEMO mode uses the same reader with an emulated port (demo_source.DemoSerial).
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
from demo_source import DemoSerial


class AdapterError(Exception):
    """Adapter error. `key` and `params` form a translatable message (see translations.py)."""

    def __init__(self, key: str, **params) -> None:
        super().__init__(key)
        self.key = key
        self.params = params


def _natural_key(name: str):
    """Sort key giving the natural order of port names (COM3 < COM10)."""
    return [int(p) if p.isdigit() else p.lower() for p in re.split(r"(\d+)", name)]


def list_serial_ports() -> list[tuple[str, str]]:
    """Return [(port name, description)] in natural order."""
    ports = [(p.device, p.description or "") for p in list_ports.comports()]
    ports.sort(key=lambda item: _natural_key(item[0]))
    return ports


class _SerialReader(QThread):
    """Reads bytes from a (real or emulated) port and decodes them into CAN frames."""

    frames = Signal(list)            # list[CanFrame]
    rejected = Signal(list)          # list[bytes]: bytes that are not a frame
    raw = Signal(bytes)              # raw bytes (only when the Raw switch is on)
    failed = Signal(str, object)     # (message key, parameters) of a fatal read error

    def __init__(self, ser, codec: AdapterCodec, raw_flag: threading.Event, parent=None) -> None:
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
                self.msleep(5)   # groups frames into batches without loading the GUI
        except (serial.SerialException, OSError) as exc:
            if not self.isInterruptionRequested():
                self.failed.emit("err_read", {"error": str(exc)})


class CanAdapter(QObject):
    frames_received = Signal(list)   # list[CanFrame]
    frames_rejected = Signal(list)   # list[bytes]: unrecognised bytes (shown in the log)
    raw_received = Signal(bytes)     # raw bytes from the port (only when Raw is on)
    raw_sent = Signal(bytes)         # raw bytes written to the port
    link_error = Signal(str, object) # (message key, parameters): the link broke

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._ser = None
        self._codec: AdapterCodec | None = None
        self._thread: QThread | None = None
        self._demo = False
        self._lock = threading.Lock()
        self._raw_flag = threading.Event()

    # --- state ---------------------------------------------------------------
    @property
    def is_open(self) -> bool:
        return self._thread is not None

    @property
    def is_demo(self) -> bool:
        return self._demo

    def set_raw_debug(self, enabled: bool) -> None:
        """Turn on/off the emission of raw bytes (the Raw hex switch)."""
        if enabled:
            self._raw_flag.set()
        else:
            self._raw_flag.clear()

    # --- open / close -----------------------------------------------------------
    def open(self, port: str, baudrate: int, bitrate_kbps: int, extended: bool,
             demo: bool = False) -> None:
        """Open the COM port (or the emulated port) and start reading.

        baudrate      COM port speed, baud
        bitrate_kbps  CAN bus speed, kbit/s (sent to the adapter only if config.SEND_INIT_ON_CONNECT)
        extended      default frame type of the protocol
        """
        if self.is_open:
            raise AdapterError("err_already_open")

        codec = make_codec(bitrate_kbps * 1000, extended)
        if demo:
            ser = DemoSerial()
        else:
            # The port is opened like in the diagnostic script can_probe.py:
            # 8N1, no flow control, DTR/RTS are set BEFORE opening.
            try:
                ser = serial.Serial()
                ser.port = port
                ser.baudrate = baudrate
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
                raise AdapterError("err_open", port=port, error=str(exc)) from exc

            try:
                if config.SEND_INIT_ON_CONNECT:     # disabled by default, see config.py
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
                raise AdapterError("err_init", error=str(exc)) from exc

        self._ser = ser
        self._codec = codec
        self._demo = demo
        thread = _SerialReader(ser, codec, self._raw_flag, self)
        thread.raw.connect(self.raw_received)
        thread.rejected.connect(self.frames_rejected)
        thread.frames.connect(self.frames_received)
        thread.failed.connect(self.link_error)
        self._thread = thread
        thread.start()

    def close(self) -> None:
        """Stop the reader and close the port."""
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

    # --- transmit ------------------------------------------------------------------
    def send(self, frame: CanFrame) -> None:
        """Send a frame. Raises AdapterError if the transmission failed."""
        if not self.is_open:
            raise AdapterError("err_not_connected")
        if self._demo:
            return   # in the emulation the frame goes nowhere
        ser, codec = self._ser, self._codec
        if ser is None or codec is None:
            raise AdapterError("err_not_connected")
        try:
            payload = codec.encode_frame(frame)
        except ValueError as exc:
            raise AdapterError("err_cannot_encode", error=str(exc)) from exc
        with self._lock:
            try:
                ser.write(payload)
                ser.flush()
            except (serial.SerialException, OSError) as exc:
                raise AdapterError("err_tx", error=str(exc)) from exc
        self.raw_sent.emit(payload)
