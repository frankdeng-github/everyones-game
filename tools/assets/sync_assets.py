#!/usr/bin/env python3
"""Import PNG/audio assets from --source, optionally repair with pixelfixer, validate dimensions, and update assets/manifest.json."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
AUDIO_EXTS = {".ogg", ".wav", ".mp3"}


def is_power_of_two(n: int) -> bool:
    return n > 0 and (n & (n - 1)) == 0


def find_pixelfixer(root: Path) -> Path | None:
    env_bin = os.environ.get("PIXELFIXER_BIN")
    if env_bin:
        p = Path(env_bin)
        if p.is_file():
            return p
    for rel in (
        root.parent / "CreateGame" / "studio" / "tools" / "pixelfixer" / "target" / "release" / "pixelfixer",
        Path("/home/frank/Frank-vault/01-Projects/CreateGame/studio/tools/pixelfixer/target/release/pixelfixer"),
    ):
        if rel.is_file():
            return rel
    return None


def validate_image_size(kind: str, w: int, h: int) -> bool:
    if kind == "sprites":
        return (w == 16 and h == 24) or (is_power_of_two(w) and is_power_of_two(h))
    return (w == 16 and h == 16) or (is_power_of_two(w) and is_power_of_two(h))


def sync_assets(source_dir: Path, root: Path, use_pixelfixer: bool = True) -> dict:
    if not source_dir.is_dir():
        raise FileNotFoundError(f"Source directory not found: {source_dir}")

    assets_dir = root / "assets"
    tex_dir = assets_dir / "textures" / "blocks"
    sprite_dir = assets_dir / "sprites"
    icon_dir = assets_dir / "icons"
    audio_dir = assets_dir / "audio"
    manifest_path = assets_dir / "manifest.json"

    tex_dir.mkdir(parents=True, exist_ok=True)
    sprite_dir.mkdir(parents=True, exist_ok=True)
    icon_dir.mkdir(parents=True, exist_ok=True)
    audio_dir.mkdir(parents=True, exist_ok=True)

    manifest: dict[str, list[dict]] = {"textures": [], "sprites": [], "icons": [], "audio": []}
    if manifest_path.is_file():
        loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
        for key in ("textures", "sprites", "icons", "audio"):
            if key in loaded and isinstance(loaded[key], list):
                manifest[key] = loaded[key]

    by_name = {
        key: {item["name"]: item for item in manifest[key]}
        for key in ("textures", "sprites", "icons", "audio")
    }

    pixelfixer = find_pixelfixer(root) if use_pixelfixer else None

    for src in sorted(source_dir.rglob("*")):
        if not src.is_file():
            continue
        rel_parts = src.relative_to(source_dir).parts
        ext = src.suffix.lower()
        name = src.stem

        if ext == ".png":
            if "sprites" in rel_parts:
                kind = "sprites"
                dest_dir = sprite_dir
            elif "icons" in rel_parts:
                kind = "icons"
                dest_dir = icon_dir
            else:
                kind = "textures"
                dest_dir = tex_dir
            dest = dest_dir / f"{name}.png"

            if pixelfixer is not None:
                res = subprocess.run(
                    [str(pixelfixer), "process", str(src), str(dest), "fast"],
                    capture_output=True,
                    text=True,
                )
                if res.returncode != 0:
                    shutil.copy2(src, dest)
            else:
                shutil.copy2(src, dest)

            with Image.open(dest) as img:
                w, h = img.size

            if not validate_image_size(kind, w, h):
                dest.unlink(missing_ok=True)
                raise ValueError(
                    f"Invalid {kind} dimensions for {src.name}: {w}x{h} "
                    f"(expected 16x16 or power-of-two, or 16x24 for sprites)"
                )

            rel_path = dest.relative_to(root).as_posix()
            entry = {"name": name, "path": rel_path, "size": [w, h]}
            existing = by_name[kind].get(name)
            if existing and "source" in existing:
                entry["source"] = existing["source"]
            by_name[kind][name] = entry

        elif ext in AUDIO_EXTS:
            dest = audio_dir / src.name
            shutil.copy2(src, dest)
            rel_path = dest.relative_to(root).as_posix()
            by_name["audio"][name] = {"name": name, "path": rel_path, "format": ext.lstrip(".")}

    out_manifest = {
        "textures": sorted(by_name["textures"].values(), key=lambda x: x["name"]),
        "sprites": sorted(by_name["sprites"].values(), key=lambda x: x["name"]),
    }
    if by_name["icons"]:
        out_manifest["icons"] = sorted(by_name["icons"].values(), key=lambda x: x["name"])
    if by_name["audio"]:
        out_manifest["audio"] = sorted(by_name["audio"].values(), key=lambda x: x["name"])

    manifest_path.write_text(json.dumps(out_manifest, indent=2) + "\n", encoding="utf-8")
    return out_manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync PNG and audio assets into Everyone's Game assets/manifest.json.")
    parser.add_argument("--source", required=True, type=Path, help="Source directory containing PNG/audio assets")
    parser.add_argument("--root", type=Path, default=ROOT, help="Repository root (default: Everyone's Game root)")
    parser.add_argument("--no-pixelfixer", action="store_true", help="Disable pixelfixer grid repair")
    args = parser.parse_args()

    try:
        manifest = sync_assets(args.source, args.root, use_pixelfixer=not args.no_pixelfixer)
    except Exception as exc:
        print(f"SYNC_ASSETS ERROR: {exc}", file=sys.stderr)
        return 1

    print(
        f"Synced assets: {len(manifest['textures'])} textures, "
        f"{len(manifest['sprites'])} sprites, {len(manifest.get('audio', []))} audio."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
