"""Application settings: one place for all non-graphical constants.

Every option below is commented. Edit values here, not in the program code.
"""

# --- Version -------------------------------------------------------------------
# Program version. Big changes: 0.3 -> 0.4 -> 0.5, small fixes: 0.4.1, 0.4.2 ...
VERSION = "0.6.1"

# --- Language ------------------------------------------------------------------
# Language used on the first start ("en" or "uk"). The user's choice made with the
# drop-down in the top-right corner is remembered between runs and overrides this value.
DEFAULT_LANGUAGE = "en"

# --- COM port (USB-CAN adapter) --------------------------------------------------
# The port is opened like in the diagnostic script can_probe.py: 8N1, no flow control,
# DTR and RTS set BEFORE opening. The COM port speed itself is stored per protocol
# in PROTOCOLS below ("serial_baudrate").
SERIAL_DTR = True              # DTR line state while opening the port
SERIAL_RTS = True              # RTS line state while opening the port
SERIAL_TIMEOUT_S = 0.05        # read timeout of the COM port, seconds

# --- CAN bus protocols -----------------------------------------------------------
# Protocols offered in the "CAN PROTOCOL" drop-down (the order is kept).
#   name              text shown in the drop-down
#   serial_baudrate   COM port speed of the USB-CAN adapter, baud
#   can_bitrate_kbps  default CAN bus speed selected for this protocol, kbit/s
#   extended_frames   True: manual frames without "x" are 11-bit, "x" means 29-bit;
#                     this value is the default frame type of the protocol
#   supports_commands True: the buttons "Send Reset" and "Request Info" are shown
PROTOCOLS = {
    "deye_hvmu": {
        "name": "Deye HVMU",
        "serial_baudrate": 2_000_000,
        "can_bitrate_kbps": 250,
        "extended_frames": True,
        "supports_commands": True,
    },
    "deye_tbd": {
        "name": "Deye (TBD)",           # placeholder: no decoding yet, frames are only logged
        "serial_baudrate": 2_000_000,
        "can_bitrate_kbps": 250,
        "extended_frames": True,
        "supports_commands": True,
    },
    "pylontech": {
        "name": "Pylontech (Alpha)",    # decoded from the public protocol, not tested on a device
        "serial_baudrate": 2_000_000,
        "can_bitrate_kbps": 500,
        "extended_frames": False,
        "supports_commands": False,
    },
}
DEFAULT_PROTOCOL = "deye_hvmu"          # protocol selected at start
DEMO_PROTOCOL = "deye_hvmu"             # protocol emulated by the DEMO mode

# CAN bus speeds offered in the speed drop-down, kbit/s (all are supported by the codec).
CAN_BITRATES_KBPS = [10, 20, 50, 100, 125, 200, 250, 400, 500, 800, 1000]

# By default the program does NOT initialise the adapter: the adapter keeps the settings
# (including CAN speed) left by CAN Monitor 3000 (connect with it first, close it, then
# start this program). The init command in adapter_codec.py (20-byte frame mode) is built
# from documentation and is NOT verified on a real adapter. Set True to try it: then the
# CAN speed from the drop-down is sent to the adapter. If the RX LED does not blink,
# set it back to False.
SEND_INIT_ON_CONNECT = False

# --- User interface ----------------------------------------------------------------
DEMO_PORT_LABEL = "DEMO"               # name of the emulation item in the COM port list
MAX_LOG_LINES = 3000                   # lines kept in the on-screen communication log
LOG_FILE_BUFFER_LINES = 200_000        # lines kept in memory for "Save log to file"
PACKET_COUNTER_MAX = 9999              # the RX+TX counter wraps to 0 after this value

# --- Batteries -----------------------------------------------------------------------
BATTERY_MIN = 1                        # lowest battery number (address)
BATTERY_MAX = 99                       # highest battery number (address)
BATTERY_OFFLINE_TIMEOUT_S = 10.0       # no frames for this long -> the battery is "offline"

CELL_COUNT_DEFAULT = 16                # number of cell rows shown at start
CELL_COUNT_MAX = 32                    # the cell count drop-down offers 1 .. this value
CELL_COLUMNS_SMALL = 2                 # cell columns when 16 cells or fewer are shown
CELL_COLUMNS_LARGE = 4                 # cell columns when more than 16 cells are shown
TEMP_COUNT_DEFAULT = 6                 # number of temperature rows shown at start
TEMP_COUNT_MAX = 10                    # the temperature drop-down offers 1 .. this value

TEMP_RAW_OFFSET = 42                   # [HYPOTHESIS] Deye: T[degC] = raw byte - 42
CELL_SUSPICIOUS_MIN_MV = 2500          # cell voltage below this is highlighted as suspicious
CELL_SUSPICIOUS_MAX_MV = 4200          # cell voltage above this is highlighted as suspicious

# --- Activity indicators (lamps in front of cells, temperatures and Pack) -------------------
INDICATOR_FLASH_S = 0.3                # how long the lamp is green after a packet with a value
INDICATOR_STALE_TIMEOUT_S = 10.0       # no new value for this long -> the lamp turns orange
INDICATOR_REFRESH_MS = 100             # how often the lamps are redrawn, milliseconds

# --- Bar charts ("All batteries" view) --------------------------------------------------
CHART_DEFAULT_VIEW = "chart"        # what "All batteries" shows at start: "chart" or "table"
# Bar colors: "coolwarm" = blue - white (average value) - red, "blue_red" = straight gradient
# from blue (lowest value) to red (highest). Can also be changed in the program.
CHART_COLOR_SCHEME = "coolwarm"
CHART_VOLT_STEP_MV = 5              # voltage scale limits and marks are multiples of this, mV
CHART_TEMP_STEP_C = 1               # temperature scale limits and marks are multiples of this, degC
CHART_MIN_DIVISIONS = 1             # division lines between the lower and the upper limit: at least
CHART_MAX_DIVISIONS = 5             # ... and at most this many
CHART_BASE_FRACTION = 0.10          # lowest part of the chart height that is always filled
CHART_FLASH_OPACITY = 0.9           # bar brightness while its value was just updated (lamp flash time): 10% dimmer
CHART_STALE_OPACITY = 0.8           # bar brightness when there is no new value for too long: 20% dimmer
CHART_VOLT_HEIGHT = 250             # height of the voltage chart, pixels
CHART_TEMP_HEIGHT = 170             # height of the temperature chart, pixels

# --- Saving data and logs ----------------------------------------------------------------
# All files are written to the folder LOG_DIR_NAME inside the program folder
# (next to the .exe, or next to main.py when running from source). It is created if missing.
LOG_DIR_NAME = "logs"
# {timestamp} is replaced by the current date and time formatted with FILE_TIMESTAMP_FORMAT.
FILE_TIMESTAMP_FORMAT = "%Y_%m_%d_%H_%M_%S"          # year_month_day_hours_minutes_seconds
LOG_FILE_TEMPLATE = "log_can_battery_monitor_{timestamp}.log"   # "Save log to file"
CELL_INFO_FILE_TEMPLATE = "cell_info_{timestamp}.csv"           # "Save cell info"
ALL_INFO_FILE_TEMPLATE = "all_info_{timestamp}.csv"             # "Start / Stop save info"
RECORD_INTERVAL_S = 10                 # period of the "Start save info" recording, seconds
# CSV format. ";" and "," are what Excel expects with Ukrainian/European regional settings.
# For English (US) Excel use CSV_DELIMITER = "," and CSV_DECIMAL_SEPARATOR = ".".
CSV_DELIMITER = ";"
CSV_DECIMAL_SEPARATOR = ","
CSV_ENCODING = "utf-8-sig"             # UTF-8 with BOM so that Excel opens the file correctly
CSV_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"  # date and time written to the CSV files

# --- Demo mode -------------------------------------------------------------------------
DEMO_BATTERY_COUNT = 8                 # number of emulated Deye batteries (1 .. 8)
DEMO_TICK_MS = 250                     # period of the emulated bus cycle, milliseconds

# --- Button commands (set by the user, do not change without confirmation) ---------------------
# Frames in the CAN Monitor text format.
CMD_RESET_TEXT = "0x17A2FF80x;8;0x01;0x00;0x00;0x00;0x00;0x00;0x00;0x00;"
CMD_REQUEST_INFO_TEXT = "0x501FF80x;8;0x00;0x0B;0xB8;0x01;0x00;0x00;0x00;0x00;"
