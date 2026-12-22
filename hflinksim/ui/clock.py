"""Local time for results: the zone at a position (timezonefinder) and its offset in a given month (Qt,
which knows about daylight saving)."""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from functools import lru_cache

from PySide6.QtCore import QDate, QDateTime, QTime, QTimeZone

try:
    from timezonefinder import TimezoneFinder
except ImportError:                      # still usable: whole hours from the longitude
    TimezoneFinder = None


@lru_cache(maxsize=1)
def _finder():
    return TimezoneFinder()


@lru_cache(maxsize=256)
def zone_at(lat: float, lon: float) -> str:
    """IANA zone name, e.g. 'Australia/Perth'."""
    name = _finder().timezone_at(lat=lat, lng=lon) if TimezoneFinder else None
    if name and QTimeZone(name.encode()).isValid():
        return name
    hours = round(lon / 15)
    return f"UTC{hours:+03d}:00" if hours else "UTC"


@dataclass(frozen=True)
class Clock:
    """How hours are shown. offset None means plain UTC."""
    place: str = "UTC"
    offset: float | None = None          # hours ahead of UTC, in the middle of the month
    changes: bool = False                # clocks change during that month

    def local(self, hour_utc: int) -> float:
        return (hour_utc + (self.offset or 0)) % 24

    def columns(self) -> list[int]:
        """The 24 UTC hours (1..24) in the order to show them."""
        if self.offset is None:
            return list(range(1, 25))
        return sorted(range(1, 25), key=self.local)

    def tick(self, hour_utc: int) -> str:
        if self.offset is None:
            return f"{hour_utc:02d}"
        h, m = divmod(round(self.local(hour_utc) * 60), 60)
        return f"{h:02d}" if not m else f"{h}:{m:02d}"

    def time(self, hour_utc: int) -> str:
        h, m = divmod(round(self.local(hour_utc) * 60), 60)
        return f"{h:02d}:{m:02d}"

    def title(self) -> str:
        if self.offset is None:
            return "Times in UTC"
        h, m = divmod(round(abs(self.offset) * 60), 60)
        sign = "-" if self.offset < 0 else "+"
        note = ", clocks change during this month" if self.changes else ""
        return f"Local time, {self.place} (UTC{sign}{h}" + (f":{m:02d}" if m else "") + f"{note})"


UTC = Clock()


def clock_for(zone: str, place: str, year: int, month: int) -> Clock:
    tz = QTimeZone(zone.encode())

    def offset(day):
        return tz.offsetFromUtc(QDateTime(QDate(year, month, day), QTime(12, 0), QTimeZone.utc())) / 3600

    return Clock(place, offset(15), offset(1) != offset(calendar.monthrange(year, month)[1]))


def choose(choice: str, cfg: dict) -> Clock:
    """choice: 'utc', 'a', 'b' (that station's local time) or 'pc' (this computer's)."""
    if choice == "utc":
        return UTC
    year, month = map(int, cfg["date"].split("-"))
    if choice == "pc":
        return clock_for(bytes(QTimeZone.systemTimeZoneId()).decode(), "this computer", year, month)
    s = cfg[choice]
    return clock_for(zone_at(s["lat"], s["lon"]), s["name"], year, month)
