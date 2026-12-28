#!/usr/bin/env python3
"""Enforce 3-plane dependency boundaries across PixelRealm crates."""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN = {
    "voxel-data": ["voxel_core", "voxel_sim", "voxel_gdext", "godot"],
    "voxel-core": ["voxel_sim", "voxel_gdext", "godot"],
    "voxel-sim": ["voxel_gdext", "godot"],
}


def main() -> int:
    errors: list[str] = []
    for crate, banned in FORBIDDEN.items():
        src_dir = ROOT / "rust" / "crates" / crate / "src"
        if not src_dir.exists():
            continue
        for rs_file in src_dir.rglob("*.rs"):
            text = rs_file.read_text(encoding="utf-8")
            for sym in banned:
                if re.search(rf"\b{sym}\b", text):
                    errors.append(f"{rs_file.relative_to(ROOT)} references forbidden '{sym}'")
    if errors:
        for e in errors:
            print(f"ARCH_GUARD ERROR: {e}", file=sys.stderr)
        return 1
    print("arch_guard: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
