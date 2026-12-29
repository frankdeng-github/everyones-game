#!/usr/bin/env python3
"""Import PNG/audio assets from --source, optionally repair with pixelfixer, validate dimensions, and update assets/manifest.json."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any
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
    ):
        if rel.is_file():
            return rel
    return None


def atomic_write_bytes(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{target.name}.", dir=str(target.parent))
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, target)
    except BaseException:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def load_manifest(root: Path) -> dict[str, list[dict[str, Any]]]:
    manifest_path = root / "assets" / "manifest.json"
    manifest: dict[str, list[dict[str, Any]]] = {
        "textures": [],
        "sprites": [],
        "icons": [],
        "audio": [],
        "models": [],
        "concepts": [],
    }
    if manifest_path.is_file():
        loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
        for key in ("textures", "sprites", "icons", "audio", "models", "concepts"):
            if isinstance(loaded.get(key), list):
                manifest[key] = loaded[key]
    return manifest


def save_manifest(root: Path, manifest: dict[str, list[dict[str, Any]]]) -> dict[str, list[dict[str, Any]]]:
    manifest_path = root / "assets" / "manifest.json"
    out: dict[str, list[dict[str, Any]]] = {
        "textures": sorted(manifest.get("textures", []), key=lambda x: x["name"]),
        "sprites": sorted(manifest.get("sprites", []), key=lambda x: x["name"]),
    }
    if manifest.get("icons"):
        out["icons"] = sorted(manifest["icons"], key=lambda x: x["name"])
    if manifest.get("audio"):
        out["audio"] = sorted(manifest["audio"], key=lambda x: x["name"])
    if manifest.get("models"):
        out["models"] = sorted(manifest["models"], key=lambda x: x["name"])
    if manifest.get("concepts"):
        out["concepts"] = sorted(manifest["concepts"], key=lambda x: x["name"])
    atomic_write_bytes(manifest_path, (json.dumps(out, indent=2) + "\n").encode("utf-8"))
    return out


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
    icon_dir = assets_dir / "icons" / "items"
    audio_dir = assets_dir / "audio"

    tex_dir.mkdir(parents=True, exist_ok=True)
    sprite_dir.mkdir(parents=True, exist_ok=True)
    icon_dir.mkdir(parents=True, exist_ok=True)
    audio_dir.mkdir(parents=True, exist_ok=True)

    manifest = load_manifest(root)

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
            fd, tmp_name = tempfile.mkstemp(prefix=f".{name}.", suffix=".png", dir=str(dest_dir))
            os.close(fd)
            tmp_path = Path(tmp_name)
            try:
                if pixelfixer is not None:
                    res = subprocess.run(
                        [str(pixelfixer), "process", str(src), str(tmp_path), "fast"],
                        capture_output=True,
                        text=True,
                        timeout=30,
                    )
                    if res.returncode != 0:
                        shutil.copy2(src, tmp_path)
                else:
                    shutil.copy2(src, tmp_path)

                with Image.open(tmp_path) as img:
                    w, h = img.size

                if not validate_image_size(kind, w, h):
                    raise ValueError(
                        f"Invalid {kind} dimensions for {src.name}: {w}x{h} "
                        f"(expected 16x16 or power-of-two, or 16x24 for sprites)"
                    )

                os.replace(tmp_path, dest)
            finally:
                if tmp_path.exists():
                    tmp_path.unlink(missing_ok=True)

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

    return save_manifest(
        root,
        {
            "textures": list(by_name["textures"].values()),
            "sprites": list(by_name["sprites"].values()),
            "icons": list(by_name["icons"].values()),
            "audio": list(by_name["audio"].values()),
            "models": manifest.get("models", []),
            "concepts": manifest.get("concepts", []),
        },
    )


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
