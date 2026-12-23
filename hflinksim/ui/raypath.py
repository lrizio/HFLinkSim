"""Ray path page: the predicted path for one band and hour, traced on a 3D globe and as a side view.

The hops, layer and reflection height are P.533's dominant mode; the curve drawn between them is for
illustration (P.533 does not trace rays). On very long paths P.533 gives no mode, so a typical geometry
is drawn dashed and labelled as such."""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QLabel, QSlider, QVBoxLayout, QWidget

from ..link import EARTH_KM
from .clock import UTC
from .heatmap import s_units
from .mapview import COASTS
from .theme import px
from .widgets import DeckButton, font

F_COLOUR, E_COLOUR = QColor("#ff5a3c"), QColor("#4aa3ff")
SPACE, TEXT, DIM = QColor("#070b11"), QColor("#e6edf3"), QColor("#8a99ab")
A_COLOUR, B_COLOUR = QColor("#3ddc84"), QColor("#4ac8ff")
E_HEIGHT = 110.0          # km
LONG_HEIGHT = 300.0       # km, used when P.533 gives no mode (its long-path method assumes this)
NO_MODE_KM = 7000.0       # beyond this P.533 stops reporting modes


# ---- geometry -------------------------------------------------------------------------------------
def unit(lat: float, lon: float) -> np.ndarray:
    la, lo = math.radians(lat), math.radians(lon)
    return np.array([math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)])


class Route:
    """The great circle from a to b; at(angle) is the unit vector that far along it from a."""

    def __init__(self, a, b, long_path=False):
        self.u, v = unit(*a), unit(*b)
        d = math.acos(float(np.clip(self.u @ v, -1.0, 1.0)))
        w = v - self.u * math.cos(d)
        if np.linalg.norm(w) < 1e-9:                      # same place or antipodes: head north
            w = np.array([0.0, 0.0, 1.0]) - self.u * self.u[2]
        self.w = w / np.linalg.norm(w)
        if long_path:
            self.w, d = -self.w, 2 * math.pi - d
        self.angle = d
        self.km = d * EARTH_KM

    def at(self, angle: float) -> np.ndarray:
        return self.u * math.cos(angle) + self.w * math.sin(angle)

    def tangent(self, angle: float) -> np.ndarray:
        return -self.u * math.sin(angle) + self.w * math.cos(angle)


def parse_mode(mode: str):
    """'2F2' -> (2, 'F2'); None when there is no mode."""
    if not mode or mode == "-":
        return None
    digits = len(mode) - len(mode.lstrip("0123456789"))
    return (int(mode[:digits]), mode[digits:]) if digits else None


def ray_shape(angle: float, hops: int, height_km: float, per_hop: int = 60):
    """[(angle along the path, altitude km)] for `hops` equal hops reflecting at `height_km` (virtual).

    Straight lines to the virtual reflection point, rounded off below it, as a real ray turns over."""
    half = angle / hops / 2

    def xy(a, r):
        return np.array([r * math.sin(a), r * math.cos(a)])

    p0, apex, p2 = xy(0, EARTH_KM), xy(half, EARTH_KM + height_km), xy(2 * half, EARTH_KM)
    q0, q2 = p0 + (apex - p0) * 0.7, p2 + (apex - p2) * 0.7
    t = np.linspace(0, 1, per_hop // 2)[:, None]
    bend = (1 - t) ** 2 * q0 + 2 * t * (1 - t) * apex + t ** 2 * q2
    line = np.linspace(0, 1, per_hop // 4, endpoint=False)[:, None]
    pts = np.vstack([p0 + (q0 - p0) * line, bend, q2 + (p2 - q2) * (line + 1 / len(line))])
    one = [(math.atan2(x, y), math.hypot(x, y) - EARTH_KM) for x, y in pts]
    return [(k * 2 * half + a, max(0.0, h)) for k in range(hops) for a, h in one]


D_LOW, D_HIGH = 60.0, 90.0   # km, the absorbing D region
S1_DBM, S9_DBM = -121.0, -73.0
RUN = 3                      # points per piece of ray; each piece has its own brightness


def strength(shape, signal_dbm: float) -> np.ndarray:
    """Brightness (1 = as transmitted) at each point of `shape`, listed from the transmitter.

    It ends at a level set by the predicted received signal. P.533 gives no loss along the way, so the
    fall is illustrative: part with distance, part in the D region, part at each ground reflection."""
    a = np.array([x for x, _ in shape])
    h = np.array([x for _, x in shape])
    travelled = np.abs(a - a[0]) / max(abs(a[-1] - a[0]), 1e-12)
    d = np.concatenate([[0.0], np.cumsum(np.abs(np.diff(np.clip(h, D_LOW, D_HIGH))))])
    d = d / d[-1] if d[-1] else travelled
    hops = max(1, int(np.sum((h[1:-1] <= 0) & (h[2:] > 0))) + 1)
    bounces = np.minimum(np.floor(travelled * hops + 1e-6), hops - 1) / max(hops - 1, 1)
    lost = 0.45 * travelled + 0.4 * d + 0.15 * (bounces if hops > 1 else travelled)
    end = 0.12 + 0.55 * min(1.0, max(0.0, (signal_dbm - S1_DBM) / (S9_DBM - S1_DBM)))
    return 1.0 - (1.0 - end) * lost


def pieces(shown: int, level: np.ndarray, dashed: bool):
    """(first point, end point, brightness) of each piece of ray to draw."""
    for n, i in enumerate(range(0, shown - 1, RUN)):
        if dashed and n % 2:
            continue
        j = min(i + RUN + 1, shown)
        yield i, j, float(level[i:j].mean())


def faded(colour: QColor, alpha: float) -> QColor:
    c = QColor(colour)
    c.setAlpha(int(255 * min(1.0, max(0.0, alpha))))
    return c


class Trace:
    """What to draw for one predicted point."""

    def __init__(self, point, km: float):
        self.point = point
        mode = parse_mode(point.mode)
        self.illustrative = mode is None and km > NO_MODE_KM
        if mode:
            self.hops, self.layer = mode
            self.height = point.height or (E_HEIGHT if self.layer == "E" else LONG_HEIGHT)
        elif self.illustrative:
            self.hops, self.layer, self.height = math.ceil(km / 3500), "F2", LONG_HEIGHT
        else:
            self.hops, self.layer, self.height = 0, "", 0.0
        self.weak = point.reliability < 10
        self.colour = E_COLOUR if self.layer == "E" else F_COLOUR

    def lines(self) -> list[str]:
        p = self.point
        if not self.hops:
            out = [f"{p.band}: no path at this hour"]
        elif self.illustrative:
            out = [f"{p.band}: about {self.hops} hops (illustration)",
                   "P.533 gives no single mode on a path this long"]
        else:
            out = [f"{p.band}: {self.hops} hop{'s' if self.hops > 1 else ''} off the {self.layer} layer",
                   f"take-off {p.elevation:.0f}°  ·  reflection height {self.height:.0f} km"]
        out += [f"reliability {p.reliability:.0f}%  ·  signal {s_units(p.signal_dbm)}  ·  S/N {p.snr_db:+.0f} dB",
                f"MUF {p.muf:.1f} MHz  ·  frequency {p.f_mhz:g} MHz"]
        if self.weak and self.hops:
            out.append("Link unlikely at this hour (ray drawn dashed)")
        return out


def level_text(point) -> str:
    """The received signal of a predicted point, for the label at the receiving station."""
    if point is None:
        return ""
    return f"receives {point.signal_dbm:.0f} dBm ({s_units(point.signal_dbm)})"


def best_point(points, hour: int):
    """The band most likely to work at that hour."""
    return max((p for p in points if p.hour == hour), key=lambda p: (p.reliability, p.snr_db), default=None)


def sun_vector(month: int, hour_utc: float) -> np.ndarray:
    day = (month - 1) * 30.4 + 15
    decl = -23.44 * math.cos(2 * math.pi * (day + 10) / 365)
    return unit(decl, (12 - hour_utc) * 15)


# ---- the globe ------------------------------------------------------------------------------------
_COAST = [np.array([unit(lat, lon) for lon, lat in line]) for line in COASTS]


class Globe(QWidget):
    """Orthographic globe with the ray raised above it. Drag to turn and tilt, wheel to zoom."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setMinimumHeight(px(280))
        self.reset_view()
        self._last = None

    def reset_view(self):
        self.tilt, self.turn, self.zoom = 62.0, 0.0, 1.0
        self.update()

    def mousePressEvent(self, e):
        self._last = e.position()

    def mouseReleaseEvent(self, _):
        self._last = None

    def mouseMoveEvent(self, e):
        if self._last is None:
            return
        d, self._last = e.position() - self._last, e.position()
        self.turn = (self.turn + d.x() * 0.4) % 360
        self.tilt = max(0.0, min(85.0, self.tilt - d.y() * 0.3))
        self.update()

    def mouseDoubleClickEvent(self, _):
        self.reset_view()

    def wheelEvent(self, e):
        self.zoom = max(0.3, min(8.0, self.zoom * 1.2 ** (e.angleDelta().y() / 120)))
        self.update()

    def camera(self, route: Route):
        """(right, up, toward the viewer) unit vectors, and globe radius and centre in pixels."""
        mid = route.angle / 2
        c, along = route.at(mid), route.tangent(mid)
        north = np.cross(c, along)
        turn, tilt = math.radians(self.turn), math.radians(self.tilt)
        right = along * math.cos(turn) + north * math.sin(turn)
        away = north * math.cos(turn) - along * math.sin(turn)
        towards = c * math.cos(tilt) - away * math.sin(tilt)
        up = c * math.sin(tilt) + away * math.cos(tilt)
        w, h = self.width(), self.height()
        if route.angle < math.pi * 0.75:
            radius = min(0.36 * w / max(math.sin(route.angle / 2), 0.06), 3.2 * h)     # leave room above for the ray
        else:
            radius = 0.44 * min(w, h)
        radius *= self.zoom
        if route.angle < math.pi * 0.75:                  # keep the middle of the path on screen
            centre = (w / 2, h * 0.68 + math.sin(tilt) * radius)
        else:
            centre = (w / 2, h / 2)
        return right, up, towards, radius, centre

    def _sphere(self, p, cam, sun):
        right, up, towards, radius, (cx, cy) = cam
        step = 3
        x = (np.arange(0, self.width() + step, step) - cx) / radius
        y = (cy - np.arange(0, self.height() + step, step)) / radius
        xx, yy = np.meshgrid(x, y)
        r2 = xx ** 2 + yy ** 2
        zz = np.sqrt(np.clip(1 - r2, 0, 1))
        light = xx * (right @ sun) + yy * (up @ sun) + zz * (towards @ sun)
        day = np.clip((light + 0.1) / 0.25, 0, 1)[..., None]
        rgb = np.array([11, 20, 34]) * (1 - day) + np.array([30, 72, 98]) * day
        rgb = rgb * (0.55 + 0.45 * zz[..., None])
        edge = np.clip((1 - np.sqrt(r2)) * radius / step + 0.5, 0, 1)
        rgba = np.dstack([rgb, edge * 255]).astype(np.uint8)
        rgba = np.ascontiguousarray(rgba)
        h, w = r2.shape
        image = QImage(rgba.data, w, h, 4 * w, QImage.Format.Format_RGBA8888)
        p.drawImage(QRectF(-step / 2, -step / 2, w * step, h * step), image)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.fillRect(self.rect(), SPACE)
        o = self.owner
        if not o.route:
            p.setPen(DIM)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Press CALCULATE to predict the link")
            return
        route, trace = o.route, o.trace
        cam = self.camera(route)
        right, up, towards, radius, (cx, cy) = cam
        basis = np.array([right, up, towards])
        self._sphere(p, cam, sun_vector(o.month, o.hour))

        def draw(vectors, pen, ground=False):
            """A 3D polyline, broken where the globe hides it."""
            q = np.asarray(vectors) @ basis.T
            seen = q[:, 2] > 0
            if not ground:
                seen |= q[:, 0] ** 2 + q[:, 1] ** 2 > 1
            path, down = QPainterPath(), False
            for (x, y, _z), ok in zip(q, seen):
                if ok:
                    point = QPointF(cx + x * radius, cy - y * radius)
                    path.lineTo(point) if down else path.moveTo(point)
                down = bool(ok)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(pen)
            p.drawPath(path)

        def screen(v):
            x, y, z = basis @ v
            return QPointF(cx + x * radius, cy - y * radius), z > 0 or x * x + y * y > 1

        grid = QPen(QColor(120, 150, 180, 45), 1)
        for lat in range(-60, 61, 30):
            draw([unit(lat, lon) for lon in range(0, 361, 4)], grid, ground=True)
        for lon in range(0, 360, 30):
            draw([unit(lat, lon) for lat in range(-90, 91, 4)], grid, ground=True)
        coast = QPen(QColor(150, 180, 205, 190), 1)
        for line in _COAST:
            draw(line, coast, ground=True)

        lift = 3.0 if route.km < NO_MODE_KM else 2.0          # heights exaggerated

        def raised(angle, alt):
            return route.at(angle) * (1 + alt * lift / EARTH_KM)

        angles = np.linspace(0, route.angle, 240)
        draw([route.at(a) for a in angles], QPen(QColor(255, 179, 71, 170), 1.5, Qt.PenStyle.DashLine), ground=True)
        for alt, colour in ((E_HEIGHT, E_COLOUR), (max(trace.height, 250.0) if trace.layer != "E" else 300.0, F_COLOUR)):
            faint = QColor(colour)
            faint.setAlpha(90)
            draw([raised(a, alt) for a in angles], QPen(faint, 1, Qt.PenStyle.DotLine))

        if trace.hops:
            shape = ray_shape(route.angle, trace.hops, trace.height)
            if o.direction:
                shape_tx = shape[::-1]
            else:
                shape_tx = shape
            points = [raised(a, h) for a, h in shape_tx]
            level = strength(shape_tx, trace.point.signal_dbm)
            for k in range(trace.hops):                        # drop lines under each reflection
                a = (k + 0.5) * route.angle / trace.hops
                top = max(h for x, h in shape if abs(x - a) < route.angle / trace.hops / 4)
                draw([route.at(a), raised(a, top)], QPen(QColor(230, 237, 243, 55), 1))
            shown = max(2, int(len(points) * o.progress))
            dashed = trace.weak or trace.illustrative
            for i, j, a in pieces(shown, level, False):
                draw(points[i:j], QPen(faded(trace.colour, 0.24 * a * a), px(4 + 6 * a), Qt.PenStyle.SolidLine,
                                       Qt.PenCapStyle.FlatCap))
            for i, j, a in pieces(shown, level, dashed):
                draw(points[i:j], QPen(faded(trace.colour, a), px(1.4 + 1.4 * a), Qt.PenStyle.SolidLine,
                                       Qt.PenCapStyle.FlatCap))
            if o.progress < 1:
                head, visible = screen(points[shown - 1])
                if visible:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(faded(QColor(255, 236, 180), level[shown - 1]))
                    p.drawEllipse(head, px(5), px(5))

        p.setFont(font(px(12.5), bold=True))
        for (name, colour), angle, tag, level in zip(zip(o.names, (A_COLOUR, B_COLOUR)), (0, route.angle), "AB",
                                                     o.levels):
            at, visible = screen(route.at(angle))
            if not visible:
                continue
            p.setPen(QPen(SPACE, 1.5))
            p.setBrush(colour)
            p.drawEllipse(at, px(6), px(6))
            text = f"{tag}  {name}"
            width = p.fontMetrics().horizontalAdvance(text)
            x = at.x() - width - px(10) if tag == "A" else at.x() + px(10)
            x = max(px(6), min(self.width() - width - px(6), x))
            p.setPen(TEXT)
            p.drawText(QPointF(x, at.y() + px(18)), text)
            wide = p.fontMetrics().horizontalAdvance(level)
            x = at.x() - wide - px(10) if tag == "A" else at.x() + px(10)
            x = max(px(6), min(self.width() - wide - px(6), x))
            p.setPen(colour)
            p.drawText(QPointF(x, at.y() + px(35)), level)
        self._card(p, o)

    def _card(self, p, o):
        lines = o.trace.lines()
        p.setFont(font(px(12.5), bold=True))
        fm = p.fontMetrics()
        width = max(fm.horizontalAdvance(t) for t in [*lines, o.heading()]) + px(24)
        row = px(19)
        box = QRectF(px(10), px(10), width, row * (len(lines) + 1) + px(14))
        p.setPen(QPen(QColor(120, 150, 180, 90), 1))
        p.setBrush(QColor(12, 20, 32, 215))
        p.drawRoundedRect(box, px(8), px(8))
        p.setPen(TEXT)
        p.drawText(QPointF(box.left() + px(12), box.top() + row), o.heading())
        p.setFont(font(px(12)))
        for i, text in enumerate(lines):
            p.setPen(o.trace.colour if i == 0 and o.trace.hops else DIM)
            p.drawText(QPointF(box.left() + px(12), box.top() + row * (i + 2)), text)
        p.setPen(DIM)
        p.setFont(font(px(11)))
        p.drawText(QRectF(0, self.height() - px(20), self.width() - px(10), px(16)), Qt.AlignmentFlag.AlignRight,
                   "ray fades as the signal weakens  ·  heights exaggerated  ·  drag turns and tilts  ·  wheel zooms  ·  double-click resets")


# ---- the side view --------------------------------------------------------------------------------
class Profile(QWidget):
    """Cross-section along the path: ground, layers and hops. A is on the left."""

    def __init__(self, owner):
        super().__init__()
        self.owner = owner
        self.setFixedHeight(px(190))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), SPACE)
        o = self.owner
        if not o.route:
            return
        route, trace = o.route, o.trace
        left, right = px(56), self.width() - px(20)
        bulge = px(38)
        base = self.height() - px(30)
        ceiling = max(400.0, trace.height * 1.12)
        scale = (base - bulge - px(14)) / ceiling

        def xy(angle, alt):
            f = angle / route.angle
            return QPointF(left + f * (right - left), base - bulge * 4 * f * (1 - f) - alt * scale)

        def curve(alt):
            path = QPainterPath(xy(0, alt))
            for a in np.linspace(0, route.angle, 120)[1:]:
                path.lineTo(xy(a, alt))
            return path

        ground = curve(0)
        ground.lineTo(right, self.height())
        ground.lineTo(left, self.height())
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(24, 44, 56))
        p.drawPath(ground)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setFont(font(px(11), bold=True))
        layers = [(E_HEIGHT, E_COLOUR, "E")]
        layers.append((trace.height if trace.layer == "F2" else 300.0, F_COLOUR, "F2"))
        for alt, colour, name in layers:
            faint = QColor(colour)
            faint.setAlpha(34)
            p.setPen(QPen(faint, px(12)))
            p.drawPath(curve(alt))
            p.setPen(colour)
            p.drawText(QPointF(px(8), xy(0, alt).y() + px(4)), f"{name} {alt:.0f}")
        if trace.hops:
            shape = ray_shape(route.angle, trace.hops, trace.height)
            if o.direction:
                shape = shape[::-1]
            points = [xy(a, h) for a, h in shape]
            level = strength(shape, trace.point.signal_dbm)
            shown = max(2, int(len(points) * o.progress))
            p.setBrush(Qt.BrushStyle.NoBrush)
            for i, j, a in pieces(shown, level, trace.weak or trace.illustrative):
                path = QPainterPath(points[i])
                for q in points[i + 1:j]:
                    path.lineTo(q)
                p.setPen(QPen(faded(trace.colour, a), px(1.3 + 1.3 * a), Qt.PenStyle.SolidLine,
                              Qt.PenCapStyle.FlatCap))
                p.drawPath(path)
            if o.progress < 1:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(faded(QColor(255, 236, 180), level[shown - 1]))
                p.drawEllipse(points[shown - 1], px(4), px(4))
        for angle, colour, name in ((0, A_COLOUR, f"A  {o.names[0]}"), (route.angle, B_COLOUR, f"B  {o.names[1]}")):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(colour)
            p.drawEllipse(xy(angle, 0), px(5), px(5))
            p.setPen(TEXT)
            p.drawText(QRectF(left - px(20) if angle == 0 else right - px(300), self.height() - px(20), px(320),
                              px(16)), Qt.AlignmentFlag.AlignLeft if angle == 0 else Qt.AlignmentFlag.AlignRight, name)
        p.setFont(font(px(11.5), bold=True))
        for level, colour, x, side in ((o.levels[0], A_COLOUR, px(8), Qt.AlignmentFlag.AlignLeft),
                                       (o.levels[1], B_COLOUR, self.width() - px(328), Qt.AlignmentFlag.AlignRight)):
            p.setPen(colour)
            p.drawText(QRectF(x, px(4), px(320), px(18)), side, level)
        p.setFont(font(px(11), bold=True))
        hop = f"  ·  {trace.hops} × {route.km / trace.hops:,.0f} km" if trace.hops else ""
        p.setPen(DIM)
        p.drawText(QRectF(0, self.height() - px(20), self.width(), px(16)), Qt.AlignmentFlag.AlignHCenter,
                   f"{route.km:,.0f} km{hop}  ·  heights in km, not to scale")


# ---- the page -------------------------------------------------------------------------------------
class RayPathPage(QWidget):
    """Controls, globe and side view. show_result() feeds it; the direction keys belong to the window."""

    def __init__(self, theme, on_direction):
        super().__init__()
        self.t = theme
        self.result = None
        self.route = self.trace = None
        self.clock = UTC
        self.direction, self.hour, self.month = 0, 9, 1
        self.names = ("A", "B")
        self.levels = ("", "")          # what A and B each receive from the other
        self.progress = 1.0

        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(px(8))
        bar = QHBoxLayout()
        self.dir_keys = []
        for i, text in enumerate(("A → B", "B → A")):
            k = DeckButton(theme, text, led=True)
            k.setFixedSize(px(230), px(38))
            k.clicked.connect(lambda i=i: on_direction(i))
            self.dir_keys.append(k)
            bar.addWidget(k)
        bar.addSpacing(px(14))
        bar.addWidget(QLabel("Band"))
        self.band = QComboBox()
        self.band.addItem("Best band at this hour", None)
        self.band.setMinimumWidth(px(200))
        self.band.currentIndexChanged.connect(lambda _: self.refresh())
        bar.addWidget(self.band)
        bar.addSpacing(px(14))
        bar.addWidget(QLabel("Time"))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 23)
        self.slider.setPageStep(1)
        self.slider.valueChanged.connect(self._slid)
        bar.addWidget(self.slider, 1)
        self.time_label = QLabel("")
        self.time_label.setMinimumWidth(px(250))
        bar.addWidget(self.time_label)
        self.play_key = DeckButton(theme, "PLAY", led=True, role="amber")
        self.play_key.setFixedSize(px(100), px(38))
        self.play_key.clicked.connect(self.toggle_play)
        bar.addWidget(self.play_key)
        v.addLayout(bar)
        self.globe = Globe(self)
        v.addWidget(self.globe, 1)
        self.profile = Profile(self)
        v.addWidget(self.profile)

        self._anim = QTimer(self)
        self._anim.timeout.connect(self._step)
        self._play = QTimer(self)
        self._play.timeout.connect(lambda: self.slider.setValue((self.slider.value() + 1) % 24))

    # ---- inputs ---------------------------------------------------------------------------
    def show_result(self, result, clock):
        first = self.result is None
        self.result, self.clock = result, clock
        cfg = result["cfg"]
        self.month = int(cfg["date"].split("-")[1])
        self.names = result["names"]
        for k, (f, t) in zip(self.dir_keys, (self.names, self.names[::-1])):
            k.set_state(text=f"{f} → {t}")
        keep = self.band.currentData()
        self.band.blockSignals(True)
        while self.band.count() > 1:
            self.band.removeItem(1)
        for band in cfg["bands"]:
            self.band.addItem(band, band)
        self.band.setCurrentIndex(max(0, self.band.findData(keep)))
        self.band.blockSignals(False)
        if first:                                         # start at midday of the clock shown
            self.hour = min(range(1, 25), key=lambda h: abs(clock.local(h) - 12))
        self._place_slider()
        self.refresh()

    def set_clock(self, clock):
        self.clock = clock
        self._place_slider()
        self.refresh()

    def set_direction(self, i: int):
        self.direction = i
        for n, k in enumerate(self.dir_keys):
            k.set_state(active=n == i)
        self.refresh()

    def set_hour(self, hour_utc: int):
        self.hour = hour_utc
        self._place_slider()
        self.refresh()

    def clear(self):
        self.stop()
        self.result = self.route = self.trace = None
        self.time_label.setText("")
        self.update_views()

    def _place_slider(self):
        self.slider.blockSignals(True)
        self.slider.setValue(self.clock.columns().index(self.hour))
        self.slider.blockSignals(False)

    def _slid(self, i: int):
        self.hour = self.clock.columns()[i]
        self.refresh()

    # ---- drawing --------------------------------------------------------------------------
    def heading(self) -> str:
        return f"{self.names[self.direction]} → {self.names[1 - self.direction]}   {self.time_text()}"

    def time_text(self) -> str:
        utc = f"{self.hour % 24:02d}:00 UTC"
        return utc if self.clock.offset is None else f"{self.clock.time(self.hour)} {self.clock.place} ({utc})"

    def refresh(self):
        if not self.result:
            return
        cfg = self.result["cfg"]
        a, b = cfg["a"], cfg["b"]
        self.route = Route((a["lat"], a["lon"]), (b["lat"], b["lon"]), cfg["path"] == "long")
        points = self.result["points"][self.direction]
        band = self.band.currentData()
        point = (best_point(points, self.hour) if band is None else
                 next((p for p in points if p.band == band and p.hour == self.hour), None))
        if point is None:
            return
        self.trace = Trace(point, self.route.km)
        other = next((p for p in self.result["points"][1 - self.direction]
                      if p.band == point.band and p.hour == self.hour), None)
        received = (other, point) if self.direction == 0 else (point, other)      # at A, at B
        self.levels = tuple(level_text(p) for p in received)
        self.time_label.setText(self.time_text())
        self.replay()

    def replay(self):
        """Trace the ray again from the transmitting end."""
        self.progress = 0.0
        self._anim.start(30)
        self.update_views()

    def _step(self):
        self.progress = min(1.0, self.progress + 0.03)
        if self.progress >= 1.0:
            self._anim.stop()
        self.update_views()

    def update_views(self):
        self.globe.update()
        self.profile.update()

    def toggle_play(self):
        if self._play.isActive():
            self.stop()
        elif self.result:
            self._play.start(1800)
            self.play_key.set_state(text="STOP", active=True)

    def stop(self):
        self._play.stop()
        self.play_key.set_state(text="PLAY", active=False)
