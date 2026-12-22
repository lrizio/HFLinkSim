"""PDF report of one result: A4 landscape, drawn with the same map and grid painters as the window (vector)."""
from __future__ import annotations

import datetime as dt

from PySide6.QtCore import QMarginsF, QRectF, Qt
from PySide6.QtGui import QColor, QPageLayout, QPageSize, QPainter, QPdfWriter, QPen

from .. import describe as words, link, sws
from .clock import UTC, Clock
from .heatmap import Heatmap
from .mapview import MapView, path_points
from .theme import px, theme_by_name
from .widgets import font

W, H = 1500, 1020          # drawing units for the printable area


class Page:
    def __init__(self, writer: QPdfWriter, theme):
        self.writer, self.t = writer, theme
        self.p = QPainter(writer)
        if not self.p.isActive():
            raise OSError("the file could not be opened for writing (is it open in a viewer?)")
        area = writer.pageLayout().paintRectPixels(writer.resolution())
        self.scale = min(area.width() / W, area.height() / H)
        self.p.scale(self.scale, self.scale)
        self.number = 1

    def new(self):
        self.writer.newPage()
        self.number += 1

    def text(self, x, y, text, size=15, bold=False, colour=None, width=W) -> float:
        """Word-wrapped text with its top at y; returns the y below it."""
        self.p.setFont(font(px(size), bold=bold))
        self.p.setPen(QColor(colour or self.t.text))
        flags = Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap
        box = self.p.boundingRect(QRectF(x, y, width - x, H), flags, text)
        self.p.drawText(box, flags, text)
        return box.bottom() + px(3)

    def table(self, y, rows, widths, size=13) -> float:
        line = px(size) * 1.7
        for i, row in enumerate(rows):
            x = 0
            self.p.setFont(font(px(size), bold=i == 0))
            for cell, width in zip(row, widths):
                self.p.setPen(QColor(self.t.text))
                self.p.drawText(QRectF(x + px(6), y, width - px(8), line), Qt.AlignmentFlag.AlignVCenter, str(cell))
                x += width
            y += line
            self.p.setPen(QPen(QColor(self.t.edge), 1))
            self.p.drawLine(0, int(y), int(x), int(y))
        return y + px(8)

    def widget(self, w, y, height) -> float:
        w.resize(W, int(height))
        self.p.save()
        self.p.translate(0, y)
        w.draw(self.p)
        self.p.restore()
        return y + height + px(10)


def write_report(path: str, result: dict, reference: dict | None = None, conditions=None,
                 clock: Clock = UTC) -> int:
    """Returns the number of pages."""
    cfg, names = result["cfg"], result["names"]
    writer = QPdfWriter(str(path))
    writer.setPageSize(QPageSize(QPageSize.PageSizeId.A4))
    writer.setPageOrientation(QPageLayout.Orientation.Landscape)
    writer.setPageMargins(QMarginsF(10, 10, 10, 10), QPageLayout.Unit.Millimeter)
    writer.setResolution(150)
    writer.setTitle(f"HFLinkSim link report: {names[0]} - {names[1]}")
    writer.setCreator("HFLinkSim")
    theme = theme_by_name("DAYLIGHT")
    page = Page(writer, theme)
    try:
        _summary(page, result, conditions)
        required = link.MODES[cfg["mode"]][1]
        for i, (tx, rx) in enumerate((names, names[::-1])):
            page.new()
            y = page.text(0, 0, f"{tx} to {rx}", 22, True)
            heat = Heatmap(theme)
            heat.flat = True
            heat.set_data(result["points"][i], required)
            heat.set_clock(clock)
            for metric in ("reliability", "snr"):
                heat.set_metric(metric)
                y = page.widget(heat, y, 475)
        if reference:
            _comparison(page, result, reference, clock)
    finally:
        page.p.end()
    return page.number


def _summary(page: Page, result: dict, conditions):
    cfg, names = result["cfg"], result["names"]
    y = page.text(0, 0, f"HF link report: {names[0]} - {names[1]}", 24, True)
    month = dt.date(*map(int, cfg["date"].split("-")), 1).strftime("%B %Y")
    path = "long" if cfg["path"] == "long" else "short"
    kind = "predicted" if result["predicted"] else "observed"
    y = page.text(0, y, f"{month}  ·  {cfg['mode']}  ·  {path} path, {words.distance_km(cfg):,.0f} km  ·  "
                        f"T index {result['t']} ({kind})  ·  made {dt.date.today():%d %B %Y}")
    rows = [("Station", "Latitude, longitude", "Power", "Noise", "Antenna")]
    for side in ("a", "b"):
        s = cfg[side]
        rows.append((s["name"], f"{s['lat']:.4f}, {s['lon']:.4f}", f"{s.get('power_w', 100):g} W",
                     s.get("noise", "RURAL").title(), words.antenna_text(cfg, side)))
    y = page.table(y + px(6), rows, (200, 220, 90, 130, 860))

    view = MapView(page.t)
    view.flat = True
    a, b = ((cfg[s]["lat"], cfg[s]["lon"], cfg[s]["name"]) for s in ("a", "b"))
    view.set_link(a, b, cfg["path"] == "long", int(cfg["date"][5:]))
    y = page.widget(view, y, 420)

    bands = cfg["bands"]
    rows = [("Antenna system", *bands)]
    for side, ants in enumerate(result["antennas"]):
        rows.append((f"{names[side]}: loss dB", *(f"{ants[band].system_loss_db:.1f}" for band in bands)))
        rows.append((f"{names[side]}: SWR at radio", *(f"{min(ants[band].swr, 999):.1f}" for band in bands)))
    y = page.table(y, rows, (320, *[(W - 320) / len(bands)] * len(bands)))

    if conditions:
        route = path_points(a[:2], b[:2], cfg["path"] == "long")
        y = page.text(0, y, f"Conditions at {conditions.fetched} UTC: {conditions.headline}", 15, True)
        for line in [*conditions.lines, sws.advice(conditions.level, route)]:
            y = page.text(0, y, line, 12.5)
    page.text(0, y + px(6), "Monthly median predictions (ITU-R P.533) with AntennaCalc antenna patterns and the "
                            "Bureau of Meteorology Space Weather Services T index. They are not the state of the "
                            "band at a particular minute. Current conditions, where shown, do not alter them.",
              12, colour=page.t.dim)


def _comparison(page: Page, result: dict, reference: dict, clock: Clock):
    names = result["names"]
    page.new()
    y = page.text(0, 0, "Comparison with the reference", 22, True)
    for line in words.changes(reference["cfg"], result["cfg"]) or ["Nothing differs from the reference."]:
        y = page.text(0, y, line, 13)
    heat = Heatmap(page.t)
    heat.flat = True
    heat.set_clock(clock)
    height = min(430, (H - y - px(20)) / 2)
    for i, (tx, rx) in enumerate((names, names[::-1])):
        heat.set_data(result["points"][i], link.MODES[result["cfg"]["mode"]][1])
        heat.set_reference(reference["points"][i], link.MODES[reference["cfg"]["mode"]][1])
        heat.set_metric("change")
        y = page.text(0, y, f"{tx} to {rx}", 14, True)
        y = page.widget(heat, y, height)
