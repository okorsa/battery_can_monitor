"""Тестовий режим: генерує кадри за структурою, описаною в протоколі Deye.

Це ЕМУЛЯЦІЯ. Значення не належать реальному пристрою. Режим вмикається лише
вибором пункту DEMO у списку портів.
"""
from __future__ import annotations

import math
import time

from PySide6.QtCore import QThread, Signal

from can_frame import CanFrame


def _cid(group: int, ftype: int, dest: int, src: int) -> int:
    return (group << 24) | (ftype << 16) | (dest << 8) | src


def _u16(value: int) -> bytes:
    return bytes([(value >> 8) & 0xFF, value & 0xFF])


class DemoThread(QThread):
    frames = Signal(list)
    failed = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._counters: dict[int, int] = {}

    def run(self) -> None:
        t0 = time.monotonic()
        tick = 0
        while not self.isInterruptionRequested():
            elapsed = time.monotonic() - t0
            batteries = [1, 2] + ([3] if elapsed > 6 else [])
            batch: list[CanFrame] = []
            for nn in batteries:
                if tick % 2 == 0:
                    batch.extend(self._group_a(nn, elapsed))
                else:
                    batch.extend(self._group_b(nn, elapsed))
                if tick % 40 == 1:
                    batch.extend(self._ident(nn))
            if tick % 8 == 3:
                batch.extend(self._misc())
            self.frames.emit(batch)
            tick += 1
            self.msleep(250)

    # --- допоміжні ---------------------------------------------------------
    @staticmethod
    def _cells(nn: int, elapsed: float) -> list[int]:
        return [
            3300 + 5 * nn + int(8 * math.sin(elapsed / 3.0 + i * 0.7 + nn))
            for i in range(16)
        ]

    @staticmethod
    def _temp_raw(nn: int, index: int) -> int:
        return 42 + 24 + (nn + index) % 3

    def _group_a(self, nn: int, elapsed: float) -> list[CanFrame]:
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
            CanFrame(_cid(0x04, 0x08, nn, nn), pack),   # дубль (адресат = відправник)
            CanFrame(_cid(0x04, 0x09, 0x80, nn), mx),
            CanFrame(_cid(0x04, 0x0D, 0x80, nn), svc),
        ]

    def _group_b(self, nn: int, elapsed: float) -> list[CanFrame]:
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
        """Кадри нестандартного вигляду: щоб перевірити відображення в журналі."""
        return [
            CanFrame(0x123, bytes([0x01, 0x02, 0x03]), extended=False),   # 11 біт, DLC 3
            CanFrame(0x7FF, b"", extended=False),                          # 11 біт, DLC 0
            CanFrame(0x18FFFFFF, bytes([0xAA, 0x55])),                     # 29 біт, DLC 2
            CanFrame(0x321, b"", extended=False, remote=True, req_dlc=2),  # RTR
        ]

    @staticmethod
    def _ident(nn: int) -> list[CanFrame]:
        return [
            CanFrame(_cid(0x04, 0x0C, 0x80, nn), b"HVMU01  "),
            CanFrame(_cid(0x04, 0x0A, 0x80, nn), b"HVMU0123"),
            CanFrame(_cid(0x04, 0x0B, 0x80, nn), b"04141603"),
        ]
