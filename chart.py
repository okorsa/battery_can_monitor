"""Bar charts of cell voltages and temperatures for the "All batteries" view.

One bar per cell, grouped by battery. The bar color shows where the value lies between the
lowest and the highest value of the chart (the average value is white in the "coolwarm"
scheme). The value scale is always a multiple of the step (5 mV, 1 degC) and changes with
hysteresis, so it does not jump when a value touches the edge.

AxisScale and the color functions have no Qt code and can be tested alone.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from typing import Callable

from PySide6.QtCore import QPoint, QRect, QRectF, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

import config
import styles

SCHEMES = ("coolwarm", "blue_red")   # the color schemes of the bars

# "coolwarm": blue -> light blue -> white (average) -> light red -> red
_COOLWARM = [
    (0.00, (59, 76, 192)),
    (0.25, (141, 176, 254)),
    (0.50, (245, 245, 245)),
    (0.75, (244, 154, 123)),
    (1.00, (180, 4, 38)),
]
# "blue_red": a straight gradient from blue (lowest) to red (highest)
_BLUE = (45, 110, 255)
_RED = (255, 60, 60)


# ---------------------------------------------------------------------------
# Colors
# ---------------------------------------------------------------------------
def _lerp(a: tuple, b: tuple, t: float) -> tuple:
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


def bar_rgb(value: float, lowest: float, mean: float, highest: float, scheme: str) -> tuple:
    """RGB color of a bar. `lowest`, `mean` and `highest` are those of the whole chart."""
    if highest <= lowest:
        t = 0.5                                        # all values are equal
    elif scheme == "blue_red":
        return _lerp(_BLUE, _RED, (value - lowest) / (highest - lowest))
    elif value >= mean:                                # coolwarm: the mean is the middle (white)
        t = 0.5 if highest <= mean else 0.5 + 0.5 * (value - mean) / (highest - mean)
    else:
        t = 0.5 if mean <= lowest else 0.5 * (value - lowest) / (mean - lowest)
    if scheme == "blue_red":
        return _lerp(_BLUE, _RED, t)
    t = min(1.0, max(0.0, t))
    for (p0, c0), (p1, c1) in zip(_COOLWARM, _COOLWARM[1:]):
        if t <= p1:
            return _lerp(c0, c1, (t - p0) / (p1 - p0))
    return _COOLWARM[-1][1]


# ---------------------------------------------------------------------------
# Value scale
# ---------------------------------------------------------------------------
class AxisScale:
    """Lower and upper limit of the scale, in integer units (mV or degC).

    * both limits are multiples of `step` (the top is rounded up, the bottom down);
    * a limit moves outwards by one step as soon as a value goes beyond it;
    * a limit moves back by one step only when the value is 2 steps (0.010 V) inside it;
    * the scale always has at least `min_div` division lines between the limits.
    """

    def __init__(self, step: int, min_div: int, max_div: int) -> None:
        self.step = step
        self.min_div = max(1, min_div)
        self.max_div = max(self.min_div, max_div)
        self.top: int | None = None
        self.bottom: int | None = None

    @property
    def valid(self) -> bool:
        return self.top is not None

    def reset(self) -> None:
        self.top = self.bottom = None

    def update(self, lowest: int, highest: int) -> None:
        """Adjust the scale to the lowest and the highest value shown."""
        step = self.step
        min_span = (self.min_div + 1) * step
        if self.top is None:
            self.top = -(-highest // step) * step           # round up
            self.bottom = (lowest // step) * step           # round down
        else:
            while highest > self.top:
                self.top += step
            while lowest < self.bottom:
                self.bottom -= step
            while (highest <= self.top - 2 * step
                   and self.top - step - self.bottom >= min_span):
                self.top -= step
            while (lowest >= self.bottom + 2 * step
                   and self.top - (self.bottom + step) >= min_span):
                self.bottom += step
        if self.top - self.bottom < min_span:
            self.top = self.bottom + min_span

    def ticks(self) -> list[int]:
        """Values of the division lines: bottom, the divisions in between, top."""
        if self.top is None:
            return []
        intervals = (self.top - self.bottom) // self.step
        multiple = 1                                         # divisions every `multiple` steps
        while math.ceil(intervals / multiple) - 1 > self.max_div:
            multiple += 1
        values = list(range(self.bottom, self.top, multiple * self.step))
        values.append(self.top)
        return values


# ---------------------------------------------------------------------------
# Chart widget
# ---------------------------------------------------------------------------
@dataclass
class ChartGroup:
    """The bars of one battery."""
    title: str                                   # text above the group: "Batt 1 (52.8 V)"
    name: str                                    # battery name for the tooltip
    values: list = field(default_factory=list)   # integer values (mV / degC) or None
    seen: list = field(default_factory=list)     # time (monotonic) of the last update or None
    cell_names: list = field(default_factory=list)


class BarChart(QWidget):
    """Bars grouped by battery with a value scale on the left."""

    _GROUP_GAP = 10          # pixels between two batteries (the blue line is in the middle)

    def __init__(self, step: int, fmt_value: Callable[[int], str],
                 fmt_tick: Callable[[int], str], parent=None) -> None:
        super().__init__(parent)
        self._scale = AxisScale(step, config.CHART_MIN_DIVISIONS, config.CHART_MAX_DIVISIONS)
        self._fmt_value = fmt_value          # text of a value in the tooltip
        self._fmt_tick = fmt_tick            # text of a scale mark
        self._groups: list[ChartGroup] = []
        self._scheme = config.CHART_COLOR_SCHEME
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    # --- data --------------------------------------------------------------------
    def set_scheme(self, scheme: str) -> None:
        if scheme in SCHEMES:
            self._scheme = scheme
            self.update()

    @property
    def scale(self) -> AxisScale:
        return self._scale

    def set_groups(self, groups: list[ChartGroup]) -> None:
        """Replace the data and adjust the scale."""
        self._groups = groups
        values = [v for g in groups for v in g.values if v is not None]
        if values:
            self._scale.update(min(values), max(values))
        else:
            self._scale.reset()
        self.update()

    # --- geometry -------------------------------------------------------------------
    def _font(self):
        font = self.font()
        font.setPointSizeF(styles.SIZE_CAPTION)
        return font

    def _layout(self) -> dict:
        """Positions of everything: plot area, bars, group spans and separators."""
        fm = QFontMetrics(self._font())
        ticks = self._scale.ticks()
        label_w = max((fm.horizontalAdvance(self._fmt_tick(t)) for t in ticks),
                      default=fm.horizontalAdvance("0.000"))
        left = label_w + 10
        top = fm.height() + 8
        plot = QRect(left, top, max(1, self.width() - left - 6), max(1, self.height() - top - 4))
        bars, spans, separators = [], [], []
        total = sum(len(g.values) for g in self._groups)
        if total:
            gap = self._GROUP_GAP
            width = (plot.width() - gap * (len(self._groups) - 1)) / total
            x = float(plot.left())
            for gi, group in enumerate(self._groups):
                start = x
                for ci in range(len(group.values)):
                    bars.append((round(x), round(x + width), gi, ci))
                    x += width
                spans.append((round(start), round(x)))
                if gi < len(self._groups) - 1:
                    separators.append(round(x + gap / 2))
                    x += gap
        return {"plot": plot, "bars": bars, "spans": spans, "separators": separators, "fm": fm}

    def _y_of(self, value: float, plot: QRect) -> float:
        """Vertical position of a value. The lowest 10% of the height is always filled:
        the scale starts above it."""
        base = config.CHART_BASE_FRACTION * plot.height()
        span = self._scale.top - self._scale.bottom
        fraction = (value - self._scale.bottom) / span
        return plot.bottom() + 1 - (base + fraction * (plot.height() - base))

    @staticmethod
    def _opacity(seen: float | None, now: float) -> float:
        """Brightness of a bar: dimmed while the value was just updated (like the lamp
        flash) and permanently dimmed when it has not been updated for too long."""
        if seen is None:
            return 1.0
        age = now - seen
        if age <= config.INDICATOR_FLASH_S:
            return config.CHART_FLASH_OPACITY
        if age >= config.INDICATOR_STALE_TIMEOUT_S:
            return config.CHART_STALE_OPACITY
        return 1.0

    # --- painting -------------------------------------------------------------------
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setFont(self._font())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        painter.setPen(QPen(QColor(styles.DIVIDER), 1))
        painter.setBrush(QColor(styles.BG_CONSOLE))
        painter.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1, self.height() - 1), 6, 6)
        if not self._scale.valid or not self._groups:
            painter.setPen(QColor(styles.TEXT_MUTED))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "--")
            painter.end()
            return

        lay = self._layout()
        plot, fm = lay["plot"], lay["fm"]
        now = time.monotonic()
        values = [v for g in self._groups for v in g.values if v is not None]
        lowest, highest = min(values), max(values)
        mean = sum(values) / len(values)

        # bars
        painter.setPen(Qt.PenStyle.NoPen)
        for x0, x1, gi, ci in lay["bars"]:
            group = self._groups[gi]
            value = group.values[ci]
            if value is None:
                continue
            r, g, b = bar_rgb(value, lowest, mean, highest, self._scheme)
            painter.setBrush(QColor(round(r), round(g), round(b)))
            painter.setOpacity(self._opacity(group.seen[ci] if ci < len(group.seen) else None, now))
            y = int(self._y_of(value, plot))
            width = x1 - x0 - (1 if x1 - x0 >= 3 else 0)       # a thin gap between the bars
            painter.drawRect(x0, y, max(1, width), plot.bottom() + 1 - y)
        painter.setOpacity(1.0)

        # scale marks: dash-dot gray line across the chart and the value on the left
        grid_pen = QPen(QColor(150, 160, 172, 175), 1, Qt.PenStyle.DashDotLine)
        for tick in self._scale.ticks():
            y = round(self._y_of(tick, plot))
            painter.setPen(grid_pen)
            painter.drawLine(plot.left() - 4, y, plot.right(), y)
            painter.setPen(QColor(styles.TEXT_LABEL))
            text = self._fmt_tick(tick)
            painter.drawText(QRect(0, y - fm.height() // 2, plot.left() - 8, fm.height()),
                             Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, text)

        # vertical blue line between the batteries
        painter.setPen(QPen(QColor(styles.BLUE), 2))
        for x in lay["separators"]:
            painter.drawLine(x, 2, x, self.height() - 3)

        # title above every battery
        painter.setPen(QColor(styles.TEXT))
        for (x0, x1), group in zip(lay["spans"], self._groups):
            text = fm.elidedText(group.title, Qt.TextElideMode.ElideRight, max(10, x1 - x0))
            painter.drawText(QRect(x0, 4, max(10, x1 - x0), fm.height()),
                             Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, text)
        painter.end()

    # --- tooltip -----------------------------------------------------------------------
    def tooltip_at(self, pos: QPoint) -> str | None:
        """Text for the bar column under the mouse: the exact value (None: no bar there)."""
        if not self._scale.valid:
            return None
        lay = self._layout()
        if not lay["plot"].adjusted(0, -4, 0, 0).contains(pos):
            return None
        for x0, x1, gi, ci in lay["bars"]:
            if x0 <= pos.x() < max(x1, x0 + 1):
                group = self._groups[gi]
                value = group.values[ci]
                if value is None:
                    return None
                name = group.cell_names[ci] if ci < len(group.cell_names) else str(ci + 1)
                return f"{group.name} \u00B7 {name}: {self._fmt_value(value)}"
        return None

    def mouseMoveEvent(self, event) -> None:
        text = self.tooltip_at(event.position().toPoint())
        if text:
            QToolTip.showText(event.globalPosition().toPoint(), text, self)
        else:
            QToolTip.hideText()

    def leaveEvent(self, event) -> None:
        QToolTip.hideText()
        super().leaveEvent(event)
