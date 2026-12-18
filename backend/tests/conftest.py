"""Puts backend/ (for `app.*`) and the flat-import agent folder on sys.path,
mirroring how graph.py and the RQ worker import things."""

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
for p in (BACKEND, BACKEND / "app" / "agents", BACKEND / "app" / "retrieval", BACKEND / "app" / "documents"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
