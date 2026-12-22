"""Current geomagnetic conditions from the BoM Space Weather Services API (needs a free key, registered at
https://sws-data.sws.bom.gov.au/register). Australian-region data. It does not change the P.533 predictions."""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .paths import USER_DATA

URL = "https://sws-data.sws.bom.gov.au/api/v1/"
KEY_FILE = USER_DATA / "sws_api_key.txt"      # data/ is in .gitignore
LEVELS = ("quiet", "unsettled", "disturbed")


def load_key() -> str:
    key = os.environ.get("SWS_API_KEY", "")
    if not key and KEY_FILE.exists():
        key = KEY_FILE.read_text(encoding="utf-8")
    return key.strip()


def save_key(key: str) -> None:
    KEY_FILE.parent.mkdir(parents=True, exist_ok=True)
    KEY_FILE.write_text(key.strip(), encoding="utf-8")


def call(method: str, key: str, options: dict | None = None, timeout: float = 15) -> list:
    body = {"api_key": key}
    if options:
        body["options"] = options
    req = urllib.request.Request(URL + method, data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json; charset=UTF-8",
                                          "User-Agent": "HFLinkSim"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.load(r)["data"]
        if data and isinstance(data[0], list):      # the live A and Dst replies are wrapped in an extra list
            data = [item for group in data for item in group]
        return data
    except urllib.error.HTTPError as e:
        try:
            why = "; ".join(x["message"] for x in json.load(e)["errors"])
        except Exception:
            why = e.reason
        if "API key" in why:
            why = "the service did not accept the API key"
        raise RuntimeError(f"Space Weather Services: {why} (HTTP {e.code})") from None
    except (urllib.error.URLError, TimeoutError) as e:
        raise RuntimeError(f"Could not reach Space Weather Services: {getattr(e, 'reason', e)}") from None


@dataclass
class Conditions:
    fetched: str                        # UTC
    level: int                          # index into LEVELS
    headline: str
    lines: list = field(default_factory=list)


def current(key: str, fetch=call, now: dt.datetime | None = None) -> Conditions:
    """Latest K, A and Dst indices and the notices in force. Raises RuntimeError if nothing can be read."""
    now = now or dt.datetime.now(dt.timezone.utc)
    lines, failed, level = [], [], 0
    region = {"location": "Australian region"}

    def get(method, options=None):
        try:
            return fetch(method, key, options)
        except RuntimeError as e:
            failed.append(str(e))
            return None

    k = get("get-k-index", region)
    if k is None:                       # no connection or bad key: the rest would fail the same way
        raise RuntimeError(failed[0])
    summary = []
    if k:
        value = int(k[-1]["index"])
        level = max(level, 2 if value >= 5 else 1 if value >= 4 else 0)
        summary.append(f"K {value}")
        lines.append(f"K index {value} for the 3 hours from {k[-1]['valid_time']} UTC")
    else:
        lines.append("No recent K index available")
    a = get("get-a-index", region)
    if a:
        summary.append(f"A {int(a[-1]['index'])}")
        lines.append(f"A index {int(a[-1]['index'])} for {a[-1]['valid_time'][:10]}")
    dst = get("get-dst-index", region)
    if dst:
        value = int(dst[-1]["index"])
        level = max(level, 2 if value <= -50 else 1 if value <= -30 else 0)
        lines.append(f"Dst {value} nT at {dst[-1]['valid_time']} UTC")
    for x in get("get-mag-alert") or []:
        level = 2
        summary.append(f"magnetic alert G{x['g_scale']}")
        lines.append(f"Magnetic alert G{x['g_scale']} ({x['description']}), valid until {x['valid_until']} UTC")
    for x in get("get-mag-warning") or []:
        level = max(level, 1)
        summary.append(f"warning {x['start_date']} to {x['end_date']}")
        forecast = ", ".join(f"{d['date']}: {d['forecast']}" for d in x.get("activity", []))
        lines.append(f"Geophysical warning {x['start_date']} to {x['end_date']} ({x.get('cause', 'cause unknown')}). "
                     f"{forecast}".strip())
    for method, name in (("get-aurora-alert", "Aurora alert"), ("get-aurora-watch", "Aurora watch"),
                         ("get-aurora-outlook", "Aurora outlook")):
        for x in get(method) or []:
            when = f"until {x['valid_until']} UTC" if "valid_until" in x else f"{x['start_date']} to {x['end_date']}"
            k_aus = f", expected K {x['k_aus']}" if x.get("k_aus") is not None else ""
            lines.append(f"{name} {when}{k_aus}")
            if method == "get-aurora-alert":
                level = 2
    if failed:
        lines.append(f"{len(failed)} item(s) could not be read: {failed[0]}")
    word = ("Quiet", "Unsettled", "Disturbed")[level]
    return Conditions(now.strftime("%Y-%m-%d %H:%M"), level,
                      f"{word} now" + (f" ({', '.join(summary)})" if summary else ""), lines)


def geomagnetic_latitude(lat: float, lon: float) -> float:
    """Degrees, centred-dipole approximation (pole at 80.7 N, 72.7 W)."""
    la, lp, dl = math.radians(lat), math.radians(80.7), math.radians(lon + 72.7)
    s = math.sin(la) * math.sin(lp) + math.cos(la) * math.cos(lp) * math.cos(dl)
    return math.degrees(math.asin(max(-1.0, min(1.0, s))))


def advice(level: int, path_latlon) -> str:
    """What the conditions mean for a path given as (lat, lon) points."""
    peak = max(abs(geomagnetic_latitude(*p)) for p in path_latlon)
    where = (f"This path reaches {peak:.0f}° geomagnetic latitude, "
             + ("where storms hit hardest." if peak >= 55 else
                "so storm effects are usually moderate." if peak >= 40 else
                "so storm effects are usually small."))
    if level == 0:
        return "Conditions are quiet; the monthly predictions are a fair guide. " + where
    return ("The predictions assume typical conditions; expect weaker signals and a lower MUF than shown, "
            "for hours to days. " + where)
