"""DEMO mode: an emulated COM port with a USB-CAN adapter and Deye HVMU batteries on the bus.

DemoSerial looks like a serial port (read / in_waiting / write / close) and "receives" the
20-byte adapter frames of emulated batteries. The program reads it exactly like a real
port: bytes -> codec -> CAN frames -> decoder -> window. So everything that works with a
real adapter (including saving data and logs) works in DEMO mode too.

This is an EMULATION. The values do not belong to a real device. The frame structure follows
the Deye protocol description (see battery_protocol.py).
"""
from __future__ import annotations

import math
import time

import config
from adapter_codec import make_codec
from can_frame import CanFrame


def _cid(group: int, ftype: int, dest: int, src: int) -> int:
    """Compose a Deye 29-bit ID from its four bytes."""
    return (group << 24) | (ftype << 16) | (dest << 8) | src


def _u16(value: int) -> bytes:
    """Big-endian unsigned 16-bit value."""
    return bytes([(value >> 8) & 0xFF, value & 0xFF])


class DemoSerial:
    """Fake serial port that produces adapter bytes of an emulated Deye HVMU bus."""

    def __init__(self) -> None:
        self._codec = make_codec(250_000, True)     # encodes frames into adapter bytes
        self._buf = bytearray()                     # bytes "received" but not yet read
        self._counters: dict[int, int] = {}         # per-battery frame counter (0..255)
        self._t0 = time.monotonic()                 # emulation start time
        self._next_tick = self._t0                  # time of the next bus cycle
        self._tick = 0                              # bus cycle number
        self.is_open = True

    # --- serial port interface used by the reader thread ---------------------
    @property
    def in_waiting(self) -> int:
        self._pump()
        return len(self._buf)

    def read(self, size: int = 1) -> bytes:
        self._pump()
        if not self._buf:
            time.sleep(0.02)                        # like a read timeout of a real port
            return b""
        data = bytes(self._buf[:size])
        del self._buf[:size]
        return data

    def write(self, data: bytes) -> int:
        return len(data)                            # nothing is connected: bytes are dropped

    def flush(self) -> None:
        pass

    def reset_input_buffer(self) -> None:
        self._buf.clear()

    def close(self) -> None:
        self.is_open = False

    # --- emulation ---------------------------------------------------------------
    def _pump(self) -> None:
        """Generate the next bus cycle when its time has come."""
        now = time.monotonic()
        if now < self._next_tick:
            return
        self._next_tick = now + config.DEMO_TICK_MS / 1000.0
        elapsed = now - self._t0
        count = max(1, min(config.DEMO_BATTERY_COUNT, config.BATTERY_MAX))
        frames: list[CanFrame] = []
        for nn in range(1, count + 1):
            if elapsed < (nn - 1) * 1.0:            # batteries appear one by one
                continue
            frames.extend(self._group_a(nn, elapsed) if self._tick % 2 == 0
                          else self._group_b(nn, elapsed))
            if self._tick % 40 == 1:
                frames.extend(self._ident(nn))
        if self._tick % 8 == 3:
            frames.extend(self._misc())
        for frame in frames:
            self._buf.extend(self._to_bytes(frame))
        self._tick += 1

    def _to_bytes(self, frame: CanFrame) -> bytes:
        """CanFrame -> 20 adapter bytes (also for remote frames, which the codec does not send)."""
        if not frame.remote:
            return self._codec.encode_frame(frame)
        msg = bytearray([0xAA, 0x55, 0x01, 0x02 if frame.extended else 0x01, 0x02])
        msg.extend(frame.can_id.to_bytes(4, "little"))
        msg.append(frame.req_dlc)
        msg.extend(bytes(8))
        msg.append(0x00)
        msg.append(sum(msg[2:]) & 0xFF)
        return bytes(msg)

    @staticmethod
    def _cells(nn: int, elapsed: float) -> list[int]:
        """16 emulated cell voltages in mV (a slow wave, different for every battery)."""
        return [
            3300 + 5 * nn + int(8 * math.sin(elapsed / 3.0 + i * 0.7 + nn))
            for i in range(16)
        ]

    @staticmethod
    def _temp_raw(nn: int, index: int) -> int:
        """Emulated raw temperature byte (about 24..26 degC with the offset of config)."""
        return config.TEMP_RAW_OFFSET + 24 + (nn + index) % 3

    def _group_a(self, nn: int, elapsed: float) -> list[CanFrame]:
        """Pack, Max/Min and service frames (0x0408, 0x0409, 0x040D)."""
        cells = self._cells(nn, elapsed)
        pack_dv = sum(cells) // 100
        counter = self._counters.get(nn, 0)
        self._counters[nn] = (counter + 1) & 0xFF
        raw = [self._temp_raw(nn, i) for i in range(6)]
        pack = _u16(pack_dv) + bytes([raw[0], max(raw), 6, min(raw), 1, counter])
        hi, lo = max(cells), min(cells)
        mx = _u16(hi) + bytes([cells.index(hi) + 1]) + _u16(lo) + bytes(
            [2, cells.index(lo) + 1, 0]
        )
        svc = bytes([0x80, raw[1], raw[2], 0, 0, hi - lo, 0, 0])
        return [
            CanFrame(_cid(0x04, 0x08, 0x80, nn), pack),
            CanFrame(_cid(0x04, 0x08, nn, nn), pack),   # duplicate (destination = source)
            CanFrame(_cid(0x04, 0x09, 0x80, nn), mx),
            CanFrame(_cid(0x04, 0x0D, 0x80, nn), svc),
        ]

    def _group_b(self, nn: int, elapsed: float) -> list[CanFrame]:
        """Temperatures, 16 cell voltages and alarm flags (0x0300, 0x0400..0x0403, 0x0500, 0x0601)."""
        cells = self._cells(nn, elapsed)
        out = [CanFrame(_cid(0x03, 0x00, 0x80, nn),
                        bytes(self._temp_raw(nn, i) for i in range(6)))]
        for k in range(4):
            chunk = b"".join(_u16(v) for v in cells[k * 4:k * 4 + 4])
            out.append(CanFrame(_cid(0x04, k, 0x80, nn), chunk))
        out.append(CanFrame(_cid(0x05, 0x00, 0x80, nn), bytes(8)))
        out.append(CanFrame(_cid(0x06, 0x01, 0x80, nn), bytes(8)))
        return out

    @staticmethod
    def _misc() -> list[CanFrame]:
        """Frames of unusual shape: to check how they are shown in the log."""
        return [
            CanFrame(0x123, bytes([0x01, 0x02, 0x03]), extended=False),   # 11-bit, DLC 3
            CanFrame(0x7FF, b"", extended=False),                          # 11-bit, DLC 0
            CanFrame(0x18FFFFFF, bytes([0xAA, 0x55])),                     # 29-bit, DLC 2
            CanFrame(0x321, b"", extended=False, remote=True, req_dlc=2),  # RTR
        ]

    @staticmethod
    def _ident(nn: int) -> list[CanFrame]:
        """ASCII identification frames (0x040A, 0x040B, 0x040C)."""
        return [
            CanFrame(_cid(0x04, 0x0C, 0x80, nn), b"HVMU01  "),
            CanFrame(_cid(0x04, 0x0A, 0x80, nn), b"HVMU0123"),
            CanFrame(_cid(0x04, 0x0B, 0x80, nn), b"04141603"),
        ]
