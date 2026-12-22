"""Solve an AntennaCalc antenna and export its pattern as a VOACAP Type 13 file.

File convention (as read by ITURHFProp):
  * azimuth block i = i degrees clockwise from the antenna's reference direction;
    TXBearing / RXBearing in the input file is the compass heading of block 0
  * 91 gains per block, elevation 0..90 degrees above the horizon
  * gains are absolute dBi (the Type 13 reader ignores the max-gain header)
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

ANTENNACALC = Path(__file__).resolve().parents[2] / "AntennaCalc"
sys.path.insert(0, str(ANTENNACALC))

from antennacalc import engine, models  # noqa: E402,F401  (models registers the antennas)
from antennacalc.design import REGISTRY, Requirements  # noqa: E402

FLOOR_DB = -99.999


def solve_antenna(key: str, f_mhz: float, height: float = 10.0, params: dict | None = None):
    """Tune and solve a wire antenna over AntennaCalc's default real ground."""
    spec = REGISTRY[key]
    req = Requirements(f_mhz=f_mhz, f_lo=f_mhz, f_hi=f_mhz, height=height)
    ex = dict(params or {})
    scales = engine.tune(spec, req, ex, {})
    res = engine.evaluate(spec, req, ex, scales, do_sweep=False, do_bands=False)
    if res.sol0 is None:
        raise ValueError(f"'{key}' has no wire model; pattern export is not supported for it yet")
    return res


def gain_table(res, boresight_deg: float = 0.0) -> np.ndarray:
    """dBi[azimuth 0..359, elevation 0..90]. `boresight_deg` is the direction in the AntennaCalc
    model (compass convention, +y = 0, +x = 90) that becomes azimuth block 0. Antenna gain only:
    feed line, balun and tuner losses are not included."""
    ground_on = res.design.structure.ground.kind != "free"
    fn, _ = engine._gain_fn_factory(res.design, res.sol0, res.sol0.pin, ground_on)
    az = np.arange(360.0)
    el = np.arange(91.0)
    A, E = np.meshgrid(az, el, indexing="ij")
    g = fn(np.radians(90.0 - E), np.radians(90.0 - (boresight_deg + A)))["total"]
    with np.errstate(divide="ignore"):
        db = 10 * np.log10(g)
    return np.maximum(db, FLOOR_DB)


def write_type13(path: Path, title: str, table: np.ndarray, f_mhz: float, offset_db: float = 0.0) -> None:
    """Write a 360 x 91 table. `offset_db` is added to every value (e.g. minus the feed-system loss)."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    out = [title[:70],
           "    4     4 parameters",
           "  0.000  [ 1] Max Gain dBi..:",
           "    13   [ 2] Antenna Type..: 360 x 91 gain values follow",
           "    0.0  [ 3] Efficiency",
           f" {f_mhz:7.3f} [ 4] Frequency"]
    vals = np.maximum(table + offset_db, FLOOR_DB)
    for i in range(360):
        for start in range(0, 91, 10):
            head = f"{i:5d}    " if start == 0 else " " * 9
            out.append(head + "".join(f"{v:7.3f}" for v in vals[i, start:start + 10]))
    Path(path).write_text("\n".join(out) + "\n", encoding="ascii")
