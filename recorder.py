"""Saving data to files: cell snapshot (CSV), continuous recording (CSV) and the log (text).

All files are written to the folder config.LOG_DIR_NAME inside the program folder; the folder
is created when needed. File names come from the templates in config.py.

A value is written only if it was received recently (not older than
config.INDICATOR_STALE_TIMEOUT_S, the same rule as the orange lamp); otherwise the cell is
left empty, never 0. Units are not written, only numbers: volts and degrees Celsius.
"""
from __future__ import annotations

import csv
import sys
import time
from datetime import datetime
from pathlib import Path

import config
from battery_protocol import ProtocolStore


# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------
def app_dir() -> Path:
    """Program folder: next to the .exe when frozen, otherwise next to the source files."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def logs_dir() -> Path:
    """The folder for all saved files (created if it does not exist)."""
    folder = app_dir() / config.LOG_DIR_NAME
    folder.mkdir(parents=True, exist_ok=True)
    return folder


def new_file_path(template: str, now: datetime | None = None) -> Path:
    """Full path for a new file from a name template; never overwrites an existing file."""
    stamp = (now or datetime.now()).strftime(config.FILE_TIMESTAMP_FORMAT)
    path = logs_dir() / template.format(timestamp=stamp)
    counter = 1
    while path.exists():                      # two saves within one second
        path = path.with_name(f"{path.stem}_{counter}{path.suffix}")
        counter += 1
    return path


# ---------------------------------------------------------------------------
# Value formatting
# ---------------------------------------------------------------------------
def protocol_label(protocol_name: str, bitrate_kbps: int) -> str:
    """Text 'Protocol, speed' written into the CSV files."""
    return f"{protocol_name}, {bitrate_kbps} kbit/s"


def _fresh(seen: float | None, now: float) -> bool:
    """True if a value received at `seen` (monotonic time) is recent enough to be saved."""
    return seen is not None and (now - seen) <= config.INDICATOR_STALE_TIMEOUT_S


def _cell_text(data, index: int, now: float) -> str:
    """Cell voltage in volts with 3 decimals, or an empty string when there is no fresh value."""
    mv = data.cells_mv[index]
    if mv is None or not _fresh(data.cells_seen[index], now):
        return ""
    return f"{mv / 1000:.3f}".replace(".", config.CSV_DECIMAL_SEPARATOR)


def _temp_text(data, index: int, now: float) -> str:
    """Temperature in degrees Celsius, or an empty string when there is no fresh value."""
    value = data.temps_c[index]
    if value is None or not _fresh(data.temps_seen[index], now):
        return ""
    return str(value)


def battery_values(store: ProtocolStore, number: int, cell_count: int, temp_count: int,
                   now: float) -> list[str]:
    """Texts of cells 1..cell_count followed by temperatures 1..temp_count of one battery."""
    data = store.get(number)
    if data is None:
        return [""] * (cell_count + temp_count)
    return ([_cell_text(data, i, now) for i in range(cell_count)]
            + [_temp_text(data, i, now) for i in range(temp_count)])


def _open_csv(path: Path):
    """Open a CSV file for writing in the configured encoding; returns (file, writer)."""
    handle = open(path, "w", newline="", encoding=config.CSV_ENCODING)
    return handle, csv.writer(handle, delimiter=config.CSV_DELIMITER, lineterminator="\r\n")


# ---------------------------------------------------------------------------
# "Save cell info": one snapshot of all batteries
# ---------------------------------------------------------------------------
def save_cell_info(store: ProtocolStore, protocol_name: str, bitrate_kbps: int,
                   cell_count: int, temp_count: int) -> Path:
    """Write the current values of all batteries into one CSV file and return its path.

    The first cell holds the protocol, speed, date and time; then come the columns
    Cell1..CellN, Temp1..TempM; every row is one battery ("Battery 1" ...).
    """
    started = datetime.now()
    path = new_file_path(config.CELL_INFO_FILE_TEMPLATE, started)
    now = time.monotonic()
    handle, writer = _open_csv(path)
    with handle:
        first = (protocol_label(protocol_name, bitrate_kbps) + ", "
                 + started.strftime(config.CSV_TIME_FORMAT))
        writer.writerow([first]
                        + [f"Cell{i + 1}" for i in range(cell_count)]
                        + [f"Temp{i + 1}" for i in range(temp_count)])
        for number in store.numbers():
            writer.writerow([f"Battery {number}"]
                            + battery_values(store, number, cell_count, temp_count, now))
    return path


# ---------------------------------------------------------------------------
# "Start save info" / "Stop save info": recording over time
# ---------------------------------------------------------------------------
class Recorder:
    """Writes the values of all batteries to a CSV file every config.RECORD_INTERVAL_S seconds.

    Row = date and time; columns = "B1, C1" .. "B1, C16", "B1, T1" .. "B1, T6", then the same
    for the next battery. The file is written while recording (not only at Stop). When a new
    battery appears, the header is extended and the whole file is rewritten.
    """

    def __init__(self) -> None:
        self._handle = None
        self._writer = None
        self.path: Path | None = None
        self._rows: list[tuple[str, dict[int, list[str]]]] = []   # (time text, {battery: values})
        self._batteries: list[int] = []                           # battery numbers in the header
        self._label = ""
        self._cells = 0
        self._temps = 0

    @property
    def active(self) -> bool:
        return self._handle is not None

    def start(self, protocol_name: str, bitrate_kbps: int, cell_count: int, temp_count: int,
              store: ProtocolStore) -> Path:
        """Create the file and write the first sample. Returns the file path."""
        self._label = protocol_label(protocol_name, bitrate_kbps)
        self._cells, self._temps = cell_count, temp_count
        self._rows.clear()
        self._batteries = []
        self.path = new_file_path(config.ALL_INFO_FILE_TEMPLATE)
        self._handle, self._writer = _open_csv(self.path)
        self._write_header()
        self.sample(store)
        return self.path

    def stop(self) -> Path | None:
        """Finish the recording and close the file. Returns the file path (None if not active)."""
        if self._handle is None:
            return None
        try:
            self._handle.flush()
            self._handle.close()
        finally:
            self._handle = None
            self._writer = None
        return self.path

    def sample(self, store: ProtocolStore) -> None:
        """Append one row with the current values of all batteries."""
        if self._handle is None:
            return
        now = time.monotonic()
        numbers = store.numbers()
        stamp = time.strftime(config.CSV_TIME_FORMAT)
        values = {n: battery_values(store, n, self._cells, self._temps, now) for n in numbers}
        self._rows.append((stamp, values))
        if any(n not in self._batteries for n in numbers):
            self._batteries = sorted(set(self._batteries) | set(numbers))
            self._rewrite_all()          # new battery: extend the header and rewrite the rows
        else:
            self._writer.writerow(self._row(stamp, values))
            self._handle.flush()

    # --- helpers ---------------------------------------------------------------------
    def _header(self) -> list[str]:
        head = [f"Date time ({self._label})"]
        for n in self._batteries:
            head += [f"B{n}, C{i + 1}" for i in range(self._cells)]
            head += [f"B{n}, T{i + 1}" for i in range(self._temps)]
        return head

    def _row(self, stamp: str, values: dict[int, list[str]]) -> list[str]:
        row = [stamp]
        for n in self._batteries:
            row += values.get(n, [""] * (self._cells + self._temps))
        return row

    def _write_header(self) -> None:
        self._writer.writerow(self._header())
        self._handle.flush()

    def _rewrite_all(self) -> None:
        """Rewrite the file from memory (called when the set of batteries grows)."""
        self._handle.close()
        self._handle, self._writer = _open_csv(self.path)
        self._write_header()
        for stamp, values in self._rows:
            self._writer.writerow(self._row(stamp, values))
        self._handle.flush()


# ---------------------------------------------------------------------------
# "Save log to file"
# ---------------------------------------------------------------------------
def save_log(lines) -> Path:
    """Write the communication log (an iterable of text lines) to a .log file; returns its path."""
    path = new_file_path(config.LOG_FILE_TEMPLATE)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        for line in lines:
            handle.write(line + "\n")
    return path
