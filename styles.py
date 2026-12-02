"""One place for colors, sizes, fonts, spacing and the Qt style sheet (QSS)."""

# --- Colors -----------------------------------------------------------------
BG_WINDOW = "#202936"
BG_PANEL = "#303C4B"
BG_INPUT = "#354253"
BG_CONSOLE = "#111923"
BLUE = "#397DCA"
BLUE_HOVER = "#4A8BDB"
BLUE_PRESSED = "#2F6AB0"
FIELD_HOVER = "#3D4C60"
TEXT = "#FFFFFF"
TEXT_LABEL = "#BFCADA"
TEXT_ROW_NAME = "#C1CCDA"
TEXT_MUTED = "#7F8DA0"
GREEN = "#8DE0AE"          # received data, "Save" buttons text
BLUE_TX = "#8FB9F4"
DIVIDER = "#485565"
AMBER = "#E5A84B"
RED = "#E06C75"
VALUE_MAX = "#FF5C5C"      # highest cell voltage / temperature
VALUE_MIN = "#4DA3FF"      # lowest cell voltage / temperature
REC_RED = "#C9737C"        # soft red of the "Stop save info" button while recording
REC_RED_HOVER = "#D5848C"
LED_IDLE = "#6A7686"       # activity lamp: no data yet (gray)
LED_ACTIVE = GREEN         # activity lamp: a value was just received (green flash)
LED_STALE = AMBER          # activity lamp: no new value for a long time (orange)

# --- Fonts ------------------------------------------------------------------
FONT_UI = '"Segoe UI", "Helvetica Neue", Arial, sans-serif'
FONT_MONO = 'Consolas, "DejaVu Sans Mono", "Courier New", monospace'
SIZE_TITLE = 17
SIZE_SECTION = 12
SIZE_VALUE = 10
SIZE_NORMAL = 9
SIZE_CAPTION = 8
SIZE_COUNTER = 20
SIZE_LOG = 9

# --- Geometry -----------------------------------------------------------------
WINDOW_SIZE = (1100, 1000)
MARGIN = 12
GAP_GROUP = 8              # gap between groups of elements
ROW_GAP = 4                # vertical gap between cell rows
COL_GAP = 6
ROW_PAD_H = 8
ROW_PAD_V = 4
ROW_RADIUS = 5
CONTROL_RADIUS = 5
CONTROL_HEIGHT = 34        # height of buttons and drop-down lists
SMALL_CONTROL_HEIGHT = 28  # height of the small count drop-downs
LOG_INITIAL_HEIGHT = 215   # height of the log block (with header and input row)
LOG_MIN_HEIGHT = 110
LED_SIZE = 6               # diameter of the activity lamps, pixels


def led_style(color: str) -> str:
    """Style sheet of an activity lamp (a small circle) of the given color."""
    radius = LED_SIZE // 2
    return (f"background: {color}; border-radius: {radius}px; "
            f"min-width: {LED_SIZE}px; max-width: {LED_SIZE}px; "
            f"min-height: {LED_SIZE}px; max-height: {LED_SIZE}px;")


def build_stylesheet() -> str:
    """The style sheet of the whole application."""
    return f"""
QWidget {{
    color: {TEXT};
    font-family: {FONT_UI};
    font-size: {SIZE_NORMAL}pt;
}}
QWidget#root, QWidget#topContent, QMessageBox, QDialog {{
    background: {BG_WINDOW};
}}
QScrollArea {{ background: {BG_WINDOW}; border: none; }}
QLabel {{ background: transparent; }}

QLabel#title {{ font-size: {SIZE_TITLE}pt; font-weight: bold; }}
QLabel#section {{ font-size: {SIZE_SECTION}pt; font-weight: bold; }}
QLabel#caption {{ color: {TEXT_LABEL}; font-size: {SIZE_CAPTION}pt; }}
QLabel#statusText {{ color: {TEXT_LABEL}; }}
QLabel#packInfo {{ color: {TEXT}; }}
QLabel#packDetails {{ color: {TEXT_MUTED}; }}
QLabel#counter {{
    font-family: {FONT_MONO};
    font-size: {SIZE_COUNTER}pt;
    font-weight: bold;
}}

QFrame#divider {{ background: {DIVIDER}; border: none; }}

/* "All batteries" table */
QWidget#ovContent {{ background: transparent; }}
QFrame#tblCell {{ background: {BG_PANEL}; border-radius: 4px; }}
QLabel#tblValue {{ color: {TEXT}; font-weight: bold; }}
QLabel#tblValue[state="warn"] {{ color: {AMBER}; }}
QLabel#tblValue[state="max"] {{ color: {VALUE_MAX}; }}
QLabel#tblValue[state="min"] {{ color: {VALUE_MIN}; }}
QLabel#tblHead {{ color: {TEXT_LABEL}; font-size: {SIZE_CAPTION}pt; }}
QLabel#tblName {{ color: {TEXT_ROW_NAME}; font-weight: bold; padding-left: 4px; }}
QLabel#tblName[offline="true"] {{ color: {TEXT_MUTED}; }}
QScrollBar:horizontal {{ background: {BG_CONSOLE}; height: 10px; margin: 0; }}
QScrollBar::handle:horizontal {{
    background: {DIVIDER}; border-radius: 4px; min-width: 24px;
}}
QScrollBar::handle:horizontal:hover {{ background: {TEXT_MUTED}; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0px; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: none; }}

QFrame#row {{
    background: {BG_PANEL};
    border-radius: {ROW_RADIUS}px;
}}
QLabel#rowName {{ color: {TEXT_ROW_NAME}; }}
QLabel#rowValue {{ color: {TEXT}; font-size: {SIZE_VALUE}pt; font-weight: bold; }}
QLabel#rowValue[state="warn"] {{ color: {AMBER}; }}
QLabel#rowValue[state="max"] {{ color: {VALUE_MAX}; }}
QLabel#rowValue[state="min"] {{ color: {VALUE_MIN}; }}

QPushButton {{
    background: {BG_INPUT};
    color: {TEXT};
    border: 1px solid {DIVIDER};
    border-radius: {CONTROL_RADIUS}px;
    padding: 0 16px;
    font-weight: 600;
}}
QPushButton:hover {{ background: {FIELD_HOVER}; }}
QPushButton:pressed {{ background: {BG_PANEL}; }}
QPushButton:disabled {{ color: {TEXT_MUTED}; }}

QPushButton#primary {{
    background: {BLUE};
    border: none;
}}
QPushButton#primary:hover {{ background: {BLUE_HOVER}; }}
QPushButton#primary:pressed {{ background: {BLUE_PRESSED}; }}
QPushButton#primary:disabled {{ background: {BG_INPUT}; color: {TEXT_MUTED}; }}

QPushButton#chip {{
    background: transparent;
    color: {TEXT_LABEL};
    border: 1px solid {DIVIDER};
    border-radius: 4px;
    padding: 2px 9px;
    font-weight: normal;
    font-size: {SIZE_CAPTION}pt;
}}
QPushButton#chip:hover {{ background: {FIELD_HOVER}; }}
QPushButton#chip:checked {{
    background: {BLUE};
    border-color: {BLUE};
    color: {TEXT};
}}

/* Save buttons: light green text like the received data in the log */
QPushButton#chipGreen {{
    background: transparent;
    color: {GREEN};
    border: 1px solid {DIVIDER};
    border-radius: 4px;
    padding: 2px 9px;
    font-weight: normal;
    font-size: {SIZE_CAPTION}pt;
}}
QPushButton#chipGreen:hover {{ background: {FIELD_HOVER}; }}
QPushButton#chipGreen[recording="true"] {{
    background: {REC_RED};
    border-color: {REC_RED};
    color: {TEXT};
}}
QPushButton#chipGreen[recording="true"]:hover {{ background: {REC_RED_HOVER}; }}

QComboBox {{
    border-radius: {CONTROL_RADIUS}px;
    padding: 0 28px 0 10px;
}}
QComboBox#inputCombo {{
    background: {BG_INPUT};
    border: 1px solid {DIVIDER};
}}
QComboBox#inputCombo:hover {{ background: {FIELD_HOVER}; }}
QComboBox#inputCombo:disabled {{ color: {TEXT_MUTED}; background: {BG_PANEL}; }}
QComboBox#blueCombo {{
    background: {BLUE};
    border: none;
    font-weight: bold;
}}
QComboBox#blueCombo:hover {{ background: {BLUE_HOVER}; }}
QComboBox#blueCombo:on {{ background: {BLUE_PRESSED}; }}
QComboBox#blueCombo:disabled {{ background: {BG_INPUT}; color: {TEXT_MUTED}; }}
QComboBox::drop-down {{ border: none; width: 24px; background: transparent; }}
QComboBox::down-arrow {{ image: none; width: 0px; height: 0px; }}
QComboBox QAbstractItemView {{
    background: {BG_INPUT};
    color: {TEXT};
    border: 1px solid {DIVIDER};
    selection-background-color: {BLUE};
    selection-color: {TEXT};
    outline: 0;
    padding: 2px;
}}

QLineEdit {{
    background: {BG_INPUT};
    border: 1px solid {DIVIDER};
    border-radius: {CONTROL_RADIUS}px;
    padding: 0 8px;
    font-family: {FONT_MONO};
    font-size: {SIZE_LOG}pt;
    selection-background-color: {BLUE};
}}
QLineEdit:focus {{ border: 1px solid {BLUE}; }}

QPlainTextEdit#console {{
    background: {BG_CONSOLE};
    color: {TEXT_MUTED};
    border: 1px solid {DIVIDER};
    border-radius: 6px;
    font-family: {FONT_MONO};
    font-size: {SIZE_LOG}pt;
    selection-background-color: {BLUE};
}}

QScrollBar:vertical {{ background: {BG_CONSOLE}; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{
    background: {DIVIDER}; border-radius: 4px; min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{ background: {TEXT_MUTED}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: none; }}

QSplitter::handle:vertical {{ background: {DIVIDER}; }}
QSplitter::handle:vertical:hover {{ background: {BLUE}; }}

QMenu {{
    background: {BG_PANEL};
    border: 1px solid {DIVIDER};
    padding: 3px;
}}
QMenu::item {{ padding: 5px 20px; }}
QMenu::item:selected {{ background: {BLUE}; }}
QMenu::item:disabled {{ color: {TEXT_MUTED}; }}
QMenu::separator {{ height: 1px; background: {DIVIDER}; margin: 4px 6px; }}

QToolTip {{
    background: {BG_CONSOLE};
    color: {TEXT};
    border: 1px solid {DIVIDER};
}}
"""
