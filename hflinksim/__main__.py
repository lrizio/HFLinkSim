"""Command line:  py -3.14 -m hflinksim examples/melbourne_perth.json [--csv out.csv]"""
from __future__ import annotations

import argparse
import csv
import json
from dataclasses import asdict
from pathlib import Path

from . import link, tindex
from .station import Station


def load(path) -> tuple[Station, Station, dict]:
    """Read a link file. Station b may say "antenna": "same"."""
    path = Path(path)
    cfg = json.loads(path.read_text(encoding="utf-8"))
    return (*link.build_stations(cfg, path.parent), cfg)


def grid(points, value, fmt) -> str:
    bands = list(dict.fromkeys(p.band for p in points))
    table = {(p.hour, p.band): value(p) for p in points}
    out = ["UTC " + "".join(f"{b:>6}" for b in bands)]
    for h in sorted({p.hour for p in points}):
        out.append(f"{h:3d} " + "".join(f"{fmt(table[(h, b)]):>6}" for b in bands))
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hflinksim", description="Predict an HF link in both directions.")
    ap.add_argument("linkfile", help="JSON file describing the two stations")
    ap.add_argument("--csv", help="write every band/hour result to this file")
    ap.add_argument("--update-tindex", action="store_true", help="download the current T index table first")
    args = ap.parse_args(argv)
    if args.update_tindex:
        tindex.update()
    a, b, cfg = load(args.linkfile)
    year, month = map(int, cfg["date"].split("-"))
    t, predicted = tindex.lookup(year, month)
    long_path = cfg.get("path", "short") == "long"
    mode = cfg.get("mode", "SSB").upper()
    print(f"{a.name} <-> {b.name}, {year}-{month:02d}, {mode}, {'long' if long_path else 'short'} path, "
          f"T index {t} ({'predicted' if predicted else 'observed'})")
    rows = []
    for tx, rx in ((a, b), (b, a)):
        pts = link.predict(tx, rx, year, month, cfg.get("bands"), mode, long_path, t_index=t)
        head = f"\n{tx.name} -> {rx.name} ({tx.power_w:g} W)"
        print(f"{head}: reliability, % of days (. = under 1)")
        print(grid(pts, lambda p: p.reliability, lambda v: "." if v < 1 else f"{v:.0f}"))
        print(f"{head}: median signal-to-noise, dB")
        print(grid(pts, lambda p: p.snr_db, lambda v: "." if v < -40 else f"{v:.0f}"))
        print("\nAntenna system  " + "".join(f"{x:>7}" for x in dict.fromkeys(p.band for p in pts)))
        for st, label in ((tx, "TX"), (rx, "RX")):
            ants = [st.antenna.at(f) for f in dict.fromkeys(p.f_mhz for p in pts)]
            print(f"{label} loss dB      " + "".join(f"{x.system_loss_db:7.1f}" for x in ants))
            print(f"{label} SWR at radio " + "".join(f"{min(x.swr, 999):7.1f}" for x in ants))
        rows += [{"from": tx.name, "to": rx.name, **asdict(p)} for p in pts]
    if args.csv:
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        print(f"\nWrote {len(rows)} rows to {args.csv}")


if __name__ == "__main__":
    main()
