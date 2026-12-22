"""AntennaCalc's whole window embedded as a page: one per station. What it shows is that station's antenna,
in the same {"state", "scales", "drawing"} form as an .antcalc file. AntennaCalc itself is not modified."""
from __future__ import annotations

import json

from PySide6.QtCore import QObject, QSettings, Qt, Signal
from PySide6.QtWidgets import QMainWindow, QMenuBar

from ..station import REGISTRY, common      # also puts AntennaCalc on sys.path

from antennacalc.ui import main_window as antcalc  # noqa: E402

# inputs that change the feed or the display only, so designed dimensions stay valid when they change
NOT_GEOMETRY = ("power", "wide", "wide_lo", "wide_hi", "coax", "coax_len", "tuner", "tuner_q", "zref")


class _NoUpdateCheck(QObject):
    """HFLinkSim does not look for AntennaCalc releases."""
    found = Signal(str, str)

    def __init__(self, version, parent=None):
        super().__init__(parent)

    def start(self):
        pass


class Designer(antcalc.MainWindow):
    def __init__(self):
        real, antcalc.UpdateChecker = antcalc.UpdateChecker, _NoUpdateCheck
        try:
            super().__init__()
        finally:
            antcalc.UpdateChecker = real
        self.settings = QSettings("HamProjects", "HFLinkSimDesigner")    # never write AntennaCalc's own
        self.setWindowFlags(Qt.WindowType.Widget)
        self.setMinimumSize(0, 0)
        self.setContentsMargins(0, 0, 0, 0)
        self.titlebar.hide()
        self._designed = None                  # (inputs key, scales) of the dimensions last designed or loaded
        bar = self.menuWidget().findChild(QMenuBar)
        for menu_action in bar.actions():
            for a in menu_action.menu().actions():
                if a.text() == "Quit":
                    menu_action.menu().removeAction(a)
                elif not a.shortcut().isEmpty():     # two designers: a shortcut belongs to the one in focus
                    a.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
                    self.addAction(a)

    # ---- behave as a page, not a window --------------------------------------------------------
    def mouseMoveEvent(self, ev):
        QMainWindow.mouseMoveEvent(self, ev)

    def mousePressEvent(self, ev):
        QMainWindow.mousePressEvent(self, ev)

    def changeEvent(self, ev):
        QMainWindow.changeEvent(self, ev)

    def _apply_theme(self, name):
        t = antcalc.theme.set_current(name)
        self.setStyleSheet(antcalc.theme.stylesheet(t))      # this page only, not the whole application
        self.inputs._fit_width()
        if self.result is not None:
            self.show_result(self.result)
        else:
            self.show_welcome()
        for w in (self.az_plot, self.el_plot, self.swr_plot, self.z_plot, self.geo, self.surface, self.editor.canvas):
            w.update()

    def shutdown(self):
        if self.worker:
            self.worker.cancel()
            self.worker.wait(10_000)

    # ---- the antenna ---------------------------------------------------------------------------
    def _key(self) -> str:
        state = {k: v for k, v in self.inputs.state().items() if k not in NOT_GEOMETRY}
        drawing = self.editor.drawing.to_dict() if state["type"] == "custom" else None
        return json.dumps([state, drawing], sort_keys=True, default=str)

    def _done(self, res, ex):
        super()._done(res, ex)
        self._designed = (self._key(), dict(res.scales))

    @property
    def designed(self) -> bool:
        """True when the dimensions on screen are the ones the link will use."""
        return self._designed is not None and self._designed[0] == self._key()

    def snapshot(self) -> dict:
        state = self.inputs.state()
        data = {"state": state, "scales": self._designed[1] if self.designed else {}}
        if state["type"] == "custom":
            data["drawing"] = self.editor.drawing.to_dict()
        return data

    def load(self, data: dict) -> None:
        state = data["state"]
        if state.get("type") not in REGISTRY:
            raise ValueError(f"unknown antenna type '{state.get('type')}'")
        self.inputs.set_state(state)
        if data.get("drawing"):
            self.editor.set_drawing(data["drawing"])
        self.result = None
        self.show_welcome()
        self._designed = (self._key(), dict(data["scales"])) if data.get("scales") else None
        self.inputs.set_progress(0, "Press DESIGN to see the results for this antenna.")

    def load_settings(self, a: dict) -> None:
        """The short antenna settings of a link file (type, design_mhz, height...)."""
        ip = self.inputs
        spec = REGISTRY[a.get("type", "dipole")]
        ip.select("dipole" if spec.key != "dipole" else "gp")       # force the type's defaults to be applied
        ip.select(spec.key)
        mhz = a.get("design_mhz", 14.15)
        band = next((b for b in common.BANDS if b[3] > 0 and b[1] <= mhz <= b[2]), None)
        if band:
            ip.band.setCurrentText(band[0])
        ip.f0.setValue(mhz)
        if not band:
            ip.flo.setValue(mhz * 0.98)
            ip.fhi.setValue(mhz * 1.02)
        state = ip.state()
        state["height"] = a.get("height") or spec.height_default
        for key, name in (("ground", "ground"), ("coax_len", "coax_len"), ("tuner", "tuner"), ("tuner_q", "tuner_q"),
                          ("feeder_key", "feeder"), ("feeder_len", "feeder_len"), ("balun_loss_db", "balun_loss"),
                          ("balun_type", "balun_type"), ("zref", "zref"), ("lmatch", "lmatch")):
            if key in a:
                state[name] = a[key]
        if "coax_key" in a:
            state["coax"] = [k for _, k in common.COAX_LABELS].index(a["coax_key"])
        if "ratio" in a:
            values = [v for _, v in common.TRANSFORMERS]
            state["ratio"] = min(range(len(values)), key=lambda i: abs(values[i] - a["ratio"]))
        if "spw" in a:
            state["quality"] = (12, 20, 30).index(a["spw"])
        if "radius" in a:
            state.update(diam="Custom diameter...", diam_custom=a["radius"] * 2000)
        choices = {p.key: {v: label for label, v in p.choices} for p in spec.params if p.kind == "choice"}
        for key, value in a.get("params", {}).items():
            value = tuple(value) if isinstance(value, list) else value
            state["params"][key] = choices[key].get(value, value) if key in choices else value
        self.load({"state": state, "scales": a.get("scales")})

    def problem(self) -> str:
        """Why the link cannot use the chosen antenna, or ''."""
        spec = self.inputs.spec
        if spec.analytic or spec.key == "magloop":
            return f"{spec.name} has no wire model, so the link cannot use it yet"
        return ""

    def antenna_summary(self) -> str:
        s, spec = self.inputs.state(), self.inputs.spec
        coax = common.COAX_LABELS[s["coax"]][1]
        parts = [spec.name, f"cut for {s['f0']:g} MHz", f"{s['height']:g} m high",
                 "no coax" if coax == "none" else f"{s['coax_len']:g} m {common.COAX[coax][0].split(' (')[0]}"]
        if s["tuner"] != "none":
            parts.append("tuner")
        return ", ".join(parts)
