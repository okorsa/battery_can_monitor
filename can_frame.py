"""CAN frame and conversion between the CAN Monitor text format and the internal structure.

Text format (China mode of CAN Monitor 3000 v0.5):
    0x17A2FF80x;8;0x01;0x00;0x00;0x00;0x00;0x00;0x00;0x00;
The `x` after the ID is a separator (neither part of the ID nor a data byte): it marks a
29-bit (extended) frame. Then come the DLC and the data bytes. The logger drops leading
zeros of the ID (0x501FF80x = 0x0501FF80).
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

MAX_EXT_ID = 0x1FFFFFFF   # largest 29-bit identifier
MAX_STD_ID = 0x7FF        # largest 11-bit identifier


class FrameParseError(ValueError):
    """The text is not a valid representation of a CAN frame."""


@dataclass(frozen=True)
class CanFrame:
    can_id: int
    data: bytes
    extended: bool = True                          # True: 29-bit ID, False: 11-bit ID
    timestamp: float = field(default_factory=time.time)
    remote: bool = False                           # RTR frame: no data, only the requested DLC
    req_dlc: int = 0                               # DLC of a remote frame

    @property
    def dlc(self) -> int:
        return self.req_dlc if self.remote else len(self.data)


def format_frame(frame: CanFrame) -> str:
    """CanFrame -> log text.

    Extended (29-bit): `0x501FF80x;8;0x00;0x0B;...;`
    Standard (11-bit): `0x123;3;0x01;0x02;0x03;`  (no `x` after the ID)
    Remote frame:      `0x123;2;RTR;`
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
    """Parse the text representation of a frame.

    Log prefixes (time, RX/TX) and the trailing "[...]" note are ignored:
        1288,6232;TX;0x501FF80x;8;0x00;...;
    The ID, DLC and data bytes are not changed, only validated.
    `extended` is the frame type allowed for IDs written with the `x` marker.
    """
    text = _LOG_SUFFIX_RE.sub("", _LOG_PREFIX_RE.sub("", text))
    tokens = [t.strip() for t in text.strip().split(";")]
    while tokens and tokens[-1] == "":
        tokens.pop()
    if not tokens:
        raise FrameParseError("Empty line")

    id_index = None
    for i, token in enumerate(tokens):
        if _ID_RE.match(token):
            id_index = i
            break
    if id_index is None:
        raise FrameParseError(
            "CAN ID in the 0x...x format not found, for example "
            "0x501FF80x;8;0x00;0x0B;0xB8;0x01;0x00;0x00;0x00;0x00;"
        )

    id_match = _ID_RE.match(tokens[id_index])
    can_id = int(id_match.group(1), 16)
    # `x` after the ID = extended frame; without `x` = standard 11-bit frame
    extended = extended if id_match.group(2) else False
    limit = MAX_EXT_ID if extended else MAX_STD_ID
    if can_id > limit:
        raise FrameParseError(f"CAN ID 0x{can_id:X} is out of the {limit.bit_length()}-bit range")

    rest = tokens[id_index + 1:]
    if not rest:
        raise FrameParseError("DLC field is missing")
    if not rest[0].isdigit():
        raise FrameParseError(f"DLC must be a number from 0 to 8, got '{rest[0]}'")
    dlc = int(rest[0])
    if dlc > 8:
        raise FrameParseError(f"DLC {dlc} is greater than 8")

    data_tokens = rest[1:]
    if any(t.upper() == "RTR" for t in data_tokens):
        raise FrameParseError("Sending remote (RTR) frames is not supported")
    if len(data_tokens) != dlc:
        raise FrameParseError(f"DLC = {dlc}, but there are {len(data_tokens)} data bytes")
    data = bytearray()
    for token in data_tokens:
        m = _BYTE_RE.match(token)
        if not m:
            raise FrameParseError(f"Invalid data byte '{token}' (0x.. expected)")
        data.append(int(m.group(1), 16))

    return CanFrame(can_id=can_id, data=bytes(data), extended=extended)
