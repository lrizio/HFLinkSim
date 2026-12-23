"""Input panel for one end of the link. The antenna itself lives in that station's Designer page.
to_dict()/from_dict() use the link-file format."""
from __future__ import annotations

import json
import os
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QFormLayout, QLabel, QLineEdit,
                               QMessageBox, QPushButton)

from ..describe import distance_km
from ..station import NOISE
from .theme import px
from .widgets import Fieldset


def dspin(lo, hi, value, step=1.0, decimals=2, suffix=""):
    w = QDoubleSpinBox()
    w.setRange(lo, hi)
    w.setDecimals(decimals)
    w.setSingleStep(step)
    w.setSuffix(suffix)
    w.setValue(value)
    return w


def combo(items, current=None):
    w = QComboBox()
    for label, data in items:
        w.addItem(label, data)
    if current is not None:
        select(w, current)
    w.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    w.setMinimumContentsLength(14)
    return w


def select(w: QComboBox, data) -> None:
    for i in range(w.count()):
        if w.itemData(i) == data:
            w.setCurrentIndex(i)
            return
    raise ValueError(f"'{data}' is not one of the choices")


class StationPanel(Fieldset):
    changed = Signal()
    design_requested = Signal()
    pick_requested = Signal()

    def __init__(self, theme, title: str, dot: str, designer, share_from=None):
        super().__init__(theme, title, dot)
        self.designer = designer
        self.share_from = share_from            # the other station's designer, if this one may share it
        self.own_antenna = share_from is None   # False until this station has had an antenna of its own
        self._extra_station: dict = {}
        form = self.form = QFormLayout(self)
        form.setContentsMargins(*self.margins(12))
        form.setSpacing(px(5))
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        self.name = QLineEdit()
        self.lat = dspin(-90, 90, 0, 0.1, 4, " °")
        self.lon = dspin(-180, 180, 0, 0.1, 4, " °")
        self.power = dspin(0.1, 10000, 100, 10, 1, " W")
        self.noise = combo([(n.title(), n) for n in NOISE], "RURAL")
        self.heading = dspin(-1, 359, -1, 5, 0, " °")
        self.heading.setSpecialValueText("At the other station")
        self.heading.setToolTip("Compass heading of the antenna's main lobe")
        for label, w in (("Name", self.name), ("Latitude (+ north)", self.lat), ("Longitude (+ east)", self.lon),
                         ("Transmit power", self.power), ("Local noise", self.noise), ("Antenna heading", self.heading)):
            form.addRow(label, w)
            if w is self.lon:
                self.pick_btn = QPushButton("PICK ON MAP")
                self.pick_btn.setToolTip("Place this station by clicking on the map")
                self.pick_btn.clicked.connect(self.pick_requested)
                form.addRow(self.pick_btn)

        self.same = QCheckBox("Same antenna system as station A")
        self.same.setVisible(share_from is not None)
        self.same.toggled.connect(self._shared_changed)
        form.addRow(self.same)
        self.summary = QLabel("")
        self.summary.setObjectName("note")
        self.summary.setWordWrap(True)
        form.addRow(self.summary)
        self.design_btn = QPushButton("DESIGN ANTENNA")
        self.design_btn.clicked.connect(self.design_requested)
        form.addRow(self.design_btn)
        self.load_btn = QPushButton("LOAD .ANTCALC")
        self.load_btn.clicked.connect(self._pick_antcalc)
        form.addRow(self.load_btn)

        self.name.editingFinished.connect(self.changed)
        for w in (self.lat, self.lon):
            w.valueChanged.connect(lambda _: self.changed.emit())
        self.refresh()

    def move_to(self, lat: float, lon: float):
        """A position picked on the map. A move of more than 50 km also replaces the name."""
        old = (self.lat.value(), self.lon.value())
        if distance_km(dict(a=dict(lat=old[0], lon=old[1]), b=dict(lat=lat, lon=lon))) > 50:
            self.name.setText(f"{abs(lat):.1f}{'S' if lat < 0 else 'N'} {abs(lon):.1f}{'W' if lon < 0 else 'E'}")
        self.lat.setValue(lat)
        self.lon.setValue(lon)
        self.changed.emit()

    def refresh(self):
        """Bring the antenna description up to date with the designer."""
        shared = self.same.isChecked()
        d = self.share_from if shared else self.designer
        problem = d.problem()
        text = f"Antenna: {d.antenna_summary()}" + (f"\n{problem}" if problem else "")
        if text != self.summary.text():
            self.summary.setText(text)

    def _shared_changed(self, shared: bool):
        if not shared and not self.own_antenna:          # start from station A's antenna
            self.designer.load(self.share_from.snapshot())
            self.own_antenna = True
        self.refresh()

    def _pick_antcalc(self):
        path, _ = QFileDialog.getOpenFileName(self, "AntennaCalc design", "",
                                              "AntennaCalc design (*.antcalc *.json)")
        if not path:
            return
        try:
            self.load_antcalc(path)
        except Exception as e:
            QMessageBox.warning(self, "HFLinkSim", f"Could not open the design: {e}")

    def load_antcalc(self, path):
        self.designer.load(json.loads(Path(path).read_text(encoding="utf-8")))
        self.own_antenna = True
        self.same.setChecked(False)          # station B: a loaded design is its own antenna
        self.refresh()

    # ---- link-file format -------------------------------------------------------------------
    def to_dict(self) -> dict:
        d = dict(self._extra_station)
        d.update(name=self.name.text().strip() or "Station", lat=round(self.lat.value(), 4),
                 lon=round(self.lon.value(), 4), power_w=self.power.value(), noise=self.noise.currentData())
        if self.heading.value() >= 0:
            d["bearing"] = self.heading.value()
        d["antenna"] = "same" if self.same.isChecked() else {"design": self.designer.snapshot()}
        return d

    def from_dict(self, d: dict, base_dir: Path | str = "."):
        d = dict(d)
        ant = d.pop("antenna")
        self.name.setText(d.pop("name"))
        self.lat.setValue(d.pop("lat"))
        self.lon.setValue(d.pop("lon"))
        self.power.setValue(d.pop("power_w", 100))
        select(self.noise, d.pop("noise", "RURAL").upper())
        heading = d.pop("bearing", None)
        self.heading.setValue(-1 if heading is None else heading)
        self._extra_station = d
        if ant == "same":
            self.own_antenna = False
        elif "design" in ant:
            self.designer.load(ant["design"])
            self.own_antenna = True
        elif "antcalc" in ant:
            self.load_antcalc(os.path.join(base_dir, ant["antcalc"]))
        else:
            self.designer.load_settings(ant)
            self.own_antenna = True
        self.same.setChecked(ant == "same")
        self.refresh()
        self.changed.emit()
