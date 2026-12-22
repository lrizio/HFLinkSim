"""Monthly T index (observed and predicted) from the Bureau of Meteorology Space Weather Services."""
from __future__ import annotations

import re
import urllib.request
from pathlib import Path

from .paths import USER_DATA

URL = "https://www.sws.bom.gov.au/Category/HF%20Systems/Global%20HF/T%20Index/TIndices.txt"
CACHE = USER_DATA / "TIndices.txt"


def parse(text: str) -> dict:
    """{(year, month): (value, predicted)}. '^' marks predictions, '*' revised observations."""
    out = {}
    for line in text.splitlines():
        cells = line.split()
        if len(cells) < 2 or not re.fullmatch(r"(19|20)\d\d", cells[0]):
            continue
        for month, cell in enumerate(cells[1:13], 1):
            m = re.fullmatch(r"(-?\d+)([*^]?)", cell)
            if m:
                out[(int(cells[0]), month)] = (int(m.group(1)), m.group(2) == "^")
    if not out:
        raise ValueError("no T index rows found")
    return out


def update(path: Path = CACHE) -> None:
    """Download the current table. The old copy is kept if the download is not a T index table."""
    req = urllib.request.Request(URL, headers={"User-Agent": "HFLinkSim/0.2"})
    with urllib.request.urlopen(req, timeout=30) as r:
        text = r.read().decode("latin-1")
    parse(text)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(text, encoding="latin-1")


def lookup(year: int, month: int, path: Path = CACHE) -> tuple[int, bool]:
    path = Path(path)
    if not path.exists():
        update(path)
    table = parse(path.read_text(encoding="latin-1"))
    if (year, month) not in table:
        last = max(table)
        raise ValueError(f"no T index for {year}-{month:02d}; the table ends at {last[0]}-{last[1]:02d}. "
                         "Try --update-tindex.")
    return table[(year, month)]
