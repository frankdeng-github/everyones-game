#!/usr/bin/env python3
"""Style-chipset-aware 3D blueprint generators and pure-Python primitive triangulators.

Supports all four Style Bible chipsets:
  - sunlit-cedar-voxel     (暖阳雪松体素)
  - crisp-minecraft-voxel  (经典像素方块 MC风)
  - cozy-storybook-lowpoly (温馨绘本低模)
  - dark-dungeon-voxel     (暗黑地牢体素)
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

STYLE_CHIPSET_IDS: tuple[str, ...] = (
    "sunlit-cedar-voxel",
    "crisp-minecraft-voxel",
    "cozy-storybook-lowpoly",
    "dark-dungeon-voxel",
)

DEFAULT_STYLE_CHIPSET = "sunlit-cedar-voxel"

_HEX_COLOR_RE = re.compile(r"#[0-9A-Fa-f]{6}\b")


def normalize_style_chipset(raw: str | None) -> str | None:
    cid = str(raw or "").strip().lower()
    if cid in STYLE_CHIPSET_IDS:
        return cid
    return None


def resolve_style_chipset(
    root: Path,
    explicit: str | None = None,
    base_root: Path | None = None,
) -> str:
    norm = normalize_style_chipset(explicit)
    if norm is not None:
        return norm
    for candidate_root in (root, base_root):
        if candidate_root is None:
            continue
        style_md = candidate_root / "workspace" / "context" / "style.md"
        if style_md.is_file():
            try:
                raw = style_md.read_text(encoding="utf-8")
            except OSError:
                continue
            m = re.search(r"##\s*Style\s+Chipset\s*\n+([a-z0-9-]+)", raw, re.IGNORECASE)
            if m:
                found = normalize_style_chipset(m.group(1))
                if found is not None:
                    return found
    return DEFAULT_STYLE_CHIPSET


def load_entity_art_spec(root: Path, entity_key: str) -> dict[str, Any]:
    spec_path = root / "workspace" / "context" / "art_specs.json"
    if not spec_path.is_file():
        return {}
    try:
        doc = json.loads(spec_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    items = doc.get("items") if isinstance(doc, dict) else None
    if not isinstance(items, dict):
        return {}
    entry = items.get(entity_key)
    return dict(entry) if isinstance(entry, dict) else {}


def _darken_hex(hex_color: str, factor: float = 0.85) -> str:
    s = hex_color.strip().lstrip("#")
    if len(s) != 6:
        return hex_color
    try:
        r = max(0, min(255, int(round(int(s[0:2], 16) * factor))))
        g = max(0, min(255, int(round(int(s[2:4], 16) * factor))))
        b = max(0, min(255, int(round(int(s[4:6], 16) * factor))))
        return f"#{r:02X}{g:02X}{b:02X}"
    except ValueError:
        return hex_color


def _lighten_hex(hex_color: str, mix: float = 0.16) -> str:
    s = hex_color.strip().lstrip("#")
    if len(s) != 6:
        return hex_color
    try:
        r = max(0, min(255, int(round(int(s[0:2], 16) + (255 - int(s[0:2], 16)) * mix))))
        g = max(0, min(255, int(round(int(s[2:4], 16) + (255 - int(s[2:4], 16)) * mix))))
        b = max(0, min(255, int(round(int(s[4:6], 16) + (255 - int(s[4:6], 16)) * mix))))
        return f"#{r:02X}{g:02X}{b:02X}"
    except ValueError:
        return hex_color


def extract_spec_cues(
    art_spec: dict[str, Any] | None,
    prompt: str | None = None,
) -> tuple[dict[str, str], dict[str, bool]]:
    """Extract explicit palette hex codes and gear toggles from art_spec & prompt."""
    spec = art_spec if isinstance(art_spec, dict) else {}
    palette_str = str(spec.get("palette") or "")
    combined_text = " ".join(
        str(spec.get(k) or "")
        for k in ("archetype", "silhouette", "outfit_gear", "palette", "signature_props", "mood", "extra_notes")
    )
    if prompt:
        combined_text = f"{combined_text} {prompt}"
    low = combined_text.lower()

    flags = {
        "unequipped": any(
            tok in low
            for tok in (
                "unequipped",
                "no weapon",
                "no tool",
                "empty hands",
                "bare hands",
                "无装备",
                "空手",
                "没有任何装备",
                "新手",
            )
        ),
        "no_backpack": any(
            tok in low
            for tok in (
                "no backpack",
                "no cape",
                "without cape",
                "without pack",
                "clean smooth back",
                "无背包",
                "无披风",
                "素背",
            )
        ),
        "bareheaded": any(
            tok in low
            for tok in (
                "bareheaded",
                "no helmet",
                "no hat",
                "无头盔",
                "不戴帽",
            )
        ),
    }

    role_keywords: list[tuple[str, tuple[str, ...]]] = [
        ("hair", ("hair", "chestnut", "brunette", "blonde", "发", "头发")),
        ("torso", ("linen", "tunic", "shirt", "coat", "robe", "wool", "chestplate", "armor", "cloth", "cream", "上衣", "外套", "麻布", "衣")),
        ("legs", ("slate", "trouser", "pants", "denim", "greaves", "leg", "裤", "下装")),
        ("boots", ("boot", "shoe", "cedar", "leather", "sole", "oak", "鞋", "靴")),
        ("accent", ("hemp", "belt", "cord", "scarf", "copper", "terracotta", "rune", "amber", "crimson", "gold", "腰带", "围巾", "符文")),
        ("skin", ("skin", "peach", "face", "肤")),
        ("eye", ("eye", "pupil", "iris", "眼")),
    ]

    extracted: dict[str, str] = {}
    search_sources = [palette_str, combined_text]
    for src in search_sources:
        if not src:
            continue
        for chunk in re.split(r"[,;。\n]+", src):
            hexes = _HEX_COLOR_RE.findall(chunk)
            if not hexes:
                continue
            c_low = chunk.lower()
            hx = hexes[0].upper()
            matched_role = False
            for role, kws in role_keywords:
                if role not in extracted and any(kw in c_low for kw in kws):
                    extracted[role] = hx
                    matched_role = True
                    break
            if not matched_role:
                for fallback_role in ("torso", "legs", "boots", "accent", "hair"):
                    if fallback_role not in extracted:
                        extracted[fallback_role] = hx
                        break

    return extracted, flags


def _merge_humanoid_palette(
    style_chipset: str,
    palette_override: dict[str, str] | None,
    spec_palette: dict[str, str],
) -> dict[str, str]:
    defaults_by_style: dict[str, dict[str, str]] = {
        "sunlit-cedar-voxel": {
            "skin": "#F0C49A",
            "skin_shade": "#E2B286",
            "hair": "#7A4A2E",
            "hair_dark": "#5E3620",
            "eye": "#232A36",
            "eye_white": "#F7F3EA",
            "torso": "#EAE0CA",
            "torso_trim": "#D8C9AE",
            "legs": "#4F5961",
            "boots": "#8C583A",
            "sole": "#4B3021",
            "accent": "#C85A32",
            "belt": "#9B7650",
            "metal": "#C98C4B",
            "glow": "#E8A838",
        },
        "crisp-minecraft-voxel": {
            "skin": "#F1C39B",
            "skin_shade": "#DFA97E",
            "hair": "#633D22",
            "hair_dark": "#4B2C16",
            "eye": "#2B4EA8",
            "eye_white": "#F8F8F8",
            "torso": "#2FA4B8",
            "torso_trim": "#238394",
            "legs": "#3B4D9B",
            "boots": "#3D3D42",
            "sole": "#252529",
            "accent": "#D97736",
            "belt": "#6E4C2E",
            "metal": "#C8CDD6",
            "glow": "#5CE1E6",
        },
        "cozy-storybook-lowpoly": {
            "skin": "#F5CCB0",
            "skin_shade": "#E7B494",
            "hair": "#8B5A3C",
            "hair_dark": "#6E432A",
            "eye": "#2A2422",
            "eye_white": "#FFFBF4",
            "torso": "#7FA06B",
            "torso_trim": "#F4EAD5",
            "legs": "#6A5C52",
            "boots": "#C9955B",
            "sole": "#6F4E37",
            "accent": "#D97A58",
            "belt": "#B57947",
            "metal": "#D6945A",
            "glow": "#F2C572",
            "cheek": "#EB9C8A",
            "scarf": "#D97A58",
            "hat": "#6BA8A9",
        },
        "dark-dungeon-voxel": {
            "skin": "#D7B79E",
            "skin_shade": "#BE9D84",
            "hair": "#2E3138",
            "hair_dark": "#1D2026",
            "eye": "#F2A541",
            "eye_white": "#3A3F4B",
            "torso": "#343B47",
            "torso_trim": "#6B7685",
            "legs": "#262B33",
            "boots": "#474E59",
            "sole": "#1B1E24",
            "accent": "#737D8C",
            "belt": "#4D423A",
            "metal": "#7B8696",
            "glow": "#F2A541",
        },
    }
    pal = dict(defaults_by_style.get(style_chipset, defaults_by_style[DEFAULT_STYLE_CHIPSET]))

    # Concept-sampled palette (if provided and no explicit spec palette overrides it)
    if palette_override:
        if palette_override.get("torso"):
            pal["torso"] = palette_override["torso"]
            pal["torso_trim"] = _darken_hex(palette_override["torso"], 0.88)
        if palette_override.get("legs"):
            pal["legs"] = palette_override["legs"]
        if palette_override.get("accent"):
            pal["accent"] = palette_override["accent"]
        if palette_override.get("head") and style_chipset != "dark-dungeon-voxel":
            pal["skin"] = palette_override["head"]
            pal["skin_shade"] = _darken_hex(palette_override["head"], 0.90)

    # Explicit art_spec hex colors always win over generic concept-band averages
    for key, hx in spec_palette.items():
        if key == "torso":
            pal["torso"] = hx
            pal["torso_trim"] = _darken_hex(hx, 0.90)
        elif key == "hair":
            pal["hair"] = hx
            pal["hair_dark"] = _darken_hex(hx, 0.78)
        elif key == "skin":
            pal["skin"] = hx
            pal["skin_shade"] = _darken_hex(hx, 0.90)
        elif key == "legs":
            pal["legs"] = hx
        elif key == "boots":
            pal["boots"] = hx
            pal["sole"] = _darken_hex(hx, 0.58)
        elif key == "accent":
            pal["accent"] = hx
            pal["belt"] = hx
            if "scarf" in pal:
                pal["scarf"] = hx
        elif key == "eye":
            pal["eye"] = hx
    return pal


def _build_sunlit_cedar_humanoid(
    h: float,
    pal: dict[str, str],
    flags: dict[str, bool],
) -> dict[str, Any]:
    u = h / 1.8
    r_mat = 0.88

    head_boxes: list[dict[str, Any]] = [
        # Base head & neck bridge
        {"center": [0.0, 1.54 * u, 0.0], "size": [0.42 * u, 0.40 * u, 0.40 * u], "color": pal["skin"], "roughness": r_mat},
        {"center": [0.0, 1.33 * u, 0.0], "size": [0.18 * u, 0.10 * u, 0.18 * u], "color": pal["skin_shade"], "roughness": r_mat},
        # Expressive voxel eyes & brows
        {"center": [-0.095 * u, 1.54 * u, 0.205 * u], "size": [0.08 * u, 0.075 * u, 0.025 * u], "color": pal["eye_white"], "roughness": 0.75},
        {"center": [0.095 * u, 1.54 * u, 0.205 * u], "size": [0.08 * u, 0.075 * u, 0.025 * u], "color": pal["eye_white"], "roughness": 0.75},
        {"center": [-0.085 * u, 1.535 * u, 0.218 * u], "size": [0.05 * u, 0.055 * u, 0.02 * u], "color": pal["eye"], "roughness": 0.65},
        {"center": [0.085 * u, 1.535 * u, 0.218 * u], "size": [0.05 * u, 0.055 * u, 0.02 * u], "color": pal["eye"], "roughness": 0.65},
        {"center": [-0.095 * u, 1.605 * u, 0.21 * u], "size": [0.09 * u, 0.028 * u, 0.025 * u], "color": pal["hair_dark"], "roughness": r_mat},
        {"center": [0.095 * u, 1.605 * u, 0.21 * u], "size": [0.09 * u, 0.028 * u, 0.025 * u], "color": pal["hair_dark"], "roughness": r_mat},
        {"center": [0.0, 1.48 * u, 0.208 * u], "size": [0.055 * u, 0.045 * u, 0.025 * u], "color": pal["skin_shade"], "roughness": r_mat},
        # Layered chestnut hair crown, bangs, sideburns & back hair
        {"center": [0.0, 1.745 * u, -0.01 * u], "size": [0.46 * u, 0.11 * u, 0.45 * u], "color": pal["hair"], "roughness": r_mat},
        {"center": [0.0, 1.68 * u, 0.195 * u], "size": [0.43 * u, 0.09 * u, 0.06 * u], "color": pal["hair"], "roughness": r_mat},
        {"center": [-0.09 * u, 1.645 * u, 0.215 * u], "size": [0.16 * u, 0.065 * u, 0.045 * u], "color": pal["hair_dark"], "roughness": r_mat},
        {"center": [0.11 * u, 1.655 * u, 0.215 * u], "size": [0.14 * u, 0.055 * u, 0.045 * u], "color": pal["hair"], "roughness": r_mat},
        {"center": [0.0, 1.56 * u, -0.205 * u], "size": [0.45 * u, 0.34 * u, 0.06 * u], "color": pal["hair_dark"], "roughness": r_mat},
        {"center": [0.215 * u, 1.60 * u, -0.04 * u], "size": [0.05 * u, 0.22 * u, 0.34 * u], "color": pal["hair"], "roughness": r_mat},
        {"center": [-0.215 * u, 1.60 * u, -0.04 * u], "size": [0.05 * u, 0.22 * u, 0.34 * u], "color": pal["hair"], "roughness": r_mat},
    ]

    torso_boxes: list[dict[str, Any]] = [
        # Main tunic torso
        {"center": [0.0, 1.03 * u, 0.0], "size": [0.46 * u, 0.58 * u, 0.28 * u], "color": pal["torso"], "roughness": 0.90},
        # Open collar & shoulder yoke
        {"center": [0.0, 1.29 * u, 0.145 * u], "size": [0.16 * u, 0.08 * u, 0.03 * u], "color": pal["skin"], "roughness": r_mat},
        {"center": [-0.12 * u, 1.29 * u, 0.142 * u], "size": [0.10 * u, 0.08 * u, 0.03 * u], "color": pal["torso_trim"], "roughness": 0.90},
        {"center": [0.12 * u, 1.29 * u, 0.142 * u], "size": [0.10 * u, 0.08 * u, 0.03 * u], "color": pal["torso_trim"], "roughness": 0.90},
        # Waist cord / belt & lower tunic hem
        {"center": [0.0, 0.84 * u, 0.0], "size": [0.485 * u, 0.07 * u, 0.305 * u], "color": pal["belt"], "roughness": 0.92},
        {"center": [0.0, 0.72 * u, 0.0], "size": [0.47 * u, 0.14 * u, 0.29 * u], "color": pal["torso_trim"], "roughness": 0.90},
    ]
    if not flags.get("unequipped") and not flags.get("no_backpack"):
        torso_boxes.extend([
            {"center": [0.0, 1.04 * u, -0.20 * u], "size": [0.34 * u, 0.36 * u, 0.14 * u], "color": pal["boots"], "roughness": 0.90},
            {"center": [0.0, 1.16 * u, -0.21 * u], "size": [0.36 * u, 0.11 * u, 0.15 * u], "color": pal["accent"], "roughness": 0.88},
        ])

    def _arm_boxes(side: float) -> list[dict[str, Any]]:
        ax = side * 0.32 * u
        return [
            # Top-to-bottom order matches FirstPersonHandView: sleeve -> cuff -> forearm -> hand
            {"center": [ax, 1.18 * u, 0.0], "size": [0.17 * u, 0.22 * u, 0.18 * u], "color": pal["torso"], "roughness": 0.90},
            {"center": [ax, 1.05 * u, 0.0], "size": [0.185 * u, 0.06 * u, 0.195 * u], "color": pal["torso_trim"], "roughness": 0.90},
            {"center": [ax, 0.91 * u, 0.0], "size": [0.145 * u, 0.24 * u, 0.145 * u], "color": pal["skin"], "roughness": r_mat},
            {"center": [ax, 0.76 * u, 0.0], "size": [0.15 * u, 0.10 * u, 0.15 * u], "color": pal["skin_shade"], "roughness": r_mat},
        ]

    def _leg_boxes(side: float) -> list[dict[str, Any]]:
        lx = side * 0.125 * u
        return [
            {"center": [lx, 0.45 * u, 0.0], "size": [0.19 * u, 0.46 * u, 0.21 * u], "color": pal["legs"], "roughness": 0.92},
            {"center": [lx, 0.23 * u, 0.0], "size": [0.205 * u, 0.07 * u, 0.225 * u], "color": _darken_hex(pal["legs"], 0.85), "roughness": 0.92},
            {"center": [lx, 0.12 * u, 0.015 * u], "size": [0.20 * u, 0.16 * u, 0.24 * u], "color": pal["boots"], "roughness": 0.88},
            {"center": [lx, 0.025 * u, 0.02 * u], "size": [0.21 * u, 0.05 * u, 0.26 * u], "color": pal["sole"], "roughness": 0.94},
        ]

    return {
        "archetype": "humanoid_novice" if flags.get("unequipped") else "humanoid_hero",
        "style_chipset": "sunlit-cedar-voxel",
        "authored_by": "template",
        "height": h,
        "default_bevel": 0.0,
        "parts": [
            {"name": "Torso", "pivot": [0.0, 1.00 * u, 0.0], "boxes": torso_boxes},
            {"name": "Head", "pivot": [0.0, 1.32 * u, 0.0], "boxes": head_boxes},
            {"name": "ArmL", "pivot": [0.32 * u, 1.25 * u, 0.0], "boxes": _arm_boxes(1.0)},
            {"name": "ArmR", "pivot": [-0.32 * u, 1.25 * u, 0.0], "boxes": _arm_boxes(-1.0)},
            {"name": "LegL", "pivot": [0.125 * u, 0.68 * u, 0.0], "boxes": _leg_boxes(1.0)},
            {"name": "LegR", "pivot": [-0.125 * u, 0.68 * u, 0.0], "boxes": _leg_boxes(-1.0)},
        ],
    }


def _build_crisp_mc_humanoid(
    h: float,
    pal: dict[str, str],
    flags: dict[str, bool],
) -> dict[str, Any]:
    # Classic 1:2.2 strict orthogonal Minecraft proportions (zero bevels)
    u = h / 1.8
    r_mat = 0.94

    head_boxes: list[dict[str, Any]] = [
        # Crisp cubic head (0.46u cube)
        {"center": [0.0, 1.56 * u, 0.0], "size": [0.46 * u, 0.46 * u, 0.46 * u], "color": pal["skin"], "roughness": r_mat},
        # Classic crisp 2-pixel rectangular eyes (sclera + iris)
        {"center": [-0.115 * u, 1.56 * u, 0.236 * u], "size": [0.115 * u, 0.058 * u, 0.014 * u], "color": pal["eye_white"], "roughness": r_mat},
        {"center": [0.115 * u, 1.56 * u, 0.236 * u], "size": [0.115 * u, 0.058 * u, 0.014 * u], "color": pal["eye_white"], "roughness": r_mat},
        {"center": [-0.086 * u, 1.56 * u, 0.244 * u], "size": [0.058 * u, 0.058 * u, 0.012 * u], "color": pal["eye"], "roughness": r_mat},
        {"center": [0.086 * u, 1.56 * u, 0.244 * u], "size": [0.058 * u, 0.058 * u, 0.012 * u], "color": pal["eye"], "roughness": r_mat},
        # Classic nose & mouth pixel block
        {"center": [0.0, 1.50 * u, 0.236 * u], "size": [0.08 * u, 0.045 * u, 0.014 * u], "color": pal["skin_shade"], "roughness": r_mat},
        {"center": [0.0, 1.44 * u, 0.236 * u], "size": [0.14 * u, 0.04 * u, 0.014 * u], "color": _darken_hex(pal["skin_shade"], 0.78), "roughness": r_mat},
        # Classic 2nd-layer orthogonal hair cap (proud by 0.02u)
        {"center": [0.0, 1.765 * u, 0.0], "size": [0.49 * u, 0.09 * u, 0.49 * u], "color": pal["hair"], "roughness": r_mat},
        {"center": [0.0, 1.70 * u, 0.238 * u], "size": [0.48 * u, 0.075 * u, 0.025 * u], "color": pal["hair"], "roughness": r_mat},
        {"center": [-0.21 * u, 1.64 * u, 0.238 * u], "size": [0.07 * u, 0.065 * u, 0.025 * u], "color": pal["hair_dark"], "roughness": r_mat},
        {"center": [0.21 * u, 1.64 * u, 0.238 * u], "size": [0.07 * u, 0.065 * u, 0.025 * u], "color": pal["hair_dark"], "roughness": r_mat},
        {"center": [0.0, 1.58 * u, -0.238 * u], "size": [0.485 * u, 0.36 * u, 0.028 * u], "color": pal["hair_dark"], "roughness": r_mat},
        {"center": [0.238 * u, 1.63 * u, -0.05 * u], "size": [0.028 * u, 0.22 * u, 0.38 * u], "color": pal["hair"], "roughness": r_mat},
        {"center": [-0.238 * u, 1.63 * u, -0.05 * u], "size": [0.028 * u, 0.22 * u, 0.38 * u], "color": pal["hair"], "roughness": r_mat},
    ]

    torso_boxes: list[dict[str, Any]] = [
        {"center": [0.0, 1.00 * u, 0.0], "size": [0.46 * u, 0.66 * u, 0.24 * u], "color": pal["torso"], "roughness": r_mat},
        {"center": [0.0, 1.30 * u, 0.125 * u], "size": [0.16 * u, 0.06 * u, 0.016 * u], "color": pal["skin"], "roughness": r_mat},
        {"center": [0.0, 0.72 * u, 0.0], "size": [0.475 * u, 0.08 * u, 0.255 * u], "color": pal["torso_trim"], "roughness": r_mat},
    ]
    if not flags.get("unequipped"):
        torso_boxes.append(
            {"center": [0.0, 0.79 * u, 0.0], "size": [0.48 * u, 0.065 * u, 0.26 * u], "color": pal["belt"], "roughness": r_mat}
        )

    def _arm_boxes(side: float) -> list[dict[str, Any]]:
        ax = side * 0.33 * u
        return [
            {"center": [ax, 1.21 * u, 0.0], "size": [0.20 * u, 0.24 * u, 0.20 * u], "color": pal["torso"], "roughness": r_mat},
            {"center": [ax, 1.07 * u, 0.0], "size": [0.212 * u, 0.055 * u, 0.212 * u], "color": pal["torso_trim"], "roughness": r_mat},
            {"center": [ax, 0.89 * u, 0.0], "size": [0.195 * u, 0.30 * u, 0.195 * u], "color": pal["skin"], "roughness": r_mat},
            {"center": [ax, 0.70 * u, 0.0], "size": [0.198 * u, 0.09 * u, 0.198 * u], "color": pal["skin_shade"], "roughness": r_mat},
        ]

    def _leg_boxes(side: float) -> list[dict[str, Any]]:
        lx = side * 0.115 * u
        return [
            {"center": [lx, 0.42 * u, 0.0], "size": [0.22 * u, 0.52 * u, 0.22 * u], "color": pal["legs"], "roughness": r_mat},
            {"center": [lx, 0.11 * u, 0.0], "size": [0.225 * u, 0.12 * u, 0.23 * u], "color": pal["boots"], "roughness": r_mat},
            {"center": [lx, 0.025 * u, 0.0], "size": [0.228 * u, 0.05 * u, 0.235 * u], "color": pal["sole"], "roughness": r_mat},
        ]

    return {
        "archetype": "humanoid_novice" if flags.get("unequipped") else "humanoid_hero",
        "style_chipset": "crisp-minecraft-voxel",
        "authored_by": "template",
        "height": h,
        "default_bevel": 0.0,
        "parts": [
            {"name": "Torso", "pivot": [0.0, 1.00 * u, 0.0], "boxes": torso_boxes},
            {"name": "Head", "pivot": [0.0, 1.33 * u, 0.0], "boxes": head_boxes},
            {"name": "ArmL", "pivot": [0.33 * u, 1.28 * u, 0.0], "boxes": _arm_boxes(1.0)},
            {"name": "ArmR", "pivot": [-0.33 * u, 1.28 * u, 0.0], "boxes": _arm_boxes(-1.0)},
            {"name": "LegL", "pivot": [0.115 * u, 0.67 * u, 0.0], "boxes": _leg_boxes(1.0)},
            {"name": "LegR", "pivot": [-0.115 * u, 0.67 * u, 0.0], "boxes": _leg_boxes(-1.0)},
        ],
    }


def _build_cozy_lowpoly_humanoid(
    h: float,
    pal: dict[str, str],
    flags: dict[str, bool],
) -> dict[str, Any]:
    # 1:2.4 warm hand-painted storybook low-poly with beveled forms, cylinders, cones & spheres
    u = h / 1.8
    r_mat = 0.82
    cheek = pal.get("cheek", "#EB9C8A")
    scarf = pal.get("scarf", pal["accent"])
    hat_col = pal.get("hat", "#6BA8A9")

    head_boxes: list[dict[str, Any]] = [
        # Softly chamfered rounded head + warm neck cylinder
        {"center": [0.0, 1.53 * u, 0.0], "size": [0.44 * u, 0.41 * u, 0.42 * u], "color": pal["skin"], "roughness": r_mat, "shape": "box", "bevel": 0.065 * u, "bevel_segments": 2},
        {"center": [0.0, 1.31 * u, 0.0], "size": [0.17 * u, 0.11 * u, 0.17 * u], "color": pal["skin_shade"], "roughness": r_mat, "shape": "cylinder", "segments": 8},
        # Expressive storybook round eyes + rosy cheeks
        {"center": [-0.095 * u, 1.53 * u, 0.20 * u], "size": [0.062 * u, 0.072 * u, 0.04 * u], "color": pal["eye"], "roughness": 0.45, "shape": "sphere", "segments": 8},
        {"center": [0.095 * u, 1.53 * u, 0.20 * u], "size": [0.062 * u, 0.072 * u, 0.04 * u], "color": pal["eye"], "roughness": 0.45, "shape": "sphere", "segments": 8},
        {"center": [-0.145 * u, 1.465 * u, 0.195 * u], "size": [0.07 * u, 0.042 * u, 0.03 * u], "color": cheek, "roughness": 0.85, "shape": "sphere", "segments": 6},
        {"center": [0.145 * u, 1.465 * u, 0.195 * u], "size": [0.07 * u, 0.042 * u, 0.03 * u], "color": cheek, "roughness": 0.85, "shape": "sphere", "segments": 6},
        # Sculpted soft hair dome + side tufts + bangs
        {"center": [0.0, 1.65 * u, -0.02 * u], "size": [0.49 * u, 0.25 * u, 0.47 * u], "color": pal["hair"], "roughness": r_mat, "shape": "sphere", "segments": 10},
        {"center": [-0.09 * u, 1.66 * u, 0.16 * u], "size": [0.22 * u, 0.10 * u, 0.12 * u], "color": pal["hair"], "roughness": r_mat, "shape": "sphere", "segments": 8, "rotation_deg": [0, 0, 10]},
        {"center": [0.10 * u, 1.665 * u, 0.16 * u], "size": [0.20 * u, 0.095 * u, 0.11 * u], "color": pal["hair_dark"], "roughness": r_mat, "shape": "sphere", "segments": 8, "rotation_deg": [0, 0, -8]},
        {"center": [0.0, 1.53 * u, -0.19 * u], "size": [0.45 * u, 0.26 * u, 0.14 * u], "color": pal["hair_dark"], "roughness": r_mat, "shape": "box", "bevel": 0.04 * u, "bevel_segments": 1},
    ]
    if not flags.get("bareheaded") and not flags.get("unequipped"):
        # Oversized cozy storybook knit beanie + wool pom-pom
        head_boxes.extend([
            {"center": [0.0, 1.685 * u, -0.02 * u], "size": [0.51 * u, 0.11 * u, 0.49 * u], "color": pal["torso_trim"], "roughness": 0.90, "shape": "cylinder", "segments": 10, "top_scale": 0.94, "rotation_deg": [-6, 0, 0]},
            {"center": [0.0, 1.76 * u, -0.04 * u], "size": [0.44 * u, 0.15 * u, 0.42 * u], "color": hat_col, "roughness": 0.88, "shape": "cone", "segments": 10, "top_scale": 0.35, "rotation_deg": [-10, 0, 0]},
            {"center": [0.0, 1.845 * u, -0.06 * u], "size": [0.095 * u, 0.095 * u, 0.095 * u], "color": pal["torso_trim"], "roughness": 0.92, "shape": "sphere", "segments": 8},
        ])

    torso_boxes: list[dict[str, Any]] = [
        # Tapered A-line cozy tunic / coat
        {"center": [0.0, 1.00 * u, 0.0], "size": [0.49 * u, 0.56 * u, 0.32 * u], "color": pal["torso"], "roughness": r_mat, "shape": "box", "top_scale": 0.80, "bevel": 0.03 * u, "bevel_segments": 1},
        # Flared warm wool hem skirt
        {"center": [0.0, 0.72 * u, 0.0], "size": [0.52 * u, 0.14 * u, 0.35 * u], "color": pal["torso_trim"], "roughness": 0.88, "shape": "box", "top_scale": 0.92, "bevel": 0.02 * u, "bevel_segments": 1},
    ]
    if flags.get("unequipped"):
        # Simple open linen collar & plain matte hemp waist cord (no scarf, no metal buckle)
        torso_boxes.extend([
            {"center": [0.0, 1.26 * u, 0.125 * u], "size": [0.15 * u, 0.08 * u, 0.04 * u], "color": pal["skin"], "roughness": r_mat, "shape": "box", "bevel": 0.01 * u},
            {"center": [0.0, 0.84 * u, 0.0], "size": [0.485 * u, 0.055 * u, 0.325 * u], "color": pal["belt"], "roughness": 0.92, "shape": "box", "bevel": 0.012 * u},
        ])
    else:
        # Plush cozy collar / knit scarf + draped scarf tail + leather belt with copper buckle
        torso_boxes.extend([
            {"center": [0.0, 1.27 * u, 0.0], "size": [0.40 * u, 0.12 * u, 0.32 * u], "color": scarf, "roughness": 0.90, "shape": "cylinder", "segments": 10, "top_scale": 0.92},
            {"center": [0.11 * u, 1.14 * u, 0.16 * u], "size": [0.11 * u, 0.22 * u, 0.06 * u], "color": scarf, "roughness": 0.90, "shape": "box", "bevel": 0.015 * u, "rotation_deg": [8, 0, -10]},
            {"center": [0.0, 0.84 * u, 0.0], "size": [0.49 * u, 0.07 * u, 0.33 * u], "color": pal["belt"], "roughness": 0.85, "shape": "box", "bevel": 0.014 * u},
            {"center": [0.0, 0.84 * u, 0.17 * u], "size": [0.09 * u, 0.08 * u, 0.04 * u], "color": pal["metal"], "roughness": 0.45, "metallic": 0.30, "shape": "box", "bevel": 0.01 * u},
        ])

    def _arm_boxes(side: float) -> list[dict[str, Any]]:
        ax = side * 0.31 * u
        return [
            # Tapered puffed storybook sleeve -> knit cuff -> rounded forearm -> rounded hand
            {"center": [ax, 1.17 * u, 0.0], "size": [0.18 * u, 0.24 * u, 0.18 * u], "color": pal["torso"], "roughness": r_mat, "shape": "cylinder", "segments": 8, "top_scale": 0.85},
            {"center": [ax, 1.04 * u, 0.0], "size": [0.195 * u, 0.065 * u, 0.195 * u], "color": pal["torso_trim"], "roughness": 0.88, "shape": "cylinder", "segments": 8, "top_scale": 1.0},
            {"center": [ax, 0.90 * u, 0.0], "size": [0.135 * u, 0.24 * u, 0.135 * u], "color": pal["skin"], "roughness": r_mat, "shape": "capsule", "segments": 8},
            {"center": [ax, 0.76 * u, 0.0], "size": [0.14 * u, 0.12 * u, 0.14 * u], "color": pal["skin_shade"], "roughness": r_mat, "shape": "sphere", "segments": 8},
        ]

    def _leg_boxes(side: float) -> list[dict[str, Any]]:
        lx = side * 0.125 * u
        return [
            {"center": [lx, 0.45 * u, 0.0], "size": [0.175 * u, 0.46 * u, 0.175 * u], "color": pal["legs"], "roughness": 0.88, "shape": "cylinder", "segments": 8, "top_scale": 1.08},
            {"center": [lx, 0.23 * u, 0.0], "size": [0.205 * u, 0.08 * u, 0.205 * u], "color": pal["torso_trim"], "roughness": 0.90, "shape": "cylinder", "segments": 8, "top_scale": 1.06},
            {"center": [lx, 0.11 * u, 0.02 * u], "size": [0.20 * u, 0.16 * u, 0.25 * u], "color": pal["boots"], "roughness": 0.84, "shape": "box", "top_scale": 0.84, "bevel": 0.028 * u, "bevel_segments": 1},
            {"center": [lx, 0.025 * u, 0.025 * u], "size": [0.21 * u, 0.05 * u, 0.265 * u], "color": pal["sole"], "roughness": 0.92, "shape": "box", "bevel": 0.012 * u},
        ]

    return {
        "archetype": "humanoid_novice" if flags.get("unequipped") else "humanoid_hero",
        "style_chipset": "cozy-storybook-lowpoly",
        "authored_by": "template",
        "height": h,
        "default_bevel": 0.02 * u,
        "default_bevel_segments": 1,
        "parts": [
            {"name": "Torso", "pivot": [0.0, 1.00 * u, 0.0], "boxes": torso_boxes},
            {"name": "Head", "pivot": [0.0, 1.32 * u, 0.0], "boxes": head_boxes},
            {"name": "ArmL", "pivot": [0.31 * u, 1.24 * u, 0.0], "boxes": _arm_boxes(1.0)},
            {"name": "ArmR", "pivot": [-0.31 * u, 1.24 * u, 0.0], "boxes": _arm_boxes(-1.0)},
            {"name": "LegL", "pivot": [0.125 * u, 0.67 * u, 0.0], "boxes": _leg_boxes(1.0)},
            {"name": "LegR", "pivot": [-0.125 * u, 0.67 * u, 0.0], "boxes": _leg_boxes(-1.0)},
        ],
    }


def _build_dark_dungeon_humanoid(
    h: float,
    pal: dict[str, str],
    flags: dict[str, bool],
) -> dict[str, Any]:
    # 1:2.6 sturdy dungeon-delver voxel with beveled forged iron plates & glowing rune inlays
    u = h / 1.8
    r_cloth = 0.90
    r_iron = 0.52
    m_iron = 0.48
    glow = pal.get("glow", "#F2A541")
    iron = pal.get("metal", "#7B8696")

    head_boxes: list[dict[str, Any]] = [
        {"center": [0.0, 1.55 * u, 0.0], "size": [0.40 * u, 0.39 * u, 0.39 * u], "color": pal["skin"], "roughness": r_cloth},
        {"center": [0.0, 1.34 * u, 0.0], "size": [0.20 * u, 0.11 * u, 0.20 * u], "color": pal["hair_dark"], "roughness": r_cloth},
        # Restrained glowing dungeon eyes under brow
        {"center": [-0.09 * u, 1.55 * u, 0.202 * u], "size": [0.075 * u, 0.045 * u, 0.025 * u], "color": glow, "emission": glow, "emission_strength": 2.0, "roughness": 0.4},
        {"center": [0.09 * u, 1.55 * u, 0.202 * u], "size": [0.075 * u, 0.045 * u, 0.025 * u], "color": glow, "emission": glow, "emission_strength": 2.0, "roughness": 0.4},
    ]
    if flags.get("bareheaded"):
        head_boxes.extend([
            {"center": [0.0, 1.75 * u, -0.01 * u], "size": [0.44 * u, 0.11 * u, 0.43 * u], "color": pal["hair"], "roughness": r_cloth},
            {"center": [0.0, 1.58 * u, -0.20 * u], "size": [0.43 * u, 0.33 * u, 0.06 * u], "color": pal["hair_dark"], "roughness": r_cloth},
            {"center": [0.0, 1.66 * u, 0.195 * u], "size": [0.42 * u, 0.06 * u, 0.04 * u], "color": iron, "roughness": r_iron, "metallic": m_iron, "bevel": 0.008 * u},
        ])
    else:
        # Forged iron dungeon helm / deep shadow cowl + brow ridge
        head_boxes.extend([
            {"center": [0.0, 1.74 * u, -0.01 * u], "size": [0.46 * u, 0.14 * u, 0.46 * u], "color": iron, "roughness": r_iron, "metallic": m_iron, "bevel": 0.016 * u},
            {"center": [0.0, 1.62 * u, 0.215 * u], "size": [0.44 * u, 0.07 * u, 0.06 * u], "color": iron, "roughness": r_iron, "metallic": m_iron, "bevel": 0.012 * u},
            {"center": [0.0, 1.57 * u, -0.21 * u], "size": [0.45 * u, 0.36 * u, 0.08 * u], "color": pal["torso"], "roughness": r_cloth, "bevel": 0.012 * u},
            {"center": [0.215 * u, 1.57 * u, -0.02 * u], "size": [0.07 * u, 0.34 * u, 0.40 * u], "color": pal["torso"], "roughness": r_cloth, "bevel": 0.01 * u},
            {"center": [-0.215 * u, 1.57 * u, -0.02 * u], "size": [0.07 * u, 0.34 * u, 0.40 * u], "color": pal["torso"], "roughness": r_cloth, "bevel": 0.01 * u},
            {"center": [0.0, 1.83 * u, 0.0], "size": [0.10 * u, 0.09 * u, 0.42 * u], "color": iron, "roughness": r_iron, "metallic": m_iron, "shape": "wedge", "bevel": 0.01 * u},
        ])

    torso_boxes: list[dict[str, Any]] = [
        # Heavy slate under-armor + beveled hammered iron breastplate
        {"center": [0.0, 1.03 * u, 0.0], "size": [0.48 * u, 0.60 * u, 0.30 * u], "color": pal["torso"], "roughness": r_cloth, "bevel": 0.01 * u},
        {"center": [0.0, 1.09 * u, 0.02 * u], "size": [0.46 * u, 0.40 * u, 0.31 * u], "color": iron, "roughness": r_iron, "metallic": m_iron, "bevel": 0.016 * u},
        # Glowing arcane rune inlay on chestplate
        {"center": [0.0, 1.10 * u, 0.185 * u], "size": [0.09 * u, 0.13 * u, 0.03 * u], "color": glow, "emission": glow, "emission_strength": 2.3, "roughness": 0.35, "rotation_deg": [0, 0, 45]},
        # Riveted dungeon belt + dark armored tassets
        {"center": [0.0, 0.82 * u, 0.0], "size": [0.51 * u, 0.08 * u, 0.33 * u], "color": pal["belt"], "roughness": 0.86, "bevel": 0.01 * u},
        {"center": [0.0, 0.82 * u, 0.175 * u], "size": [0.11 * u, 0.09 * u, 0.04 * u], "color": iron, "roughness": r_iron, "metallic": m_iron},
        {"center": [0.0, 0.70 * u, 0.0], "size": [0.46 * u, 0.16 * u, 0.31 * u], "color": pal["legs"], "roughness": r_cloth, "bevel": 0.01 * u},
    ]

    def _arm_boxes(side: float) -> list[dict[str, Any]]:
        ax = side * 0.335 * u
        return [
            # Angled forged pauldron (sleeve top) -> iron vambrace cuff -> armored forearm -> gauntlet
            {"center": [ax + side * 0.005 * u, 1.24 * u, 0.0], "size": [0.21 * u, 0.15 * u, 0.23 * u], "color": iron, "roughness": r_iron, "metallic": m_iron, "shape": "wedge", "rotation_deg": [0, side * -90, 0], "bevel": 0.012 * u},
            {"center": [ax, 1.07 * u, 0.0], "size": [0.18 * u, 0.22 * u, 0.18 * u], "color": pal["torso"], "roughness": r_cloth, "bevel": 0.008 * u},
            {"center": [ax, 0.90 * u, 0.0], "size": [0.19 * u, 0.16 * u, 0.19 * u], "color": iron, "roughness": r_iron, "metallic": m_iron, "bevel": 0.012 * u},
            {"center": [ax, 0.76 * u, 0.0], "size": [0.165 * u, 0.12 * u, 0.165 * u], "color": pal["legs"], "roughness": 0.85, "bevel": 0.01 * u},
        ]

    def _leg_boxes(side: float) -> list[dict[str, Any]]:
        lx = side * 0.13 * u
        return [
            {"center": [lx, 0.45 * u, 0.0], "size": [0.20 * u, 0.46 * u, 0.22 * u], "color": pal["legs"], "roughness": r_cloth, "bevel": 0.008 * u},
            {"center": [lx, 0.38 * u, 0.115 * u], "size": [0.15 * u, 0.12 * u, 0.05 * u], "color": iron, "roughness": r_iron, "metallic": m_iron, "bevel": 0.01 * u},
            {"center": [lx, 0.13 * u, 0.015 * u], "size": [0.22 * u, 0.18 * u, 0.25 * u], "color": iron, "roughness": r_iron, "metallic": m_iron, "bevel": 0.012 * u},
            {"center": [lx, 0.025 * u, 0.02 * u], "size": [0.23 * u, 0.05 * u, 0.27 * u], "color": pal["sole"], "roughness": 0.94},
        ]

    return {
        "archetype": "humanoid_novice" if flags.get("unequipped") else "humanoid_hero",
        "style_chipset": "dark-dungeon-voxel",
        "authored_by": "template",
        "height": h,
        "default_bevel": 0.01 * u,
        "default_bevel_segments": 1,
        "parts": [
            {"name": "Torso", "pivot": [0.0, 1.02 * u, 0.0], "boxes": torso_boxes},
            {"name": "Head", "pivot": [0.0, 1.34 * u, 0.0], "boxes": head_boxes},
            {"name": "ArmL", "pivot": [0.345 * u, 1.26 * u, 0.0], "boxes": _arm_boxes(1.0)},
            {"name": "ArmR", "pivot": [-0.345 * u, 1.26 * u, 0.0], "boxes": _arm_boxes(-1.0)},
            {"name": "LegL", "pivot": [0.13 * u, 0.68 * u, 0.0], "boxes": _leg_boxes(1.0)},
            {"name": "LegR", "pivot": [-0.13 * u, 0.68 * u, 0.0], "boxes": _leg_boxes(-1.0)},
        ],
    }


def build_styled_humanoid_blueprint(
    height: float,
    style_chipset: str,
    palette_override: dict[str, str] | None = None,
    art_spec: dict[str, Any] | None = None,
    prompt: str | None = None,
) -> dict[str, Any]:
    cid = normalize_style_chipset(style_chipset) or DEFAULT_STYLE_CHIPSET
    spec_pal, flags = extract_spec_cues(art_spec, prompt=prompt)
    pal = _merge_humanoid_palette(cid, palette_override, spec_pal)
    if cid == "crisp-minecraft-voxel":
        return _build_crisp_mc_humanoid(height, pal, flags)
    if cid == "cozy-storybook-lowpoly":
        return _build_cozy_lowpoly_humanoid(height, pal, flags)
    if cid == "dark-dungeon-voxel":
        return _build_dark_dungeon_humanoid(height, pal, flags)
    return _build_sunlit_cedar_humanoid(height, pal, flags)


def apply_style_chipset_to_non_humanoid(
    blueprint: dict[str, Any],
    style_chipset: str,
) -> dict[str, Any]:
    """Adapt non-hero archetypes (slime, companion_bot, villager, goblin, golem, quadruped) to the active Style Bible."""
    cid = normalize_style_chipset(style_chipset) or DEFAULT_STYLE_CHIPSET
    bp = json.loads(json.dumps(blueprint))
    bp["style_chipset"] = cid
    bp.setdefault("authored_by", "template")
    h = max(0.5, float(bp.get("height") or 1.6))
    u = h / 1.8

    if cid == "crisp-minecraft-voxel":
        bp["default_bevel"] = 0.0
        for part in bp.get("parts") or []:
            for box in part.get("boxes") or []:
                box["roughness"] = 0.94
                box["bevel"] = 0.0
                box["metallic"] = 0.0
    elif cid == "cozy-storybook-lowpoly":
        bp["default_bevel"] = round(0.022 * u, 4)
        bp["default_bevel_segments"] = 1
        for part in bp.get("parts") or []:
            pname = str(part.get("name", ""))
            for idx, box in enumerate(part.get("boxes") or []):
                box["roughness"] = min(0.86, float(box.get("roughness", 0.85)))
                if box.get("color"):
                    box["color"] = _lighten_hex(str(box["color"]), 0.12)
                s = box.get("size") or [0.2, 0.2, 0.2]
                if pname == "Head" and idx > 0 and max(float(v) for v in s) <= 0.18 * u:
                    box.setdefault("shape", "sphere")
                    box.setdefault("segments", 8)
                elif pname in {"LegL", "LegR", "ArmL", "ArmR"} and idx == 0:
                    box.setdefault("shape", "cylinder")
                    box.setdefault("segments", 8)
                    box.setdefault("top_scale", 1.05)
    elif cid == "dark-dungeon-voxel":
        bp["default_bevel"] = round(0.01 * u, 4)
        bp["default_bevel_segments"] = 1
        for part in bp.get("parts") or []:
            pname = str(part.get("name", ""))
            for idx, box in enumerate(part.get("boxes") or []):
                col = str(box.get("color") or "#666666")
                if box.get("emission_strength", 0.0) > 0:
                    box["color"] = "#F2A541"
                    box["emission"] = "#F2A541"
                    box["emission_strength"] = max(2.0, float(box["emission_strength"]))
                elif pname == "Head" and idx in {1, 2}:
                    # Eyes get restrained amber dungeon glow
                    box["color"] = "#F2A541"
                    box["emission"] = "#F2A541"
                    box["emission_strength"] = 1.9
                else:
                    box["color"] = _darken_hex(col, 0.62)
                    if idx == 0 and pname in {"Torso", "Head"}:
                        box["metallic"] = 0.35
                        box["roughness"] = 0.58
    else:
        bp["default_bevel"] = 0.0
    return bp


# ---------------------------------------------------------------------------
# Pure-Python rich primitive triangulator (fallback when Blender is absent)
# ---------------------------------------------------------------------------

def _euler_xyz_matrix(rx_deg: float, ry_deg: float, rz_deg: float) -> tuple[tuple[float, float, float], ...]:
    rx, ry, rz = math.radians(rx_deg), math.radians(ry_deg), math.radians(rz_deg)
    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)
    # R = Rz * Ry * Rx (matches Blender XYZ Euler)
    return (
        (cy * cz, cz * sx * sy - cx * sz, cx * cz * sy + sx * sz),
        (cy * sz, cx * cz + sx * sy * sz, cx * sy * sz - cz * sx),
        (-sy, cy * sx, cx * cy),
    )


def _apply_rot(m: tuple[tuple[float, float, float], ...], p: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = p
    return (
        m[0][0] * x + m[0][1] * y + m[0][2] * z,
        m[1][0] * x + m[1][1] * y + m[1][2] * z,
        m[2][0] * x + m[2][1] * y + m[2][2] * z,
    )


def _face_normal(p0: tuple[float, float, float], p1: tuple[float, float, float], p2: tuple[float, float, float]) -> tuple[float, float, float]:
    ux, uy, uz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
    vx, vy, vz = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
    nx, ny, nz = uy * vz - uz * vy, uz * vx - ux * vz, ux * vy - uy * vx
    ln = math.sqrt(nx * nx + ny * ny + nz * nz)
    if ln < 1e-9:
        return (0.0, 1.0, 0.0)
    return (nx / ln, ny / ln, nz / ln)


def _emit_poly(
    verts: list[tuple[float, float, float]],
    pos: list[float],
    nrm: list[float],
    uvs: list[float],
    idx: list[int],
) -> None:
    if len(verts) < 3:
        return
    n = _face_normal(verts[0], verts[1], verts[2])
    base = len(pos) // 3
    for vx, vy, vz in verts:
        pos.extend((vx, vy, vz))
        nrm.extend(n)
        uvs.extend(((vx + 0.5) % 1.0, (vy + 0.5) % 1.0))
    for i in range(1, len(verts) - 1):
        idx.extend((base, base + i, base + i + 1))


def triangulate_primitive_py(
    box: dict[str, Any],
    pivot: tuple[float, float, float],
    default_bevel: float = 0.0,
) -> tuple[list[float], list[float], list[float], list[int]]:
    """Build triangulated mesh buffers (positions, normals, uvs, indices) in glTF Y-up space."""
    shape = str(box.get("shape") or "box").strip().lower()
    c = box.get("center") or [0.0, 0.0, 0.0]
    s = box.get("size") or [0.2, 0.2, 0.2]
    cx, cy, cz = float(c[0]), float(c[1]), float(c[2])
    sx, sy, sz = max(1e-4, float(s[0])), max(1e-4, float(s[1])), max(1e-4, float(s[2]))
    hx, hy, hz = sx * 0.5, sy * 0.5, sz * 0.5
    px, py, pz = pivot
    top_scale_raw = box.get("top_scale")
    segments = max(5, min(24, int(box.get("segments", 8) or 8)))
    bevel = float(box.get("bevel", default_bevel if shape == "box" else 0.0) or 0.0)
    rot_deg = box.get("rotation_deg") or [0.0, 0.0, 0.0]
    rx, ry, rz = (
        float(rot_deg[0]) if len(rot_deg) > 0 else 0.0,
        float(rot_deg[1]) if len(rot_deg) > 1 else 0.0,
        float(rot_deg[2]) if len(rot_deg) > 2 else 0.0,
    )
    has_rot = abs(rx) > 1e-6 or abs(ry) > 1e-6 or abs(rz) > 1e-6
    rot_m = _euler_xyz_matrix(rx, ry, rz) if has_rot else None
    ox, oy, oz = cx - px, cy - py, cz - pz

    def _xform(p: tuple[float, float, float]) -> tuple[float, float, float]:
        q = _apply_rot(rot_m, p) if rot_m is not None else p
        return (q[0] + ox, q[1] + oy, q[2] + oz)

    local_faces: list[list[tuple[float, float, float]]] = []

    if shape in {"cylinder", "cone"}:
        ts = float(top_scale_raw) if top_scale_raw is not None else (0.0 if shape == "cone" else 1.0)
        ts = max(0.0, min(2.5, ts))
        bot_ring = [
            (hx * math.cos(2.0 * math.pi * i / segments), -hy, hz * math.sin(2.0 * math.pi * i / segments))
            for i in range(segments)
        ]
        if ts < 1e-4:
            apex = (0.0, hy, 0.0)
            for i in range(segments):
                j = (i + 1) % segments
                local_faces.append([bot_ring[j], bot_ring[i], apex])
            local_faces.append(list(bot_ring))
        else:
            top_ring = [
                (hx * ts * math.cos(2.0 * math.pi * i / segments), hy, hz * ts * math.sin(2.0 * math.pi * i / segments))
                for i in range(segments)
            ]
            for i in range(segments):
                j = (i + 1) % segments
                local_faces.append([bot_ring[j], bot_ring[i], top_ring[i], top_ring[j]])
            local_faces.append(list(reversed(top_ring)))
            local_faces.append(list(bot_ring))
    elif shape in {"sphere", "capsule"}:
        rings = max(4, min(12, segments // 2 + 2))
        cap_r = min(hx, hz)
        half_body = max(0.0, hy - cap_r) if shape == "capsule" else 0.0
        ring_verts: list[list[tuple[float, float, float]]] = []
        for r in range(1, rings):
            phi = math.pi * r / rings  # 0 (top) .. pi (bottom)
            sin_p = math.sin(phi)
            cos_p = math.cos(phi)
            if shape == "capsule":
                y_val = (half_body if cos_p >= 0 else -half_body) + cos_p * min(cap_r, hy)
            else:
                y_val = hy * cos_p
            row = [
                (hx * sin_p * math.cos(2.0 * math.pi * i / segments), y_val, hz * sin_p * math.sin(2.0 * math.pi * i / segments))
                for i in range(segments)
            ]
            ring_verts.append(row)
        top_pole = (0.0, hy, 0.0)
        bot_pole = (0.0, -hy, 0.0)
        for i in range(segments):
            j = (i + 1) % segments
            local_faces.append([top_pole, ring_verts[0][j], ring_verts[0][i]])
            local_faces.append([bot_pole, ring_verts[-1][i], ring_verts[-1][j]])
        for r in range(len(ring_verts) - 1):
            for i in range(segments):
                j = (i + 1) % segments
                local_faces.append([ring_verts[r][i], ring_verts[r][j], ring_verts[r + 1][j], ring_verts[r + 1][i]])
    elif shape == "wedge":
        # Sloped prism: full height at back (-Z), sloping down to front (+Z)
        v0 = (-hx, -hy, hz)
        v1 = (hx, -hy, hz)
        v2 = (hx, -hy, -hz)
        v3 = (-hx, -hy, -hz)
        v4 = (-hx, hy, -hz)
        v5 = (hx, hy, -hz)
        local_faces = [
            [v0, v3, v2, v1],  # bottom
            [v3, v4, v5, v2],  # back
            [v0, v1, v5, v4],  # sloped front
            [v0, v4, v3],      # left
            [v1, v2, v5],      # right
        ]
    else:
        ts = float(top_scale_raw) if top_scale_raw is not None else 1.0
        ts = max(0.05, min(2.5, ts))
        b = min(bevel, min(sx, sy, sz) * 0.38) if bevel > 1e-4 and abs(ts - 1.0) < 1e-4 else 0.0
        if b > 1e-4:
            # 24-vertex exact chamfered cuboid (6 main faces + 12 edge bevels + 8 corner tris)
            ix, iy, iz = hx - b, hy - b, hz - b
            # Helper for outward-oriented quads/tris on chamfered box
            def _f(pts: list[tuple[float, float, float]]) -> None:
                # Ensure outward orientation relative to center (0,0,0)
                n = _face_normal(pts[0], pts[1], pts[2])
                cx_f = sum(p[0] for p in pts) / len(pts)
                cy_f = sum(p[1] for p in pts) / len(pts)
                cz_f = sum(p[2] for p in pts) / len(pts)
                if n[0] * cx_f + n[1] * cy_f + n[2] * cz_f < 0:
                    pts = list(reversed(pts))
                local_faces.append(pts)

            # 6 inset main faces
            _f([(-ix, -iy, hz), (ix, -iy, hz), (ix, iy, hz), (-ix, iy, hz)])
            _f([(ix, -iy, -hz), (-ix, -iy, -hz), (-ix, iy, -hz), (ix, iy, -hz)])
            _f([(hx, -iy, iz), (hx, -iy, -iz), (hx, iy, -iz), (hx, iy, iz)])
            _f([(-hx, -iy, -iz), (-hx, -iy, iz), (-hx, iy, iz), (-hx, iy, -iz)])
            _f([(-ix, hy, iz), (ix, hy, iz), (ix, hy, -iz), (-ix, hy, -iz)])
            _f([(-ix, -hy, -iz), (ix, -hy, -iz), (ix, -hy, iz), (-ix, -hy, iz)])
            # 12 beveled edges
            for sy_s in (-1.0, 1.0):
                _f([(-ix, sy_s * hy, iz), (ix, sy_s * hy, iz), (ix, sy_s * iy, hz), (-ix, sy_s * iy, hz)])
                _f([(-ix, sy_s * hy, -iz), (ix, sy_s * hy, -iz), (ix, sy_s * iy, -hz), (-ix, sy_s * iy, -hz)])
            for sx_s in (-1.0, 1.0):
                _f([(sx_s * hx, iy, -iz), (sx_s * hx, iy, iz), (sx_s * ix, hy, iz), (sx_s * ix, hy, -iz)])
                _f([(sx_s * hx, -iy, -iz), (sx_s * hx, -iy, iz), (sx_s * ix, -hy, iz), (sx_s * ix, -hy, -iz)])
                _f([(sx_s * hx, -iy, iz), (sx_s * hx, iy, iz), (sx_s * ix, iy, hz), (sx_s * ix, -iy, hz)])
                _f([(sx_s * hx, -iy, -iz), (sx_s * hx, iy, -iz), (sx_s * ix, iy, -hz), (sx_s * ix, -iy, -hz)])
            # 8 corner triangles
            for sx_s in (-1.0, 1.0):
                for sy_s in (-1.0, 1.0):
                    for sz_s in (-1.0, 1.0):
                        _f([
                            (sx_s * hx, sy_s * iy, sz_s * iz),
                            (sx_s * ix, sy_s * hy, sz_s * iz),
                            (sx_s * ix, sy_s * iy, sz_s * hz),
                        ])
        else:
            tx, tz = hx * ts, hz * ts
            local_faces = [
                [(-hx, -hy, hz), (hx, -hy, hz), (tx, hy, tz), (-tx, hy, tz)],
                [(hx, -hy, -hz), (-hx, -hy, -hz), (-tx, hy, -tz), (tx, hy, -tz)],
                [(hx, -hy, hz), (hx, -hy, -hz), (tx, hy, -tz), (tx, hy, tz)],
                [(-hx, -hy, -hz), (-hx, -hy, hz), (-tx, hy, tz), (-tx, hy, -tz)],
                [(-tx, hy, tz), (tx, hy, tz), (tx, hy, -tz), (-tx, hy, -tz)],
                [(-hx, -hy, -hz), (hx, -hy, -hz), (hx, -hy, hz), (-hx, -hy, hz)],
            ]

    pos: list[float] = []
    nrm: list[float] = []
    uvs: list[float] = []
    idx: list[int] = []
    for f in local_faces:
        _emit_poly([_xform(p) for p in f], pos, nrm, uvs, idx)
    return pos, nrm, uvs, idx
