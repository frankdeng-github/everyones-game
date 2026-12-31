#!/usr/bin/env python3
"""Generate deterministic 16x16 block textures, 16x24 HD-2D sprites, and assets/manifest.json."""

import json
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[2]
DATA_BLOCKS = ROOT / "data" / "blocks.json"
TEX_DIR = ROOT / "assets" / "textures" / "blocks"
SPRITE_DIR = ROOT / "assets" / "sprites"
ICON_DIR = ROOT / "assets" / "icons" / "items"
MANIFEST_PATH = ROOT / "assets" / "manifest.json"

PALETTE = {
    "grass_top": (86, 164, 62, 255),
    "grass_side": (118, 84, 54, 255),
    "dirt": (118, 84, 54, 255),
    "stone": (126, 128, 134, 255),
    "oak_log_top": (164, 128, 82, 255),
    "oak_log_side": (102, 70, 40, 255),
    "oak_leaves": (58, 132, 48, 255),
    "sand": (220, 202, 144, 255),
    "water": (48, 124, 214, 184),
    "planks": (176, 132, 82, 255),
    "cobblestone": (108, 108, 114, 255),
    "coal_ore": (126, 128, 134, 255),
    "camp_beacon_top": (244, 198, 78, 255),
    "camp_beacon_side": (196, 116, 46, 255),
    "torch": (0, 0, 0, 0),
}


def _clamp(val: int) -> int:
    return max(0, min(255, val))


def _shade(color: tuple[int, int, int, int], delta: int) -> tuple[int, int, int, int]:
    return (_clamp(color[0] + delta), _clamp(color[1] + delta), _clamp(color[2] + delta), color[3])


def _hash2d(x: int, y: int, seed: int = 0) -> int:
    n = (x * 374761393 + y * 668265263 + seed * 1442695041) & 0xFFFFFFFF
    n = ((n ^ (n >> 13)) * 1274126177) & 0xFFFFFFFF
    return (n ^ (n >> 16)) & 0xFF


def make_block_texture(name: str, out_path: Path) -> None:
    if name == "torch":
        img = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rectangle([7, 6, 8, 15], fill=(122, 82, 42, 255))
        draw.rectangle([7, 7, 7, 14], fill=(156, 108, 58, 255))
        draw.rectangle([6, 4, 9, 6], fill=(236, 132, 34, 255))
        draw.rectangle([7, 2, 8, 5], fill=(255, 224, 96, 255))
        draw.point((7, 3), fill=(255, 252, 210, 255))
        img.save(out_path)
        return

    base = PALETTE.get(name, (200, 60, 200, 255))
    img = Image.new("RGBA", (16, 16), base)
    draw = ImageDraw.Draw(img)

    for y in range(16):
        for x in range(16):
            h = _hash2d(x, y, sum(ord(c) for c in name))
            delta = (h % 17) - 8
            if name == "grass_top":
                if h > 210:
                    delta += 14
                elif h < 45:
                    delta -= 14
            elif name == "dirt":
                if h > 225:
                    delta -= 18
                elif h < 30:
                    delta += 12
            elif name in ("stone", "coal_ore"):
                band = ((x + y * 2) % 6 == 0)
                delta = (delta // 2) + (8 if band else -4)
            elif name == "oak_log_side":
                groove = (x % 4 == 0)
                delta = -18 if groove else ((h % 11) - 5)
            elif name == "oak_leaves":
                if h < 38:
                    draw.point((x, y), fill=(0, 0, 0, 0))
                    continue
                delta = 16 if h > 195 else (-14 if h < 90 else (h % 9) - 4)
            elif name == "sand":
                ripple = ((y + (x // 4)) % 4 == 0)
                delta = 10 if ripple else ((h % 9) - 4)
            elif name == "water":
                wave = ((x + y) % 5 == 0)
                delta = 22 if wave else ((h % 7) - 3)
            elif name == "planks":
                seam = (y % 4 == 0) or (x == (8 if (y // 4) % 2 == 0 else 0))
                delta = -32 if seam else ((h % 9) - 4)
            elif name == "cobblestone":
                mortar = (y in (0, 5, 10, 15)) or (x in (0, 7, 15) and y % 5 != 0)
                delta = -28 if mortar else ((h % 13) - 6)

            draw.point((x, y), fill=_shade(base, delta))

    if name == "grass_side":
        grass = PALETTE["grass_top"]
        for x in range(16):
            overhang = 3 + (_hash2d(x, 0, 91) % 3)
            for y in range(overhang):
                d = 10 if y == 0 else (-8 if y == overhang - 1 else 0)
                draw.point((x, y), fill=_shade(grass, d))
    elif name == "oak_log_top":
        bark = (92, 62, 34, 255)
        ring = (138, 102, 62, 255)
        draw.rectangle([0, 0, 15, 15], outline=bark)
        draw.rectangle([1, 1, 14, 14], outline=bark)
        draw.rectangle([3, 3, 12, 12], outline=ring)
        draw.rectangle([5, 5, 10, 10], outline=ring)
        draw.rectangle([7, 7, 8, 8], fill=ring)
    elif name == "coal_ore":
        clusters = [
            (3, 3), (4, 3), (3, 4),
            (10, 5), (11, 5), (11, 6),
            (6, 10), (7, 10), (6, 11), (7, 11),
            (12, 12), (13, 12),
        ]
        for px, py in clusters:
            draw.point((px, py), fill=(26, 26, 32, 255))
    elif name == "camp_beacon_top":
        draw.rectangle([0, 0, 15, 15], outline=(112, 68, 32, 255))
        draw.rectangle([3, 3, 12, 12], fill=(252, 224, 118, 255))
        draw.rectangle([5, 5, 10, 10], fill=(255, 248, 206, 255))
    elif name == "camp_beacon_side":
        draw.rectangle([0, 0, 15, 15], outline=(104, 60, 28, 255))
        draw.rectangle([5, 3, 10, 12], fill=(252, 214, 104, 255))
        draw.rectangle([6, 4, 9, 11], fill=(255, 246, 196, 255))

    img.save(out_path)


def make_hero_sprite(out_path: Path) -> None:
    img = Image.new("RGBA", (16, 24), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    outline = (28, 24, 34, 255)
    hair = (74, 46, 32, 255)
    skin = (242, 202, 166, 255)
    tunic = (58, 124, 208, 255)
    tunic_hi = (92, 158, 236, 255)
    belt = (128, 82, 42, 255)
    boots = (52, 46, 58, 255)

    # Head & hair
    draw.rectangle([4, 1, 11, 9], fill=outline)
    draw.rectangle([5, 2, 10, 4], fill=hair)
    draw.rectangle([5, 5, 10, 8], fill=skin)
    draw.point((6, 6), fill=outline)
    draw.point((9, 6), fill=outline)

    # Torso & tunic
    draw.rectangle([3, 10, 12, 18], fill=outline)
    draw.rectangle([4, 11, 11, 17], fill=tunic)
    draw.rectangle([5, 11, 8, 14], fill=tunic_hi)
    draw.rectangle([4, 15, 11, 16], fill=belt)

    # Boots
    draw.rectangle([4, 19, 6, 23], fill=boots)
    draw.rectangle([9, 19, 11, 23], fill=boots)
    img.save(out_path)


def make_companion_sprite(out_path: Path) -> None:
    img = Image.new("RGBA", (16, 24), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    outline = (24, 36, 32, 255)
    cloak = (76, 186, 136, 255)
    cloak_hi = (122, 224, 172, 255)
    face = (248, 232, 164, 255)
    boots = (44, 54, 52, 255)

    # Ears
    draw.rectangle([4, 2, 5, 4], fill=cloak)
    draw.rectangle([10, 2, 11, 4], fill=cloak)
    # Head
    draw.rectangle([4, 4, 11, 10], fill=outline)
    draw.rectangle([5, 5, 10, 9], fill=face)
    draw.point((6, 7), fill=outline)
    draw.point((9, 7), fill=outline)
    # Body
    draw.rectangle([3, 11, 12, 18], fill=outline)
    draw.rectangle([4, 12, 11, 17], fill=cloak)
    draw.rectangle([5, 12, 8, 15], fill=cloak_hi)
    # Feet
    draw.rectangle([4, 19, 6, 22], fill=boots)
    draw.rectangle([9, 19, 11, 22], fill=boots)
    img.save(out_path)


def make_elder_npc_sprite(out_path: Path) -> None:
    img = Image.new("RGBA", (16, 24), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    outline = (36, 26, 24, 255)
    hair = (224, 220, 214, 255)
    skin = (238, 196, 158, 255)
    robe = (148, 78, 52, 255)
    robe_hi = (188, 112, 76, 255)
    draw.rectangle([4, 1, 11, 9], fill=outline)
    draw.rectangle([5, 2, 10, 4], fill=hair)
    draw.rectangle([5, 5, 10, 8], fill=skin)
    draw.point((6, 6), fill=outline)
    draw.point((9, 6), fill=outline)
    draw.rectangle([5, 8, 10, 11], fill=hair)  # beard
    draw.rectangle([3, 10, 12, 20], fill=outline)
    draw.rectangle([4, 11, 11, 19], fill=robe)
    draw.rectangle([5, 12, 8, 16], fill=robe_hi)
    draw.rectangle([4, 20, 6, 23], fill=(64, 46, 36, 255))
    draw.rectangle([9, 20, 11, 23], fill=(64, 46, 36, 255))
    img.save(out_path)


def make_slime_sprite(out_path: Path) -> None:
    img = Image.new("RGBA", (16, 24), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    outline = (24, 68, 42, 255)
    body = (72, 196, 108, 255)
    hi = (146, 238, 162, 255)
    draw.rectangle([2, 11, 13, 21], fill=outline)
    draw.rectangle([3, 10, 12, 11], fill=outline)
    draw.rectangle([3, 12, 12, 20], fill=body)
    draw.rectangle([4, 11, 11, 13], fill=body)
    draw.rectangle([4, 13, 6, 15], fill=hi)
    draw.point((5, 16), fill=(20, 28, 24, 255))
    draw.point((10, 16), fill=(20, 28, 24, 255))
    img.save(out_path)


def make_goblin_sprite(out_path: Path) -> None:
    img = Image.new("RGBA", (16, 24), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    outline = (28, 36, 22, 255)
    skin = (98, 154, 68, 255)
    tunic = (118, 82, 48, 255)
    eye = (232, 68, 52, 255)
    draw.rectangle([2, 4, 4, 6], fill=skin)  # left ear
    draw.rectangle([11, 4, 13, 6], fill=skin)  # right ear
    draw.rectangle([4, 3, 11, 9], fill=outline)
    draw.rectangle([5, 4, 10, 8], fill=skin)
    draw.point((6, 6), fill=eye)
    draw.point((9, 6), fill=eye)
    draw.rectangle([3, 10, 12, 18], fill=outline)
    draw.rectangle([4, 11, 11, 17], fill=tunic)
    draw.rectangle([4, 19, 6, 23], fill=outline)
    draw.rectangle([9, 19, 11, 23], fill=outline)
    img.save(out_path)


def make_golem_sprite(out_path: Path) -> None:
    img = Image.new("RGBA", (16, 24), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    outline = (38, 40, 46, 255)
    stone = (122, 126, 136, 255)
    moss = (86, 148, 72, 255)
    core = (236, 172, 58, 255)
    draw.rectangle([4, 1, 11, 7], fill=outline)
    draw.rectangle([5, 2, 10, 6], fill=stone)
    draw.point((6, 4), fill=core)
    draw.point((9, 4), fill=core)
    draw.rectangle([2, 8, 13, 18], fill=outline)
    draw.rectangle([3, 9, 12, 17], fill=stone)
    draw.rectangle([3, 9, 7, 11], fill=moss)
    draw.rectangle([6, 12, 9, 14], fill=core)
    draw.rectangle([3, 18, 6, 23], fill=outline)
    draw.rectangle([9, 18, 12, 23], fill=outline)
    img.save(out_path)


def make_item_icon(name: str, out_path: Path) -> None:
    img = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    handle = (118, 76, 40, 255)
    handle_hi = (154, 104, 58, 255)
    wood_head = (176, 132, 82, 255)
    wood_edge = (112, 78, 42, 255)
    stone_head = (138, 142, 150, 255)
    stone_edge = (84, 88, 96, 255)
    head_c, edge_c = (stone_head, stone_edge) if name.startswith("stone_") else (wood_head, wood_edge)

    def draw_stick_diag(start: int = 2, end: int = 12) -> None:
        for i in range(start, end + 1):
            x, y = i, 15 - i
            draw.point((x, y), fill=handle)
            if x + 1 < 16:
                draw.point((x + 1, y), fill=handle_hi)

    if name == "stick":
        draw_stick_diag(3, 12)
    elif name.endswith("_pickaxe"):
        draw_stick_diag(2, 11)
        for px, py in [
            (6, 2), (7, 2), (8, 2), (9, 2), (10, 2), (11, 3),
            (12, 4), (13, 5), (13, 6), (13, 7), (13, 8), (13, 9),
        ]:
            draw.point((px, py), fill=edge_c)
        for px, py in [
            (7, 3), (8, 3), (9, 3), (10, 3), (11, 4), (12, 5), (12, 6), (12, 7), (12, 8),
        ]:
            draw.point((px, py), fill=head_c)
    elif name.endswith("_axe"):
        draw_stick_diag(2, 12)
        draw.rectangle([7, 2, 12, 7], fill=edge_c)
        draw.rectangle([8, 3, 11, 6], fill=head_c)
        draw.rectangle([11, 4, 13, 8], fill=head_c)
    elif name.endswith("_shovel"):
        draw_stick_diag(2, 9)
        draw.rectangle([9, 2, 14, 7], fill=edge_c)
        draw.rectangle([10, 3, 13, 6], fill=head_c)
    elif name.endswith("_sword"):
        draw_stick_diag(2, 5)
        for px, py in [(4, 9), (5, 10), (6, 11), (7, 12)]:
            draw.point((px, py), fill=edge_c)
        for i in range(6, 14):
            x, y = i, 15 - i
            draw.point((x, y), fill=head_c)
            if x - 1 >= 0:
                draw.point((x - 1, y), fill=edge_c)
            if y + 1 < 16:
                draw.point((x, y + 1), fill=edge_c)
    elif name == "coal":
        draw.polygon([(4, 11), (3, 7), (6, 4), (11, 4), (13, 8), (10, 12)], fill=(32, 34, 40, 255))
        draw.polygon([(6, 6), (10, 6), (11, 8), (8, 10), (5, 8)], fill=(58, 62, 72, 255))
    elif name == "slime_gel":
        draw.ellipse([3, 4, 12, 13], fill=(96, 206, 104, 235), outline=(48, 124, 56, 255))
        draw.rectangle([5, 6, 7, 8], fill=(176, 244, 178, 255))
    elif name == "goblin_fang":
        draw.polygon([(4, 12), (7, 4), (12, 3), (9, 10)], fill=(238, 232, 212, 255), outline=(146, 132, 110, 255))
    elif name == "apple":
        draw.rectangle([7, 2, 8, 4], fill=(116, 74, 38, 255))
        draw.rectangle([9, 2, 11, 4], fill=(78, 168, 64, 255))
        draw.ellipse([3, 4, 12, 13], fill=(208, 44, 42, 255), outline=(124, 24, 24, 255))
        draw.rectangle([5, 6, 6, 8], fill=(246, 126, 112, 255))
    elif name == "bread":
        draw.rounded_rectangle([2, 5, 13, 12], radius=3, fill=(198, 142, 68, 255), outline=(122, 76, 32, 255))
        draw.line([(5, 6), (6, 9)], fill=(234, 192, 116, 255))
        draw.line([(8, 6), (9, 9)], fill=(234, 192, 116, 255))
        draw.line([(11, 6), (11, 9)], fill=(234, 192, 116, 255))
    img.save(out_path)


def main() -> None:
    TEX_DIR.mkdir(parents=True, exist_ok=True)
    SPRITE_DIR.mkdir(parents=True, exist_ok=True)
    ICON_DIR.mkdir(parents=True, exist_ok=True)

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
        textures.append({
            "name": name,
            "path": f"assets/textures/blocks/{name}.png",
            "size": [16, 16],
            "source": "starter",
        })

    make_hero_sprite(SPRITE_DIR / "hero.png")
    make_companion_sprite(SPRITE_DIR / "companion.png")
    make_elder_npc_sprite(SPRITE_DIR / "elder_npc.png")
    make_slime_sprite(SPRITE_DIR / "slime.png")
    make_goblin_sprite(SPRITE_DIR / "goblin.png")
    make_golem_sprite(SPRITE_DIR / "golem.png")

    from sync_assets import load_manifest, save_manifest

    existing = load_manifest(ROOT)
    preserved_sources = {"create_art", "manual"}

    tex_by_name = {item["name"]: item for item in textures}
    for old_item in existing.get("textures", []):
        if old_item.get("source") in preserved_sources and old_item.get("name") in tex_by_name:
            tex_by_name[old_item["name"]] = old_item

    starter_sprites = [
        {"name": "hero", "path": "assets/sprites/hero.png", "size": [16, 24], "source": "starter"},
        {"name": "companion", "path": "assets/sprites/companion.png", "size": [16, 24], "source": "starter"},
        {"name": "elder_npc", "path": "assets/sprites/elder_npc.png", "size": [16, 24], "source": "starter"},
        {"name": "slime", "path": "assets/sprites/slime.png", "size": [16, 24], "source": "starter"},
        {"name": "goblin", "path": "assets/sprites/goblin.png", "size": [16, 24], "source": "starter"},
        {"name": "golem", "path": "assets/sprites/golem.png", "size": [16, 24], "source": "starter"},
    ]
    sprite_by_name = {item["name"]: item for item in starter_sprites}
    for old_item in existing.get("sprites", []):
        if old_item.get("source") in preserved_sources and old_item.get("name") in sprite_by_name:
            sprite_by_name[old_item["name"]] = old_item

    starter_icon_names = [
        "stick",
        "wood_pickaxe",
        "wood_axe",
        "wood_shovel",
        "stone_pickaxe",
        "stone_axe",
        "stone_shovel",
        "apple",
        "bread",
    ]
    starter_icons = []
    for iname in starter_icon_names:
        make_item_icon(iname, ICON_DIR / f"{iname}.png")
        starter_icons.append({
            "name": iname,
            "path": f"assets/icons/items/{iname}.png",
            "size": [16, 16],
            "source": "starter",
        })
    icon_by_name = {item["name"]: item for item in starter_icons}
    for old_item in existing.get("icons", []):
        if old_item.get("source") in preserved_sources:
            icon_by_name[old_item["name"]] = old_item

    save_manifest(
        ROOT,
        {
            "textures": list(tex_by_name.values()),
            "sprites": list(sprite_by_name.values()),
            "icons": list(icon_by_name.values()),
            "audio": existing.get("audio", []),
        },
    )
    print(f"Generated {len(textures)} block textures, {len(starter_sprites)} sprites, and {len(starter_icons)} item icons.")


if __name__ == "__main__":
    main()
