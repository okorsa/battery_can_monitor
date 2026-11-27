"""CAN-кадр і перетворення між текстовим представленням CAN Monitor та
внутрішньою структурою.

Текстовий формат (режим China у CAN Monitor 3000 v0.5):
    0x17A2FF80x;8;0x01;0x00;0x00;0x00;0x00;0x00;0x00;0x00;
Тут `x` після ID є роздільником (не частина ID і не байт даних),
далі DLC і байти даних. Ведучі нулі в ID логер відкидає (0x501FF80x = 0x0501FF80).
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

MAX_EXT_ID = 0x1FFFFFFF
MAX_STD_ID = 0x7FF


class FrameParseError(ValueError):
    """Текст не є коректним представленням CAN-кадру."""


@dataclass(frozen=True)
class CanFrame:
    can_id: int
    data: bytes
    extended: bool = True
    timestamp: float = field(default_factory=time.time)
    remote: bool = False      # RTR-кадр: даних немає, лише запитаний DLC
    req_dlc: int = 0          # DLC remote-кадру

    @property
    def dlc(self) -> int:
        return self.req_dlc if self.remote else len(self.data)


def format_frame(frame: CanFrame) -> str:
    """CanFrame -> текст журналу.

    Розширений (29 біт): `0x501FF80x;8;0x00;0x0B;...;`
    Стандартний (11 біт): `0x123;3;0x01;0x02;0x03;`  (без `x` після ID)
    Remote-кадр:          `0x123;2;RTR;`
    """
    id_text = f"0x{frame.can_id:X}" + ("x" if frame.extended else "")
    parts = [id_text, str(frame.dlc)]
    if frame.remote:
        parts.append("RTR")
    else:
        parts.extend(f"0x{b:02X}" for b in frame.data)
    return ";".join(parts) + ";"


_ID_RE = re.compile(r"^0[xX]([0-9A-Fa-f]{1,8})([xX]?)$")
_LOG_PREFIX_RE = re.compile(r"^\s*(?:RX|TX)\s+", re.IGNORECASE)
_LOG_SUFFIX_RE = re.compile(r"\s*\[[^\]]*\]\s*$")
_BYTE_RE = re.compile(r"^0[xX]([0-9A-Fa-f]{1,2})$")


def parse_text_frame(text: str, extended: bool = True) -> CanFrame:
    """Розбирає текстове представлення кадру.

    Допускаються префікси журналу (час, RX/TX), вони ігноруються:
        1288,6232;TX;0x501FF80x;8;0x00;...;
    ID, DLC і байти даних не змінюються, лише перевіряються.
    """
    text = _LOG_SUFFIX_RE.sub("", _LOG_PREFIX_RE.sub("", text))
    tokens = [t.strip() for t in text.strip().split(";")]
    while tokens and tokens[-1] == "":
        tokens.pop()
    if not tokens:
        raise FrameParseError("Порожній рядок")

    id_index = None
    for i, token in enumerate(tokens):
        if _ID_RE.match(token):
            id_index = i
            break
    if id_index is None:
        raise FrameParseError(
            "Не знайдено CAN ID у форматі 0x...x, наприклад "
            "0x501FF80x;8;0x00;0x0B;0xB8;0x01;0x00;0x00;0x00;0x00;"
        )

    id_match = _ID_RE.match(tokens[id_index])
    can_id = int(id_match.group(1), 16)
    # `x` після ID = розширений кадр; без `x` = стандартний 11-бітний
    extended = extended if id_match.group(2) else False
    limit = MAX_EXT_ID if extended else MAX_STD_ID
    if can_id > limit:
        raise FrameParseError(f"CAN ID 0x{can_id:X} виходить за межі {limit.bit_length()} біт")

    rest = tokens[id_index + 1:]
    if not rest:
        raise FrameParseError("Відсутнє поле DLC")
    if not rest[0].isdigit():
        raise FrameParseError(f"DLC має бути числом від 0 до 8, отримано '{rest[0]}'")
    dlc = int(rest[0])
    if dlc > 8:
        raise FrameParseError(f"DLC {dlc} більше 8")

    data_tokens = rest[1:]
    if any(t.upper() == "RTR" for t in data_tokens):
        raise FrameParseError("Remote-кадри (RTR) надсилати не підтримується")
    if len(data_tokens) != dlc:
        raise FrameParseError(
            f"DLC = {dlc}, але байтів даних {len(data_tokens)}"
        )
    data = bytearray()
    for token in data_tokens:
        m = _BYTE_RE.match(token)
        if not m:
            raise FrameParseError(f"Некоректний байт даних '{token}' (очікується 0x..)")
        data.append(int(m.group(1), 16))

    return CanFrame(can_id=can_id, data=bytes(data), extended=extended)
