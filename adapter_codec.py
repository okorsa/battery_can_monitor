"""Кодек протоколу адаптера (байти, які фізично йдуть через COM-порт, 2 000 000 бод).

Формат ПРИЙМАННЯ підтверджено вашими RAW-логами (1618 кадрів, жодної помилки суми):
фіксований кадр з 20 байтів

    байт  0-1   AA 55        заголовок
    байт  2     01           тип: кадр даних
    байт  3     01 / 02      ID: 01 = стандартний (11 біт), 02 = розширений (29 біт)
    байт  4     01 / 02      01 = кадр даних, 02 = remote (RTR)
    байти 5-8   ID           4 байти, молодший байт першим (08 80 00 03 -> 0x03008008)
    байт  9     DLC          0..8
    байти 10-17 дані         8 байтів, невикористані доповнені нулями
    байт  18    00           резерв
    байт  19    сума         (сума байтів 2..18) & 0xFF

Приклад з логу:  AA 55 01 02 01 08 80 00 03 06 40 40 40 3F 40 40 00 00 00 14
                 -> ID 0x03008008, DLC 6, дані 40 40 40 3F 40 40

ПЕРЕДАВАННЯ кадрів кодується в той самий формат (за документацією адаптерів цього типу).
Це ще не перевірено на вашому пристрої. Команда ініціалізації (init_command) теж
не перевірена, тому за замовчуванням вимкнена (config.SEND_INIT_ON_CONNECT).
"""
from __future__ import annotations

from can_frame import MAX_EXT_ID, MAX_STD_ID, CanFrame


class AdapterCodec:
    """Інтерфейс кодека: CanFrame <-> байти адаптера."""

    name = "base"

    def init_command(self) -> bytes | None:
        return None

    def encode_frame(self, frame: CanFrame) -> bytes:
        raise NotImplementedError

    def feed(self, data: bytes) -> list[CanFrame]:
        """Додає отримані з порту байти й повертає всі повністю прийняті кадри."""
        raise NotImplementedError

    def take_rejected(self) -> list[bytes]:
        """Байти, які не вдалося розпізнати як кадр (для показу в журналі). Скидає накопичене."""
        return []

    def reset(self) -> None:
        pass


class Fixed20Codec(AdapterCodec):
    name = ("20-байтовий кадр AA 55 01 (прийом підтверджено логами, "
            "передача за документацією, не перевірена)")

    _SYNC = b"\xAA\x55"
    _LEN = 20
    _MAX_BUFFER = 4096
    _BITRATES = {
        1_000_000: 0x01, 800_000: 0x02, 500_000: 0x03, 400_000: 0x04,
        250_000: 0x05, 200_000: 0x06, 125_000: 0x07, 100_000: 0x08,
        50_000: 0x09, 20_000: 0x0A, 10_000: 0x0B, 5_000: 0x0C,
    }

    def __init__(self, bitrate: int = 250_000, extended: bool = True) -> None:
        if bitrate not in self._BITRATES:
            raise ValueError(f"Непідтримувана швидкість CAN: {bitrate}")
        self._bitrate = bitrate
        self._extended = extended
        self._buf = bytearray()
        self._junk = bytearray()

    def reset(self) -> None:
        self._buf.clear()
        self._junk.clear()

    # --- передавання -----------------------------------------------------
    def init_command(self) -> bytes:
        """Команда налаштування адаптера (режим 20-байтових кадрів). НЕ ПЕРЕВІРЕНА."""
        msg = bytearray([0xAA, 0x55, 0x02, self._BITRATES[self._bitrate]])
        msg.append(0x02 if self._extended else 0x01)   # тип кадру: 1 std, 2 ext
        msg.extend(b"\x00\x00\x00\x00")                # фільтр ID (приймати все)
        msg.extend(b"\x00\x00\x00\x00")                # маска
        msg.append(0x00)                               # режим: нормальний
        msg.append(0x00)                               # автоповтор увімкнено
        msg.extend(b"\x00\x00\x00\x00")
        msg.append(sum(msg[2:]) & 0xFF)
        return bytes(msg)

    def encode_frame(self, frame: CanFrame) -> bytes:
        if frame.remote:
            raise ValueError("відправка remote-кадрів (RTR) не підтримується")
        if frame.dlc > 8:
            raise ValueError("DLC більше 8")
        if frame.extended and frame.can_id > MAX_EXT_ID:
            raise ValueError("ID виходить за межі 29 біт")
        if not frame.extended and frame.can_id > MAX_STD_ID:
            raise ValueError("ID виходить за межі 11 біт")
        msg = bytearray([0xAA, 0x55, 0x01, 0x02 if frame.extended else 0x01, 0x01])
        msg.extend(frame.can_id.to_bytes(4, "little"))
        msg.append(frame.dlc)
        msg.extend(bytes(frame.data).ljust(8, b"\x00"))
        msg.append(0x00)
        msg.append(sum(msg[2:]) & 0xFF)
        return bytes(msg)

    # --- приймання -------------------------------------------------------
    @staticmethod
    def _parse(f: bytes) -> CanFrame | None:
        """20 байтів -> CanFrame, або None, якщо це не коректний кадр."""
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
                keep = 1 if buf and buf[-1] == 0xAA else 0     # AA може бути початком заголовка
                cut = len(buf) - keep
                self._junk.extend(buf[:cut])
                del buf[:cut]
                break
            if i:
                self._junk.extend(buf[:i])
                del buf[:i]
            if len(buf) < self._LEN:
                break                                          # кадр ще не дочитано
            frame = self._parse(bytes(buf[:self._LEN]))
            if frame is None:                                  # збій суми / формату: пропускаємо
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
    return Fixed20Codec(bitrate=bitrate, extended=extended)
