"""Put src and tests on sys.path so pytest can import the package and harness."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_SRC = str(ROOT / "src")
_TESTS = str(Path(__file__).resolve().parent)
for _path in (_SRC, _TESTS):
    if _path not in sys.path:
        sys.path.insert(0, _path)
