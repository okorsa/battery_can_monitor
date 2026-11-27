"""Adapter codec: the bytes that physically travel through the COM port (2,000,000 baud).

The RECEIVE format is confirmed by real RAW logs (1618 frames, no checksum errors):
a fixed frame of 20 bytes

    byte  0-1   AA 55        header
    byte  2     01           type: data frame
    byte  3     01 / 02      ID type: 01 = standard (11-bit), 02 = extended (29-bit)
    byte  4     01 / 02      01 = data frame, 02 = remote (RTR)
    bytes 5-8   ID           4 bytes, least significant byte first (08 80 00 03 -> 0x03008008)
    byte  9     DLC          0..8
    bytes 10-17 data         8 bytes, unused ones padded with zeros
    byte  18    00           reserved
    byte  19    checksum     (sum of bytes 2..18) & 0xFF

Example from a log:  AA 55 01 02 01 08 80 00 03 06 40 40 40 3F 40 40 00 00 00 14
                     -> ID 0x03008008, DLC 6, data 40 40 40 3F 40 40

TRANSMITTED frames are encoded in the same format (per the documentation of adapters of this
type). This is not yet verified on the real device. The init command (init_command) is not
verified either, so it is disabled by default (config.SEND_INIT_ON_CONNECT).
"""
from __future__ import annotations

from can_frame import MAX_EXT_ID, MAX_STD_ID, CanFrame


class AdapterCodec:
    """Codec interface: CanFrame <-> adapter bytes."""

    name = "base"

    def init_command(self) -> bytes | None:
        """Bytes that configure the adapter after the port is opened (None = nothing to send)."""
        return None

    def encode_frame(self, frame: CanFrame) -> bytes:
        raise NotImplementedError

    def feed(self, data: bytes) -> list[CanFrame]:
        """Add bytes received from the port and return all completely received frames."""
        raise NotImplementedError

    def take_rejected(self) -> list[bytes]:
        """Bytes that could not be recognised as a frame (shown in the log). Clears them."""
        return []

    def reset(self) -> None:
        pass


class Fixed20Codec(AdapterCodec):
    name = "20-byte frame AA 55 01"

    _SYNC = b"\xAA\x55"        # frame header
    _LEN = 20                  # frame length in bytes
    _MAX_BUFFER = 4096         # limit of the receive buffer, bytes
    # CAN speed (bit/s) -> speed code used by the init command
    _BITRATES = {
        1_000_000: 0x01, 800_000: 0x02, 500_000: 0x03, 400_000: 0x04,
        250_000: 0x05, 200_000: 0x06, 125_000: 0x07, 100_000: 0x08,
        50_000: 0x09, 20_000: 0x0A, 10_000: 0x0B, 5_000: 0x0C,
    }

    def __init__(self, bitrate: int = 250_000, extended: bool = True) -> None:
        if bitrate not in self._BITRATES:
            raise ValueError(f"Unsupported CAN bit rate: {bitrate}")
        self._bitrate = bitrate
        self._extended = extended
        self._buf = bytearray()      # bytes received but not yet parsed
        self._junk = bytearray()     # bytes skipped as not belonging to a frame

    def reset(self) -> None:
        self._buf.clear()
        self._junk.clear()

    # --- transmit ------------------------------------------------------------
    def init_command(self) -> bytes:
        """Adapter setup command (20-byte frame mode). NOT VERIFIED."""
        msg = bytearray([0xAA, 0x55, 0x02, self._BITRATES[self._bitrate]])
        msg.append(0x02 if self._extended else 0x01)   # frame type: 1 std, 2 ext
        msg.extend(b"\x00\x00\x00\x00")                # ID filter (accept everything)
        msg.extend(b"\x00\x00\x00\x00")                # mask
        msg.append(0x00)                               # mode: normal
        msg.append(0x00)                               # automatic retransmission on
        msg.extend(b"\x00\x00\x00\x00")
        msg.append(sum(msg[2:]) & 0xFF)
        return bytes(msg)

    def encode_frame(self, frame: CanFrame) -> bytes:
        """CanFrame -> 20 bytes for the adapter. Raises ValueError for frames that cannot be sent."""
        if frame.remote:
            raise ValueError("sending remote (RTR) frames is not supported")
        if frame.dlc > 8:
            raise ValueError("DLC is greater than 8")
        if frame.extended and frame.can_id > MAX_EXT_ID:
            raise ValueError("ID is out of the 29-bit range")
        if not frame.extended and frame.can_id > MAX_STD_ID:
            raise ValueError("ID is out of the 11-bit range")
        msg = bytearray([0xAA, 0x55, 0x01, 0x02 if frame.extended else 0x01, 0x01])
        msg.extend(frame.can_id.to_bytes(4, "little"))
        msg.append(frame.dlc)
        msg.extend(bytes(frame.data).ljust(8, b"\x00"))
        msg.append(0x00)
        msg.append(sum(msg[2:]) & 0xFF)
        return bytes(msg)

    # --- receive -------------------------------------------------------------
    @staticmethod
    def _parse(f: bytes) -> CanFrame | None:
        """20 bytes -> CanFrame, or None if this is not a valid frame."""
        if f[2] != 0x01 or f[3] not in (0x01, 0x02) or f[4] not in (0x01, 0x02):
            return None
        if (sum(f[2:19]) & 0xFF) != f[19] or f[9] > 8:
            return None
        extended = f[3] == 0x02
        can_id = int.from_bytes(f[5:9], "little")
        if can_id > (MAX_EXT_ID if extended else MAX_STD_ID):
            return None
        if f[4] == 0x02:
            return CanFrame(can_id=can_id, data=b"", extended=extended, remote=True, req_dlc=f[9])
        return CanFrame(can_id=can_id, data=bytes(f[10:10 + f[9]]), extended=extended)

    def feed(self, data: bytes) -> list[CanFrame]:
        buf = self._buf
        buf.extend(data)
        frames: list[CanFrame] = []
        while True:
            i = buf.find(self._SYNC)
            if i < 0:
                keep = 1 if buf and buf[-1] == 0xAA else 0     # AA may be the start of a header
                cut = len(buf) - keep
                self._junk.extend(buf[:cut])
                del buf[:cut]
                break
            if i:
                self._junk.extend(buf[:i])
                del buf[:i]
            if len(buf) < self._LEN:
                break                                          # the frame is not complete yet
            frame = self._parse(bytes(buf[:self._LEN]))
            if frame is None:                                  # checksum / format error: skip a byte
                self._junk.append(buf[0])
                del buf[:1]
                continue
            del buf[:self._LEN]
            frames.append(frame)
        if len(buf) > self._MAX_BUFFER:
            self._junk.extend(buf)
            buf.clear()
        return frames

    def take_rejected(self) -> list[bytes]:
        if not self._junk:
            return []
        chunk = bytes(self._junk)
        self._junk.clear()
        return [chunk]


def make_codec(bitrate: int, extended: bool) -> AdapterCodec:
    """Create the codec for the adapter. `bitrate` is in bit/s."""
    return Fixed20Codec(bitrate=bitrate, extended=extended)
