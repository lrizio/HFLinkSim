"""Band-by-band, hour-by-hour prediction of one direction of a link."""
from __future__ import annotations

import math
import tempfile
from dataclasses import dataclass
from pathlib import Path

from . import antenna, engine, tindex
from .station import AntennaSystem, Station

BANDS = {"160m": 1.85, "80m": 3.6, "60m": 5.36, "40m": 7.1, "30m": 10.12, "20m": 14.15,
         "17m": 18.12, "15m": 21.2, "12m": 24.94, "10m": 28.5}
# mode: (bandwidth Hz, signal-to-noise needed in that bandwidth, dB)
MODES = {"SSB": (2400.0, 4.0), "CW": (500.0, -3.0), "FT8": (2500.0, -21.0)}
EARTH_KM = 6371.0


@dataclass
class Point:
    band: str
    f_mhz: float
    hour: int              # UTC, 1..24
    muf: float             # basic MUF, MHz
    signal_dbm: float      # at the receiver input
    snr_db: float
    reliability: float     # % of days in the month the required SNR is reached
    mode: str              # dominant propagation mode, "-" if none
    elevation: float | None
    height: float | None = None      # virtual reflection height of the dominant mode, km


def bearing(here: tuple, there: tuple, long_path: bool = False) -> float:
    """Great-circle initial bearing in degrees."""
    la1, lo1, la2, lo2 = map(math.radians, (*here, *there))
    y = math.sin(lo2 - lo1) * math.cos(la2)
    x = math.cos(la1) * math.sin(la2) - math.sin(la1) * math.cos(la2) * math.cos(lo2 - lo1)
    b = math.degrees(math.atan2(y, x))
    return (b + (180 if long_path else 0)) % 360


def reliability(snr: float, required: float, upper_decile: float, lower_decile: float) -> float:
    """Basic circuit reliability, ITU-R P.842 (same formula as P533's CircuitReliability)."""
    if snr >= required:
        return min(130.0 - 80.0 / (1.0 + (snr - required) / lower_decile), 100.0)
    return max(80.0 / (1.0 + (required - snr) / upper_decile) - 30.0, 0.0)


def noise_penalty_db(famt_db: float, gain: float, noise_figure_db: float) -> float:
    """SNR lost to the receiver's own noise and to losses ahead of it.

    P.533 assumes external noise is the only noise. With `gain` = antenna efficiency x feed-line
    transmission, external noise reaches the receiver as fa*gain, the losses add (1 - gain) and the
    receiver adds (fr - 1), all in units of kT0b."""
    fa, fr = 10 ** (famt_db / 10), 10 ** (noise_figure_db / 10)
    return 10 * math.log10(1 + (fr - gain) / (fa * gain))


def _col(row: dict, start: str):
    for k, v in row.items():
        if k.startswith(start):
            return v
    return None


def build_stations(cfg: dict, base_dir=".") -> tuple[Station, Station]:
    """Stations "a" and "b" of a link file. Station b may say "antenna": "same";
    .antcalc paths are relative to `base_dir`."""
    stations = []
    for key in ("a", "b"):
        s = dict(cfg[key])
        ant = s.pop("antenna")
        if ant == "same":
            if not stations:
                raise ValueError('station "a" cannot use "same"')
            system = stations[0].antenna
        elif "design" in ant:
            system = AntennaSystem.from_design(ant["design"])
        elif "antcalc" in ant:
            system = AntennaSystem.from_antcalc(Path(base_dir) / ant["antcalc"])
        else:
            system = AntennaSystem(**ant)
        stations.append(Station(antenna=system, **s))
    return stations[0], stations[1]


def predict(tx: Station, rx: Station, year: int, month: int, bands=None, mode: str = "SSB",
            long_path: bool = False, hours=range(1, 25), workdir: Path | None = None,
            t_index: int | None = None) -> list[Point]:
    """Transmit at `tx`, receive at `rx`."""
    bw, req_snr = MODES[mode.upper()]
    if t_index is None:
        t_index = tindex.lookup(year, month)[0]
    ssn = min(max(t_index, 1), 311)          # P.533 accepts 1..311
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(workdir or tmp).resolve()
        points = []
        for band in (bands or [b for b in BANDS if b != "160m"]):
            f = BANDS[band]
            t, r = tx.antenna.at(f), rx.antenna.at(f)
            tfile, rfile = work / f"{band}_tx.13", work / f"{band}_rx.13"
            # Transmit: every loss reduces the radiated signal.
            antenna.write_type13(tfile, f"TX {tx.name} {band}", t.table, f, -t.system_loss_db)
            # Receive: directivity here; efficiency and feed losses go into noise_penalty_db.
            antenna.write_type13(rfile, f"RX {rx.name} {band}", r.table, f, -10 * math.log10(r.efficiency))
            gain = r.efficiency * 10 ** (-r.system_loss_db / 10)
            rows = engine.run(
                work / band, tx.position, rx.position, [f], hours, year, month, ssn,
                tx_ant=tfile, rx_ant=rfile, power_w=tx.power_w, bw_hz=bw, snr_req_db=req_snr,
                noise=rx.noise, long_path=long_path,
                tx_bearing=_heading(tx, rx, long_path), rx_bearing=_heading(rx, tx, long_path))
            for row in rows:
                snr = _col(row, "SNR") - noise_penalty_db(_col(row, "FamT"), gain, rx.noise_figure_db)
                ele = _col(row, "Dominant mode - Elevation")
                points.append(Point(
                    band, f, int(row["Hour"]), _col(row, "BMUF"),
                    _col(row, "Pr") + 30 + 10 * math.log10(gain), snr,
                    reliability(snr, req_snr, _col(row, "DuSN"), _col(row, "DlSN")),
                    str(_col(row, "Dominant mode") or "-").replace("NONE", "-"), ele,
                    _col(row, "Dominant mode - Virtual height") or None))
    return points


def _heading(station: Station, other: Station, long_path: bool) -> float:
    """Value for TXBearing / RXBearing: the compass heading of pattern block 0."""
    ant = station.antenna
    main_lobe = station.bearing
    if main_lobe is None:
        main_lobe = bearing(station.position, other.position, long_path)
    # +0.01: the reader truncates to whole degrees
    return round(main_lobe - ant.boresight) % 360 + 0.01
