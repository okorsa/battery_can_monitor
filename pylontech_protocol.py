"""Decoder of the Pylontech CAN protocol (ALPHA: built from the public description,
not tested on a real battery).

Source: the publicly available description of the Pylontech CAN protocol (US2000B / US3000
class batteries): standard 11-bit frames, 500 kbit/s, every frame is sent about once per
second, multi-byte values are little-endian, signed values are two's complement.

    0x351  charge/discharge limits  uint16 charge voltage 0.1 V; int16 charge current limit 0.1 A;
                                    int16 discharge current limit 0.1 A; int16 discharge voltage 0.1 V
    0x355  state                    uint16 SOC %; uint16 SOH %
    0x356  measurements             int16 voltage 0.01 V; int16 current 0.1 A; int16 temperature 0.1 degC
    0x359  protection / alarms      bytes 0..3 flag bitfields; byte 4 module count; bytes 5..6 "PN"
    0x35C  request flags            byte 0: bit7 charge enable, bit6 discharge enable,
                                    bit5 force charge I, bit4 force charge II
    0x35E  manufacturer name        ASCII
    0x305  inverter heartbeat       (sent by the inverter, ignored)

With several modules the source describes the address offset: ID = base + 0x1000 * adr
(adr 0..7, set by DIP switches). Such frames are shown as battery number adr + 1.

The protocol gives only pack-level values: there are no per-cell voltages and no individual
temperature sensors, so the cell and temperature rows stay "--". The bit meaning of the
alarm bytes is not confirmed, so they are shown as raw hex.
"""
from __future__ import annotations

import time

import config
from battery_protocol import BatteryData, FrameEffect, ProtocolStore
from can_frame import CanFrame

_KNOWN_BASE_IDS = {0x351, 0x355, 0x356, 0x359, 0x35C, 0x35E}
_MAX_ADDRESS = 7   # DIP switch address range of the module offset


def _i16(data: bytes, i: int) -> int:
    """Little-endian signed 16-bit value at offset i."""
    value = data[i] | (data[i + 1] << 8)
    return value - 0x10000 if value & 0x8000 else value


def _u16(data: bytes, i: int) -> int:
    """Little-endian unsigned 16-bit value at offset i."""
    return data[i] | (data[i + 1] << 8)


def _split_id(can_id: int) -> tuple[int, int]:
    """CAN ID -> (base ID, module address 0..7)."""
    return can_id & 0x0FFF, (can_id >> 12) & 0x0F


class PylontechStore(ProtocolStore):
    """Decoder of Pylontech battery frames."""

    def __init__(self) -> None:
        super().__init__()
        self._last_flags: dict[int, bytes] = {}

    def clear(self) -> None:
        super().clear()
        self._last_flags.clear()

    def process(self, frame: CanFrame) -> FrameEffect:
        if frame.remote:
            return FrameEffect()
        base, address = _split_id(frame.can_id)
        if base not in _KNOWN_BASE_IDS or address > _MAX_ADDRESS:
            return FrameEffect()
        if frame.can_id != base + 0x1000 * address or len(frame.data) < 2:
            return FrameEffect()

        number = address + 1
        if not (config.BATTERY_MIN <= number <= config.BATTERY_MAX):
            return FrameEffect()
        d = frame.data
        battery, is_new = self._touch(number)
        alarm = None
        try:
            alarm = self._decode(battery, base, d)
        except IndexError:
            pass   # a frame shorter than the protocol says: keep what was decoded so far
        return FrameEffect(battery=number, is_new=is_new, alarm=alarm)

    def _decode(self, battery: BatteryData, base: int, d: bytes) -> tuple | None:
        if base == 0x351 and len(d) >= 8:
            battery.details["charge_limit"] = f"{_u16(d, 0) / 10:.1f} V / {_i16(d, 2) / 10:.1f} A"
            battery.details["discharge_limit"] = f"{_i16(d, 6) / 10:.1f} V / {_i16(d, 4) / 10:.1f} A"
        elif base == 0x355 and len(d) >= 4:
            battery.summary["soc"] = f"{_u16(d, 0)} %"
            battery.summary["soh"] = f"{_u16(d, 2)} %"
        elif base == 0x356 and len(d) >= 6:
            battery.summary["pack"] = f"{_i16(d, 0) / 100:.2f} V"
            battery.summary["current"] = f"{_i16(d, 2) / 10:.1f} A"
            battery.summary["temp_avg"] = f"{_i16(d, 4) / 10:.1f} °C"
            battery.pack_seen = time.monotonic()
        elif base == 0x359 and len(d) >= 5:
            flags = bytes(d[:4])
            battery.details["flags"] = " ".join(f"{b:02X}" for b in flags)
            battery.details["modules"] = str(d[4])
            previous = self._last_flags.get(battery.number, bytes(4))
            self._last_flags[battery.number] = flags
            if any(flags) and flags != previous:
                return ("msg_alarm", {"n": battery.number, "id": 0x359,
                                      "data": " ".join(f"{b:02X}" for b in d)})
        elif base == 0x35C and len(d) >= 1:
            b = d[0]
            parts = ["CHG " + ("on" if b & 0x80 else "off"),
                     "DSG " + ("on" if b & 0x40 else "off")]
            if b & 0x20:
                parts.append("force charge I")
            if b & 0x10:
                parts.append("force charge II")
            battery.details["requests"] = ", ".join(parts)
        elif base == 0x35E:
            text = bytes(d).split(b"\x00")[0].decode("ascii", errors="replace").strip()
            if text:
                battery.details["vendor"] = text
        return None
