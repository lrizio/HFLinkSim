"""HFLinkSim window: station panels on the left; path map, band-by-hour grid and antenna losses on the right."""
from __future__ import annotations

import csv
import datetime as dt
import json
import os
from dataclasses import asdict
from pathlib import Path

from PySide6.QtCore import QPoint, QSettings, QThread, QTimer, Qt, Signal
from PySide6.QtWidgets import (QApplication, QCheckBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout, QHeaderView,
                               QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton, QScrollArea, QSizeGrip, QSizePolicy, QSpinBox,
                               QStackedWidget, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .. import describe as words, link, sws, tindex
from ..paths import APP_DIR
from . import clock
from .designer import Designer
from .heatmap import Heatmap
from .mapview import MapView, path_points
from .raypath import RayPathPage
from .report import write_report
from .station_panel import StationPanel, combo, select
from .theme import THEMES, is_light, px, set_scale, stylesheet, theme_by_name
from .widgets import DeckButton, Fieldset, LedLabel

VERSION = "0.7.0"
_EDGE = 5
ALL_BANDS = [b for b in link.BANDS]
EXAMPLE = APP_DIR / "examples" / "melbourne_perth.json"


class Worker(QThread):
    """Predicts both directions, one band at a time, so it can report progress and stop."""
    progress = Signal(str)
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, cfg: dict, base_dir: str, parent=None):
        super().__init__(parent)
        self.cfg, self.base_dir = cfg, base_dir

    def run(self):
        try:
            cfg = self.cfg
            year, month = map(int, cfg["date"].split("-"))
            t, predicted = tindex.lookup(year, month)
            self.progress.emit("Solving antennas...")
            a, b = link.build_stations(cfg, self.base_dir)
            results, antennas = [], []
            for n, (tx, rx) in enumerate(((a, b), (b, a))):
                points = []
                for band in cfg["bands"]:
                    if self.isInterruptionRequested():
                        return
                    self.progress.emit(f"{tx.name} to {rx.name}: {band}")
                    points += link.predict(tx, rx, year, month, [band], cfg["mode"],
                                           cfg["path"] == "long", t_index=t)
                results.append(points)
            for st in (a, b):
                antennas.append({band: st.antenna.at(link.BANDS[band]) for band in cfg["bands"]})
            self.done.emit({"points": results, "antennas": antennas, "names": (a.name, b.name),
                            "t": t, "predicted": predicted, "cfg": cfg})
        except Exception as e:
            self.failed.emit(str(e) or type(e).__name__)


class ConditionsWorker(QThread):
    done = Signal(object)
    failed = Signal(str)

    def __init__(self, key: str, parent=None):
        super().__init__(parent)
        self.key = key

    def run(self):
        try:
            self.done.emit(sws.current(self.key))
        except Exception as e:
            self.failed.emit(str(e) or type(e).__name__)


class DragBar(QFrame):
    def __init__(self, win):
        super().__init__()
        self.win = win
        self._off: QPoint | None = None

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and not (self.win.isFullScreen() or self.win.isMaximized()):
            self._off = e.globalPosition().toPoint() - self.win.frameGeometry().topLeft()

    def mouseMoveEvent(self, e):
        if self._off is not None:
            self.win.move(e.globalPosition().toPoint() - self._off)

    def mouseReleaseEvent(self, _):
        self._off = None

    def mouseDoubleClickEvent(self, _):
        self.win.toggle_max()


class MainWindow(QWidget):
    def __init__(self, theme_name: str = "SHACK"):
        super().__init__()
        self.setWindowTitle("HFLinkSim")
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.theme_name = theme_name
        self.result = None
        self.reference = None                  # an earlier result to compare against
        self.conditions = None                 # sws.Conditions once fetched
        self.worker: Worker | None = None
        self.sws_worker: ConditionsWorker | None = None
        self.direction = 0
        self.settings = QSettings("HamProjects", "HFLinkSim")
        self.time_choice = str(self.settings.value("times", "a"))     # utc, a, b or pc
        self.quantity = "reliability"
        self.base_dir = str(EXAMPLE.parent)
        self.root: QWidget | None = None
        self._outer = QVBoxLayout(self)
        self._outer.setContentsMargins(*(_EDGE,) * 4)
        set_scale(1.0)
        self.designers = (Designer(), Designer())     # kept across theme changes
        self.page = 0                                 # 0 link, 1 antenna A, 2 antenna B, 3 ray path
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1500, screen.width()), min(960, screen.height()))
        self.build_ui()
        if EXAMPLE.exists():
            self.load_cfg(json.loads(EXAMPLE.read_text(encoding="utf-8")), str(EXAMPLE.parent))
        self.stale = False
        self._watch = QTimer(self)
        self._watch.timeout.connect(self.check_stale)
        self._watch.start(500)

    # ---- build ------------------------------------------------------------------------------
    def build_ui(self):
        self.t = t = theme_by_name(self.theme_name)
        QApplication.instance().setStyleSheet(stylesheet(t))
        if self.root is not None:
            for d in self.designers:
                d.setParent(None)                     # or they would be deleted with the old widgets
            self.root.setParent(None)
            self.root.deleteLater()
        self.root = QWidget()
        self._outer.addWidget(self.root)
        v = QVBoxLayout(self.root)
        v.setContentsMargins(px(14), px(4), px(14), px(4))
        v.setSpacing(px(8))

        bar = DragBar(self)
        hb = QHBoxLayout(bar)
        hb.setContentsMargins(px(6), px(4), 0, 0)
        title = QLabel(f"HFLinkSim v{VERSION}")
        title.setObjectName("title")
        hb.addWidget(title)
        hb.addSpacing(px(12))
        self.page_keys = []
        for i, text in enumerate(("LINK", "ANTENNA A", "ANTENNA B", "RAY PATH")):
            k = DeckButton(t, text, led=True)
            k.setFixedSize(px(132), px(36))
            k.clicked.connect(lambda i=i: self.show_page(i))
            self.page_keys.append(k)
        for i in (0, 3, 1, 2):                        # RAY PATH sits next to LINK
            hb.addWidget(self.page_keys[i])
        hb.addStretch(1)
        self.led = LedLabel(t, "Ready")
        self.led.lit = True
        self.led.setMinimumWidth(px(260))
        hb.addWidget(self.led)
        for text, fn in (("OPEN", self.open_link), ("SAVE", self.save_link), ("CSV", self.export_csv), ("PDF", self.export_pdf),
                         ("THEME", self.next_theme), ("–", self.showMinimized), ("▢", self.toggle_max),
                         ("CLOSE", self.close)):
            b = QPushButton(text)
            b.setMinimumWidth(px(40 if len(text) == 1 else 70))
            b.clicked.connect(fn)
            hb.addWidget(b)
        v.addWidget(bar)

        self.pages = QStackedWidget()
        v.addWidget(self.pages, 1)
        link_page = QWidget()
        body = QHBoxLayout(link_page)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(px(10))
        self.pages.addWidget(link_page)

        # left: inputs
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, px(8), 0)
        for d in self.designers:
            d._apply_theme("DAYLIGHT" if is_light(t) else "SHACK")
        da, db = self.designers
        self.panel_a = StationPanel(t, "STATION A", t.main, da)
        self.panel_b = StationPanel(t, "STATION B", t.sub, db, share_from=da)
        self.panel_a.design_requested.connect(lambda: self.show_page(1))
        self.panel_b.design_requested.connect(lambda: self.show_page(2))
        self.panel_a.pick_requested.connect(lambda: self.pick("a"))
        self.panel_b.pick_requested.connect(lambda: self.pick("b"))
        for panel in (self.panel_a, self.panel_b):
            panel.changed.connect(self.refresh_map)
            lv.addWidget(panel)
        lv.addStretch(1)
        station_keys = QHBoxLayout()
        self.station_keys = []
        for i, text in enumerate(("STATION A", "STATION B")):
            k = DeckButton(t, text, led=True)
            k.setFixedHeight(px(38))
            k.clicked.connect(lambda i=i: self.show_station(i))
            self.station_keys.append(k)
            station_keys.addWidget(k)
        scroll = QScrollArea()
        scroll.setWidget(left)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        link_box = Fieldset(t, "LINK", t.amber)
        lf = QFormLayout(link_box)
        lf.setContentsMargins(*link_box.margins(12))
        today = dt.date.today()
        self.year = QSpinBox()
        self.year.setRange(1938, 2100)
        self.year.setValue(today.year)
        self.month = combo([(dt.date(2000, m, 1).strftime("%B"), m) for m in range(1, 13)], today.month)
        self.mode = combo([(m, m) for m in link.MODES], "SSB")
        self.path = combo([("Short path", "short"), ("Long path", "long")], "short")
        date_row = QHBoxLayout()
        date_row.addWidget(self.month, 1)
        date_row.addWidget(self.year)
        lf.addRow("Month", date_row)
        lf.addRow("Mode", self.mode)
        lf.addRow("Path", self.path)
        self.times = combo([("Local time at station A", "a"), ("Local time at station B", "b"),
                            ("This computer's time", "pc"), ("UTC", "utc")])
        select(self.times, self.time_choice if self.time_choice in ("a", "b", "pc", "utc") else "a")
        self.times.currentIndexChanged.connect(self._times_changed)
        lf.addRow("Show times in", self.times)
        band_box = QWidget()
        bg = QHBoxLayout(band_box)
        bg.setContentsMargins(0, 0, 0, 0)
        self.band_checks = {}
        cols = [QVBoxLayout() for _ in range(5)]
        for i, band in enumerate(ALL_BANDS):
            c = QCheckBox(band)
            c.setChecked(band != "160m")
            self.band_checks[band] = c
            cols[i % 5].addWidget(c)
        for c in cols:
            bg.addLayout(c)
        lf.addRow(band_box)
        upd = QPushButton("UPDATE T INDEX")
        upd.setToolTip("Download the current table from the Bureau of Meteorology Space Weather Services")
        upd.clicked.connect(self.update_tindex)
        lf.addRow(upd)
        self.path.currentIndexChanged.connect(self.refresh_map)
        self.month.currentIndexChanged.connect(self.refresh_map)

        self.run_btn = DeckButton(t, "CALCULATE", role="green")
        self.run_btn.setFixedHeight(px(52))
        self.run_btn.clicked.connect(self.calculate)

        column = QWidget()
        column.setFixedWidth(px(420))
        cv = QVBoxLayout(column)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.addLayout(station_keys)
        cv.addWidget(scroll, 1)
        cv.addWidget(link_box)
        cv.addWidget(self.run_btn)
        body.addWidget(column)

        # right: results
        rv = QVBoxLayout()
        body.addLayout(rv, 1)
        top = QHBoxLayout()
        self.notice = QLabel("Current conditions not checked.")
        self.notice.setObjectName("note")
        self.notice.setWordWrap(True)
        self.notice.setMinimumHeight(px(34))
        self.notice.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        top.addWidget(self.notice, 1)
        self.check_btn = QPushButton("CHECK CONDITIONS")
        self.check_btn.setToolTip("Geomagnetic indices and warnings from Space Weather Services (Australian region)")
        self.check_btn.clicked.connect(self.check_conditions)
        key_btn = QPushButton("API KEY")
        key_btn.clicked.connect(self.enter_key)
        self.ref_btn = QPushButton("KEEP AS REFERENCE")
        self.ref_btn.setToolTip("Remember these results, then change an antenna (or anything else), CALCULATE "
                                "and press CHANGE")
        self.ref_btn.clicked.connect(self.keep_reference)
        for b in (self.check_btn, key_btn, self.ref_btn):
            top.addWidget(b)
        rv.addLayout(top)
        self.map = MapView(t)
        self.map.picked.connect(self._picked)
        self.map.pick_ended.connect(self._pick_ended)
        rv.addWidget(self.map, 4)

        self.result_box = QWidget()                   # hidden while picking, so the map gets the room
        results = QVBoxLayout(self.result_box)
        results.setContentsMargins(0, 0, 0, 0)
        rv.addWidget(self.result_box, 8)
        keys = QHBoxLayout()
        self.dir_keys, self.metric_keys = [], {}
        for i, text in enumerate(("A → B", "B → A")):
            k = DeckButton(t, text, led=True)
            k.clicked.connect(lambda i=i: self.show_direction(i))
            self.dir_keys.append(k)
            keys.addWidget(k, 3)
        keys.addSpacing(px(16))
        for name, text in (("reliability", "RELIABILITY"), ("snr", "SIGNAL / NOISE"), ("signal", "S-METER"), ("change", "CHANGE")):
            k = DeckButton(t, text, led=True, role="amber")
            k.clicked.connect(lambda n=name: self.show_metric(n))
            self.metric_keys[name] = k
            keys.addWidget(k, 2)
        for k in self.dir_keys + list(self.metric_keys.values()):
            k.setFixedHeight(px(40))
        results.addLayout(keys)

        self.heat = Heatmap(t)
        self.heat.hovered.connect(self._hover)
        results.addWidget(self.heat, 1)
        self.detail = QLabel("Hover over a cell for details.")
        self.detail.setObjectName("note")
        self.detail.setWordWrap(True)
        self.detail.setMinimumHeight(px(34))
        self.detail.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        results.addWidget(self.detail)

        self.table = QTableWidget(4, 0)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setVerticalHeaderLabels(["A loss dB", "A SWR at radio", "B loss dB", "B SWR at radio"])
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setFixedHeight(px(158))
        results.addWidget(self.table)

        self.designer_labels = []
        for i, d in enumerate(self.designers):
            page = QWidget()
            pv = QVBoxLayout(page)
            pv.setContentsMargins(0, 0, 0, 0)
            strip = QHBoxLayout()
            label = QLabel("")
            label.setObjectName("note")
            label.setWordWrap(True)
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
            strip.addWidget(label, 1)
            copy = QPushButton(f"COPY FROM STATION {'BA'[i]}")
            copy.clicked.connect(lambda _=False, i=i: self.copy_antenna(1 - i, i))
            strip.addWidget(copy)
            pv.addLayout(strip)
            pv.addWidget(d, 1)
            d.show()
            self.designer_labels.append(label)
            self.pages.addWidget(page)

        self.ray = RayPathPage(t, self.show_direction)
        self.pages.addWidget(self.ray)

        foot = QHBoxLayout()
        self.footer = QLabel("Predictions are monthly medians (ITU-R P.533), not the state of the band right now.")
        self.footer.setObjectName("footer")
        self.footer.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        foot.addWidget(self.footer, 1)
        foot.addWidget(QSizeGrip(self.root), 0, Qt.AlignmentFlag.AlignBottom)
        v.addLayout(foot)
        self.show_station(0)
        self.pages.setCurrentIndex(self.page)
        for n, k in enumerate(self.page_keys):
            k.set_state(active=n == self.page)
        self.show_direction(self.direction)
        self.show_metric(self.quantity)

    # ---- picking a location -----------------------------------------------------------------
    def pick(self, which: str):
        if self.map.pick == which:                 # the same button again cancels
            self.map.end_pick()
            return
        self.map.end_pick()
        self.result_box.hide()
        (self.panel_a if which == "a" else self.panel_b).pick_btn.setText("CANCEL PICKING")
        self.map.start_pick(which)

    def _pick_ended(self):
        self.result_box.show()
        for panel in (self.panel_a, self.panel_b):
            panel.pick_btn.setText("PICK ON MAP")

    def _picked(self, which: str, lat: float, lon: float):
        (self.panel_a if which == "a" else self.panel_b).move_to(lat, lon)
        self.refresh_map()
        self.check_stale()

    # ---- time shown -------------------------------------------------------------------------
    def _clock(self):
        return clock.choose(self.time_choice, self.result["cfg"]) if self.result else clock.UTC

    def _times_changed(self, *_):
        self.time_choice = self.times.currentData()
        self.settings.setValue("times", self.time_choice)
        self._apply_clock()

    def _apply_clock(self):
        c = self._clock()
        self.heat.set_clock(c)
        if self.result:
            self.ray.set_clock(c)
        self.map.hour_text = self._hour_text(c, self.map.hour)
        self.map.update()

    @staticmethod
    def _hour_text(c, hour) -> str:
        if hour is None or c.offset is None:
            return ""
        return f"{c.time(hour)} {c.place} time ({hour % 24:02d}:00 UTC)"

    # ---- pages ------------------------------------------------------------------------------
    def show_page(self, i: int):
        self.map.end_pick()
        previous, self.page = self.page, i
        panels = (self.panel_a, self.panel_b)
        if i != 3:
            self.ray.stop()
        if previous in (1, 2) and previous != i:                      # leaving a designer: keep its power setting
            panels[previous - 1].power.setValue(self.designers[previous - 1].inputs.power.value())
        b = self.panel_b
        if previous == 2 and i != 2 and b.same.isChecked() and self._b_differs():
            b.own_antenna = True                            # changed on B's page: B now has its own antenna
            b.same.setChecked(False)
        if i in (1, 2):
            panel = panels[i - 1]
            if i == 2 and previous != 2 and b.same.isChecked():
                self.designers[1].load(self.designers[0].snapshot())      # show what B is using
            self.designers[i - 1].inputs.power.setValue(panel.power.value())
            self.show_station(i - 1)
        self.pages.setCurrentIndex(i)
        for n, k in enumerate(self.page_keys):
            k.set_state(active=n == i)
        self.check_stale()
        if i in (0, 3) and previous in (1, 2) and self.antennas_changed():
            self.calculate()
        if i == 3:
            self.ray.replay()

    def _b_differs(self) -> bool:
        a, b = (d.snapshot() for d in self.designers)
        for x in (a, b):
            x["state"].pop("power")
        return (a["state"], a.get("drawing")) != (b["state"], b.get("drawing"))

    def antennas_changed(self) -> bool:
        """True when results are on screen but an antenna has been altered since."""
        if not self.result or (self.worker and self.worker.isRunning()):
            return False
        now, then = self.cfg(), self.result["cfg"]
        return any(now[s]["antenna"] != then[s]["antenna"] for s in ("a", "b"))

    def copy_antenna(self, source: int, target: int):
        panels = (self.panel_a, self.panel_b)
        src = self.designers[0] if panels[source].same.isChecked() else self.designers[source]
        self.designers[target].load(src.snapshot())
        panels[target].own_antenna = True
        self.check_stale()

    def _refresh_antennas(self):
        for panel in (self.panel_a, self.panel_b):
            panel.refresh()
        for i, (d, label) in enumerate(zip(self.designers, self.designer_labels)):
            name = (self.panel_a, self.panel_b)[i].name.text()
            note = d.problem() or ("The link will use the dimensions shown." if d.designed else
                                   "The link tunes this antenna when it calculates; press DESIGN to see it, "
                                   "and to apply a target gain or optimisation.")
            if i == 1 and self.panel_b.same.isChecked():
                note = "It is the same as station A's; change anything here and B gets its own."
            label.setText(f"Antenna for station {'AB'[i]} ({name}). {note} Go back to LINK to see the effect.")

    # ---- link file --------------------------------------------------------------------------
    def cfg(self) -> dict:
        return {"date": f"{self.year.value()}-{self.month.currentData():02d}", "mode": self.mode.currentData(),
                "path": self.path.currentData(),
                "bands": [b for b, c in self.band_checks.items() if c.isChecked()],
                "a": self.panel_a.to_dict(), "b": self.panel_b.to_dict()}

    def load_cfg(self, cfg: dict, base_dir: str):
        self.base_dir = base_dir
        year, month = map(int, cfg["date"].split("-"))
        self.year.setValue(year)
        select(self.month, month)
        select(self.mode, cfg.get("mode", "SSB").upper())
        select(self.path, cfg.get("path", "short"))
        if "bands" in cfg:
            for band, c in self.band_checks.items():
                c.setChecked(band in cfg["bands"])
        self.panel_a.from_dict(cfg["a"], base_dir)
        self.panel_b.from_dict(cfg["b"], base_dir)
        self.refresh_map()

    def open_link(self):
        path, _ = QFileDialog.getOpenFileName(self, "Open link", self.base_dir, "Link file (*.json)")
        if not path:
            return
        try:
            self.load_cfg(json.loads(Path(path).read_text(encoding="utf-8")), os.path.dirname(path))
            self.clear_result()
            self.status(f"Opened {os.path.basename(path)}")
        except Exception as e:
            QMessageBox.warning(self, "HFLinkSim", f"Could not open the link file: {e}")

    def save_link(self):
        path, _ = QFileDialog.getSaveFileName(self, "Save link", self.base_dir, "Link file (*.json)")
        if path:
            Path(path).write_text(json.dumps(self.cfg(), indent=2), encoding="utf-8")
            self.status(f"Saved {os.path.basename(path)}")

    def export_csv(self):
        if not self.result:
            QMessageBox.information(self, "HFLinkSim", "Press CALCULATE first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export results", "link.csv", "CSV (*.csv)")
        if not path:
            return
        a, b = self.result["names"]
        c = self._clock()
        local = (lambda h: {}) if c.offset is None else (lambda h: {f"local_time_{c.place}": c.time(h)})
        rows = [{"from": f, "to": to, **local(p.hour), **asdict(p)}
                for (f, to), pts in zip(((a, b), (b, a)), self.result["points"]) for p in pts]
        with open(path, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        self.status(f"Wrote {len(rows)} rows")

    # ---- actions ----------------------------------------------------------------------------
    def status(self, text: str, colour: str | None = None):
        self.led.set_state(text[:60], colour or self.t.main, True)

    def check_stale(self):
        """Say so when the inputs no longer match the results on screen."""
        self._refresh_antennas()
        busy = self.worker is not None and self.worker.isRunning()
        stale = self.result is not None and self.cfg() != self.result["cfg"]
        if stale != self.stale and not busy:
            self.stale = stale
            self.status("Inputs changed: press CALCULATE" if stale else "Done", self.t.amber if stale else None)

    def calculate(self):
        if self.worker and self.worker.isRunning():
            self.worker.requestInterruption()
            self.status("Stopping...", self.t.amber)
            return
        cfg = self.cfg()
        if not cfg["bands"]:
            QMessageBox.information(self, "HFLinkSim", "Tick at least one band.")
            return
        self.worker = Worker(cfg, self.base_dir, self)
        self.worker.progress.connect(lambda m: self.status(m, self.t.amber))
        self.worker.done.connect(self.show_result)
        self.worker.failed.connect(self._failed)
        self.worker.finished.connect(self._finished)
        self.run_btn.set_state(text="STOP", role="red", active=True)
        self.worker.start()

    def _finished(self):
        self.run_btn.set_state(text="CALCULATE", role="green", active=False)
        if self.led.text == "Stopping...":
            self.status("Stopped")

    def _failed(self, message: str):
        self.status("Failed", self.t.red)
        QMessageBox.warning(self, "HFLinkSim", message)

    def update_tindex(self):
        try:
            tindex.update()
            self.status("T index table updated")
        except Exception as e:
            QMessageBox.warning(self, "HFLinkSim", f"Could not download the T index table: {e}")

    def export_pdf(self):
        if not self.result:
            QMessageBox.information(self, "HFLinkSim", "Press CALCULATE first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save report", "link_report.pdf", "PDF (*.pdf)")
        if not path:
            return
        try:
            write_report(path, self.result, self.reference, self.conditions, self._clock())
            self.status(f"Wrote {os.path.basename(path)}")
        except Exception as e:
            QMessageBox.warning(self, "HFLinkSim", f"Could not write the report: {e}")

    # ---- comparison -------------------------------------------------------------------------
    def keep_reference(self):
        if not self.result:
            QMessageBox.information(self, "HFLinkSim", "Press CALCULATE first.")
            return
        self.reference = self.result
        self._apply_reference()
        self.status("Reference kept")

    def _apply_reference(self):
        if self.reference:
            required = link.MODES[self.reference["cfg"]["mode"]][1]
            self.heat.set_reference(self.reference["points"][self.direction], required)
        else:
            self.heat.set_reference([])
        self._reference_note()

    def _reference_note(self):
        if self.quantity != "change" or not (self.reference and self.result):
            self.detail.setText("Hover over a cell for details.")
            return
        diff = words.changes(self.reference["cfg"], self.result["cfg"])
        self.detail.setText("Changed from reference: " + ("; ".join(diff) if diff else "nothing yet"))
        self.detail.setToolTip("\n".join(diff))

    # ---- current conditions -----------------------------------------------------------------
    def enter_key(self) -> bool:
        key, ok = QInputDialog.getText(
            self, "Space Weather Services API key",
            "Register for a free key at https://sws-data.sws.bom.gov.au/register and paste it here:",
            QLineEdit.EchoMode.Password)
        if ok and key.strip():
            sws.save_key(key)
            self.status("API key saved")
            return True
        return False

    def check_conditions(self):
        if self.sws_worker and self.sws_worker.isRunning():
            return
        key = sws.load_key()
        if not key:
            if not self.enter_key():
                return
            key = sws.load_key()
        self.sws_worker = ConditionsWorker(key, self)
        self.sws_worker.done.connect(self.show_conditions)
        self.sws_worker.failed.connect(self._conditions_failed)
        self.notice.setText("Checking current conditions...")
        self.sws_worker.start()

    def _conditions_failed(self, message: str):
        self.conditions = None
        self.notice.setStyleSheet(f"color: {self.t.red};")
        self.notice.setText(message)
        self.notice.setToolTip(message)

    def show_conditions(self, c):
        self.conditions = c
        a, b = self.panel_a, self.panel_b
        route = path_points((a.lat.value(), a.lon.value()), (b.lat.value(), b.lon.value()),
                            self.path.currentData() == "long")
        advice = sws.advice(c.level, route)
        colour = (self.t.main, self.t.amber, self.t.red)[c.level]
        self.notice.setStyleSheet(f"color: {colour}; font-weight: bold;")
        self.notice.setText(f"{('✔', '▲', '⚠')[c.level]} {c.headline}, {c.fetched[11:]} UTC. {advice}")
        self.notice.setToolTip("\n".join(c.lines + [advice]))

    def show_result(self, result: dict):
        self.result = result
        self.stale = False
        a, b = result["names"]
        self.dir_keys[0].set_state(text=f"{a} → {b}")
        self.dir_keys[1].set_state(text=f"{b} → {a}")
        cfg = result["cfg"]
        kind = "predicted" if result["predicted"] else "observed"
        self.footer.setText(f"{cfg['date']}  ·  T index {result['t']} ({kind})  ·  {cfg['mode']}  ·  monthly "
                            "medians (ITU-R P.533), not the state of the band right now.")
        bands = cfg["bands"]
        self.table.setColumnCount(len(bands))
        self.table.setHorizontalHeaderLabels(bands)
        for side, ants in enumerate(result["antennas"]):
            for col, band in enumerate(bands):
                x = ants[band]
                for row, text in ((2 * side, f"{x.system_loss_db:.1f}"), (2 * side + 1, f"{min(x.swr, 999):.1f}")):
                    item = QTableWidgetItem(text)
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                    self.table.setItem(row, col, item)
        self.ray.show_result(result, self._clock())
        self.show_direction(self.direction)
        self._apply_clock()
        self.status("Done")

    def clear_result(self):
        self.result = self.reference = None
        self.ray.clear()
        self.heat.set_data([], 0)
        self.heat.set_reference([])
        self.table.setColumnCount(0)

    def show_station(self, i: int):
        for n, (key, panel) in enumerate(zip(self.station_keys, (self.panel_a, self.panel_b))):
            key.set_state(active=n == i)
            panel.setVisible(n == i)

    def show_direction(self, i: int):
        self.direction = i
        for n, k in enumerate(self.dir_keys):
            k.set_state(active=n == i)
        self.ray.set_direction(i)
        if self.result:
            self.heat.set_data(self.result["points"][i], link.MODES[self.result["cfg"]["mode"]][1])
        self._apply_reference()

    def show_metric(self, name: str):
        self.quantity = name
        for n, k in self.metric_keys.items():
            k.set_state(active=n == name)
        self.heat.set_metric(name)
        self._reference_note()

    def refresh_map(self, *_):
        if not hasattr(self, "map"):
            return
        a, b = self.panel_a, self.panel_b
        self.map.set_link((a.lat.value(), a.lon.value(), a.name.text()), (b.lat.value(), b.lon.value(), b.name.text()),
                          self.path.currentData() == "long", self.month.currentData(), self.map.hour)

    def _hover(self, point):
        self.detail.setText(self.heat.describe(point).replace("\n", "   ·   "))
        self.map.hour = point.hour
        self.map.hour_text = self._hour_text(self.heat.clock, point.hour)
        self.map.update()

    # ---- window -----------------------------------------------------------------------------
    def next_theme(self):
        if self.worker and self.worker.isRunning():
            return
        self.map.end_pick()
        self.ray.stop()
        band, hour = self.ray.band.currentData(), self.ray.hour
        cfg, result = self.cfg(), self.result
        designs = [(d.result, d._designed) for d in self.designers]
        names = [t.name for t in THEMES]
        self.theme_name = names[(names.index(self.theme_name) + 1) % len(names)]
        self.build_ui()
        self.load_cfg(cfg, self.base_dir)
        for d, (res, done) in zip(self.designers, designs):
            d._designed = done
            if res is not None:                       # loading clears the plots: put them back
                d.result = res
                d.show_result(res)
                d.inputs.set_progress(1.0, "Done.")
        if result:
            self.show_result(result)
            self.ray.band.setCurrentIndex(max(0, self.ray.band.findData(band)))
            self.ray.set_hour(hour)
        if self.conditions:
            self.show_conditions(self.conditions)

    def toggle_max(self):
        self.showNormal() if self.isMaximized() else self.showMaximized()

    def closeEvent(self, e):
        for d in self.designers:
            d.shutdown()
        if self.worker and self.worker.isRunning():
            self.worker.requestInterruption()
            self.worker.wait(10_000)
        if self.sws_worker and self.sws_worker.isRunning():
            self.sws_worker.wait(20_000)
        super().closeEvent(e)
