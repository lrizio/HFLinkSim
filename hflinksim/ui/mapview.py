"""Map: coastlines, both stations, the great-circle path and the night side at a chosen hour.
The view zooms to short paths and shows the whole world for long ones."""
from __future__ import annotations

import json
import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from .theme import is_light, px
from .widgets import font, paint_glow_dot, paint_recess

COASTS = json.loads((Path(__file__).parent / "coastlines.json").read_text())
WORLD = (-180.0, 90.0, 360.0, 180.0)      # west, north, longitude span, latitude span


def path_points(a, b, long_path=False, n=180):
    """(lat, lon) along the great circle from a to b."""
    def vec(p):
        la, lo = math.radians(p[0]), math.radians(p[1])
        return (math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la))
    u, v = vec(a), vec(b)
    d = math.acos(max(-1.0, min(1.0, sum(x * y for x, y in zip(u, v)))))
    if d < 1e-6 or math.pi - d < 1e-6:
        return [a, b]
    w = [(y - x * math.cos(d)) / math.sin(d) for x, y in zip(u, v)]    # unit vector toward b
    total = d - 2 * math.pi if long_path else d
    out = []
    for i in range(n + 1):
        t = total * i / n
        x, y, z = (ui * math.cos(t) + wi * math.sin(t) for ui, wi in zip(u, w))
        out.append((math.degrees(math.asin(max(-1.0, min(1.0, z)))), math.degrees(math.atan2(y, x))))
    return out


def unwrap(lon: float, previous: float) -> float:
    """The same meridian, within 180 degrees of `previous`."""
    return lon + 360 * round((previous - lon) / 360)


def view_window(points, aspect: float):
    """(west, north, lon_span, lat_span) framing the path."""
    lons = [points[0][1]]
    for _, lon in points[1:]:
        lons.append(unwrap(lon, lons[-1]))
    lats = [lat for lat, _ in points]
    span = max((max(lons) - min(lons)) * 1.5, (max(lats) - min(lats)) * 1.6 * aspect, 70.0)
    lat_span = span / aspect
    if span >= 250 or lat_span >= 180:
        return WORLD
    mid_lat = max(-90 + lat_span / 2, min(90 - lat_span / 2, (max(lats) + min(lats)) / 2))
    return ((max(lons) + min(lons) - span) / 2, mid_lat + lat_span / 2, span, lat_span)


def night_polygon(month: int, hour_utc: float):
    """(lon, lat) outline of the night side for mid-month."""
    day = (month - 1) * 30.4 + 15
    decl = math.radians(-23.44 * math.cos(2 * math.pi * (day + 10) / 365))
    if abs(decl) < 1e-3:
        decl = 1e-3
    sun_lon = (12 - hour_utc) * 15
    pts = []
    for lon in range(-180, 181, 3):
        lat = math.degrees(math.atan(-math.cos(math.radians(lon - sun_lon)) / math.tan(decl)))
        pts.append((lon, lat))
    pole = -90 if decl > 0 else 90
    return pts + [(180, pole), (-180, pole)]


class MapView(QWidget):
    flat = False                   # plain frame and dots, for print
    picked = Signal(str, float, float)      # station 'a' or 'b', latitude, longitude
    pick_ended = Signal()

    def __init__(self, theme):
        super().__init__()
        self.t = theme
        self.a = self.b = None            # (lat, lon, name)
        self.long_path = False
        self.month, self.hour = 1, None
        self.hour_text = ""             # how to name the shaded hour
        self.pick: str | None = None    # station being placed by clicking
        self._span, self._centre = 360.0, (0.0, 0.0)
        self._frame = None              # (rect, west, north, lon_span, lat_span) as last drawn
        self._press = self._cursor = None
        self._dragged = False
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumHeight(px(220))

    def set_link(self, a, b, long_path, month, hour=None):
        self.a, self.b, self.long_path, self.month, self.hour = a, b, long_path, month, hour
        self.update()

    # ---- placing a station with the mouse ----------------------------------------------------
    def start_pick(self, which: str):
        self.pick = which
        station = self.a if which == "a" else self.b
        self._span, self._centre = 360.0, (station[1] if station else 0.0, 0.0)
        self._cursor = self._press = None
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setFocus()
        self.update()

    def end_pick(self):
        if self.pick:
            self.pick = None
            self.unsetCursor()
            self.update()
            self.pick_ended.emit()

    def position_at(self, pos: QPointF):
        """(lat, lon) under a point of the widget, or None outside the map."""
        if not self._frame or not self._frame[0].contains(pos):
            return None
        r, west, north, lon_span, lat_span = self._frame
        lat = north - (pos.y() - r.top()) / r.height() * lat_span
        lon = west + (pos.x() - r.left()) / r.width() * lon_span
        return max(-90.0, min(90.0, lat)), (lon + 180) % 360 - 180

    def mousePressEvent(self, e):
        if self.pick and e.button() == Qt.MouseButton.LeftButton:
            self._press, self._dragged = e.position(), False
        elif self.pick and e.button() == Qt.MouseButton.RightButton:
            self.end_pick()

    def mouseMoveEvent(self, e):
        if not self.pick:
            return
        self._cursor = e.position()
        if self._press is not None and self._frame:
            move = e.position() - self._press
            if self._dragged or move.manhattanLength() > 4:
                r, _, _, lon_span, lat_span = self._frame
                self._centre = (self._centre[0] - move.x() / r.width() * lon_span,
                                self._centre[1] + move.y() / r.height() * lat_span)
                self._press, self._dragged = e.position(), True
        self.update()

    def mouseReleaseEvent(self, e):
        if not self.pick or self._press is None or e.button() != Qt.MouseButton.LeftButton:
            return
        self._press = None
        where = None if self._dragged else self.position_at(e.position())
        if where:
            which = self.pick
            self.end_pick()
            self.picked.emit(which, *where)

    def wheelEvent(self, e):
        if not self.pick:
            return e.ignore()
        before = self.position_at(e.position())
        self._span = max(4.0, min(360.0, self._span * 0.8 ** (e.angleDelta().y() / 120)))
        self.repaint()
        after = self.position_at(e.position())
        if before and after:            # keep the place under the pointer where it is
            self._centre = (self._centre[0] + (before[1] - after[1] + 180) % 360 - 180,
                            self._centre[1] + before[0] - after[0])
        self.update()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.end_pick()
        else:
            super().keyPressEvent(e)

    def paintEvent(self, _):
        self.draw(QPainter(self))

    def draw(self, p: QPainter):
        """Paint at the widget's size; the PDF report calls this with its own painter."""
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        t = self.t
        frame = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if self.flat:
            p.setPen(QPen(QColor(t.edge), 1))
            p.setBrush(QColor(t.screen))
            p.drawRoundedRect(frame, px(10), px(10))
        else:
            paint_recess(p, frame, t, px(10))
        pad = px(3)
        r = QRectF(self.rect()).adjusted(pad, pad, -pad, -pad)
        route = path_points(self.a[:2], self.b[:2], self.long_path) if self.a and self.b else []
        west, north, lon_span, lat_span = view_window(route, r.width() / r.height()) if route else WORLD
        if self.pick:                                           # the view the user is zooming and dragging
            lon_span = self._span
            if lon_span >= 360 and r.width() < 2 * r.height():
                h = r.width() / 2
                r = QRectF(r.left(), (self.height() - h) / 2, r.width(), h)
            lat_span = lon_span * r.height() / r.width()
            if lat_span > 180:
                lat_span, w = 180.0, r.height() * lon_span / 180
                r = QRectF((self.width() - w) / 2, r.top(), w, r.height())
            lon0, lat0 = self._centre
            lat0 = max(-90 + lat_span / 2, min(90 - lat_span / 2, lat0))
            self._centre = (lon0, lat0)
            west, north = lon0 - lon_span / 2, lat0 + lat_span / 2
        elif lon_span >= 360:                                   # whole world: keep its 2:1 shape
            w = min(r.width(), r.height() * 2)
            r = QRectF((self.width() - w) / 2, (self.height() - w / 2) / 2, w, w / 2)
        self._frame = (r, west, north, lon_span, lat_span)

        def xy(lon, lat):
            return QPointF(r.left() + (lon - west) / lon_span * r.width(),
                           r.top() + (north - lat) / lat_span * r.height())

        def near(lon):
            """The same meridian, moved into the visible window."""
            return west + (lon - west) % 360

        copies = (-360, 0, 360)
        p.setClipRect(r)
        p.setPen(QPen(QColor(t.edge), 1, Qt.PenStyle.DotLine))
        for lon in range(-180, 180, 30 if lon_span < 180 else 60):
            p.drawLine(xy(near(lon), 90), xy(near(lon), -90))
        for lat in range(-60, 61, 30):
            p.drawLine(xy(west, lat), xy(west + lon_span, lat))
        p.setPen(QPen(QColor(t.dim), 1))
        for line in COASTS:
            for off in copies:
                p.drawPolyline(QPolygonF([xy(lon + off, lat) for lon, lat in line]))
        if self.hour is not None and not self.pick:
            shade = QColor("#000000")
            shade.setAlpha(45 if is_light(t) else 110)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(shade)
            night = night_polygon(self.month, self.hour)
            for off in copies:
                p.drawPolygon(QPolygonF([xy(lon + off, lat) for lon, lat in night]))
        if route:
            self._paint_route(p, route, xy, near, lon_span, r)
        p.setClipping(False)
        p.setFont(font(px(11.5), bold=True))
        p.setPen(QColor(t.dim))
        if self.pick:
            p.setPen(QColor(t.amber))
            text = f"Click to place station {self.pick.upper()}  ·  wheel zooms  ·  drag moves  ·  Esc cancels"
            where = self.position_at(self._cursor) if self._cursor is not None else None
            if where:
                text += f"  ·  {where[0]:+.2f}, {where[1]:+.2f}"
            p.drawText(QPointF(px(12), self.height() - px(10)), text)
        elif self.hour is not None:
            when = self.hour_text or f"{self.hour % 24:02d}:00 UTC"
            p.drawText(QPointF(px(12), self.height() - px(10)), f"night shaded at {when}, mid-month")

    def _paint_route(self, p, route, xy, near, lon_span, r):
        t = self.t
        line = QPainterPath()
        last = near(route[0][1])
        line.moveTo(xy(last, route[0][0]))
        for lat, lon in route[1:]:
            last = unwrap(lon, last)
            line.lineTo(xy(last, lat))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(t.amber), px(2)))
        for off in (-360, 0, 360):
            p.drawPath(line.translated(off / lon_span * r.width(), 0))
        p.setFont(font(px(12), bold=True))
        for station, colour, tag in ((self.a, t.main, "A"), (self.b, t.sub, "B")):
            lat, lon, name = station
            c = xy(near(lon), lat)
            if self.flat:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(colour))
                p.drawEllipse(c, px(5), px(5))
            else:
                paint_glow_dot(p, c, px(16), colour, True, t.led_off)
            text = f"{tag}  {name}"
            tw = p.fontMetrics().horizontalAdvance(text)
            x = c.x() + px(10) if c.x() + px(14) + tw < r.right() else c.x() - px(10) - tw
            y = c.y() + px(4) if tag == "A" else c.y() - px(6)
            p.setPen(QColor(t.screen))
            p.drawText(QPointF(x + 1, y + 1), text)
            p.setPen(QColor(t.text))
            p.drawText(QPointF(x, y), text)
