"""Run ITURHFProp (ITU-R P.533) for one point-to-point path and parse its report."""
from __future__ import annotations

import math
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXE = ROOT / "engine" / "ITURHFProp.exe"
DATA = ROOT / "third_party" / "ITU-R-HF" / "ITURHFProp" / "Data"

REPORT = "RPT_D | RPT_BMUF | RPT_OPMUF | RPT_E | RPT_PR | RPT_NOISETOTAL | RPT_SNR | RPT_SNRD | RPT_BCR | RPT_DOMMODE"


def run(workdir: Path, tx: tuple, rx: tuple, freqs, hours, year: int, month: int, ssn: int,
        tx_ant="ISOTROPIC", rx_ant="ISOTROPIC", tx_bearing: float | None = None,
        rx_bearing: float | None = None, power_w: float = 100.0, bw_hz: float = 2400.0,
        snr_req_db: float = 10.0, noise: str = "RURAL", long_path: bool = False) -> list[dict]:
    """tx / rx are (lat, lng) in decimal degrees. hours are UTC, 1..24.
    With no bearings given, both antennas' reference directions point at the other station."""
    workdir = Path(workdir).resolve()
    workdir.mkdir(parents=True, exist_ok=True)
    manual = tx_bearing is not None or rx_bearing is not None
    q = lambda s: f'"{s}"'
    lines = [
        'PathName "HFLinkSim"', 'PathTXName "TX"', 'PathRXName "RX"',
        f"Path.L_tx.lat {tx[0]}", f"Path.L_tx.lng {tx[1]}",
        f"Path.L_rx.lat {rx[0]}", f"Path.L_rx.lng {rx[1]}",
        f"TXAntFilePath {q(tx_ant)}", f"RXAntFilePath {q(rx_ant)}", "TXGOS 0.0", "RXGOS 0.0",
        f"AntennaOrientation {q('MANUAL' if manual else 'TX2RX')}",
        f"Path.year {year}", f"Path.month {month}",
        "Path.hour " + ",".join(str(h) for h in hours),
        f"Path.SSN {ssn}",
        "Path.frequency " + ",".join(f"{f:.3f}" for f in freqs),
        f"Path.txpower {10 * math.log10(power_w / 1000.0):.3f}",
        f"Path.BW {bw_hz}", f"Path.SNRr {snr_req_db}", "Path.SNRXXp 90",
        f"Path.ManMadeNoise {q(noise)}", 'Path.Modulation "ANALOG"', f'Path.SorL "{"LONGPATH" if long_path else "SHORTPATH"}"',
        f"RptFileFormat {q(REPORT)}",
    ]
    if manual:
        lines += [f"TXBearing {tx_bearing or 0.0}", f"RXBearing {rx_bearing or 0.0}"]
    for corner in ("LL", "LR", "UL", "UR"):
        lines += [f"{corner}.lat {rx[0]}", f"{corner}.lng {rx[1]}"]
    lines += ["latinc 1.0", "lnginc 1.0", f"DataFilePath {q(DATA.as_posix() + '/')}"]
    inp, out = workdir / "link.in", workdir / "link.out"
    inp.write_text("\n".join(lines) + "\n", encoding="ascii")
    out.unlink(missing_ok=True)
    p = subprocess.run([str(EXE), "-s", str(inp), str(out)], capture_output=True, text=True, timeout=300,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))   # no console flash from the GUI
    if p.returncode != 0 or not out.exists():
        raise RuntimeError(f"ITURHFProp failed (exit {p.returncode}): {p.stdout}{p.stderr}")
    return parse(out.read_text(encoding="latin-1"))


def parse(text: str) -> list[dict]:
    """Rows of the CSV block as dicts keyed by the report's column descriptions."""
    names = [m.group(1).strip() for m in re.finditer(r"^Column \d+: (.*)$", text, re.M)]
    body = text.split("Calculated Parameters ****", 1)[1].split("End Calculated Parameters", 1)[0]
    rows = []
    for line in body.splitlines():
        cells = [c.strip() for c in line.split(",")]
        if len(cells) < 4 or not cells[0].isdigit():
            continue
        row = {}
        for name, cell in zip(names, cells):
            try:
                row[name] = float(cell)
            except ValueError:
                row[name] = cell
        rows.append(row)
    return rows
