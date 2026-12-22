"""Where files that change are kept. Run from source: data/ in the project. Built exe: the user's own
AppData folder, so the program folder can be copied or replaced without carrying the API key with it."""
from __future__ import annotations

import os
import sys
from pathlib import Path

FROZEN = getattr(sys, "frozen", False)
ROOT = Path(__file__).resolve().parents[1]            # in a built exe: the bundled files
APP_DIR = Path(sys.executable).parent if FROZEN else ROOT
USER_DATA = Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "HFLinkSim" if FROZEN else ROOT / "data"
