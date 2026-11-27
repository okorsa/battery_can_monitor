"""Єдине місце для кольорів, розмірів, шрифтів, відступів і QSS."""

# --- Кольори -------------------------------------------------------------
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
GREEN = "#8DE0AE"
BLUE_TX = "#8FB9F4"
DIVIDER = "#485565"
AMBER = "#E5A84B"
RED = "#E06C75"

# --- Шрифти --------------------------------------------------------------
FONT_UI = '"Segoe UI", "Helvetica Neue", Arial, sans-serif'
FONT_MONO = 'Consolas, "DejaVu Sans Mono", "Courier New", monospace'
SIZE_TITLE = 17
SIZE_SECTION = 12
SIZE_VALUE = 10
SIZE_NORMAL = 9
SIZE_CAPTION = 8
SIZE_COUNTER = 20
SIZE_LOG = 9

# --- Геометрія -----------------------------------------------------------
WINDOW_SIZE = (850, 800)
MARGIN = 12
GAP_GROUP = 8              # проміжок між групами елементів
ROW_GAP = 4                # вертикальний проміжок між рядками комірок
COL_GAP = 6
ROW_PAD_H = 8
ROW_PAD_V = 4
ROW_RADIUS = 5
CONTROL_RADIUS = 5
CONTROL_HEIGHT = 34        # висота кнопок і списків
LOG_INITIAL_HEIGHT = 215   # висота блоку журналу (з заголовком і рядком вводу)
LOG_MIN_HEIGHT = 110


def build_stylesheet() -> str:
    return f"""
QWidget {{
    color: {TEXT};
    font-family: {FONT_UI};
    font-size: {SIZE_NORMAL}pt;
}}
QWidget#root, QMessageBox, QDialog {{
    background: {BG_WINDOW};
}}
QLabel {{ background: transparent; }}

QLabel#title {{ font-size: {SIZE_TITLE}pt; font-weight: bold; }}
QLabel#section {{ font-size: {SIZE_SECTION}pt; font-weight: bold; }}
QLabel#caption {{ color: {TEXT_LABEL}; font-size: {SIZE_CAPTION}pt; }}
QLabel#statusText {{ color: {TEXT_LABEL}; }}
QLabel#packInfo {{ color: {TEXT_MUTED}; }}
QLabel#counter {{
    font-family: {FONT_MONO};
    font-size: {SIZE_COUNTER}pt;
    font-weight: bold;
}}

QFrame#divider {{ background: {DIVIDER}; border: none; }}

QFrame#row {{
    background: {BG_PANEL};
    border-radius: {ROW_RADIUS}px;
}}
QLabel#rowName {{ color: {TEXT_ROW_NAME}; }}
QLabel#rowValue {{ color: {TEXT}; font-size: {SIZE_VALUE}pt; font-weight: bold; }}
QLabel#rowValue[state="warn"] {{ color: {AMBER}; }}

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

QComboBox {{
    border-radius: {CONTROL_RADIUS}px;
    padding: 0 28px 0 10px;
}}
QComboBox#inputCombo {{
    background: {BG_INPUT};
    border: 1px solid {DIVIDER};
}}
QComboBox#inputCombo:hover {{ background: {FIELD_HOVER}; }}
QComboBox#inputCombo:disabled {{ color: {TEXT_MUTED}; }}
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
