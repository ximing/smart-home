"""Product source must not name the forbidden miot modules or fastmcp."""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "smarthome"

FORBIDDEN = (
    "miot.client",
    "miot.camera",
    "miot.mcp",
    "miot.lan",
    "miot.central_hub",
    "miot.mips_local",
    "miot.mips_cloud",
    "MiotProxy",
    "fastmcp",
)

PATTERN = re.compile(
    "|".join(
        rf"(?<![A-Za-z0-9_]){re.escape(name)}(?![A-Za-z0-9_])" for name in FORBIDDEN
    )
)


def test_src_smarthome_has_no_forbidden_names():
    assert SOURCE.is_dir(), "src/smarthome is missing"
    offenders: list[str] = []
    for path in sorted(SOURCE.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix in {".pyc", ".so", ".png"}:
            continue
        text = path.read_bytes().decode("utf-8", errors="ignore")
        found = PATTERN.findall(text)
        if found:
            relative = path.relative_to(SOURCE)
            offenders.append(f"{relative}: {', '.join(sorted(set(found)))}")
    assert offenders == []
