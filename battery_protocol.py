"""Розшифрування кадрів акумуляторів Deye (HVMU01) і зберігання даних.

Виявлення акумулятора (identify_battery) і розшифрування вимірювань
(BatteryStore._decode) розділені. Протокол розшифрований зворотною розробкою,
тож усе, що позначено [ГІПОТЕЗА] або [НЕВІДОМО], не подається як факт.

ID = [група][тип][кому][від], по одному байту.
Кадри акумулятора до master: кому = 0x80, від = номер акумулятора nn.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

import config
from can_frame import CanFrame

MASTER_ADDR = 0x80

# (група, тип) -> очікуваний DLC. Саме ці кадри підтверджують наявність акумулятора.
_DETECT_DLC: dict[tuple[int, int], int] = {
    (0x04, 0x00): 8, (0x04, 0x01): 8, (0x04, 0x02): 8, (0x04, 0x03): 8,   # Cell
    (0x04, 0x08): 8,                                                       # Pack
    (0x04, 0x09): 8,                                                       # Max/Min
    (0x04, 0x0D): 8,                                                       # службові
    (0x04, 0x0A): 8, (0x04, 0x0B): 8, (0x04, 0x0C): 8,                     # ASCII-ідент.
    (0x03, 0x00): 6,                                                       # Temp 1-6
}
# [ГІПОТЕЗА] прапорці аварій: у всіх записаних логах завжди нулі
_ALARM_TYPES = {(0x05, 0x00), (0x06, 0x01)}


def split_id(can_id: int) -> tuple[int, int, int, int]:
    return (can_id >> 24) & 0xFF, (can_id >> 16) & 0xFF, (can_id >> 8) & 0xFF, can_id & 0xFF


def identify_battery(frame: CanFrame) -> int | None:
    """Повертає номер акумулятора, якщо кадр є підтвердженим кадром акумулятора.

    Дублі 0x0408nnnn (адресат = відправник) не мають адресата 0x80 і тому
    відкидаються. Адреси поза 1..99 ігноруються.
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


@dataclass
class BatteryData:
    number: int
    cells_mv: list = field(default_factory=lambda: [None] * config.CELL_COUNT)
    temps_raw: list = field(default_factory=lambda: [None] * config.TEMP_COUNT)
    pack_dv: int | None = None        # 0.1 В
    max_mv: int | None = None
    max_cell: int | None = None
    min_mv: int | None = None
    min_cell: int | None = None
    delta_mv: int | None = None
    counter: int | None = None
    last_seen: float = 0.0

    def temp_c(self, index: int) -> int | None:
        raw = self.temps_raw[index]
        if raw is None or raw == 0:
            return None
        return raw - config.TEMP_RAW_OFFSET


@dataclass
class FrameEffect:
    battery: int | None = None      # номер акумулятора, дані якого оновлено
    is_new: bool = False            # акумулятор виявлено вперше
    alarm: str | None = None        # текст попередження про ненульові прапорці


def _u16(data: bytes, i: int) -> int:
    return (data[i] << 8) | data[i + 1]


class BatteryStore:
    def __init__(self) -> None:
        self._items: dict[int, BatteryData] = {}
        self._last_alarm: dict[tuple[int, int], bytes] = {}

    def clear(self) -> None:
        self._items.clear()
        self._last_alarm.clear()

    def numbers(self) -> list[int]:
        return sorted(self._items)

    def get(self, number: int) -> BatteryData | None:
        return self._items.get(number)

    def is_online(self, number: int, timeout: float | None = None) -> bool:
        item = self._items.get(number)
        if item is None:
            return False
        limit = config.BATTERY_OFFLINE_TIMEOUT_S if timeout is None else timeout
        return (time.monotonic() - item.last_seen) <= limit

    def process(self, frame: CanFrame) -> FrameEffect:
        if frame.remote or not frame.extended:
            return FrameEffect()   # лише журнал: це не кадри акумуляторів
        group, ftype, dest, src = split_id(frame.can_id)

        if (frame.extended and dest == MASTER_ADDR and (group, ftype) in _ALARM_TYPES
                and frame.dlc == 8 and config.BATTERY_MIN <= src <= config.BATTERY_MAX):
            return self._check_alarm(frame, src)

        number = identify_battery(frame)
        if number is None:
            return FrameEffect()

        is_new = number not in self._items
        if is_new:
            self._items[number] = BatteryData(number=number)
        battery = self._items[number]
        battery.last_seen = time.monotonic()
        self._decode(battery, group, ftype, frame.data)
        return FrameEffect(battery=number, is_new=is_new)

    # --- розшифрування -----------------------------------------------------
    @staticmethod
    def _decode(battery: BatteryData, group: int, ftype: int, d: bytes) -> None:
        if group == 0x04 and 0x00 <= ftype <= 0x03:
            base = ftype * 4
            for k in range(4):
                battery.cells_mv[base + k] = _u16(d, 2 * k)
        elif group == 0x03 and ftype == 0x00:
            for i in range(min(config.TEMP_COUNT, len(d))):
                battery.temps_raw[i] = d[i]
        elif group == 0x04 and ftype == 0x08:
            battery.pack_dv = _u16(d, 0)
            battery.counter = d[7]
        elif group == 0x04 and ftype == 0x09:
            battery.max_mv = _u16(d, 0)
            battery.max_cell = d[2]
            battery.min_mv = _u16(d, 3)
            battery.min_cell = d[6]
        elif group == 0x04 and ftype == 0x0D:
            battery.delta_mv = d[5]
        # 0x040A/0B/0C (ASCII-ідентифікація) лише підтверджують присутність.

    def _check_alarm(self, frame: CanFrame, number: int) -> FrameEffect:
        key = (number, frame.can_id)
        previous = self._last_alarm.get(key, bytes(8))
        self._last_alarm[key] = frame.data
        if any(frame.data) and frame.data != previous:
            hex_data = " ".join(f"{b:02X}" for b in frame.data)
            return FrameEffect(alarm=(
                f"Battery №{number}: ненульові байти в 0x{frame.can_id:08X} "
                f"({hex_data}). Можлива аварія [ГІПОТЕЗА]"
            ))
        return FrameEffect()
