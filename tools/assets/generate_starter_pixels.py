#!/usr/bin/env python3
"""Generate deterministic 16x16 block textures, 16x24 sprites, and assets/manifest.json."""

import json
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
DATA_BLOCKS = ROOT / "data" / "blocks.json"
TEX_DIR = ROOT / "assets" / "textures" / "blocks"
SPRITE_DIR = ROOT / "assets" / "sprites"
MANIFEST_PATH = ROOT / "assets" / "manifest.json"

PALETTE = {
    "grass_top": (92, 168, 66, 255),
    "grass_side": (118, 86, 56, 255),
    "dirt": (121, 85, 58, 255),
    "stone": (128, 128, 132, 255),
    "oak_log_top": (164, 128, 82, 255),
    "oak_log_side": (104, 72, 42, 255),
    "oak_leaves": (62, 134, 52, 220),
    "sand": (218, 202, 146, 255),
    "water": (52, 122, 212, 180),
    "planks": (176, 134, 84, 255),
    "cobblestone": (106, 106, 112, 255),
    "coal_ore": (82, 82, 86, 255),
    "camp_beacon_top": (248, 208, 92, 255),
    "camp_beacon_side": (212, 126, 48, 255),
}


def make_block_texture(name: str, out_path: Path) -> None:
    base = PALETTE.get(name, (200, 60, 200, 255))
    img = Image.new("RGBA", (16, 16), base)
    draw = ImageDraw.Draw(img)
    for y in range(16):
        for x in range(16):
            delta = ((x * 7 + y * 13) % 17) - 8
            r = max(0, min(255, base[0] + delta))
            g = max(0, min(255, base[1] + delta))
            b = max(0, min(255, base[2] + delta))
            draw.point((x, y), fill=(r, g, b, base[3]))
    if name == "grass_side":
        draw.rectangle([0, 0, 15, 3], fill=PALETTE["grass_top"])
    elif name == "coal_ore":
        for px, py in [(3, 4), (4, 4), (10, 9), (11, 10), (6, 12)]:
            draw.point((px, py), fill=(24, 24, 28, 255))
    elif name == "camp_beacon_top":
        draw.rectangle([4, 4, 11, 11], fill=(255, 246, 190, 255))
    img.save(out_path)


def make_sprite(out_path: Path, body_color: tuple[int, int, int, int], accent: tuple[int, int, int, int]) -> None:
    img = Image.new("RGBA", (16, 24), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rectangle([4, 2, 11, 9], fill=accent)
    draw.rectangle([3, 10, 12, 18], fill=body_color)
    draw.rectangle([4, 19, 6, 23], fill=(50, 50, 60, 255))
    draw.rectangle([9, 19, 11, 23], fill=(50, 50, 60, 255))
    img.save(out_path)


def main() -> None:
    TEX_DIR.mkdir(parents=True, exist_ok=True)
    SPRITE_DIR.mkdir(parents=True, exist_ok=True)

    blocks = json.loads(DATA_BLOCKS.read_text(encoding="utf-8"))
    tex_names = sorted({
        t
        for b in blocks
        if b["id"] != 0
        for t in (b["textures"]["top"], b["textures"]["side"], b["textures"]["bottom"])
    })

    textures = []
    for name in tex_names:
        out = TEX_DIR / f"{name}.png"
        make_block_texture(name, out)
        textures.append({"name": name, "path": f"assets/textures/blocks/{name}.png", "size": [16, 16]})

    make_sprite(SPRITE_DIR / "hero.png", (64, 128, 216, 255), (240, 200, 160, 255))
    make_sprite(SPRITE_DIR / "companion.png", (96, 204, 148, 255), (250, 230, 140, 255))

    manifest = {
        "textures": textures,
        "sprites": [
            {"name": "hero", "path": "assets/sprites/hero.png", "size": [16, 24]},
            {"name": "companion", "path": "assets/sprites/companion.png", "size": [16, 24]},
        ],
    }
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Generated {len(textures)} block textures and 2 sprites.")


if __name__ == "__main__":
    main()
