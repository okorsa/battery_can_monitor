"""Battery data model and the decoder for Deye HVMU01 batteries.

The protocol was reverse-engineered, so everything marked [HYPOTHESIS] or [UNKNOWN]
is not presented as a fact.

Every protocol decoder ("store") has the same interface (ProtocolStore):
    process(frame) -> FrameEffect   decode one frame, update the stored batteries
    clear(), numbers(), get(n), is_online(n)
so the window does not depend on the protocol.

Deye CAN ID = [group][type][destination][source], one byte each.
Frames from a battery to the master: destination = 0x80, source = battery number nn.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import config
from can_frame import CanFrame

MASTER_ADDR = 0x80   # address of the master (the device that collects the battery data)

# (group, type) -> expected DLC. Exactly these frames confirm the presence of a battery.
_DETECT_DLC: dict[tuple[int, int], int] = {
    (0x04, 0x00): 8, (0x04, 0x01): 8, (0x04, 0x02): 8, (0x04, 0x03): 8,   # Cell voltages
    (0x04, 0x08): 8,                                                       # Pack
    (0x04, 0x09): 8,                                                       # Max/Min
    (0x04, 0x0D): 8,                                                       # service
    (0x04, 0x0A): 8, (0x04, 0x0B): 8, (0x04, 0x0C): 8,                     # ASCII identification
    (0x03, 0x00): 6,                                                       # Temp 1-6
}
# [HYPOTHESIS] alarm flags: always zeros in all recorded logs
_ALARM_TYPES = {(0x05, 0x00), (0x06, 0x01)}


@dataclass
class BatteryData:
    """Everything known about one battery. Fields a protocol does not provide stay None."""
    number: int
    cells_mv: list = field(default_factory=lambda: [None] * config.CELL_COUNT_MAX)
    cells_seen: list = field(default_factory=lambda: [None] * config.CELL_COUNT_MAX)
    temps_c: list = field(default_factory=lambda: [None] * config.TEMP_COUNT_MAX)
    temps_seen: list = field(default_factory=lambda: [None] * config.TEMP_COUNT_MAX)
    pack_seen: float | None = None                       # time (monotonic) of the last pack value
    delta_seen: float | None = None                      # time (monotonic) of the last cell delta
    summary: dict = field(default_factory=dict)          # {text key: value} shown next to "Pack"
    details: dict = field(default_factory=dict)          # {text key: value} shown in the extra line
    last_seen: float = 0.0                               # time (monotonic) of the last frame


@dataclass
class FrameEffect:
    """What one processed frame changed."""
    battery: int | None = None      # number of the battery whose data was updated
    is_new: bool = False            # the battery was detected for the first time
    alarm: tuple | None = None      # (text key, parameters) of a warning about non-zero flags


class ProtocolStore:
    """Base class: storage of the batteries found on the bus."""

    def __init__(self) -> None:
        self._items: dict[int, BatteryData] = {}

    def clear(self) -> None:
        self._items.clear()

    def numbers(self) -> list[int]:
        return sorted(self._items)

    def get(self, number: int) -> BatteryData | None:
        return self._items.get(number)

    def is_online(self, number: int, timeout: float | None = None) -> bool:
        """True if frames of this battery were received during the last `timeout` seconds."""
        item = self._items.get(number)
        if item is None:
            return False
        limit = config.BATTERY_OFFLINE_TIMEOUT_S if timeout is None else timeout
        return (time.monotonic() - item.last_seen) <= limit

    def process(self, frame: CanFrame) -> FrameEffect:
        raise NotImplementedError

    def _touch(self, number: int) -> tuple[BatteryData, bool]:
        """Return the battery record (created on first use) and whether it is new."""
        is_new = number not in self._items
        if is_new:
            self._items[number] = BatteryData(number=number)
        battery = self._items[number]
        battery.last_seen = time.monotonic()
        return battery, is_new


class NullStore(ProtocolStore):
    """Placeholder for protocols without a decoder (Deye (TBD)): frames are only logged."""

    def process(self, frame: CanFrame) -> FrameEffect:
        return FrameEffect()


def split_id(can_id: int) -> tuple[int, int, int, int]:
    """29-bit Deye ID -> (group, type, destination, source)."""
    return (can_id >> 24) & 0xFF, (can_id >> 16) & 0xFF, (can_id >> 8) & 0xFF, can_id & 0xFF


def identify_battery(frame: CanFrame) -> int | None:
    """Return the battery number if the frame is a confirmed battery frame.

    Duplicates 0x0408nnnn (destination = source) have no 0x80 destination and are
    rejected. Addresses outside 1..99 are ignored.
    """
    if not frame.extended or frame.remote:
        return None
    group, ftype, dest, src = split_id(frame.can_id)
    if dest != MASTER_ADDR:
        return None
    if not (config.BATTERY_MIN <= src <= config.BATTERY_MAX):
        return None
    expected = _DETECT_DLC.get((group, ftype))
    if expected is None or frame.dlc != expected:
        return None
    return src


def _u16(data: bytes, i: int) -> int:
    """Big-endian unsigned 16-bit value at offset i."""
    return (data[i] << 8) | data[i + 1]


class BatteryStore(ProtocolStore):
    """Decoder of Deye HVMU01 frames."""

    def __init__(self) -> None:
        super().__init__()
        self._last_alarm: dict[tuple[int, int], bytes] = {}

    def clear(self) -> None:
        super().clear()
        self._last_alarm.clear()

    def process(self, frame: CanFrame) -> FrameEffect:
        if frame.remote or not frame.extended:
            return FrameEffect()   # log only: these are not battery frames
        group, ftype, dest, src = split_id(frame.can_id)

        if (dest == MASTER_ADDR and (group, ftype) in _ALARM_TYPES
                and frame.dlc == 8 and config.BATTERY_MIN <= src <= config.BATTERY_MAX):
            return self._check_alarm(frame, src)

        number = identify_battery(frame)
        if number is None:
            return FrameEffect()

        battery, is_new = self._touch(number)
        self._decode(battery, group, ftype, frame.data)
        return FrameEffect(battery=number, is_new=is_new)

    # --- decoding ------------------------------------------------------------
    @staticmethod
    def _decode(battery: BatteryData, group: int, ftype: int, d: bytes) -> None:
        now = time.monotonic()
        if group == 0x04 and 0x00 <= ftype <= 0x03:
            # 0x0400..0x0403: four cell voltages each, unsigned 16-bit big-endian, mV
            base = ftype * 4
            for k in range(4):
                mv = _u16(d, 2 * k)
                battery.cells_mv[base + k] = mv or None      # 0 = no value
                battery.cells_seen[base + k] = now if mv else None
        elif group == 0x03 and ftype == 0x00:
            # 0x0300: six temperature bytes. [HYPOTHESIS] degC = raw - TEMP_RAW_OFFSET
            for i in range(min(6, len(d))):
                raw = d[i]
                battery.temps_c[i] = (raw - config.TEMP_RAW_OFFSET) if raw else None
                battery.temps_seen[i] = now if raw else None
        elif group == 0x04 and ftype == 0x08:
            # 0x0408: pack voltage in 0.1 V; the last byte is a counter
            battery.summary["pack"] = f"{_u16(d, 0) / 10:.1f} V"
            battery.pack_seen = now
        elif group == 0x04 and ftype == 0x0D:
            # 0x040D: byte 5 = cell voltage difference, mV
            battery.summary["delta"] = f"{d[5]} mV"
            battery.delta_seen = now
        # 0x0409 (max/min cell) is not displayed; 0x040A/0B/0C (ASCII identification)
        # only confirm the presence of the battery.

    def _check_alarm(self, frame: CanFrame, number: int) -> FrameEffect:
        key = (number, frame.can_id)
        previous = self._last_alarm.get(key, bytes(8))
        self._last_alarm[key] = frame.data
        if any(frame.data) and frame.data != previous:
            hex_data = " ".join(f"{b:02X}" for b in frame.data)
            return FrameEffect(alarm=("msg_alarm", {
                "n": number, "id": frame.can_id, "data": hex_data}))
        return FrameEffect()
