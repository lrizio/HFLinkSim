"""Plain-text descriptions of a link file's settings, for the comparison note and the report."""
from __future__ import annotations

import math
import os

from .station import REGISTRY, common


def antenna_text(cfg: dict, side: str) -> str:
    ant = cfg[side]["antenna"]
    if ant == "same":
        return antenna_text(cfg, "a")
    if "antcalc" in ant:
        return os.path.basename(ant["antcalc"])
    if "design" in ant:            # AntennaCalc's saved inputs: put them in the short form
        s = ant["design"]["state"]
        ant = dict(type=s["type"], design_mhz=s["f0"], height=s["height"], tuner=s["tuner"], coax_len=s["coax_len"],
                   coax_key=common.COAX_LABELS[s["coax"]][1], ratio=common.TRANSFORMERS[s["ratio"]][1])
    spec = REGISTRY[ant.get("type", "dipole")]
    parts = [spec.name, f"cut for {ant.get('design_mhz', 14.15):g} MHz",
             f"{ant.get('height') or spec.height_default:g} m high"]
    coax = ant.get("coax_key", spec.feed_coax)
    parts.append("no coax" if coax == "none" else
                 f"{ant.get('coax_len', spec.feed_len):g} m {common.COAX[coax][0].split(' (')[0]}")
    ratio = ant.get("ratio", spec.feed_ratio)
    if ratio != 1:
        parts.append(f"{ratio:g}:1")
    if ant.get("tuner", "none") != "none":
        parts.append("tuner")
    return ", ".join(parts)


def distance_km(cfg: dict) -> float:
    (a, b), r = (cfg["a"], cfg["b"]), 6371.0
    la1, la2 = math.radians(a["lat"]), math.radians(b["lat"])
    h = (math.sin((la2 - la1) / 2) ** 2
         + math.cos(la1) * math.cos(la2) * math.sin(math.radians(b["lon"] - a["lon"]) / 2) ** 2)
    d = 2 * r * math.asin(min(1.0, math.sqrt(h)))
    return 2 * math.pi * r - d if cfg.get("path") == "long" else d


def changes(old: dict, new: dict) -> list[str]:
    """What differs between two link configurations."""
    out = []
    for key, name in (("date", "month"), ("mode", "mode"), ("path", "path")):
        if old.get(key) != new.get(key):
            out.append(f"{name}: {old.get(key)} -> {new.get(key)}")
    for side in ("a", "b"):
        s, t, who = old[side], new[side], f"station {side.upper()}"
        if (s["lat"], s["lon"]) != (t["lat"], t["lon"]):
            out.append(f"{who} moved: {s['name']} -> {t['name']}")
        for key, name, unit in (("power_w", "power", " W"), ("noise", "noise", ""), ("bearing", "heading", "°")):
            if s.get(key) != t.get(key):
                before, after = (x.get(key) if x.get(key) is not None else "auto" for x in (s, t))
                out.append(f"{who} {name}: {before} -> {after}{unit}")
        before, after = antenna_text(old, side), antenna_text(new, side)
        if before != after:
            out.append(f"{who} antenna: {before} -> {after}")
        elif (s["antenna"] != t["antenna"] and "same" not in (s["antenna"], t["antenna"])):
            out.append(f"{who} antenna details changed ({after})")
    return out
