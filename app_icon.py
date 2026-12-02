"""Application icon: a battery drawn in code (no image files needed at run time).

`python app_icon.py` writes assets/icon.ico, which BUILD_EXE.bat uses for the .exe file.
"""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import (QColor, QFont, QFontMetricsF, QGuiApplication, QIcon, QImage,
                           QPainter, QPen, QPixmap)

ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)   # sizes included in the icon

_BACKGROUND = "#303C4B"   # rounded square behind the battery
_OUTLINE = "#E8EEF6"      # battery body outline and terminal
_LEVEL = "#8DE0AE"        # charge level bars
_TEXT = "#FF4B4B"         # the red "CAN" caption
_CAPTION = "CAN"


def render_image(size: int) -> QImage:
    """Draw the battery icon as a square image of `size` pixels."""
    image = QImage(size, size, QImage.Format.Format_ARGB32)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = float(size)

    # background: rounded square
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(_BACKGROUND))
    painter.drawRoundedRect(QRectF(0, 0, s, s), s * 0.2, s * 0.2)

    # battery body (horizontal) and the terminal on the right
    body = QRectF(s * 0.14, s * 0.52, s * 0.64, s * 0.34)
    pen = QPen(QColor(_OUTLINE), max(1.0, s * 0.055))
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRoundedRect(body, s * 0.06, s * 0.06)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor(_OUTLINE))
    painter.drawRoundedRect(QRectF(s * 0.80, s * 0.61, s * 0.07, s * 0.16), s * 0.02, s * 0.02)

    # three charge level bars inside the body
    painter.setBrush(QColor(_LEVEL))
    pad = s * 0.055
    gap = s * 0.03
    inner_left = body.left() + pad + s * 0.02
    inner_width = body.width() - 2 * pad - s * 0.04
    bar_width = (inner_width - 2 * gap) / 3
    for i in range(3):
        painter.drawRoundedRect(
            QRectF(inner_left + i * (bar_width + gap), body.top() + pad + s * 0.02,
                   bar_width, body.height() - 2 * pad - s * 0.04),
            s * 0.02, s * 0.02)

    # red caption "CAN" above the battery, as large as fits the width
    font = QFont("Arial")
    font.setBold(True)
    font.setPixelSize(max(6, int(s * 0.40)))
    metrics = QFontMetricsF(font)
    width = metrics.horizontalAdvance(_CAPTION)
    if width > s * 0.80:                       # shrink the font so the caption fits
        font.setPixelSize(max(6, int(font.pixelSize() * s * 0.80 / width)))
    painter.setFont(font)
    painter.setPen(QColor(_TEXT))
    painter.drawText(QRectF(0, s * 0.06, s, s * 0.42), Qt.AlignmentFlag.AlignCenter, _CAPTION)
    painter.end()
    return image


def make_icon() -> QIcon:
    """QIcon with the battery in all sizes (window title bar, taskbar)."""
    icon = QIcon()
    for size in ICON_SIZES:
        icon.addPixmap(QPixmap.fromImage(render_image(size)))
    return icon


def write_ico(path: Path) -> bool:
    """Write a Windows .ico file with the 256 px image. Returns True if it was written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    return render_image(256).save(str(path), "ICO")


if __name__ == "__main__":
    _app = QGuiApplication([])   # fonts need a Qt application object
    target = Path(__file__).resolve().parent / "assets" / "icon.ico"
    print(("written: " if write_ico(target) else "FAILED: ") + str(target))
