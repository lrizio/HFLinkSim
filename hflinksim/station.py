"""One end of a link: location, antenna system, power and noise environment."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path

import numpy as np

from . import antenna  # puts AntennaCalc on sys.path

from antennacalc import common, engine, mom  # noqa: E402
from antennacalc.design import REGISTRY, Requirements  # noqa: E402

NOISE = ("CITY", "RESIDENTIAL", "RURAL", "QUIETRURAL", "QUIET", "NOISY")
FEED_KEYS = ("coax_key", "coax_len", "ratio", "tuner", "tuner_q", "feeder_key", "feeder_len",
             "balun_loss_db", "balun_type", "zref")


@dataclass
class BandAntenna:
    """What the antenna system does at one frequency."""
    f_mhz: float
    table: np.ndarray        # antenna gain dBi[az, el]; block 0 = the antenna's reference direction
    efficiency: float        # fraction of the power into the antenna that is radiated
    feed_loss_db: float      # feeder + balun + coax + tuner
    mismatch_db: float       # reflected at the radio when no tuner can take it
    swr: float               # at the radio, before any tuner

    @property
    def system_loss_db(self) -> float:
        return self.feed_loss_db + self.mismatch_db


class AntennaSystem:
    def __init__(self, type: str = "dipole", design_mhz: float = 14.15, height: float | None = None,
                 params: dict | None = None, ground: str = "Average s=0.005, er=13",
                 scales: dict | None = None, **feed):
        if type not in REGISTRY:
            raise ValueError(f"unknown antenna type '{type}'; known: {', '.join(sorted(REGISTRY))}")
        unknown = set(feed) - set(FEED_KEYS) - {"radius", "sigma", "spw", "lmatch", "auto_tune", "hollow_wall_mm",
                                               "choke_ohm"}
        if unknown:
            raise ValueError(f"unknown antenna setting(s): {', '.join(sorted(unknown))}")
        self.spec = spec = REGISTRY[type]
        kw = dict(ratio=spec.feed_ratio, coax_key=spec.feed_coax, coax_len=spec.feed_len)
        kw.update(feed)
        g = common.GROUND_BY_LABEL[ground]
        self.req = Requirements(f_mhz=design_mhz, f_lo=design_mhz, f_hi=design_mhz,
                                height=spec.height_default if height is None else height,
                                ground=mom.Ground(g.kind, g.sigma, g.eps_r), **kw)
        self.ex = dict(params or {})
        self._scales = dict(scales) if scales is not None else None
        self._cache: dict = {}

    @classmethod
    def from_antcalc(cls, path) -> "AntennaSystem":
        """The same antenna and feed system as a design saved by AntennaCalc (.antcalc)."""
        return cls.from_design(json.loads(Path(path).read_text(encoding="utf-8")))

    @classmethod
    def from_design(cls, data: dict) -> "AntennaSystem":
        """From AntennaCalc's saved form: {"state": its inputs, "scales": ..., "drawing": ...}."""
        s = data["state"]
        spec = REGISTRY[s["type"]]
        params = {}
        choices = {p.key: dict(p.choices) for p in spec.params if p.kind == "choice"}
        for k, v in s.get("params", {}).items():
            params[k] = choices[k].get(v, v) if k in choices else v
        if data.get("drawing") and s["type"] == "custom":
            params["drawing"] = data["drawing"]
        material = next((m for m in common.MATERIALS.values() if m[0] == s.get("mat")), None)
        diam = common.DIAM_BY_LABEL.get(s.get("diam"), s.get("diam_custom", 2.0))
        feed = dict(radius=diam / 2000.0, ratio=common.TRANSFORMERS[s["ratio"]][1],
                    coax_key=common.COAX_LABELS[s["coax"]][1], coax_len=s["coax_len"],
                    zref=s["zref"], lmatch=s["lmatch"], spw=(12, 20, 30)[s["quality"]],
                    feeder_key=s["feeder"], feeder_len=s["feeder_len"], balun_loss_db=s["balun_loss"],
                    tuner=s["tuner"], tuner_q=s["tuner_q"], balun_type=s["balun_type"])
        feed["auto_tune"] = s.get("autotune", True)
        if s.get("hollow_on"):
            feed["hollow_wall_mm"] = s.get("wall", 1.0)
        if "choke" in s:
            feed["choke_ohm"] = s["choke"]
        if material:
            feed["sigma"] = material[1]
        return cls(s["type"], s["f0"], s["height"], params, s["ground"], data.get("scales") or None, **feed)

    @cached_property
    def design(self):
        if self._scales is None:
            self._scales = engine.tune(self.spec, self.req, self.ex, {}) if self.req.auto_tune else {}
        d = self.spec.builder(self.req, self.ex, self._scales)
        if d.structure is None or d.imp_override is not None:
            raise ValueError(f"'{self.spec.key}' has no wire model; HFLinkSim cannot use it yet")
        return d

    def _solve(self, f_mhz: float):
        model = mom.Model(self.design.structure, engine.seg_len_for(self.req, self.design, f_mhz))
        z, sol = engine.terminal_z(self.design, model, f_mhz)
        return model, z, sol

    @cached_property
    def _feed_chain(self):
        z0 = self._solve(self.req.f_mhz)[1] if self.req.lmatch else None
        return engine.make_feed(self.design, self.req, z0)

    def at(self, f_mhz: float) -> BandAntenna:
        """Same physical antenna (tuned once, at design_mhz) evaluated at another frequency."""
        if f_mhz not in self._cache:
            _, z, sol = self._solve(f_mhz)
            pat = engine.compute_pattern(self.design, sol, self.req, fine=False)
            res = type("R", (), dict(design=self.design, sol0=sol))
            out = self._feed_chain.apply(z, f_mhz)
            swr = common.swr_from_z(out["zrig"], self.req.zref)
            gamma2 = ((swr - 1) / (swr + 1)) ** 2
            mismatch = 0.0 if out["tuner_ok"] else -10 * math.log10(max(1 - gamma2, 1e-6))
            self._cache[f_mhz] = BandAntenna(f_mhz, antenna.gain_table(res), max(pat.efficiency, 1e-4),
                                             out["total_loss_db"], mismatch, swr)
        return self._cache[f_mhz]

    @cached_property
    def boresight(self) -> float:
        """Model direction of the main lobe at 20 degrees elevation, on the design frequency."""
        return float(np.argmax(np.round(self.at(self.req.f_mhz).table[:, 20], 3)))


@dataclass
class Station:
    name: str
    lat: float
    lon: float
    antenna: AntennaSystem
    power_w: float = 100.0
    noise: str = "RURAL"            # man-made noise at this site, used when it receives
    noise_figure_db: float = 10.0   # receiver noise figure
    bearing: float | None = None    # compass heading of the antenna's main lobe; None = at the other station
    extra: dict = field(default_factory=dict)

    def __post_init__(self):
        if not (-90 <= self.lat <= 90 and -180 <= self.lon <= 180):
            raise ValueError(f"{self.name}: latitude/longitude out of range ({self.lat}, {self.lon})")
        self.noise = self.noise.upper()
        if self.noise not in NOISE:
            raise ValueError(f"{self.name}: noise must be one of {', '.join(NOISE)}")
        if self.power_w <= 0:
            raise ValueError(f"{self.name}: power must be above zero")

    @property
    def position(self):
        return (self.lat, self.lon)
