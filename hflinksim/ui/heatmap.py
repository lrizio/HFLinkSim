"""Band-by-hour grid: one hue from the screen colour (poor) to bright (good), value printed in each cell."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QToolTip, QWidget

from .clock import UTC, Clock
from .theme import is_light, px, shade
from .widgets import font, paint_recess


def s_units(dbm: float) -> str:
    """HF S-meter: S9 = -73 dBm, 6 dB per unit."""
    if dbm > -73:
        return f"S9+{dbm + 73:.0f}"
    return f"S{max(0, round(9 + (dbm + 73) / 6))}"


# name: (title, value from a Point, value at the pale end, value at the strong end, cell text)
METRICS = {
    "reliability": ("Reliability, % of days in the month", lambda p, req: p.reliability, 0, 100,
                    lambda v: "" if v < 1 else f"{v:.0f}"),
    "snr": ("Median signal-to-noise above what the mode needs, dB", lambda p, req: p.snr_db - req, -20, 25,
            lambda v: "" if v < -30 else f"{v:+.0f}"),
    "signal": ("Median signal at the receiver, S-units", lambda p, req: p.signal_dbm, -127, -63,
               lambda v: "" if v < -130 else s_units(v)),
    # value is filled in from the reference run; two hues around a neutral middle
    "change": ("Signal-to-noise change from the reference, dB (blue better, red worse)", None, -12, 12,
               lambda v: f"{v:+.0f}" if round(v) else "0"),
}


def mix(a: QColor, b: QColor, f: float) -> QColor:
    return QColor(*(round(x + (y - x) * f) for x, y in ((a.red(), b.red()), (a.green(), b.green()),
                                                       (a.blue(), b.blue()))))


class Heatmap(QWidget):
    hovered = Signal(object)       # Point or None
    flat = False                   # plain frame, for print

    def __init__(self, theme):
        super().__init__()
        self.t = theme
        self.points = {}
        self.bands: list = []
        self.quantity = "reliability"
        self.required = 0.0
        self.reference: dict = {}
        self.ref_required = 0.0
        self.clock = UTC
        self._hot = None
        self.setMouseTracking(True)
        self.setMinimumHeight(px(250))

    def set_data(self, points, required_snr: float):
        self.points = {(p.band, p.hour): p for p in points}
        self.bands = list(dict.fromkeys(p.band for p in points))
        self.required = required_snr
        self._hot = None
        self.update()

    def set_clock(self, clock: Clock):
        self.clock = clock
        self.update()

    def set_reference(self, points, required_snr: float = 0.0):
        self.reference = {(p.band, p.hour): p for p in points}
        self.ref_required = required_snr
        self.update()

    def value(self, pt):
        """What the cell shows, or None for a blank cell."""
        if self.quantity != "change":
            return METRICS[self.quantity][1](pt, self.required)
        ref = self.reference.get((pt.band, pt.hour))
        if ref is None:
            return None
        new, old = pt.snr_db - self.required, ref.snr_db - self.ref_required
        return None if new < -30 and old < -30 else new - old

    def set_metric(self, name: str):
        self.quantity = name
        self.update()

    def colour(self, value: float) -> QColor:
        _, _, lo, hi, _ = METRICS[self.quantity]
        f = max(0.0, min(1.0, (value - lo) / (hi - lo)))
        base = QColor(self.t.screen)
        if self.quantity == "change":
            neutral = mix(base, QColor(self.t.dim), 0.3)
            pole = QColor(self.t.teal_edge if value > 0 else self.t.red)
            return mix(neutral, pole, min(1.0, abs(value) / hi))
        mid = QColor(self.t.teal_edge)
        end = QColor(shade(self.t.teal_edge, -110 if is_light(self.t) else 90))
        return mix(base, mid, f / 0.65) if f < 0.65 else mix(mid, end, (f - 0.65) / 0.35)

    def _grid(self) -> QRectF:
        return QRectF(px(48), px(30), self.width() - px(58), self.height() - px(58))

    def paintEvent(self, _):
        self.draw(QPainter(self))

    def draw(self, p: QPainter):
        """Paint at the widget's size; the PDF report calls this with its own painter."""
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = self.t
        frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self.flat:                  # the recess shading prints as a black bar
            p.setPen(QPen(QColor(t.edge), 1))
            p.setBrush(QColor(t.screen))
            p.drawRoundedRect(frame, px(10), px(10))
        else:
            paint_recess(p, frame, t, px(10))
        title, *_rest, text = METRICS[self.quantity]
        p.setPen(QColor(t.text))
        p.setFont(font(px(12.5), bold=True))
        head = QRectF(px(12), px(6), self.width() - px(24), px(20))
        p.drawText(head, Qt.AlignmentFlag.AlignVCenter, title)
        p.drawText(head, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, self.clock.title())
        if not self.points:
            p.setPen(QColor(t.dim))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Press CALCULATE to predict the link")
            return
        if self.quantity == "change" and not self.reference:
            p.setPen(QColor(t.dim))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter,
                       "Press KEEP AS REFERENCE, change something, then CALCULATE")
            return
        g = self._grid()
        cw, ch = g.width() / 24, g.height() / len(self.bands)
        cell_font = font(min(px(12), ch * 0.55, cw * 0.36), bold=True)
        for row, band in enumerate(self.bands):
            p.setFont(font(px(12), bold=True))
            p.setPen(QColor(t.dim))
            p.drawText(QRectF(0, g.top() + row * ch, g.left() - px(8), ch),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, band)
            p.setFont(cell_font)
            for col, hour in enumerate(self.clock.columns()):
                pt = self.points.get((band, hour))
                if pt is None:
                    continue
                v = self.value(pt)
                if v is None:
                    continue
                cell = QRectF(g.left() + col * cw, g.top() + row * ch, cw, ch).adjusted(1, 1, -1, -1)
                c = self.colour(v)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(c)
                p.drawRoundedRect(cell, px(3), px(3))
                luminance = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
                p.setPen(QColor("#0b0f12" if luminance > 120 else "#e8eef4"))
                p.drawText(cell, Qt.AlignmentFlag.AlignCenter, text(v))
        p.setFont(font(px(11.5), bold=True))
        p.setPen(QColor(t.dim))
        for col, hour in enumerate(self.clock.columns()):
            p.drawText(QRectF(g.left() + col * cw, g.bottom() + px(2), cw, px(16)),
                       Qt.AlignmentFlag.AlignCenter, self.clock.tick(hour))
        p.drawText(QRectF(0, g.bottom() + px(2), g.left() - px(8), px(16)), Qt.AlignmentFlag.AlignRight,
                   "UTC" if self.clock.offset is None else "local")
        if self._hot:
            band, hour = self._hot
            row = self.bands.index(band)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(t.amber), px(2)))
            col = self.clock.columns().index(hour)
            p.drawRoundedRect(QRectF(g.left() + col * cw, g.top() + row * ch, cw, ch), px(3), px(3))

    def mouseMoveEvent(self, e):
        g = self._grid()
        pos = e.position()
        if not self.points or not g.contains(pos):
            return
        row = min(int((pos.y() - g.top()) / g.height() * len(self.bands)), len(self.bands) - 1)
        hour = self.clock.columns()[min(int((pos.x() - g.left()) / g.width() * 24), 23)]
        key = (self.bands[row], hour)
        pt = self.points.get(key)
        if pt is None:
            return
        if key != self._hot:
            self._hot = key
            self.update()
            self.hovered.emit(pt)
        QToolTip.showText(e.globalPosition().toPoint(), self.describe(pt), self)

    def describe(self, pt) -> str:
        text = describe(pt, self.clock)
        if self.quantity == "change" and (v := self.value(pt)) is not None:
            text += f"\nchange from reference {v:+.1f} dB"
        return text


def describe(pt, clock: Clock = UTC) -> str:
    mode = "" if pt.mode == "-" else f", {pt.mode} at {pt.elevation:.0f}°"      # none given on very long paths
    local = "" if clock.offset is None else f"  =  {clock.time(pt.hour)} at {clock.place}"
    return (f"{pt.band}  {pt.hour % 24:02d}:00 UTC{local}\n"
            f"reliability {pt.reliability:.0f}%\n"
            f"signal-to-noise {pt.snr_db:+.0f} dB in the mode's bandwidth\n"
            f"signal {pt.signal_dbm:.0f} dBm ({s_units(pt.signal_dbm)})\n"
            f"MUF {pt.muf:.1f} MHz{mode}")
