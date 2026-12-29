#!/usr/bin/env python3
"""Voxel / Low-Poly 3D character pipeline for Everyone's Game (Blender 5.3 + pure-Python glTF fallback)."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
from providers_3d import ProviderNotConfiguredError, generate_glb_with_provider, get_provider_statuses
from sync_assets import atomic_write_bytes, load_manifest, save_manifest

_SLUG_RE = re.compile(r"^[a-z0-9_]+$")


def _load_entities(root: Path) -> list[dict[str, Any]]:
    p = root / "data" / "entities.json"
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    ent_dir = root / "entities"
    if ent_dir.is_dir():
        records: list[dict[str, Any]] = []
        for f in sorted(ent_dir.glob("*.json")):
            data = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(data, list):
                records.extend(item for item in data if isinstance(item, dict))
            elif isinstance(data, dict):
                records.append(data)
        return records
    return []


def _save_entities(root: Path, entities: list[dict[str, Any]]) -> None:
    p = root / "data" / "entities.json"
    if p.is_file() or not (root / "entities").is_dir():
        atomic_write_bytes(p, (json.dumps(entities, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        return
    ent_dir = root / "entities"
    for ent in entities:
        key = str(ent.get("key") or "").strip()
        if not key:
            continue
        atomic_write_bytes(ent_dir / f"{key}.json", (json.dumps(ent, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def _find_entity(entities: list[dict[str, Any]], key: str) -> dict[str, Any] | None:
    for ent in entities:
        if ent.get("key") == key:
            return ent
    return None


def _entity_model_slug(ent: dict[str, Any]) -> str:
    slug = str(ent.get("model") or ent.get("sprite") or ent.get("key") or "entity").strip()
    return slug if _SLUG_RE.match(slug) else re.sub(r"[^a-z0-9_]+", "_", slug.lower()).strip("_") or "entity"


def upsert_manifest_model(
    root: Path,
    name: str,
    rel_path: str,
    style: str = "voxel_lowpoly",
    triangles: int = 0,
    parts: list[str] | None = None,
    source: str = "local_voxel_blender",
) -> None:
    manifest = load_manifest(root)
    by_name = {item["name"]: item for item in manifest.get("models", []) if "name" in item}
    by_name[name] = {
        "name": name,
        "path": rel_path,
        "format": "glb",
        "style": style,
        "triangles": triangles,
        "parts": parts or [],
        "source": source,
    }
    manifest["models"] = list(by_name.values())
    save_manifest(root, manifest)


def upsert_manifest_concept(
    root: Path,
    name: str,
    rel_path: str,
    size: list[int],
    source: str = "manual",
) -> None:
    manifest = load_manifest(root)
    by_name = {item["name"]: item for item in manifest.get("concepts", []) if "name" in item}
    by_name[name] = {
        "name": name,
        "path": rel_path,
        "size": size,
        "source": source,
    }
    manifest["concepts"] = list(by_name.values())
    save_manifest(root, manifest)


def _sample_band_color(img: Image.Image, y0_frac: float, y1_frac: float, fallback: str) -> str:
    rgba = img.convert("RGBA")
    w, h = rgba.size
    if w == 0 or h == 0:
        return fallback
    bg = rgba.getpixel((0, 0))
    y0 = max(0, int(h * y0_frac))
    y1 = min(h, max(y0 + 1, int(h * y1_frac)))
    r_sum = g_sum = b_sum = count = 0
    step_x = max(1, w // 24)
    step_y = max(1, (y1 - y0) // 16)
    for y in range(y0, y1, step_y):
        for x in range(0, w, step_x):
            r, g, b, a = rgba.getpixel((x, y))
            if a < 40:
                continue
            if abs(r - bg[0]) < 18 and abs(g - bg[1]) < 18 and abs(b - bg[2]) < 18:
                continue
            r_sum += r
            g_sum += g
            b_sum += b
            count += 1
    if count == 0:
        return fallback
    return f"#{r_sum // count:02x}{g_sum // count:02x}{b_sum // count:02x}"


def extract_palette_from_image(img_path: Path | None, defaults: dict[str, str]) -> dict[str, str]:
    if not img_path or not img_path.is_file():
        return dict(defaults)
    try:
        with Image.open(img_path) as img:
            return {
                "head": _sample_band_color(img, 0.08, 0.36, defaults["head"]),
                "torso": _sample_band_color(img, 0.36, 0.70, defaults["torso"]),
                "legs": _sample_band_color(img, 0.70, 0.96, defaults["legs"]),
                "accent": defaults["accent"],
                "eye": defaults["eye"],
            }
    except Exception:
        return dict(defaults)


def _infer_archetype(entity_key: str, category: str, style: str) -> str:
    if style and style != "auto":
        return style
    k = entity_key.lower()
    if "companion" in k or category == "companion":
        return "companion_bot"
    if "elder" in k or "villager" in k or category == "npc":
        return "villager_npc"
    if "slime" in k:
        return "slime_cube"
    if "goblin" in k:
        return "goblin_raider"
    if "golem" in k:
        return "stone_golem"
    if category == "creature":
        return "quadruped_beast"
    return "humanoid_hero"


def build_voxel_blueprint(
    entity_key: str,
    category: str,
    height: float,
    style: str = "auto",
    palette_override: dict[str, str] | None = None,
) -> dict[str, Any]:
    arch = _infer_archetype(entity_key, category, style)
    h = max(0.5, float(height or 1.6))

    default_palettes: dict[str, dict[str, str]] = {
        "humanoid_hero": {"head": "#F0C49A", "torso": "#3C6E9C", "legs": "#473A31", "accent": "#C85A32", "eye": "#1E2638"},
        "companion_bot": {"head": "#4EA8DE", "torso": "#2F6D80", "legs": "#234957", "accent": "#7BF1A8", "eye": "#7BF1A8"},
        "villager_npc": {"head": "#E8BE96", "torso": "#8C583A", "legs": "#593A28", "accent": "#D49B38", "eye": "#261F18"},
        "slime_cube": {"head": "#6BCB77", "torso": "#4D9E58", "legs": "#3B7A43", "accent": "#A8F0AE", "eye": "#182419"},
        "goblin_raider": {"head": "#6A994E", "torso": "#7F5539", "legs": "#4A3525", "accent": "#B08968", "eye": "#F2C14E"},
        "stone_golem": {"head": "#7D8597", "torso": "#5C677D", "legs": "#475063", "accent": "#57CC99", "eye": "#80ED99"},
        "quadruped_beast": {"head": "#A47148", "torso": "#8B5E34", "legs": "#6F4518", "accent": "#D4A373", "eye": "#1B1B1B"},
    }
    pal = dict(default_palettes.get(arch, default_palettes["humanoid_hero"]))
    if palette_override:
        pal.update(palette_override)

    parts: list[dict[str, Any]] = []

    if arch == "slime_cube":
        s = h
        parts = [
            {
                "name": "Torso",
                "pivot": [0.0, s * 0.5, 0.0],
                "boxes": [
                    {"center": [0.0, s * 0.5, 0.0], "size": [s * 0.95, s * 0.85, s * 0.95], "color": pal["head"], "roughness": 0.45},
                    {"center": [0.0, s * 0.48, 0.0], "size": [s * 0.55, s * 0.5, s * 0.55], "color": pal["torso"], "roughness": 0.6},
                ],
            },
            {
                "name": "Head",
                "pivot": [0.0, s * 0.58, 0.0],
                "boxes": [
                    {"center": [-s * 0.18, s * 0.58, s * 0.48], "size": [s * 0.14, s * 0.14, s * 0.06], "color": pal["eye"]},
                    {"center": [s * 0.18, s * 0.58, s * 0.48], "size": [s * 0.14, s * 0.14, s * 0.06], "color": pal["eye"]},
                    {"center": [0.0, s * 0.94, 0.0], "size": [s * 0.35, s * 0.12, s * 0.35], "color": pal["accent"], "roughness": 0.4},
                ],
            },
        ]
    elif arch == "companion_bot":
        u = h / 1.2
        parts = [
            {
                "name": "Torso",
                "pivot": [0.0, 0.55 * u, 0.0],
                "boxes": [
                    {"center": [0.0, 0.56 * u, 0.0], "size": [0.42 * u, 0.38 * u, 0.32 * u], "color": pal["torso"]},
                    {"center": [0.0, 0.56 * u, 0.17 * u], "size": [0.16 * u, 0.16 * u, 0.04 * u], "color": pal["accent"], "emission": pal["accent"], "emission_strength": 1.6},
                    {"center": [0.0, 0.25 * u, 0.0], "size": [0.22 * u, 0.16 * u, 0.22 * u], "color": pal["legs"]},
                ],
            },
            {
                "name": "Head",
                "pivot": [0.0, 0.78 * u, 0.0],
                "boxes": [
                    {"center": [0.0, 0.96 * u, 0.0], "size": [0.46 * u, 0.38 * u, 0.42 * u], "color": pal["head"]},
                    {"center": [-0.1 * u, 0.97 * u, 0.22 * u], "size": [0.09 * u, 0.09 * u, 0.04 * u], "color": pal["eye"], "emission": pal["eye"], "emission_strength": 1.5},
                    {"center": [0.1 * u, 0.97 * u, 0.22 * u], "size": [0.09 * u, 0.09 * u, 0.04 * u], "color": pal["eye"], "emission": pal["eye"], "emission_strength": 1.5},
                    {"center": [0.0, 1.21 * u, 0.0], "size": [0.06 * u, 0.14 * u, 0.06 * u], "color": pal["accent"]},
                ],
            },
            {"name": "ArmL", "pivot": [0.28 * u, 0.7 * u, 0.0], "boxes": [{"center": [0.29 * u, 0.54 * u, 0.0], "size": [0.12 * u, 0.32 * u, 0.12 * u], "color": pal["head"]}]},
            {"name": "ArmR", "pivot": [-0.28 * u, 0.7 * u, 0.0], "boxes": [{"center": [-0.29 * u, 0.54 * u, 0.0], "size": [0.12 * u, 0.32 * u, 0.12 * u], "color": pal["head"]}]},
        ]
    elif arch == "quadruped_beast":
        u = h
        parts = [
            {
                "name": "Torso",
                "pivot": [0.0, 0.55 * u, 0.0],
                "boxes": [
                    {"center": [0.0, 0.55 * u, 0.0], "size": [0.46 * u, 0.38 * u, 0.78 * u], "color": pal["torso"]},
                    {"center": [0.0, 0.62 * u, -0.45 * u], "size": [0.12 * u, 0.12 * u, 0.18 * u], "color": pal["accent"]},
                ],
            },
            {
                "name": "Head",
                "pivot": [0.0, 0.72 * u, 0.38 * u],
                "boxes": [
                    {"center": [0.0, 0.76 * u, 0.52 * u], "size": [0.36 * u, 0.34 * u, 0.34 * u], "color": pal["head"]},
                    {"center": [-0.1 * u, 0.8 * u, 0.7 * u], "size": [0.07 * u, 0.07 * u, 0.04 * u], "color": pal["eye"]},
                    {"center": [0.1 * u, 0.8 * u, 0.7 * u], "size": [0.07 * u, 0.07 * u, 0.04 * u], "color": pal["eye"]},
                ],
            },
            {"name": "LegL", "pivot": [0.15 * u, 0.38 * u, 0.25 * u], "boxes": [
                {"center": [0.15 * u, 0.19 * u, 0.25 * u], "size": [0.14 * u, 0.38 * u, 0.14 * u], "color": pal["legs"]},
                {"center": [-0.15 * u, 0.19 * u, -0.25 * u], "size": [0.14 * u, 0.38 * u, 0.14 * u], "color": pal["legs"]},
            ]},
            {"name": "LegR", "pivot": [-0.15 * u, 0.38 * u, 0.25 * u], "boxes": [
                {"center": [-0.15 * u, 0.19 * u, 0.25 * u], "size": [0.14 * u, 0.38 * u, 0.14 * u], "color": pal["legs"]},
                {"center": [0.15 * u, 0.19 * u, -0.25 * u], "size": [0.14 * u, 0.38 * u, 0.14 * u], "color": pal["legs"]},
            ]},
        ]
    else:
        # Articulated humanoid / villager / goblin / golem
        u = h / 1.8
        bulk = 1.28 if arch == "stone_golem" else (0.88 if arch == "goblin_raider" else 1.0)
        head_boxes = [
            {"center": [0.0, 1.56 * u, 0.0], "size": [0.42 * u * bulk, 0.42 * u * bulk, 0.42 * u * bulk], "color": pal["head"]},
            {"center": [-0.09 * u * bulk, 1.58 * u, 0.22 * u * bulk], "size": [0.07 * u, 0.07 * u, 0.03 * u], "color": pal["eye"]},
            {"center": [0.09 * u * bulk, 1.58 * u, 0.22 * u * bulk], "size": [0.07 * u, 0.07 * u, 0.03 * u], "color": pal["eye"]},
        ]
        if arch == "humanoid_hero":
            head_boxes.append({"center": [0.0, 1.79 * u, -0.02 * u], "size": [0.46 * u, 0.12 * u, 0.46 * u], "color": pal["accent"]})
        elif arch == "villager_npc":
            head_boxes.append({"center": [0.0, 1.78 * u, 0.0], "size": [0.64 * u, 0.08 * u, 0.64 * u], "color": pal["accent"]})
            head_boxes.append({"center": [0.0, 1.38 * u, 0.18 * u], "size": [0.24 * u, 0.18 * u, 0.08 * u], "color": "#EFE6D8"})
        elif arch == "goblin_raider":
            head_boxes.append({"center": [-0.26 * u, 1.58 * u, 0.0], "size": [0.16 * u, 0.08 * u, 0.08 * u], "color": pal["head"]})
            head_boxes.append({"center": [0.26 * u, 1.58 * u, 0.0], "size": [0.16 * u, 0.08 * u, 0.08 * u], "color": pal["head"]})

        torso_boxes = [
            {"center": [0.0, 1.04 * u, 0.0], "size": [0.46 * u * bulk, 0.62 * u, 0.28 * u * bulk], "color": pal["torso"]},
        ]
        if arch == "humanoid_hero":
            torso_boxes.append({"center": [0.0, 1.02 * u, -0.18 * u], "size": [0.4 * u, 0.56 * u, 0.06 * u], "color": pal["accent"]})
        elif arch == "stone_golem":
            torso_boxes.append({"center": [0.0, 1.1 * u, 0.19 * u], "size": [0.18 * u, 0.18 * u, 0.04 * u], "color": pal["accent"], "emission": pal["accent"], "emission_strength": 1.8})

        arm_r_boxes = [
            {"center": [-0.33 * u * bulk, 1.02 * u, 0.0], "size": [0.18 * u * bulk, 0.58 * u, 0.18 * u * bulk], "color": pal["torso"]},
        ]
        if arch in {"humanoid_hero", "goblin_raider"}:
            arm_r_boxes.append({"center": [-0.33 * u * bulk, 0.74 * u, 0.26 * u], "size": [0.08 * u, 0.08 * u, 0.44 * u], "color": pal["accent"]})

        parts = [
            {"name": "Torso", "pivot": [0.0, 1.04 * u, 0.0], "boxes": torso_boxes},
            {"name": "Head", "pivot": [0.0, 1.35 * u, 0.0], "boxes": head_boxes},
            {"name": "ArmL", "pivot": [0.33 * u * bulk, 1.28 * u, 0.0], "boxes": [{"center": [0.33 * u * bulk, 1.02 * u, 0.0], "size": [0.18 * u * bulk, 0.58 * u, 0.18 * u * bulk], "color": pal["torso"]}]},
            {"name": "ArmR", "pivot": [-0.33 * u * bulk, 1.28 * u, 0.0], "boxes": arm_r_boxes},
            {"name": "LegL", "pivot": [0.12 * u * bulk, 0.72 * u, 0.0], "boxes": [{"center": [0.12 * u * bulk, 0.36 * u, 0.0], "size": [0.2 * u * bulk, 0.72 * u, 0.22 * u * bulk], "color": pal["legs"]}]},
            {"name": "LegR", "pivot": [-0.12 * u * bulk, 0.72 * u, 0.0], "boxes": [{"center": [-0.12 * u * bulk, 0.36 * u, 0.0], "size": [0.2 * u * bulk, 0.72 * u, 0.22 * u * bulk], "color": pal["legs"]}]},
        ]

    return {"archetype": arch, "height": h, "parts": parts}


def _hex_to_rgba_float(hex_color: str) -> list[float]:
    s = hex_color.strip().lstrip("#")
    if len(s) != 6:
        return [0.8, 0.8, 0.8, 1.0]
    return [int(s[0:2], 16) / 255.0, int(s[2:4], 16) / 255.0, int(s[4:6], 16) / 255.0, 1.0]


def _box_mesh_data(cx: float, cy: float, cz: float, sx: float, sy: float, sz: float) -> tuple[list[float], list[float], list[int]]:
    hx, hy, hz = sx * 0.5, sy * 0.5, sz * 0.5
    x0, x1 = cx - hx, cx + hx
    y0, y1 = cy - hy, cy + hy
    z0, z1 = cz - hz, cz + hz
    faces = [
        ((0.0, 0.0, 1.0), [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]),
        ((0.0, 0.0, -1.0), [(x1, y0, z0), (x0, y0, z0), (x0, y1, z0), (x1, y1, z0)]),
        ((1.0, 0.0, 0.0), [(x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1)]),
        ((-1.0, 0.0, 0.0), [(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)]),
        ((0.0, 1.0, 0.0), [(x0, y1, z1), (x1, y1, z1), (x1, y1, z0), (x0, y1, z0)]),
        ((0.0, -1.0, 0.0), [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)]),
    ]
    pos: list[float] = []
    nrm: list[float] = []
    idx: list[int] = []
    for base_i, (normal, corners) in enumerate(faces):
        v0 = base_i * 4
        for vx, vy, vz in corners:
            pos.extend((vx, vy, vz))
            nrm.extend(normal)
        idx.extend((v0, v0 + 1, v0 + 2, v0, v0 + 2, v0 + 3))
    return pos, nrm, idx


def build_glb_pure_python(blueprint: dict[str, Any], output_path: Path) -> dict[str, Any]:
    """Pure-Python binary glTF 2.0 (.glb) writer used when --no-blender is requested or Blender is absent."""
    bin_buf = bytearray()
    buffer_views: list[dict[str, Any]] = []
    accessors: list[dict[str, Any]] = []
    materials: list[dict[str, Any]] = []
    mat_map: dict[str, int] = {}
    meshes: list[dict[str, Any]] = []
    nodes: list[dict[str, Any]] = [{"name": "Root", "children": []}]

    def _append_bin(raw: bytes, target: int) -> int:
        while len(bin_buf) % 4 != 0:
            bin_buf.append(0)
        offset = len(bin_buf)
        bin_buf.extend(raw)
        bv_idx = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(raw), "target": target})
        return bv_idx

    total_tris = 0
    total_verts = 0
    part_names: list[str] = []

    for part in blueprint.get("parts") or []:
        name = str(part.get("name", "Part"))
        part_names.append(name)
        px, py, pz = [float(v) for v in (part.get("pivot") or [0.0, 0.0, 0.0])]
        primitives: list[dict[str, Any]] = []

        for box in part.get("boxes") or []:
            cx, cy, cz = [float(v) for v in (box.get("center") or [0.0, 0.0, 0.0])]
            sx, sy, sz = [float(v) for v in (box.get("size") or [0.2, 0.2, 0.2])]
            col = str(box.get("color") or "#CCCCCC")
            if col not in mat_map:
                mat_map[col] = len(materials)
                materials.append(
                    {
                        "name": f"Mat_{len(materials)}",
                        "pbrMetallicRoughness": {
                            "baseColorFactor": _hex_to_rgba_float(col),
                            "metallicFactor": 0.0,
                            "roughnessFactor": float(box.get("roughness", 0.85)),
                        },
                    }
                )
            pos, nrm, idx = _box_mesh_data(cx - px, cy - py, cz - pz, sx, sy, sz)
            xs, ys, zs = pos[0::3], pos[1::3], pos[2::3]
            bv_pos = _append_bin(struct.pack(f"<{len(pos)}f", *pos), 34962)
            bv_nrm = _append_bin(struct.pack(f"<{len(nrm)}f", *nrm), 34962)
            bv_idx = _append_bin(struct.pack(f"<{len(idx)}H", *idx), 34963)

            acc_pos = len(accessors)
            accessors.append({
                "bufferView": bv_pos,
                "componentType": 5126,
                "count": len(pos) // 3,
                "type": "VEC3",
                "min": [min(xs), min(ys), min(zs)],
                "max": [max(xs), max(ys), max(zs)],
            })
            acc_nrm = len(accessors)
            accessors.append({"bufferView": bv_nrm, "componentType": 5126, "count": len(nrm) // 3, "type": "VEC3"})
            acc_idx = len(accessors)
            accessors.append({"bufferView": bv_idx, "componentType": 5123, "count": len(idx), "type": "SCALAR"})

            primitives.append({"attributes": {"POSITION": acc_pos, "NORMAL": acc_nrm}, "indices": acc_idx, "material": mat_map[col]})
            total_verts += len(pos) // 3
            total_tris += len(idx) // 3

        mesh_idx = len(meshes)
        meshes.append({"name": f"{name}_Mesh", "primitives": primitives})
        node_idx = len(nodes)
        nodes.append({"name": name, "mesh": mesh_idx, "translation": [px, py, pz]})
        nodes[0]["children"].append(node_idx)

    while len(bin_buf) % 4 != 0:
        bin_buf.append(0)

    gltf_json = {
        "asset": {"version": "2.0", "generator": "everyones-game-entity-3d-pipeline"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": materials,
        "bufferViews": buffer_views,
        "accessors": accessors,
        "buffers": [{"byteLength": len(bin_buf)}],
    }
    json_bytes = json.dumps(gltf_json, separators=(",", ":")).encode("utf-8")
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "

    total_len = 12 + 8 + len(json_bytes) + 8 + len(bin_buf)
    glb = bytearray()
    glb.extend(struct.pack("<III", 0x46546C67, 2, total_len))
    glb.extend(struct.pack("<II", len(json_bytes), 0x4E4F534A))
    glb.extend(json_bytes)
    glb.extend(struct.pack("<II", len(bin_buf), 0x004E4942))
    glb.extend(bin_buf)

    atomic_write_bytes(output_path, bytes(glb))
    return {
        "ok": True,
        "triangles": total_tris,
        "vertices": total_verts,
        "parts": sorted(part_names),
        "file_size_bytes": len(glb),
    }


def _run_blender(args: list[str], timeout: float = 90.0) -> dict[str, Any]:
    blender_bin = shutil.which("blender")
    if not blender_bin:
        raise RuntimeError("blender binary not found in PATH")
    script = Path(__file__).resolve().parent / "blender_voxel_builder.py"
    cmd = [blender_bin, "--background", "--factory-startup", "--python", str(script), "--", *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    for line in proc.stdout.splitlines():
        if line.startswith("EG3D_JSON:"):
            return json.loads(line[len("EG3D_JSON:") :])
    if proc.returncode != 0:
        raise RuntimeError(f"Blender failed (rc={proc.returncode}): {(proc.stderr or proc.stdout)[-800:]}")
    raise RuntimeError("Blender finished without EG3D_JSON output")


def cmd_status(root: Path) -> dict[str, Any]:
    entities = _load_entities(root)
    blender_bin = shutil.which("blender")
    blender_ver = None
    if blender_bin:
        try:
            res = subprocess.run([blender_bin, "--version"], capture_output=True, text=True, timeout=5, check=False)
            if res.returncode == 0 and res.stdout:
                blender_ver = res.stdout.splitlines()[0].strip()
        except Exception:
            pass

    ent_status: dict[str, Any] = {}
    for ent in entities:
        key = str(ent.get("key", ""))
        slug = _entity_model_slug(ent)
        model_rel = f"assets/models/entities/{slug}.glb"
        bp_rel = f"assets/models/entities/{slug}.blueprint.json"
        concept_rel = f"assets/concepts/entities/{slug}.png"
        model_abs = root / model_rel
        ent_status[key] = {
            "key": key,
            "model_slug": slug,
            "visual_type": ent.get("visual_type", "sprite_2d"),
            "art_prompt": ent.get("art_prompt") or "",
            "has_model": model_abs.is_file(),
            "model_path": model_rel,
            "model_size_bytes": model_abs.stat().st_size if model_abs.is_file() else 0,
            "has_blueprint": (root / bp_rel).is_file(),
            "blueprint_path": bp_rel,
            "has_concept": (root / concept_rel).is_file(),
            "concept_path": concept_rel,
        }

    return {
        "ok": True,
        "blender_available": blender_bin is not None,
        "blender_version": blender_ver,
        "providers": get_provider_statuses(root),
        "entities": ent_status,
    }


def generate_voxel_for_entity(
    root: Path,
    entity_key: str,
    model_slug: str | None = None,
    style: str = "auto",
    prompt: str | None = None,
    blueprint_json: Path | None = None,
    use_palette_from_concept: bool = True,
    activate: bool = False,
    use_blender: bool = True,
) -> dict[str, Any]:
    entities = _load_entities(root)
    ent = _find_entity(entities, entity_key)
    if ent is None:
        raise ValueError(f"Unknown entity_key: {entity_key}")

    slug = model_slug or _entity_model_slug(ent)
    if not _SLUG_RE.match(slug):
        raise ValueError(f"Invalid model slug: {slug}")

    model_rel = f"assets/models/entities/{slug}.glb"
    bp_rel = f"assets/models/entities/{slug}.blueprint.json"
    model_abs = root / model_rel
    bp_abs = root / bp_rel

    if blueprint_json and blueprint_json.is_file():
        blueprint = json.loads(blueprint_json.read_text(encoding="utf-8"))
    else:
        concept_path = root / "assets" / "concepts" / "entities" / f"{slug}.png"
        sprite_path = root / "assets" / "sprites" / f"{ent.get('sprite') or slug}.png"
        pal_override = None
        if use_palette_from_concept:
            src_img = concept_path if concept_path.is_file() else (sprite_path if sprite_path.is_file() else None)
            if src_img:
                base_bp = build_voxel_blueprint(entity_key, str(ent.get("category", "creature")), float(ent.get("height", 1.6)), style)
                arch = base_bp["archetype"]
                # Sample only if image exists
                pal_override = extract_palette_from_image(
                    src_img,
                    {"head": "#CCCCCC", "torso": "#888888", "legs": "#444444", "accent": "#C85A32", "eye": "#1E2638"},
                )
                if arch == "slime_cube":
                    pal_override["eye"] = "#182419"
        blueprint = build_voxel_blueprint(
            entity_key,
            str(ent.get("category", "creature")),
            float(ent.get("height", 1.6)),
            style=style,
            palette_override=pal_override,
        )

    atomic_write_bytes(bp_abs, (json.dumps(blueprint, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))

    if use_blender and shutil.which("blender"):
        stats = _run_blender(["build", str(bp_abs), str(model_abs)])
        source = "local_voxel_blender"
    else:
        stats = build_glb_pure_python(blueprint, model_abs)
        source = "local_voxel_python"

    upsert_manifest_model(
        root,
        name=slug,
        rel_path=model_rel,
        style=f"voxel:{blueprint.get('archetype', 'custom')}",
        triangles=int(stats.get("triangles", 0)),
        parts=list(stats.get("parts") or []),
        source=source,
    )

    if activate or prompt is not None:
        if activate:
            ent["visual_type"] = "voxel_model"
            ent["model"] = slug
        if prompt is not None and prompt.strip():
            ent["art_prompt"] = prompt.strip()
        _save_entities(root, entities)

    return {
        "ok": True,
        "entity_key": entity_key,
        "model_slug": slug,
        "model_path": model_rel,
        "blueprint_path": bp_rel,
        "source": source,
        **stats,
    }


def normalize_model_for_entity(
    root: Path,
    entity_key: str,
    input_path: Path,
    model_slug: str | None = None,
    target_height: float | None = None,
    target_tris: int = 3000,
    yaw_deg: float = 0.0,
    source: str = "manual_glb",
    activate: bool = False,
) -> dict[str, Any]:
    entities = _load_entities(root)
    ent = _find_entity(entities, entity_key)
    if ent is None:
        raise ValueError(f"Unknown entity_key: {entity_key}")
    slug = model_slug or _entity_model_slug(ent)
    h = float(target_height) if target_height and target_height > 0 else float(ent.get("height", 1.6))
    model_rel = f"assets/models/entities/{slug}.glb"
    model_abs = root / model_rel

    if shutil.which("blender"):
        stats = _run_blender(["normalize", str(input_path), str(model_abs), str(h), str(int(target_tris)), str(float(yaw_deg))])
    else:
        raw = input_path.read_bytes()
        if raw[:4] != b"glTF":
            raise RuntimeError("Blender not found and input is not a .glb file")
        atomic_write_bytes(model_abs, raw)
        stats = {"ok": True, "triangles": 0, "parts": [], "file_size_bytes": len(raw)}

    upsert_manifest_model(
        root,
        name=slug,
        rel_path=model_rel,
        style="model_3d",
        triangles=int(stats.get("triangles", 0)),
        parts=list(stats.get("parts") or []),
        source=source,
    )
    if activate:
        ent["visual_type"] = "model_3d"
        ent["model"] = slug
        _save_entities(root, entities)

    return {"ok": True, "entity_key": entity_key, "model_slug": slug, "model_path": model_rel, **stats}


def generate_with_external_provider(
    root: Path,
    provider: str,
    entity_key: str,
    prompt: str | None = None,
    target_tris: int = 3000,
    activate: bool = False,
) -> dict[str, Any]:
    entities = _load_entities(root)
    ent = _find_entity(entities, entity_key)
    if ent is None:
        raise ValueError(f"Unknown entity_key: {entity_key}")
    slug = _entity_model_slug(ent)
    concept_path = root / "assets" / "concepts" / "entities" / f"{slug}.png"
    used_prompt = (prompt or ent.get("art_prompt") or f"voxel low-poly 3D game character {ent.get('name', entity_key)}").strip()

    raw_glb = generate_glb_with_provider(root, provider, used_prompt, concept_path if concept_path.is_file() else None, target_tris)
    with tempfile.NamedTemporaryFile(prefix=f"{slug}_", suffix=".glb", delete=False) as tf:
        tf.write(raw_glb)
        tmp_path = Path(tf.name)
    try:
        return normalize_model_for_entity(
            root,
            entity_key=entity_key,
            input_path=tmp_path,
            model_slug=slug,
            target_tris=target_tris,
            source=provider,
            activate=activate,
        )
    finally:
        tmp_path.unlink(missing_ok=True)


def generate_starter_models(root: Path, activate: bool = False, use_blender: bool = True) -> dict[str, Any]:
    entities = _load_entities(root)
    results = []
    for ent in entities:
        key = str(ent.get("key", ""))
        if not key:
            continue
        res = generate_voxel_for_entity(
            root,
            entity_key=key,
            use_palette_from_concept=False,
            activate=activate,
            use_blender=use_blender,
        )
        results.append(res)
    return {"ok": True, "count": len(results), "models": results}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="3D Voxel Character Pipeline for Everyone's Game.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_st = sub.add_parser("status")
    p_st.add_argument("--root", type=Path, default=ROOT)
    p_st.add_argument("--project", type=Path, default=None)

    p_vox = sub.add_parser("generate-voxel")
    p_vox.add_argument("--root", type=Path, default=ROOT)
    p_vox.add_argument("--project", type=Path, default=None)
    p_vox.add_argument("--entity-key", required=True)
    p_vox.add_argument("--model-slug", default=None)
    p_vox.add_argument("--style", default="auto")
    p_vox.add_argument("--prompt", default=None)
    p_vox.add_argument("--blueprint-json", type=Path, default=None)
    p_vox.add_argument("--use-palette-from-concept", action="store_true")
    p_vox.add_argument("--activate", action="store_true")
    p_vox.add_argument("--no-blender", action="store_true")

    p_prov = sub.add_parser("generate-provider")
    p_prov.add_argument("--root", type=Path, default=ROOT)
    p_prov.add_argument("--project", type=Path, default=None)
    p_prov.add_argument("--provider", required=True)
    p_prov.add_argument("--entity-key", required=True)
    p_prov.add_argument("--prompt", default=None)
    p_prov.add_argument("--target-tris", type=int, default=3000)
    p_prov.add_argument("--activate", action="store_true")

    p_norm = sub.add_parser("normalize")
    p_norm.add_argument("--root", type=Path, default=ROOT)
    p_norm.add_argument("--project", type=Path, default=None)
    p_norm.add_argument("--entity-key", required=True)
    p_norm.add_argument("--input", type=Path, required=True)
    p_norm.add_argument("--model-slug", default=None)
    p_norm.add_argument("--target-height", type=float, default=None)
    p_norm.add_argument("--target-tris", type=int, default=3000)
    p_norm.add_argument("--yaw-deg", type=float, default=0.0)
    p_norm.add_argument("--activate", action="store_true")

    p_starters = sub.add_parser("generate-starter-models")
    p_starters.add_argument("--root", type=Path, default=ROOT)
    p_starters.add_argument("--project", type=Path, default=None)
    p_starters.add_argument("--activate", action="store_true")
    p_starters.add_argument("--no-blender", action="store_true")

    args = parser.parse_args(argv)
    target_root = args.project.resolve() if args.project is not None else args.root
    try:
        if args.command == "status":
            out = cmd_status(target_root)
        elif args.command == "generate-voxel":
            out = generate_voxel_for_entity(
                target_root,
                entity_key=args.entity_key,
                model_slug=args.model_slug,
                style=args.style,
                prompt=args.prompt,
                blueprint_json=args.blueprint_json,
                use_palette_from_concept=args.use_palette_from_concept,
                activate=args.activate,
                use_blender=not args.no_blender,
            )
        elif args.command == "generate-provider":
            out = generate_with_external_provider(
                target_root,
                provider=args.provider,
                entity_key=args.entity_key,
                prompt=args.prompt,
                target_tris=args.target_tris,
                activate=args.activate,
            )
        elif args.command == "normalize":
            out = normalize_model_for_entity(
                target_root,
                entity_key=args.entity_key,
                input_path=args.input,
                model_slug=args.model_slug,
                target_height=args.target_height,
                target_tris=args.target_tris,
                yaw_deg=args.yaw_deg,
                activate=args.activate,
            )
        else:
            out = generate_starter_models(target_root, activate=args.activate, use_blender=not args.no_blender)
    except ProviderNotConfiguredError as exc:
        print(json.dumps({"ok": False, "code": "provider_not_configured", "provider": exc.provider, "required_env": exc.required_env, "error": str(exc), "hint": exc.hint}, ensure_ascii=False))
        return 2
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1

    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
