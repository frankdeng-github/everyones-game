#!/usr/bin/env python3
"""Enforce 3-plane dependency boundaries, asset/data cross-refs, licenses, and repo hygiene."""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FORBIDDEN_RUST = {
    "voxel-data": [
        "voxel_world",
        "voxel_protocol",
        "voxel_server",
        "voxel_client",
        "voxel_gdext",
        "godot",
    ],
    "voxel-world": [
        "voxel_protocol",
        "voxel_server",
        "voxel_client",
        "voxel_gdext",
        "godot",
        "GreedyMesher",
        "ChunkMeshData",
    ],
    "voxel-protocol": ["voxel_server", "voxel_client", "voxel_gdext", "godot"],
    "voxel-server": [
        "voxel_client",
        "voxel_gdext",
        "godot",
        "GreedyMesher",
        "ChunkMeshData",
    ],
    "voxel-client": ["voxel_server", "voxel_gdext", "godot"],
}

GDEXT_BANNED = ["rand::", "tokio::", "std::fs::write"]
GODOT_BANNED = ["OS.execute", "voxel_sim", "voxel_server"]
HARDCODED_TMP_RE = re.compile(r"""['"]/tmp/""")


def check_repo(root: Path) -> list[str]:
    errors: list[str] = []

    # 1. 3-plane Rust dependency boundaries
    for crate, banned in FORBIDDEN_RUST.items():
        src_dir = root / "rust" / "crates" / crate / "src"
        if src_dir.exists():
            for rs_file in src_dir.rglob("*.rs"):
                text = rs_file.read_text(encoding="utf-8")
                for sym in banned:
                    if re.search(rf"\b{sym}\b", text):
                        errors.append(f"{rs_file.relative_to(root)} references forbidden '{sym}'")
        cargo_toml = root / "rust" / "crates" / crate / "Cargo.toml"
        if cargo_toml.is_file():
            text = cargo_toml.read_text(encoding="utf-8")
            for sym in banned:
                kebab = sym.replace("_", "-")
                if re.search(rf"\b({sym}|{kebab})\b", text):
                    errors.append(f"{cargo_toml.relative_to(root)} depends on forbidden '{sym}'")

    # 2. voxel-gdext thinness
    gdext_src = root / "rust" / "crates" / "voxel-gdext" / "src"
    if gdext_src.exists():
        for rs_file in gdext_src.rglob("*.rs"):
            text = rs_file.read_text(encoding="utf-8")
            for sym in GDEXT_BANNED:
                if sym in text:
                    errors.append(f"{rs_file.relative_to(root)} violates gdext thinness ('{sym}')")

    # 3. godot/scripts/ forbidden patterns
    godot_scripts = root / "godot" / "scripts"
    if godot_scripts.exists():
        for gd_file in godot_scripts.rglob("*.gd"):
            text = gd_file.read_text(encoding="utf-8")
            for sym in GODOT_BANNED:
                if sym in text:
                    errors.append(f"{gd_file.relative_to(root)} contains forbidden '{sym}'")
            if HARDCODED_TMP_RE.search(text):
                errors.append(f"{gd_file.relative_to(root)} contains hardcoded '/tmp/'")

    # 4. License files
    for lic in ("LICENSE", "assets/LICENSE-ASSETS.md"):
        lic_path = root / lic
        if not lic_path.is_file() or lic_path.stat().st_size == 0:
            errors.append(f"Missing or empty license file: {lic}")

    # 5. data/blocks.json <-> assets/manifest.json cross-refs
    blocks_path = root / "data" / "blocks.json"
    manifest_path = root / "assets" / "manifest.json"
    if blocks_path.is_file():
        if not manifest_path.is_file():
            errors.append("Missing assets/manifest.json while data/blocks.json exists")
        else:
            blocks = json.loads(blocks_path.read_text(encoding="utf-8"))
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
            tex_names = {t["name"] for t in manifest.get("textures", []) if "name" in t}
            for b in blocks:
                if b.get("id", 0) == 0:
                    continue
                for face in ("top", "side", "bottom"):
                    tname = b.get("textures", {}).get(face)
                    if tname and tname not in tex_names:
                        errors.append(
                            f"data/blocks.json block '{b.get('key')}' references missing texture '{tname}' in assets/manifest.json"
                        )
            for section in ("textures", "sprites", "icons", "audio"):
                for entry in manifest.get(section, []):
                    rel = entry.get("path", "")
                    if not rel or not (root / rel).is_file():
                        errors.append(f"assets/manifest.json {section} entry '{entry.get('name')}' missing file '{rel}'")

    # 6. No hardcoded /tmp/ in tools/, scripts/, tests/
    for folder in ("tools", "scripts", "tests"):
        d = root / folder
        if not d.exists():
            continue
        for f in d.rglob("*"):
            if not f.is_file() or f.suffix not in {".py", ".sh"}:
                continue
            if f.name == "arch_guard.py":
                continue
            text = f.read_text(encoding="utf-8", errors="ignore")
            if HARDCODED_TMP_RE.search(text):
                errors.append(f"{f.relative_to(root)} contains hardcoded '/tmp/'")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Everyone's Game architecture and asset guardrails.")
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root")
    args = parser.parse_args()

    errors = check_repo(args.root)
    if errors:
        for e in errors:
            print(f"ARCH_GUARD ERROR: {e}", file=sys.stderr)
        return 1
    print("arch_guard: OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
