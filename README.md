# battery_can_monitor
HV Deye can monitor

A Python + PySide6 program for monitoring high-voltage batteries through a USB-CAN adapter:
cell voltages, temperature sensors, a log of all CAN frames, sending your own frames and
recording data to CSV files. Version 0.6.1.

Tested with a Deye BOS-GM5.1 battery and a USB-CAN Analyzer (V8.00) adapter.
Connect the adapter to the last communication port of the battery, in place of the
terminator plug (120 Ohm).

## Hardware connection

The adapter is connected to the battery CAN bus through the Ethernet (RJ45) port:

| RJ45 pin | Signal  |
|----------|---------|
| 7        | CAN-Hi  |
| 8        | CAN-Low |
| 2        | +12 V   |
| 3        | GND     |

+12V are needed to power the HVMU board when it is connected without the main module (master).

## How to run

There are two ways: run the Python code directly, or build an .exe file.

### 1. Run the Python code

Needs Python 3.10 or newer.

```
pip install -r requirements.txt
python main.py
```

### 2. Build an .exe file (Windows 10)

Run `BUILD_EXE.bat` on Windows (double-click or start it from a command prompt).
It installs the requirements, creates the icon and builds the program with PyInstaller.
The result is `dist\CANBatteryMonitor.exe`. The `logs` folder with saved files appears next to the exe.

The list of ports has a DEMO item: an emulated COM port with eight Deye HVMU batteries.
The data goes the same way as from a real adapter, so everything works in DEMO, including recording.

## Features

- Languages: English (default) and Ukrainian, switched in the top-right corner.
  All texts are in `translations.py`; the choice is remembered.
- Protocols (`config.py`, `PROTOCOLS`): **Deye HVMU**, **Deye (TBD)** (placeholder, log only),
  **Pylontech (Alpha)** (built from the public protocol description, not tested on a device;
  only pack-level data is available: voltage, current, SOC, SOH, temperature, limits, flags;
  there are no cells, so `--` is shown).
  The CAN speed is chosen in a separate list. After connecting, the port, protocol and speed lists are disabled.
- **All batteries** shows **bar charts** by default (the **Chart** / **Table** buttons switch to the tables below):
  one bar per cell, grouped by battery with a title like `Batt 1 (52.8 V)` and a blue line between batteries; the
  second chart shows the temperatures. Hover a bar to see the exact value (e.g. `3.308 V`).
  - Colors: `Blue - white - red` (coolwarm, the average value is white) or `Blue to red` (straight gradient);
    the lowest value of all batteries is blue, the highest is red. Choose it in the list next to the buttons
    (default: `CHART_COLOR_SCHEME` in `config.py`).
  - The scale limits are multiples of 5 mV (1 °C for temperatures): the top is the highest value rounded up, the
    bottom is the lowest value rounded down. A limit grows by one step when a value goes beyond it and moves back
    only when the value is 2 steps (0.010 V) inside it. Between the limits there are 1 to 5 divisions
    (`CHART_MIN_DIVISIONS`, `CHART_MAX_DIVISIONS`). The lowest 10% of the height is always filled.
  - A bar is 10% dimmer (90% brightness) while its value was just updated (as long as the lamp flashes) and
    permanently 20% dimmer (80%) when there is no new value for more than `INDICATOR_STALE_TIMEOUT_S`
    (`CHART_FLASH_OPACITY`, `CHART_STALE_OPACITY`).
- The **Table** view of **All batteries**: two tables with a row per battery
  (rows are named like the list items, `Battery №1` ...): voltages (`Pack V`, `Delta mV`, `Cell1 V` ... `CellN V`)
  and, below them, temperatures (`Temp1 °C` ... `TempM °C`). Every value has its own activity lamp. If the table is wider than the window, it scrolls
  horizontally. Select a single battery to see its cells in the usual list.
- The number of cells (1-32) and temperature sensors (1-10) is chosen in the lists, 16 and 6 by default.
- Lamps next to cells, temperatures and Pack: gray, a green flash when a value is received,
  orange if there is no new value for more than 10 s (`INDICATOR_STALE_TIMEOUT_S`).
- The highest cell voltage / temperature is red, the lowest is blue.
- The RX+TX packet counter counts up to 9999 and then starts from 0.
- Saving (folder `logs` next to the program, created automatically; the path is shown after saving):
  - **Save cell info** -> `cell_info_<date_time>.csv`: a snapshot of all batteries.
  - **Start save info / Stop save info** -> `all_info_<date_time>.csv`: recording every 10 s
    (`RECORD_INTERVAL_S`); rows are written immediately, not at Stop. Columns `B1, C1` ... `B1, T6`, `B2, C1` ...;
    a cell is empty when there is no data.
  - **Save log to file** -> `log_can_battery_monitor_<year_month_day_hours_minutes_seconds>.log`.
  - The CSV format (delimiter, decimal separator) and the file name templates are set in `config.py`.
    The defaults are `;` and `,` (for Excel with Ukrainian/European regional settings).

## Adapter

- Port: 2,000,000 baud, 8N1 (`config.py`, set separately for each protocol).
- By default the program does not initialise the adapter and uses the settings left by
  CAN Monitor 3000: connect with it first, close it, then start this program.
  Because of this the CAN speed from the list is sent to the adapter only when
  `SEND_INIT_ON_CONNECT = True` (the init command is not verified).
- Receiving frames (20-byte format `AA 55 01 ...`) is verified on real logs.
  Transmitted frames are encoded in the same format, but this is not yet verified on the device.

## Photo interface
<img width="898" height="910" alt="can bus an" src="https://github.com/user-attachments/assets/e82ba9c3-570a-4de4-af3d-08ae9ac6ad22" />
