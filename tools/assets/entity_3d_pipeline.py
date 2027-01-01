#!/usr/bin/env python3
"""Voxel / Low-Poly 3D character pipeline for Everyone's Game (Blender 5.3 + pure-Python glTF fallback)."""

from __future__ import annotations

import argparse
import base64
import io
import json
import math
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
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from providers_3d import ProviderNotConfiguredError, generate_glb_with_provider, get_provider_statuses
from sync_assets import atomic_write_bytes, load_manifest, save_manifest
import model_inspector
import style_3d_blueprints
from tools.assets.phase_c_contracts import DEFAULT_PRESERVE_RIG, PRESERVE_RIG_MODES

_SLUG_RE = re.compile(r"^[a-z0-9_]+$")


def _emit_progress(stage: str, percent: int, message: str) -> None:
    payload = {
        "stage": stage,
        "percent": max(0, min(100, int(percent))),
        "message": message,
    }
    try:
        sys.stderr.write("EG3D_PROGRESS:" + json.dumps(payload, ensure_ascii=False) + "\n")
        sys.stderr.flush()
    except OSError:
        pass


def _short_key(raw: Any) -> str:
    s = str(raw or "").strip()
    if ":" in s:
        return s.rsplit(":", 1)[-1].strip()
    return s


def _project_extends_base_pack(root: Path) -> bool:
    proj_json = root / "project.json"
    if not proj_json.is_file():
        return False
    try:
        doc = json.loads(proj_json.read_text(encoding="utf-8"))
        return isinstance(doc, dict) and bool(doc.get("extends_base_pack"))
    except Exception:
        return False


def _effective_base_root(root: Path, base_root: Path | None) -> Path | None:
    if base_root is None:
        return None
    try:
        if base_root.resolve() == root.resolve():
            return None
    except OSError:
        if base_root == root:
            return None
    if not _project_extends_base_pack(root):
        return None
    return base_root


def _resolve_existing_asset(root: Path, rel_path: str, base_root: Path | None = None) -> tuple[Path | None, str]:
    proj_cand = root / rel_path
    if proj_cand.is_file():
        return proj_cand, ("project" if _effective_base_root(root, base_root) is not None else "base")
    eff_base = _effective_base_root(root, base_root)
    if eff_base is not None:
        base_cand = eff_base / rel_path
        if base_cand.is_file():
            return base_cand, "base"
    return None, "missing"


def _load_entities(root: Path, base_root: Path | None = None) -> list[dict[str, Any]]:
    p = root / "data" / "entities.json"
    if p.is_file() and not (root / "project.json").is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    proj_records: list[dict[str, Any]] = []
    flat = root / "entities.json"
    if flat.is_file():
        data = json.loads(flat.read_text(encoding="utf-8"))
        if isinstance(data, list):
            proj_records.extend(item for item in data if isinstance(item, dict))
        elif isinstance(data, dict):
            proj_records.append(data)
    ent_dir = root / "entities"
    if ent_dir.is_dir():
        for f in sorted(ent_dir.glob("*.json")):
            data = json.loads(f.read_text(encoding="utf-8"))
            if isinstance(data, list):
                proj_records.extend(item for item in data if isinstance(item, dict))
            elif isinstance(data, dict):
                proj_records.append(data)
    eff_base = _effective_base_root(root, base_root)
    if eff_base is not None and (eff_base / "data" / "entities.json").is_file():
        base_records = json.loads((eff_base / "data" / "entities.json").read_text(encoding="utf-8"))
        out: list[dict[str, Any]] = []
        idx_by_key: dict[str, int] = {}
        for rec in base_records:
            if not isinstance(rec, dict):
                continue
            k = _short_key(rec.get("key"))
            if k:
                idx_by_key[k] = len(out)
            out.append(dict(rec))
        for rec in proj_records:
            k = _short_key(rec.get("key"))
            if not k:
                continue
            if k in idx_by_key:
                merged = dict(out[idx_by_key[k]])
                merged.update(rec)
                out[idx_by_key[k]] = merged
            else:
                idx_by_key[k] = len(out)
                out.append(dict(rec))
        return out
    if proj_records:
        return proj_records
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    return []


def _save_entities(root: Path, entities: list[dict[str, Any]]) -> None:
    p = root / "data" / "entities.json"
    if p.is_file() and not (root / "project.json").is_file():
        atomic_write_bytes(p, (json.dumps(entities, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        return
    if not (root / "entities").is_dir() and not (root / "project.json").is_file():
        atomic_write_bytes(p, (json.dumps(entities, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        return
    ent_dir = root / "entities"
    for ent in entities:
        key = _short_key(ent.get("key"))
        if not key:
            continue
        atomic_write_bytes(ent_dir / f"{key}.json", (json.dumps(ent, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def _save_single_entity(root: Path, ent: dict[str, Any], entities: list[dict[str, Any]]) -> None:
    p = root / "data" / "entities.json"
    if p.is_file() and not (root / "project.json").is_file():
        atomic_write_bytes(p, (json.dumps(entities, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        return
    if not (root / "entities").is_dir() and not (root / "project.json").is_file():
        atomic_write_bytes(p, (json.dumps(entities, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        return
    key = _short_key(ent.get("key"))
    if not key:
        return
    atomic_write_bytes(root / "entities" / f"{key}.json", (json.dumps(ent, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def _find_entity(entities: list[dict[str, Any]], key: str) -> dict[str, Any] | None:
    clean = _short_key(key)
    for ent in entities:
        if ent.get("key") == key or _short_key(ent.get("key")) == clean:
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
    extra: dict[str, Any] | None = None,
) -> None:
    manifest_path = root / "assets" / "manifest.json"
    extra_sections: dict[str, Any] = {}
    if manifest_path.is_file():
        try:
            raw_loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if isinstance(raw_loaded, dict):
                for k, v in raw_loaded.items():
                    if k not in ("textures", "sprites", "icons", "audio", "models", "concepts") and v:
                        extra_sections[k] = v
        except Exception:
            pass
    manifest = load_manifest(root)
    by_name = {item["name"]: item for item in manifest.get("models", []) if "name" in item}
    entry: dict[str, Any] = {
        "name": name,
        "path": rel_path,
        "format": "glb",
        "style": style,
        "triangles": triangles,
        "parts": parts or [],
        "source": source,
    }
    if extra:
        for k, v in extra.items():
            if v is not None and v != "":
                entry[k] = v
    by_name[name] = entry
    manifest["models"] = list(by_name.values())
    saved = save_manifest(root, manifest)
    if extra_sections:
        merged = dict(saved)
        for k, v in extra_sections.items():
            merged[k] = sorted(v, key=lambda x: x.get("name", "")) if isinstance(v, list) else v
        atomic_write_bytes(manifest_path, (json.dumps(merged, indent=2) + "\n").encode("utf-8"))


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
    style_chipset: str | None = None,
    art_spec: dict[str, Any] | None = None,
    prompt: str | None = None,
) -> dict[str, Any]:
    arch = _infer_archetype(entity_key, category, style)
    h = max(0.5, float(height or 1.6))
    resolved_chipset = (
        style_3d_blueprints.normalize_style_chipset(style_chipset)
        or style_3d_blueprints.DEFAULT_STYLE_CHIPSET
    )

    if arch == "humanoid_hero":
        return style_3d_blueprints.build_styled_humanoid_blueprint(
            h,
            resolved_chipset,
            palette_override=palette_override,
            art_spec=art_spec,
            prompt=prompt,
        )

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

    bp_out: dict[str, Any] = {"archetype": arch, "height": h, "parts": parts}
    return style_3d_blueprints.apply_style_chipset_to_non_humanoid(bp_out, resolved_chipset)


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


def _resolve_blueprint_tex_path(texture_root: Path | None, tex_ref: str, textures_map: dict[str, str]) -> Path:
    ref = textures_map.get(tex_ref, tex_ref).strip()
    if not ref:
        raise ValueError("Empty texture reference")
    rel = Path(ref)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError(f"Unsafe texture path: {ref}")
    if texture_root is None:
        raise ValueError(f"Cannot resolve texture '{ref}' without texture_root")
    root_res = texture_root.resolve()
    cand = (root_res / rel).resolve()
    if not cand.is_relative_to(root_res):
        raise ValueError(f"Texture path escapes root: {ref}")
    if not cand.is_file():
        raise FileNotFoundError(f"Texture file not found: {cand}")
    return cand


def _resolve_box_faces_py(
    box: dict[str, Any],
    textures_map: dict[str, str],
    texture_root: Path | None,
    img_size_cache: dict[Path, tuple[int, int]],
) -> list[dict[str, Any]]:
    cx, cy, cz = [float(v) for v in (box.get("center") or [0.0, 0.0, 0.0])]
    sx, sy, sz = [float(v) for v in (box.get("size") or [0.2, 0.2, 0.2])]
    hx, hy, hz = sx * 0.5, sy * 0.5, sz * 0.5
    x0, x1 = cx - hx, cx + hx
    y0, y1 = cy - hy, cy + hy
    z0, z1 = cz - hz, cz + hz

    canonical_faces = [
        ("front", (0.0, 0.0, 1.0), [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]),
        ("back", (0.0, 0.0, -1.0), [(x1, y0, z0), (x0, y0, z0), (x0, y1, z0), (x1, y1, z0)]),
        ("right", (1.0, 0.0, 0.0), [(x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1)]),
        ("left", (-1.0, 0.0, 0.0), [(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)]),
        ("top", (0.0, 1.0, 0.0), [(x0, y1, z1), (x1, y1, z1), (x1, y1, z0), (x0, y1, z0)]),
        ("bottom", (0.0, -1.0, 0.0), [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)]),
    ]

    box_tex = box.get("texture")
    box_uv = box.get("uv")
    box_uv_px = box.get("uv_pixels")
    uv_map = box.get("uv_map") if isinstance(box.get("uv_map"), dict) else {}
    uv_px_map = box.get("uv_pixels_map") if isinstance(box.get("uv_pixels_map"), dict) else {}
    face_textures = box.get("textures") if isinstance(box.get("textures"), dict) else {}

    out: list[dict[str, Any]] = []
    for fname, normal, corners in canonical_faces:
        tex_ref = box_tex
        f_uv = uv_map.get(fname, box_uv)
        f_uv_px = uv_px_map.get(fname, box_uv_px)

        spec = face_textures.get(fname, face_textures.get("all"))
        if isinstance(spec, str):
            tex_ref = spec
        elif isinstance(spec, dict):
            if spec.get("texture"):
                tex_ref = spec.get("texture")
            if spec.get("uv") is not None:
                f_uv = spec.get("uv")
            if spec.get("uv_pixels") is not None:
                f_uv_px = spec.get("uv_pixels")

        tex_path: Path | None = None
        if isinstance(tex_ref, str) and tex_ref.strip():
            tex_path = _resolve_blueprint_tex_path(texture_root, tex_ref, textures_map)

        if f_uv is not None:
            u0, v0, u1, v1 = [float(v) for v in f_uv]
        elif f_uv_px is not None:
            if tex_path is None:
                raise ValueError("uv_pixels requires a texture")
            if tex_path not in img_size_cache:
                with Image.open(tex_path) as im:
                    img_size_cache[tex_path] = (max(1, im.width), max(1, im.height))
            iw, ih = img_size_cache[tex_path]
            px, py, pw, ph = [float(v) for v in f_uv_px]
            u0, v0, u1, v1 = px / iw, py / ih, (px + pw) / iw, (py + ph) / ih
        else:
            u0, v0, u1, v1 = 0.0, 0.0, 1.0, 1.0

        out.append({
            "name": fname,
            "normal": normal,
            "corners": corners,
            "texture_path": tex_path,
            "uv": (u0, v0, u1, v1),
        })
    return out


def build_glb_pure_python(
    blueprint: dict[str, Any],
    output_path: Path,
    texture_root: Path | None = None,
) -> dict[str, Any]:
    """Pure-Python binary glTF 2.0 (.glb) writer with pixel-texture UV support."""
    bin_buf = bytearray()
    buffer_views: list[dict[str, Any]] = []
    accessors: list[dict[str, Any]] = []
    materials: list[dict[str, Any]] = []
    mat_map: dict[tuple[str, float, str, float, str], int] = {}
    images_gltf: list[dict[str, Any]] = []
    textures_gltf: list[dict[str, Any]] = []
    tex_path_to_idx: dict[Path, int] = {}
    img_size_cache: dict[Path, tuple[int, int]] = {}
    meshes: list[dict[str, Any]] = []
    nodes: list[dict[str, Any]] = [{"name": "Root", "children": []}]

    raw_textures = blueprint.get("textures")
    textures_map: dict[str, str] = (
        {str(k): str(v) for k, v in raw_textures.items()} if isinstance(raw_textures, dict) else {}
    )

    def _append_bin(raw: bytes, target: int | None) -> int:
        while len(bin_buf) % 4 != 0:
            bin_buf.append(0)
        offset = len(bin_buf)
        bin_buf.extend(raw)
        bv_idx = len(buffer_views)
        bv: dict[str, Any] = {"buffer": 0, "byteOffset": offset, "byteLength": len(raw)}
        if target is not None:
            bv["target"] = target
        buffer_views.append(bv)
        return bv_idx

    def _get_or_add_texture(tex_path: Path) -> int:
        res_p = tex_path.resolve()
        if res_p in tex_path_to_idx:
            return tex_path_to_idx[res_p]
        raw_png = res_p.read_bytes()
        bv_img = _append_bin(raw_png, None)
        img_idx = len(images_gltf)
        images_gltf.append({"bufferView": bv_img, "mimeType": "image/png", "name": res_p.stem})
        tex_idx = len(textures_gltf)
        textures_gltf.append({"sampler": 0, "source": img_idx})
        tex_path_to_idx[res_p] = tex_idx
        return tex_idx

    def _get_or_add_material(
        col: str,
        rough: float,
        metallic: float,
        em_col: str,
        em_str: float,
        tex_path: Path | None,
    ) -> int:
        tkey = str(tex_path.resolve()) if tex_path is not None else ""
        mkey = (col.lower(), round(rough, 3), round(metallic, 3), em_col.lower(), round(em_str, 3), tkey)
        if mkey in mat_map:
            return mat_map[mkey]
        pbr: dict[str, Any] = {
            "metallicFactor": max(0.0, min(1.0, metallic)),
            "roughnessFactor": max(0.0, min(1.0, rough)),
        }
        if tex_path is not None:
            pbr["baseColorTexture"] = {"index": _get_or_add_texture(tex_path)}
            pbr["baseColorFactor"] = [1.0, 1.0, 1.0, 1.0]
        else:
            pbr["baseColorFactor"] = _hex_to_rgba_float(col)
        mat_def: dict[str, Any] = {"name": f"Mat_{len(materials)}", "pbrMetallicRoughness": pbr}
        if em_str > 0.0 and em_col:
            ef = _hex_to_rgba_float(em_col)
            mat_def["emissiveFactor"] = [min(1.0, ef[0] * em_str), min(1.0, ef[1] * em_str), min(1.0, ef[2] * em_str)]
        mat_idx = len(materials)
        materials.append(mat_def)
        mat_map[mkey] = mat_idx
        return mat_idx

    default_bevel = max(0.0, float(blueprint.get("default_bevel", 0.0) or 0.0))
    total_tris = 0
    total_verts = 0
    part_names: list[str] = []

    for part in blueprint.get("parts") or []:
        name = str(part.get("name", "Part"))
        part_names.append(name)
        px, py, pz = [float(v) for v in (part.get("pivot") or [0.0, 0.0, 0.0])]
        primitives: list[dict[str, Any]] = []

        for box in part.get("boxes") or []:
            col = str(box.get("color") or "#CCCCCC")
            rough = float(box.get("roughness", 0.85))
            metallic = float(box.get("metallic", 0.0))
            em_col = str(box.get("emission") or "")
            em_str = float(box.get("emission_strength", 0.0))
            shape = str(box.get("shape") or "box").strip().lower()
            has_texture = bool(box.get("texture") or box.get("textures"))
            box_bevel = float(box.get("bevel", default_bevel if (shape == "box" and not has_texture) else 0.0) or 0.0)
            has_taper = box.get("top_scale") is not None and abs(float(box.get("top_scale")) - 1.0) > 1e-4
            rot_deg = box.get("rotation_deg")
            has_rot = bool(rot_deg and len(rot_deg) >= 3 and any(abs(float(v)) > 1e-6 for v in rot_deg[:3]))
            use_rich_prim = (shape != "box") or (not has_texture and (box_bevel > 1e-4 or has_taper or has_rot))

            if use_rich_prim:
                mid = _get_or_add_material(col, rough, metallic, em_col, em_str, None)
                pos, nrm, uvs, idx = style_3d_blueprints.triangulate_primitive_py(
                    box,
                    (px, py, pz),
                    default_bevel=default_bevel if not has_texture else 0.0,
                )
                if not pos or not idx:
                    continue
                xs, ys, zs = pos[0::3], pos[1::3], pos[2::3]
                bv_pos = _append_bin(struct.pack(f"<{len(pos)}f", *pos), 34962)
                bv_nrm = _append_bin(struct.pack(f"<{len(nrm)}f", *nrm), 34962)
                bv_uv = _append_bin(struct.pack(f"<{len(uvs)}f", *uvs), 34962)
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
                acc_uv = len(accessors)
                accessors.append({"bufferView": bv_uv, "componentType": 5126, "count": len(uvs) // 2, "type": "VEC2"})
                acc_idx = len(accessors)
                accessors.append({"bufferView": bv_idx, "componentType": 5123, "count": len(idx), "type": "SCALAR"})
                primitives.append({
                    "attributes": {"POSITION": acc_pos, "NORMAL": acc_nrm, "TEXCOORD_0": acc_uv},
                    "indices": acc_idx,
                    "material": mid,
                })
                total_verts += len(pos) // 3
                total_tris += len(idx) // 3
                continue

            faces = _resolve_box_faces_py(box, textures_map, texture_root, img_size_cache)

            # Group faces by material index inside this box
            by_mat: dict[int, list[dict[str, Any]]] = {}
            for fspec in faces:
                mid = _get_or_add_material(col, rough, metallic, em_col, em_str, fspec["texture_path"])
                by_mat.setdefault(mid, []).append(fspec)

            for mid, fgroup in by_mat.items():
                pos: list[float] = []
                nrm: list[float] = []
                uvs: list[float] = []
                idx: list[int] = []
                for f_i, fspec in enumerate(fgroup):
                    v0 = f_i * 4
                    u0, v0_uv, u1, v1_uv = fspec["uv"]
                    face_uvs = [(u0, v1_uv), (u1, v1_uv), (u1, v0_uv), (u0, v0_uv)]
                    for (vx, vy, vz), (tu, tv) in zip(fspec["corners"], face_uvs):
                        pos.extend((vx - px, vy - py, vz - pz))
                        nrm.extend(fspec["normal"])
                        uvs.extend((tu, tv))
                    idx.extend((v0, v0 + 1, v0 + 2, v0, v0 + 2, v0 + 3))

                xs, ys, zs = pos[0::3], pos[1::3], pos[2::3]
                bv_pos = _append_bin(struct.pack(f"<{len(pos)}f", *pos), 34962)
                bv_nrm = _append_bin(struct.pack(f"<{len(nrm)}f", *nrm), 34962)
                bv_uv = _append_bin(struct.pack(f"<{len(uvs)}f", *uvs), 34962)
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
                acc_uv = len(accessors)
                accessors.append({"bufferView": bv_uv, "componentType": 5126, "count": len(uvs) // 2, "type": "VEC2"})
                acc_idx = len(accessors)
                accessors.append({"bufferView": bv_idx, "componentType": 5123, "count": len(idx), "type": "SCALAR"})

                primitives.append({
                    "attributes": {"POSITION": acc_pos, "NORMAL": acc_nrm, "TEXCOORD_0": acc_uv},
                    "indices": acc_idx,
                    "material": mid,
                })
                total_verts += len(pos) // 3
                total_tris += len(idx) // 3

        mesh_idx = len(meshes)
        meshes.append({"name": f"{name}_Mesh", "primitives": primitives})
        node_idx = len(nodes)
        nodes.append({"name": name, "mesh": mesh_idx, "translation": [px, py, pz]})
        nodes[0]["children"].append(node_idx)

    while len(bin_buf) % 4 != 0:
        bin_buf.append(0)

    gltf_json: dict[str, Any] = {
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
    if textures_gltf:
        gltf_json["samplers"] = [{"magFilter": 9728, "minFilter": 9728, "wrapS": 33071, "wrapT": 33071}]
        gltf_json["images"] = images_gltf
        gltf_json["textures"] = textures_gltf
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


def _validate_assembly_parts(parts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(parts, list) or not parts:
        raise ValueError("parts must be a non-empty list of part specifications")
    by_name: dict[str, dict[str, Any]] = {}
    ordered: list[dict[str, Any]] = []
    for raw in parts:
        if not isinstance(raw, dict):
            raise ValueError("Each part specification must be a JSON object")
        name = str(raw.get("name") or "").strip()
        if not name or name == "Root":
            raise ValueError(f"Invalid part name: {name!r}")
        if name in by_name:
            raise ValueError(f"Duplicate part name: {name!r}")
        path_str = str(raw.get("path") or "").strip()
        if not path_str:
            raise ValueError(f"Part '{name}' missing required 'path'")
        parent = str(raw.get("parent") or "Root").strip() or "Root"
        offset = raw.get("offset") if raw.get("offset") is not None else [0.0, 0.0, 0.0]
        rot_deg = raw.get("rotation_deg") if raw.get("rotation_deg") is not None else [0.0, 0.0, 0.0]
        scale = raw.get("scale") if raw.get("scale") is not None else [1.0, 1.0, 1.0]
        if isinstance(scale, (int, float)):
            scale = [float(scale), float(scale), float(scale)]
        if len(offset) != 3 or len(rot_deg) != 3 or len(scale) != 3:
            raise ValueError(f"Part '{name}' offset, rotation_deg, and scale must have 3 elements")
        entry = {
            "name": name,
            "path": str(Path(path_str)),
            "parent": parent,
            "offset": [float(v) for v in offset],
            "rotation_deg": [float(v) for v in rot_deg],
            "scale": [float(v) for v in scale],
        }
        by_name[name] = entry
        ordered.append(entry)

    for entry in ordered:
        parent = entry["parent"]
        if parent != "Root" and parent not in by_name:
            raise ValueError(f"Part '{entry['name']}' references unknown parent '{parent}'")

    for entry in ordered:
        seen: set[str] = set()
        cur = entry["name"]
        while cur != "Root":
            if cur in seen:
                raise ValueError(f"Cycle detected in part hierarchy involving '{cur}'")
            seen.add(cur)
            cur = by_name[cur]["parent"]
    return ordered


def _quat_mul(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return (
        aw * bx + ax * bw + ay * bz - az * by,
        aw * by - ax * bz + ay * bw + az * bx,
        aw * bz + ax * by - ay * bx + az * bw,
        aw * bw - ax * bx - ay * by - az * bz,
    )


def _euler_deg_xyz_to_quat(rot_deg: list[float]) -> tuple[float, float, float, float]:
    rx, ry, rz = [math.radians(float(a)) * 0.5 for a in rot_deg]
    qx = (math.sin(rx), 0.0, 0.0, math.cos(rx))
    qy = (0.0, math.sin(ry), 0.0, math.cos(ry))
    qz = (0.0, 0.0, math.sin(rz), math.cos(rz))
    q = _quat_mul(_quat_mul(qz, qy), qx)
    n = math.sqrt(q[0] * q[0] + q[1] * q[1] + q[2] * q[2] + q[3] * q[3])
    if n <= 1e-9:
        return (0.0, 0.0, 0.0, 1.0)
    return (q[0] / n, q[1] / n, q[2] / n, q[3] / n)


def _mat4_det3(m: list[float]) -> float:
    return (
        m[0] * (m[5] * m[10] - m[9] * m[6])
        - m[4] * (m[1] * m[10] - m[9] * m[2])
        + m[8] * (m[1] * m[6] - m[5] * m[2])
    )


def _mat4_transform_normal(m: list[float], n: tuple[float, float, float]) -> tuple[float, float, float]:
    # Cofactor matrix of upper-left 3x3 (proportional to inverse-transpose)
    c00 = m[5] * m[10] - m[9] * m[6]
    c01 = -(m[4] * m[10] - m[8] * m[6])
    c02 = m[4] * m[9] - m[8] * m[5]
    c10 = -(m[1] * m[10] - m[9] * m[2])
    c11 = m[0] * m[10] - m[8] * m[2]
    c12 = -(m[0] * m[9] - m[8] * m[1])
    c20 = m[1] * m[6] - m[5] * m[2]
    c21 = -(m[0] * m[6] - m[4] * m[2])
    c22 = m[0] * m[5] - m[4] * m[1]
    nx, ny, nz = n
    ox = c00 * nx + c01 * ny + c02 * nz
    oy = c10 * nx + c11 * ny + c12 * nz
    oz = c20 * nx + c21 * ny + c22 * nz
    length = math.sqrt(ox * ox + oy * oy + oz * oz)
    if length <= 1e-9:
        return (0.0, 1.0, 0.0)
    return (ox / length, oy / length, oz / length)


def _load_gltf_or_glb_chunks(path: Path) -> tuple[dict[str, Any], bytes]:
    ext = path.suffix.lower()
    if ext == ".glb":
        raw = path.read_bytes()
        if len(raw) < 20 or raw[:4] != b"glTF":
            raise ValueError(f"Invalid .glb header: {path}")
        magic, version, total_len = struct.unpack_from("<III", raw, 0)
        if magic != 0x46546C67 or version != 2 or total_len > len(raw):
            raise ValueError(f"Malformed .glb container: {path}")
        pos = 12
        gltf_doc: dict[str, Any] | None = None
        bin_chunk = b""
        while pos + 8 <= total_len:
            chunk_len, chunk_type = struct.unpack_from("<II", raw, pos)
            pos += 8
            chunk_data = raw[pos : pos + chunk_len]
            pos += chunk_len
            if chunk_type == 0x4E4F534A:
                gltf_doc = json.loads(chunk_data.decode("utf-8"))
            elif chunk_type == 0x004E4942:
                bin_chunk = chunk_data
        if gltf_doc is None:
            raise ValueError(f"Missing JSON chunk in {path}")
        return gltf_doc, bin_chunk
    if ext == ".gltf":
        gltf_doc = json.loads(path.read_text(encoding="utf-8"))
        bin_chunk = b""
        buffers = gltf_doc.get("buffers") or []
        if buffers and isinstance(buffers[0], dict) and isinstance(buffers[0].get("uri"), str):
            uri = buffers[0]["uri"]
            if uri.startswith("data:") and "," in uri:
                bin_chunk = base64.b64decode(uri.split(",", 1)[1])
            else:
                rel = Path(uri)
                if not rel.is_absolute() and ".." not in rel.parts:
                    cand = (path.parent / rel).resolve()
                    if cand.is_relative_to(path.parent.resolve()) and cand.is_file():
                        bin_chunk = cand.read_bytes()
        return gltf_doc, bin_chunk
    raise RuntimeError(f"Pure-Python assembler requires .glb/.gltf (install Blender for {ext}): {path}")


def _extract_gltf_image_bytes(gltf: dict[str, Any], bin_chunk: bytes, img_idx: int, src_dir: Path) -> tuple[bytes, str] | None:
    images = gltf.get("images") or []
    if not (0 <= img_idx < len(images)):
        return None
    img_def = images[img_idx]
    mime = str(img_def.get("mimeType") or "image/png")
    if "bufferView" in img_def:
        bv = gltf["bufferViews"][int(img_def["bufferView"])]
        off = int(bv.get("byteOffset", 0))
        length = int(bv["byteLength"])
        return bin_chunk[off : off + length], mime
    uri = img_def.get("uri")
    if isinstance(uri, str):
        if uri.startswith("data:") and "," in uri:
            header, b64_data = uri.split(",", 1)
            if ";" in header and ":" in header:
                mime = header.split(":", 1)[1].split(";", 1)[0] or mime
            return base64.b64decode(b64_data), mime
        rel = Path(uri)
        if not rel.is_absolute() and ".." not in rel.parts:
            cand = (src_dir / rel).resolve()
            if cand.is_relative_to(src_dir.resolve()) and cand.is_file():
                if cand.suffix.lower() in {".jpg", ".jpeg"}:
                    mime = "image/jpeg"
                return cand.read_bytes(), mime
    return None


def _make_derived_pbr_pngs(size: int = 64) -> tuple[bytes, bytes]:
    s = max(16, min(256, int(size)))
    ao_img = Image.new("RGB", (s, s))
    px_ao = ao_img.load()
    for y in range(s):
        # Soft vertical ambient occlusion gradient (slightly darker near seams/bottom)
        val = int(round(220 + 35 * (1.0 - y / max(1, s - 1))))
        for x in range(s):
            px_ao[x, y] = (val, val, val)
    ao_buf = io.BytesIO()
    ao_img.save(ao_buf, format="PNG")

    nrm_img = Image.new("RGB", (s, s), (128, 128, 255))
    nrm_buf = io.BytesIO()
    nrm_img.save(nrm_buf, format="PNG")
    return ao_buf.getvalue(), nrm_buf.getvalue()


def assemble_glb_pure_python(
    parts: list[dict[str, Any]],
    output_path: Path,
    *,
    target_height: float = 1.6,
    yaw_deg: float = 0.0,
    bake_pbr: bool = False,
    bake_size: int = 256,
    grounded: bool = True,
) -> dict[str, Any]:
    """Deterministic pure-Python glTF 2.0 (.glb) split-parts scene-node combiner (zero-Blender fallback)."""
    parts_spec = _validate_assembly_parts(parts)

    bin_buf = bytearray()
    buffer_views: list[dict[str, Any]] = []
    accessors: list[dict[str, Any]] = []
    materials: list[dict[str, Any]] = []
    images_gltf: list[dict[str, Any]] = []
    textures_gltf: list[dict[str, Any]] = []
    samplers_gltf: list[dict[str, Any]] = []

    def _append_bin(raw: bytes, target: int | None) -> int:
        while len(bin_buf) % 4 != 0:
            bin_buf.append(0)
        offset = len(bin_buf)
        bin_buf.extend(raw)
        bv_idx = len(buffer_views)
        bv: dict[str, Any] = {"buffer": 0, "byteOffset": offset, "byteLength": len(raw)}
        if target is not None:
            bv["target"] = target
        buffer_views.append(bv)
        return bv_idx

    def _ensure_default_sampler() -> int:
        if not samplers_gltf:
            samplers_gltf.append({"magFilter": 9729, "minFilter": 9987, "wrapS": 10497, "wrapT": 10497})
        return 0

    # Extract each part's flattened primitives in the part's own scene space
    extracted_parts: list[dict[str, Any]] = []
    for entry in parts_spec:
        part_path = Path(entry["path"])
        if not part_path.is_file():
            raise FileNotFoundError(f"Part '{entry['name']}' file not found: {part_path}")
        gltf_doc, src_bin = _load_gltf_or_glb_chunks(part_path)

        src_samplers = gltf_doc.get("samplers") or []
        src_textures = gltf_doc.get("textures") or []
        src_materials = gltf_doc.get("materials") or []
        src_meshes = gltf_doc.get("meshes") or []
        src_nodes = gltf_doc.get("nodes") or []
        src_scenes = gltf_doc.get("scenes") or []
        scene_idx = int(gltf_doc.get("scene", 0)) if src_scenes else 0
        root_nodes = src_scenes[scene_idx].get("nodes", []) if src_scenes else list(range(len(src_nodes)))

        sampler_remap: dict[int, int] = {}
        for s_i, s_def in enumerate(src_samplers):
            sampler_remap[s_i] = len(samplers_gltf)
            samplers_gltf.append(dict(s_def))

        image_remap: dict[int, int] = {}
        texture_remap: dict[int, int] = {}

        def _remap_texture(src_tex_idx: int) -> int | None:
            if src_tex_idx in texture_remap:
                return texture_remap[src_tex_idx]
            if not (0 <= src_tex_idx < len(src_textures)):
                return None
            t_def = src_textures[src_tex_idx]
            src_img_idx = t_def.get("source")
            if src_img_idx is None:
                return None
            src_img_idx = int(src_img_idx)
            if src_img_idx not in image_remap:
                img_pair = _extract_gltf_image_bytes(gltf_doc, src_bin, src_img_idx, part_path.parent)
                if img_pair is None:
                    return None
                raw_img, mime = img_pair
                bv_img = _append_bin(raw_img, None)
                image_remap[src_img_idx] = len(images_gltf)
                images_gltf.append({"bufferView": bv_img, "mimeType": mime})
            new_tex: dict[str, Any] = {"source": image_remap[src_img_idx]}
            if "sampler" in t_def and int(t_def["sampler"]) in sampler_remap:
                new_tex["sampler"] = sampler_remap[int(t_def["sampler"])]
            else:
                new_tex["sampler"] = _ensure_default_sampler()
            new_idx = len(textures_gltf)
            textures_gltf.append(new_tex)
            texture_remap[src_tex_idx] = new_idx
            return new_idx

        mat_remap: dict[int, int] = {}

        def _remap_material(src_mat_idx: int | None) -> int:
            if src_mat_idx is None or not (0 <= src_mat_idx < len(src_materials)):
                key = -1
                if key not in mat_remap:
                    mat_remap[key] = len(materials)
                    materials.append({
                        "name": f"{entry['name']}_DefaultMat",
                        "pbrMetallicRoughness": {"baseColorFactor": [0.8, 0.8, 0.8, 1.0], "metallicFactor": 0.0, "roughnessFactor": 0.85},
                    })
                return mat_remap[key]
            if src_mat_idx in mat_remap:
                return mat_remap[src_mat_idx]
            m_copy = json.loads(json.dumps(src_materials[src_mat_idx]))
            pbr = m_copy.get("pbrMetallicRoughness")
            if isinstance(pbr, dict):
                for tk in ("baseColorTexture", "metallicRoughnessTexture"):
                    if isinstance(pbr.get(tk), dict) and "index" in pbr[tk]:
                        mapped = _remap_texture(int(pbr[tk]["index"]))
                        if mapped is not None:
                            pbr[tk]["index"] = mapped
                        else:
                            pbr.pop(tk, None)
            for tk in ("normalTexture", "occlusionTexture", "emissiveTexture"):
                if isinstance(m_copy.get(tk), dict) and "index" in m_copy[tk]:
                    mapped = _remap_texture(int(m_copy[tk]["index"]))
                    if mapped is not None:
                        m_copy[tk]["index"] = mapped
                    else:
                        m_copy.pop(tk, None)
            new_mid = len(materials)
            materials.append(m_copy)
            mat_remap[src_mat_idx] = new_mid
            return new_mid

        part_prims: list[dict[str, Any]] = []

        def _visit_part_node(n_idx: int, parent_mat: list[float]) -> None:
            node = src_nodes[n_idx]
            wmat = model_inspector._mat4_mul(parent_mat, model_inspector._node_local_matrix(node))
            det_neg = _mat4_det3(wmat) < 0.0
            m_idx = node.get("mesh")
            if m_idx is not None and 0 <= int(m_idx) < len(src_meshes):
                mesh = src_meshes[int(m_idx)]
                for prim in mesh.get("primitives") or []:
                    attrs = prim.get("attributes") or {}
                    if "POSITION" not in attrs:
                        continue
                    raw_pos = model_inspector._read_accessor(gltf_doc, src_bin, int(attrs["POSITION"]))
                    positions = [
                        model_inspector._mat4_transform_point(wmat, (float(p[0]), float(p[1]), float(p[2])))
                        for p in raw_pos
                    ]
                    if "NORMAL" in attrs:
                        raw_nrm = model_inspector._read_accessor(gltf_doc, src_bin, int(attrs["NORMAL"]))
                        normals = [
                            _mat4_transform_normal(wmat, (float(n[0]), float(n[1]), float(n[2])))
                            for n in raw_nrm
                        ]
                    else:
                        normals = [(0.0, 1.0, 0.0)] * len(positions)
                    if "TEXCOORD_0" in attrs:
                        raw_uv = model_inspector._read_accessor(gltf_doc, src_bin, int(attrs["TEXCOORD_0"]))
                        uvs = [(float(u[0]), float(u[1])) for u in raw_uv]
                    else:
                        uvs = [(0.0, 0.0)] * len(positions)
                    if "indices" in prim:
                        indices = [int(i) for i in model_inspector._read_accessor(gltf_doc, src_bin, int(prim["indices"]))]
                    else:
                        indices = list(range(len(positions)))
                    if det_neg:
                        for t_i in range(0, len(indices) - 2, 3):
                            indices[t_i + 1], indices[t_i + 2] = indices[t_i + 2], indices[t_i + 1]
                    mid = _remap_material(prim.get("material"))
                    part_prims.append({
                        "positions": positions,
                        "normals": normals,
                        "uvs": uvs,
                        "indices": indices,
                        "material": mid,
                    })
            for ch in node.get("children") or []:
                _visit_part_node(int(ch), wmat)

        ident = model_inspector._mat4_identity()
        for rn in root_nodes:
            _visit_part_node(int(rn), ident)
        if not part_prims:
            raise RuntimeError(f"Part '{entry['name']}' contains no mesh primitives: {part_path}")
        extracted_parts.append({"spec": entry, "primitives": part_prims})

    # Optional derived PBR AO & Normal maps for pure-Python fallback
    if bake_pbr:
        ao_png, nrm_png = _make_derived_pbr_pngs(min(bake_size, 128))
        sampler_idx = _ensure_default_sampler()
        bv_ao = _append_bin(ao_png, None)
        img_ao_idx = len(images_gltf)
        images_gltf.append({"bufferView": bv_ao, "mimeType": "image/png", "name": "BakedAO"})
        tex_ao_idx = len(textures_gltf)
        textures_gltf.append({"sampler": sampler_idx, "source": img_ao_idx})

        bv_nrm = _append_bin(nrm_png, None)
        img_nrm_idx = len(images_gltf)
        images_gltf.append({"bufferView": bv_nrm, "mimeType": "image/png", "name": "BakedNormal"})
        tex_nrm_idx = len(textures_gltf)
        textures_gltf.append({"sampler": sampler_idx, "source": img_nrm_idx})

        for mat in materials:
            mat.setdefault("occlusionTexture", {"index": tex_ao_idx, "strength": 1.0})
            mat.setdefault("normalTexture", {"index": tex_nrm_idx, "scale": 1.0})

    # Build combined node transforms and hierarchy (Node 0 is identity Root)
    nodes: list[dict[str, Any]] = [{"name": "Root", "children": []}]
    node_idx_by_name: dict[str, int] = {"Root": 0}
    hierarchy: dict[str, str] = {}
    yaw_rad = math.radians(float(yaw_deg))
    cos_y, sin_y = math.cos(yaw_rad), math.sin(yaw_rad)
    q_yaw = (0.0, math.sin(yaw_rad * 0.5), 0.0, math.cos(yaw_rad * 0.5))

    for p_rec in extracted_parts:
        spec = p_rec["spec"]
        name = spec["name"]
        parent = spec["parent"]
        tx, ty, tz = spec["offset"]
        q = _euler_deg_xyz_to_quat(spec["rotation_deg"])
        sx, sy, sz = spec["scale"]
        if parent == "Root" and abs(yaw_deg) > 1e-4:
            rx_t = cos_y * tx + sin_y * tz
            rz_t = -sin_y * tx + cos_y * tz
            tx, tz = rx_t, rz_t
            q = _quat_mul(q_yaw, q)
        node_idx = len(nodes)
        node_idx_by_name[name] = node_idx
        hierarchy[name] = parent
        node_def: dict[str, Any] = {
            "name": name,
            "translation": [tx, ty, tz],
            "rotation": [q[0], q[1], q[2], q[3]],
            "scale": [sx, sy, sz],
        }
        nodes.append(node_def)

    for p_rec in extracted_parts:
        spec = p_rec["spec"]
        child_i = node_idx_by_name[spec["name"]]
        parent_i = node_idx_by_name[spec["parent"]]
        nodes[parent_i].setdefault("children", []).append(child_i)

    # Compute world bounds across all part primitives
    world_mats: dict[int, list[float]] = {}

    def _compute_world_mats(n_i: int, p_mat: list[float]) -> None:
        wmat = model_inspector._mat4_mul(p_mat, model_inspector._node_local_matrix(nodes[n_i]))
        world_mats[n_i] = wmat
        for ch in nodes[n_i].get("children") or []:
            _compute_world_mats(ch, wmat)

    _compute_world_mats(0, model_inspector._mat4_identity())

    bmin = [1e9, 1e9, 1e9]
    bmax = [-1e9, -1e9, -1e9]
    for p_rec in extracted_parts:
        n_i = node_idx_by_name[p_rec["spec"]["name"]]
        wmat = world_mats[n_i]
        for prim in p_rec["primitives"]:
            for pt in prim["positions"]:
                wp = model_inspector._mat4_transform_point(wmat, pt)
                for k in range(3):
                    bmin[k] = min(bmin[k], wp[k])
                    bmax[k] = max(bmax[k], wp[k])

    cur_h = max(1e-4, bmax[1] - bmin[1])
    norm_scale = (float(target_height) / cur_h) if target_height > 0.0 else 1.0
    cx = (bmin[0] + bmax[0]) * 0.5
    cz = (bmin[2] + bmax[2]) * 0.5
    cy_base = bmin[1] if grounded else 0.0
    shift = (-cx * norm_scale, -cy_base * norm_scale, -cz * norm_scale)

    # Apply uniform normalization to vertex positions and node local translations so Root stays identity
    for p_rec in extracted_parts:
        spec = p_rec["spec"]
        n_i = node_idx_by_name[spec["name"]]
        t = nodes[n_i]["translation"]
        t = [t[0] * norm_scale, t[1] * norm_scale, t[2] * norm_scale]
        if spec["parent"] == "Root":
            t = [t[0] + shift[0], t[1] + shift[1], t[2] + shift[2]]
        nodes[n_i]["translation"] = t
        if abs(norm_scale - 1.0) > 1e-6:
            for prim in p_rec["primitives"]:
                prim["positions"] = [
                    (p[0] * norm_scale, p[1] * norm_scale, p[2] * norm_scale)
                    for p in prim["positions"]
                ]

    # Serialize meshes and buffers
    meshes: list[dict[str, Any]] = []
    total_tris = 0
    total_verts = 0
    part_names: list[str] = []

    for p_rec in extracted_parts:
        name = p_rec["spec"]["name"]
        part_names.append(name)
        n_i = node_idx_by_name[name]
        gltf_prims: list[dict[str, Any]] = []
        for prim in p_rec["primitives"]:
            pos_flat: list[float] = []
            nrm_flat: list[float] = []
            uv_flat: list[float] = []
            for p in prim["positions"]:
                pos_flat.extend(p)
            for n in prim["normals"]:
                nrm_flat.extend(n)
            for u in prim["uvs"]:
                uv_flat.extend(u)
            idxs = prim["indices"]

            xs, ys, zs = pos_flat[0::3], pos_flat[1::3], pos_flat[2::3]
            bv_pos = _append_bin(struct.pack(f"<{len(pos_flat)}f", *pos_flat), 34962)
            bv_nrm = _append_bin(struct.pack(f"<{len(nrm_flat)}f", *nrm_flat), 34962)
            bv_uv = _append_bin(struct.pack(f"<{len(uv_flat)}f", *uv_flat), 34962)

            max_idx = max(idxs) if idxs else 0
            if max_idx < 65535:
                bv_idx = _append_bin(struct.pack(f"<{len(idxs)}H", *idxs), 34963)
                idx_comp_type = 5123
            else:
                bv_idx = _append_bin(struct.pack(f"<{len(idxs)}I", *idxs), 34963)
                idx_comp_type = 5125

            acc_pos = len(accessors)
            accessors.append({
                "bufferView": bv_pos,
                "componentType": 5126,
                "count": len(pos_flat) // 3,
                "type": "VEC3",
                "min": [min(xs), min(ys), min(zs)],
                "max": [max(xs), max(ys), max(zs)],
            })
            acc_nrm = len(accessors)
            accessors.append({"bufferView": bv_nrm, "componentType": 5126, "count": len(nrm_flat) // 3, "type": "VEC3"})
            acc_uv = len(accessors)
            accessors.append({"bufferView": bv_uv, "componentType": 5126, "count": len(uv_flat) // 2, "type": "VEC2"})
            acc_idx = len(accessors)
            accessors.append({"bufferView": bv_idx, "componentType": idx_comp_type, "count": len(idxs), "type": "SCALAR"})

            gltf_prims.append({
                "attributes": {"POSITION": acc_pos, "NORMAL": acc_nrm, "TEXCOORD_0": acc_uv},
                "indices": acc_idx,
                "material": prim["material"],
            })
            total_verts += len(pos_flat) // 3
            total_tris += len(idxs) // 3

        mesh_idx = len(meshes)
        meshes.append({"name": f"{name}_Mesh", "primitives": gltf_prims})
        nodes[n_i]["mesh"] = mesh_idx

    while len(bin_buf) % 4 != 0:
        bin_buf.append(0)

    gltf_out: dict[str, Any] = {
        "asset": {"version": "2.0", "generator": "everyones-game-split-parts-assembler"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": nodes,
        "meshes": meshes,
        "materials": materials,
        "bufferViews": buffer_views,
        "accessors": accessors,
        "buffers": [{"byteLength": len(bin_buf)}],
    }
    if samplers_gltf:
        gltf_out["samplers"] = samplers_gltf
    if images_gltf:
        gltf_out["images"] = images_gltf
    if textures_gltf:
        gltf_out["textures"] = textures_gltf

    json_bytes = json.dumps(gltf_out, separators=(",", ":")).encode("utf-8")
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
    dims = [round((bmax[k] - bmin[k]) * norm_scale, 4) for k in range(3)]
    return {
        "ok": True,
        "triangles": total_tris,
        "triangle_count": total_tris,
        "vertices": total_verts,
        "dimensions": dims,
        "height_m": dims[1],
        "parts": sorted(part_names),
        "hierarchy": hierarchy,
        "pbr_baked": bool(bake_pbr),
        "pbr_maps": ["ao", "normal"] if bake_pbr else [],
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


def cmd_status(root: Path, base_root: Path | None = None) -> dict[str, Any]:
    entities = _load_entities(root, base_root=base_root)
    eff_base = _effective_base_root(root, base_root)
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
        model_abs, model_scope = _resolve_existing_asset(root, model_rel, base_root=base_root)
        bp_abs, bp_scope = _resolve_existing_asset(root, bp_rel, base_root=base_root)
        concept_abs, concept_scope = _resolve_existing_asset(root, concept_rel, base_root=base_root)
        bp_archetype = ""
        bp_style_chipset = ""
        bp_authored_by = ""
        bp_box_count = 0
        if bp_abs is not None:
            try:
                bp_doc = json.loads(bp_abs.read_text(encoding="utf-8"))
                if isinstance(bp_doc, dict):
                    bp_archetype = str(bp_doc.get("archetype") or "")
                    bp_style_chipset = str(bp_doc.get("style_chipset") or "")
                    bp_authored_by = str(bp_doc.get("authored_by") or "")
                    for p_item in bp_doc.get("parts") or []:
                        if isinstance(p_item, dict):
                            bp_box_count += len(p_item.get("boxes") or [])
            except (OSError, json.JSONDecodeError):
                pass
        ent_status[key] = {
            "key": key,
            "model_slug": slug,
            "visual_type": ent.get("visual_type", "sprite_2d"),
            "art_prompt": ent.get("art_prompt") or "",
            "has_model": model_abs is not None,
            "model_scope": model_scope,
            "model_path": model_rel,
            "model_size_bytes": model_abs.stat().st_size if model_abs is not None else 0,
            "has_blueprint": bp_abs is not None,
            "blueprint_scope": bp_scope,
            "blueprint_path": bp_rel,
            "blueprint_archetype": bp_archetype,
            "blueprint_style_chipset": bp_style_chipset,
            "blueprint_authored_by": bp_authored_by,
            "blueprint_box_count": bp_box_count,
            "has_concept": concept_abs is not None,
            "concept_scope": concept_scope,
            "concept_path": concept_rel,
        }

    return {
        "ok": True,
        "blender_available": blender_bin is not None,
        "blender_version": blender_ver,
        "active_style_chipset": style_3d_blueprints.resolve_style_chipset(root, base_root=eff_base),
        "supported_style_chipsets": list(style_3d_blueprints.STYLE_CHIPSET_IDS),
        "providers": get_provider_statuses(eff_base or root),
        "entities": ent_status,
    }


def generate_voxel_for_entity(
    root: Path,
    entity_key: str,
    model_slug: str | None = None,
    style: str = "auto",
    style_chipset: str | None = None,
    prompt: str | None = None,
    blueprint_json: Path | None = None,
    blueprint_data: dict[str, Any] | None = None,
    recompile_existing: bool = False,
    use_palette_from_concept: bool = True,
    activate: bool = False,
    use_blender: bool = True,
    inspect: bool = True,
    max_tris: int = 3000,
    base_root: Path | None = None,
) -> dict[str, Any]:
    entities = _load_entities(root, base_root=base_root)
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
    eff_base = _effective_base_root(root, base_root)
    resolved_chipset = style_3d_blueprints.resolve_style_chipset(root, explicit=style_chipset, base_root=eff_base)

    _emit_progress(
        "blueprint",
        20,
        "正在读取现有自定义 3D 蓝图..." if recompile_existing else f"正在按风格「{resolved_chipset}」解析设定并生成 3D 蓝图...",
    )
    if blueprint_data is not None:
        blueprint = dict(blueprint_data)
        blueprint.setdefault("authored_by", "ai")
    elif blueprint_json and blueprint_json.is_file():
        blueprint = json.loads(blueprint_json.read_text(encoding="utf-8"))
    elif recompile_existing:
        existing_bp, _ = _resolve_existing_asset(root, bp_rel, base_root=base_root)
        if existing_bp is None:
            raise FileNotFoundError(f"Existing blueprint not found for recompile: {bp_rel}")
        blueprint = json.loads(existing_bp.read_text(encoding="utf-8"))
    else:
        art_spec = style_3d_blueprints.load_entity_art_spec(root, entity_key)
        spec_pal, _ = style_3d_blueprints.extract_spec_cues(art_spec, prompt=prompt)
        concept_path, _ = _resolve_existing_asset(root, f"assets/concepts/entities/{slug}.png", base_root=base_root)
        sprite_path, _ = _resolve_existing_asset(root, f"assets/sprites/{ent.get('sprite') or slug}.png", base_root=base_root)
        pal_override = None
        if use_palette_from_concept and not spec_pal:
            src_img = concept_path if concept_path is not None else sprite_path
            if src_img:
                base_bp = build_voxel_blueprint(
                    entity_key,
                    str(ent.get("category", "creature")),
                    float(ent.get("height", 1.6)),
                    style=style,
                    style_chipset=resolved_chipset,
                )
                arch = base_bp["archetype"]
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
            style_chipset=resolved_chipset,
            art_spec=art_spec,
            prompt=prompt,
        )

    atomic_write_bytes(bp_abs, (json.dumps(blueprint, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))

    if use_blender and shutil.which("blender"):
        _emit_progress("build", 45, "正在调用 Blender 5.3 构建 3D 网格与材质并导出 .glb...")
        stats = _run_blender(["build", str(bp_abs), str(model_abs), str(root)])
        source = "local_voxel_blender"
    else:
        _emit_progress("build", 45, "正在使用内置构建器生成 3D 网格并导出 .glb...")
        stats = build_glb_pure_python(blueprint, model_abs, texture_root=root)
        source = "local_voxel_python"

    inspection_res: dict[str, Any] | None = None
    manifest_extra: dict[str, Any] = {}
    if inspect:
        _emit_progress(
            "inspect",
            72,
            f"网格已导出（{int(stats.get('triangles', 0))} 三角面），正在体检几何并渲染 4 视图...",
        )
        exp_w = float(ent["width"]) if ent.get("width") else None
        exp_h = float(ent["height"]) if ent.get("height") else None
        inspection_res = model_inspector.inspect_model(
            model_abs,
            blueprint_data=blueprint,
            texture_root=root,
            title=f"{entity_key} ({slug})",
            expected_width=exp_w,
            expected_height=exp_h,
            max_triangles=max_tris,
            require_symmetry=blueprint.get("archetype") not in {"slime_cube", "custom"},
        )
        manifest_extra["preview_path"] = f"assets/models/entities/{slug}.sheet.png"

    _emit_progress("bake_anim", 88, "正在更新资源清单并烘焙骨骼动作...")
    if blueprint.get("style_chipset"):
        manifest_extra["style_chipset"] = str(blueprint["style_chipset"])
    upsert_manifest_model(
        root,
        name=slug,
        rel_path=model_rel,
        style=f"voxel:{blueprint.get('archetype', 'custom')}",
        triangles=int(stats.get("triangles", 0)),
        parts=list(stats.get("parts") or []),
        source=source,
        extra=manifest_extra or None,
    )

    try:
        import entity_anim_pipeline
        baked_anims = entity_anim_pipeline.rebake_entity_animations_if_present(
            root, slug, model_abs, base_root=base_root
        )
        if baked_anims:
            stats["baked_animations"] = baked_anims.get("baked_clips", [])
    except Exception:
        pass

    _emit_progress("done", 98, "正在保存实体配置并完成入库...")
    if activate or prompt is not None:
        if activate:
            ent["visual_type"] = "voxel_model"
            ent["model"] = slug
        if prompt is not None and prompt.strip():
            ent["art_prompt"] = prompt.strip()
        _save_single_entity(root, ent, entities)

    out: dict[str, Any] = {
        "ok": True,
        "entity_key": entity_key,
        "model_slug": slug,
        "model_path": model_rel,
        "blueprint_path": bp_rel,
        "style_chipset": str(blueprint.get("style_chipset") or resolved_chipset),
        "recompiled_existing": bool(recompile_existing),
        "source": source,
        **stats,
    }
    if inspection_res is not None:
        out["sheet_path"] = inspection_res["sheet_path"]
        out["report_path"] = inspection_res["report_path"]
        out["inspection"] = {
            "passed": inspection_res["passed"],
            "counts": inspection_res["counts"],
            "defects": inspection_res["defects"],
        }
    return out


def normalize_model_for_entity(
    root: Path,
    entity_key: str,
    input_path: Path,
    model_slug: str | None = None,
    target_height: float | None = None,
    target_tris: int = 3000,
    yaw_deg: float = 0.0,
    voxel_size: float = 0.0,
    preserve_rig: str = DEFAULT_PRESERVE_RIG,
    source: str = "manual_glb",
    activate: bool = False,
    inspect: bool = True,
    manifest_extra: dict[str, Any] | None = None,
    base_root: Path | None = None,
) -> dict[str, Any]:
    if preserve_rig not in PRESERVE_RIG_MODES:
        raise ValueError(f"Unsupported preserve_rig mode: {preserve_rig!r}; expected one of {PRESERVE_RIG_MODES}")
    entities = _load_entities(root, base_root=base_root)
    ent = _find_entity(entities, entity_key)
    if ent is None:
        raise ValueError(f"Unknown entity_key: {entity_key}")
    slug = model_slug or _entity_model_slug(ent)
    h = float(target_height) if target_height and target_height > 0 else float(ent.get("height", 1.6))
    model_rel = f"assets/models/entities/{slug}.glb"
    model_abs = root / model_rel

    if shutil.which("blender"):
        stats = _run_blender([
            "normalize", str(input_path), str(model_abs),
            str(h), str(int(target_tris)), str(float(yaw_deg)), str(float(voxel_size)),
            "--preserve-rig", preserve_rig,
        ])
    else:
        raw = input_path.read_bytes()
        if raw[:4] != b"glTF":
            raise RuntimeError("Blender not found and input is not a .glb file")
        atomic_write_bytes(model_abs, raw)
        stats = {"ok": True, "triangles": 0, "parts": [], "file_size_bytes": len(raw)}

    extra = dict(manifest_extra or {})
    inspection_res: dict[str, Any] | None = None
    if inspect:
        exp_w = float(ent["width"]) if ent.get("width") else None
        inspection_res = model_inspector.inspect_model(
            model_abs,
            texture_root=root,
            title=f"{entity_key} ({slug})",
            expected_width=exp_w,
            expected_height=h,
            max_triangles=target_tris,
            require_symmetry=False,
        )
        extra["preview_path"] = f"assets/models/entities/{slug}.sheet.png"

    upsert_manifest_model(
        root,
        name=slug,
        rel_path=model_rel,
        style="model_3d",
        triangles=int(stats.get("triangles", 0)),
        parts=list(stats.get("parts") or []),
        source=source,
        extra=extra or None,
    )
    try:
        import entity_anim_pipeline
        baked_anims = entity_anim_pipeline.rebake_entity_animations_if_present(
            root, slug, model_abs, base_root=base_root
        )
        if baked_anims:
            stats["baked_animations"] = baked_anims.get("baked_clips", [])
    except Exception:
        pass
    if activate:
        ent["visual_type"] = "model_3d"
        ent["model"] = slug
        _save_single_entity(root, ent, entities)

    out: dict[str, Any] = {"ok": True, "entity_key": entity_key, "model_slug": slug, "model_path": model_rel, **stats}
    if inspection_res is not None:
        out["sheet_path"] = inspection_res["sheet_path"]
        out["report_path"] = inspection_res["report_path"]
        out["inspection"] = {
            "passed": inspection_res["passed"],
            "counts": inspection_res["counts"],
            "defects": inspection_res["defects"],
        }
    return out


def normalize_prop_model(
    root: Path,
    prop_slug: str,
    input_path: Path,
    *,
    target_height: float = 1.0,
    target_tris: int = 2000,
    yaw_deg: float = 0.0,
    voxel_size: float = 0.0,
    source: str = "manual_glb",
    inspect: bool = True,
    manifest_extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not _SLUG_RE.match(prop_slug):
        raise ValueError(f"Invalid prop slug: {prop_slug}")
    model_rel = f"assets/models/props/{prop_slug}.glb"
    model_abs = root / model_rel

    if shutil.which("blender"):
        stats = _run_blender([
            "normalize", str(input_path), str(model_abs),
            str(float(target_height)), str(int(target_tris)), str(float(yaw_deg)), str(float(voxel_size)),
        ])
    else:
        raw = input_path.read_bytes()
        if raw[:4] != b"glTF":
            raise RuntimeError("Blender not found and input is not a .glb file")
        atomic_write_bytes(model_abs, raw)
        stats = {"ok": True, "triangles": 0, "parts": [], "file_size_bytes": len(raw)}

    extra = dict(manifest_extra or {})
    inspection_res: dict[str, Any] | None = None
    if inspect:
        inspection_res = model_inspector.inspect_model(
            model_abs,
            texture_root=root,
            title=f"prop:{prop_slug}",
            expected_height=target_height,
            max_triangles=target_tris,
            require_symmetry=False,
        )
        extra["preview_path"] = f"assets/models/props/{prop_slug}.sheet.png"

    upsert_manifest_model(
        root,
        name=prop_slug,
        rel_path=model_rel,
        style="prop_3d",
        triangles=int(stats.get("triangles", 0)),
        parts=list(stats.get("parts") or []),
        source=source,
        extra=extra or None,
    )
    out: dict[str, Any] = {"ok": True, "prop_slug": prop_slug, "model_path": model_rel, **stats}
    if inspection_res is not None:
        out["sheet_path"] = inspection_res["sheet_path"]
        out["report_path"] = inspection_res["report_path"]
        out["inspection"] = {
            "passed": inspection_res["passed"],
            "counts": inspection_res["counts"],
            "defects": inspection_res["defects"],
        }
    return out


def assemble_split_parts(
    root: Path,
    parts: list[dict[str, Any]],
    *,
    entity_key: str | None = None,
    prop_slug: str | None = None,
    model_slug: str | None = None,
    target_height: float | None = None,
    target_tris: int = 3000,
    yaw_deg: float = 0.0,
    voxel_size: float = 0.0,
    bake_pbr: bool = False,
    bake_size: int = 256,
    grounded: bool = True,
    activate: bool = False,
    use_blender: bool = True,
    inspect: bool = True,
    base_root: Path | None = None,
) -> dict[str, Any]:
    """Assemble multiple external 3D parts into one normalized .glb, run 4-view QA, and register in manifest.json."""
    if not entity_key and not prop_slug:
        raise ValueError("assemble_split_parts requires either entity_key or prop_slug")
    validated_parts = _validate_assembly_parts(parts)
    for part in validated_parts:
        if not Path(part["path"]).is_file():
            raise FileNotFoundError(f"Part '{part['name']}' file not found: {part['path']}")

    entities: list[dict[str, Any]] = []
    ent: dict[str, Any] | None = None
    exp_w: float | None = None
    if entity_key:
        entities = _load_entities(root, base_root=base_root)
        ent = _find_entity(entities, entity_key)
        if ent is None:
            raise ValueError(f"Unknown entity_key: {entity_key}")
        slug = model_slug or _entity_model_slug(ent)
        if not _SLUG_RE.match(slug):
            raise ValueError(f"Invalid model slug: {slug}")
        eff_height = float(target_height) if target_height is not None and target_height > 0 else float(ent.get("height", 1.6))
        exp_w = float(ent["width"]) if ent.get("width") else None
        model_rel = f"assets/models/entities/{slug}.glb"
        preview_rel = f"assets/models/entities/{slug}.sheet.png"
        style = "model_3d"
        title = f"{entity_key} ({slug})"
    else:
        slug = str(prop_slug or "").strip()
        if not _SLUG_RE.match(slug):
            raise ValueError(f"Invalid prop slug: {slug}")
        eff_height = float(target_height) if target_height is not None and target_height > 0 else 1.0
        model_rel = f"assets/models/props/{slug}.glb"
        preview_rel = f"assets/models/props/{slug}.sheet.png"
        style = "prop_3d"
        title = f"prop:{slug}"

    model_abs = root / model_rel
    spec_payload = {
        "parts": validated_parts,
        "target_height": eff_height,
        "target_tris": int(target_tris),
        "yaw_deg": float(yaw_deg),
        "voxel_size": float(voxel_size),
        "bake_pbr": bool(bake_pbr),
        "bake_size": int(bake_size),
        "grounded": bool(grounded),
    }

    if use_blender and shutil.which("blender"):
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix="eg_assemble_",
            suffix=".json",
            delete=False,
        ) as tf:
            json.dump(spec_payload, tf, indent=2)
            spec_tmp = Path(tf.name)
        try:
            bl_args = [
                "assemble",
                str(spec_tmp),
                str(model_abs),
                "--target-height",
                str(eff_height),
                "--target-tris",
                str(int(target_tris)),
                "--yaw-deg",
                str(float(yaw_deg)),
                "--voxel-size",
                str(float(voxel_size)),
                "--bake-size",
                str(int(bake_size)),
            ]
            if bake_pbr:
                bl_args.append("--bake-pbr")
            if not grounded:
                bl_args.append("--no-ground")
            stats = _run_blender(bl_args, timeout=150.0)
            source = "split_parts_blender"
        finally:
            spec_tmp.unlink(missing_ok=True)
    else:
        stats = assemble_glb_pure_python(
            validated_parts,
            model_abs,
            target_height=eff_height,
            yaw_deg=yaw_deg,
            bake_pbr=bake_pbr,
            bake_size=bake_size,
            grounded=grounded,
        )
        source = "split_parts_python"

    extra: dict[str, Any] = {
        "pbr_baked": bool(stats.get("pbr_baked", False)),
        "assembly_parts": [p["name"] for p in validated_parts],
    }
    if stats.get("pbr_maps"):
        extra["pbr_maps"] = list(stats["pbr_maps"])

    inspection_res: dict[str, Any] | None = None
    if inspect:
        inspection_res = model_inspector.inspect_model(
            model_abs,
            texture_root=root,
            title=title,
            expected_width=exp_w,
            expected_height=(eff_height if eff_height > 0 else None),
            max_triangles=target_tris,
            require_symmetry=False,
        )
        extra["preview_path"] = preview_rel

    upsert_manifest_model(
        root,
        name=slug,
        rel_path=model_rel,
        style=style,
        triangles=int(stats.get("triangles", 0)),
        parts=list(stats.get("parts") or []),
        source=source,
        extra=extra,
    )

    if entity_key and ent is not None:
        try:
            import entity_anim_pipeline
            baked_anims = entity_anim_pipeline.rebake_entity_animations_if_present(
                root, slug, model_abs, base_root=base_root
            )
            if baked_anims:
                stats["baked_animations"] = baked_anims.get("baked_clips", [])
        except Exception:
            pass
        if activate:
            ent["visual_type"] = "model_3d"
            ent["model"] = slug
            _save_single_entity(root, ent, entities)

    out: dict[str, Any] = {
        "ok": True,
        "model_slug": slug,
        "model_path": model_rel,
        "source": source,
        **stats,
    }
    if entity_key:
        out["entity_key"] = entity_key
    if prop_slug:
        out["prop_slug"] = slug
    if inspection_res is not None:
        out["sheet_path"] = inspection_res["sheet_path"]
        out["report_path"] = inspection_res["report_path"]
        out["inspection"] = {
            "passed": inspection_res["passed"],
            "counts": inspection_res["counts"],
            "defects": inspection_res["defects"],
        }
    return out


def inspect_entity_model(
    root: Path,
    *,
    entity_key: str | None = None,
    glb_path: Path | None = None,
    blueprint_path: Path | None = None,
    max_tris: int = 3000,
    require_symmetry: bool = True,
    base_root: Path | None = None,
) -> dict[str, Any]:
    exp_w: float | None = None
    exp_h: float | None = None
    title = ""
    if entity_key:
        entities = _load_entities(root, base_root=base_root)
        ent = _find_entity(entities, entity_key)
        if ent is None:
            raise ValueError(f"Unknown entity_key: {entity_key}")
        slug = _entity_model_slug(ent)
        if glb_path is None:
            resolved_glb, _ = _resolve_existing_asset(root, f"assets/models/entities/{slug}.glb", base_root=base_root)
            glb_path = resolved_glb or (root / "assets" / "models" / "entities" / f"{slug}.glb")
        if blueprint_path is None:
            resolved_bp, _ = _resolve_existing_asset(root, f"assets/models/entities/{slug}.blueprint.json", base_root=base_root)
            if resolved_bp is not None:
                blueprint_path = resolved_bp
        exp_w = float(ent["width"]) if ent.get("width") else None
        exp_h = float(ent["height"]) if ent.get("height") else None
        title = f"{entity_key} ({slug})"
    if glb_path is None or not glb_path.is_file():
        raise FileNotFoundError(f"Model .glb not found: {glb_path}")
    return model_inspector.inspect_model(
        glb_path,
        blueprint_path=blueprint_path,
        texture_root=root,
        title=title or glb_path.stem,
        expected_width=exp_w,
        expected_height=exp_h,
        max_triangles=max_tris,
        require_symmetry=require_symmetry,
    )


def generate_with_external_provider(
    root: Path,
    provider: str,
    entity_key: str,
    prompt: str | None = None,
    target_tris: int = 3000,
    activate: bool = False,
    base_root: Path | None = None,
) -> dict[str, Any]:
    entities = _load_entities(root, base_root=base_root)
    ent = _find_entity(entities, entity_key)
    if ent is None:
        raise ValueError(f"Unknown entity_key: {entity_key}")
    slug = _entity_model_slug(ent)
    eff_base = _effective_base_root(root, base_root)
    concept_path, _ = _resolve_existing_asset(root, f"assets/concepts/entities/{slug}.png", base_root=base_root)
    used_prompt = (prompt or ent.get("art_prompt") or "").strip()
    if not used_prompt:
        import prompt_compiler
        used_prompt = prompt_compiler.compile_prompt(
            root, entity_key, kind="entity_concept", view_mode="single_3d", repo_root=eff_base or ROOT
        )["prompt"]

    _emit_progress("build", 28, f"正在请求外部 3D 引擎（{provider}）生成模型网格...")
    raw_glb = generate_glb_with_provider(eff_base or root, provider, used_prompt, concept_path, target_tris)
    with tempfile.NamedTemporaryFile(prefix=f"{slug}_", suffix=".glb", delete=False) as tf:
        tf.write(raw_glb)
        tmp_path = Path(tf.name)
    try:
        _emit_progress("inspect", 68, "外部 3D 模型已返回，正在用 Blender 标准化身高、朝向与减面...")
        return normalize_model_for_entity(
            root,
            entity_key=entity_key,
            input_path=tmp_path,
            model_slug=slug,
            target_tris=target_tris,
            source=provider,
            activate=activate,
            base_root=base_root,
        )
    finally:
        tmp_path.unlink(missing_ok=True)


def generate_starter_models(root: Path, activate: bool = False, use_blender: bool = True, base_root: Path | None = None) -> dict[str, Any]:
    entities = _load_entities(root, base_root=base_root)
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
            base_root=base_root,
        )
        results.append(res)
    return {"ok": True, "count": len(results), "models": results}


def project_voxel_skin_for_entity(
    root: Path,
    entity_key: str,
    *,
    model_slug: str | None = None,
    texels_per_meter: int = 32,
    route: str = "auto",
    painted_sheet: Path | None = None,
    prompt: str | None = None,
    style_brief: str | None = None,
    execute: bool = False,
    activate: bool = False,
    use_blender: bool = True,
    inspect: bool = True,
    max_tris: int = 3000,
    max_colors: int = 32,
    include_top: bool = True,
    create_art_url: str | None = None,
) -> dict[str, Any]:
    from tools.assets import voxel_texture_projector

    res = voxel_texture_projector.project_voxel_skin(
        root,
        entity_key,
        model_slug=model_slug,
        texels_per_meter=texels_per_meter,
        route=route,
        painted_sheet=painted_sheet,
        prompt=prompt,
        style_brief=style_brief,
        execute=execute,
        activate=activate,
        use_blender=use_blender,
        inspect=inspect,
        max_tris=max_tris,
        max_colors=max_colors,
        include_top=include_top,
        create_art_url=create_art_url,
    )
    if not res.get("dry_run"):
        slug = str(res.get("model_slug") or "")
        if slug:
            manifest = load_manifest(root)
            for item in manifest.get("models", []):
                if item.get("name") == slug:
                    item["skin_texels_per_meter"] = int(res.get("texels_per_meter", texels_per_meter))
                    item["skin_route"] = str(res.get("route", route))
                    item["skin_qa_status"] = str((res.get("projection") or {}).get("qa_status", "unknown"))
                    break
            save_manifest(root, manifest)
    return res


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
    p_vox.add_argument("--style-chipset", default=None)
    p_vox.add_argument("--prompt", default=None)
    p_vox.add_argument("--blueprint-json", type=Path, default=None)
    p_vox.add_argument("--recompile-existing", action="store_true")
    p_vox.add_argument("--use-palette-from-concept", action="store_true")
    p_vox.add_argument("--activate", action="store_true")
    p_vox.add_argument("--no-blender", action="store_true")
    p_vox.add_argument("--no-inspect", action="store_true")
    p_vox.add_argument("--max-tris", type=int, default=3000)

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
    p_norm.add_argument("--voxel-size", type=float, default=0.0)
    p_norm.add_argument("--preserve-rig", choices=PRESERVE_RIG_MODES, default=DEFAULT_PRESERVE_RIG)
    p_norm.add_argument("--activate", action="store_true")
    p_norm.add_argument("--no-inspect", action="store_true")

    p_ins = sub.add_parser("inspect")
    p_ins.add_argument("--root", type=Path, default=ROOT)
    p_ins.add_argument("--project", type=Path, default=None)
    p_ins.add_argument("--entity-key", default=None)
    p_ins.add_argument("--glb", type=Path, default=None)
    p_ins.add_argument("--blueprint", type=Path, default=None)
    p_ins.add_argument("--max-tris", type=int, default=3000)
    p_ins.add_argument("--no-symmetry", action="store_true")

    p_starters = sub.add_parser("generate-starter-models")
    p_starters.add_argument("--root", type=Path, default=ROOT)
    p_starters.add_argument("--project", type=Path, default=None)
    p_starters.add_argument("--activate", action="store_true")
    p_starters.add_argument("--no-blender", action="store_true")

    p_skin = sub.add_parser("project-skin")
    p_skin.add_argument("--root", type=Path, default=ROOT)
    p_skin.add_argument("--project", type=Path, default=None)
    p_skin.add_argument("--entity-key", required=True)
    p_skin.add_argument("--model-slug", default=None)
    p_skin.add_argument("--texels-per-meter", type=int, default=32)
    p_skin.add_argument("--route", default="auto")
    p_skin.add_argument("--painted-sheet", type=Path, default=None)
    p_skin.add_argument("--prompt", default=None)
    p_skin.add_argument("--style-brief", default=None)
    p_skin.add_argument("--execute", action="store_true")
    p_skin.add_argument("--dry-run", action="store_true")
    p_skin.add_argument("--activate", action="store_true")
    p_skin.add_argument("--no-blender", action="store_true")
    p_skin.add_argument("--no-inspect", action="store_true")
    p_skin.add_argument("--max-tris", type=int, default=3000)
    p_skin.add_argument("--max-colors", type=int, default=32)

    p_asm = sub.add_parser("assemble")
    p_asm.add_argument("--root", type=Path, default=ROOT)
    p_asm.add_argument("--project", type=Path, default=None)
    p_asm.add_argument("--parts-json", type=Path, required=True)
    p_asm.add_argument("--entity-key", default=None)
    p_asm.add_argument("--prop-slug", default=None)
    p_asm.add_argument("--model-slug", default=None)
    p_asm.add_argument("--target-height", type=float, default=None)
    p_asm.add_argument("--target-tris", type=int, default=3000)
    p_asm.add_argument("--yaw-deg", type=float, default=0.0)
    p_asm.add_argument("--voxel-size", type=float, default=0.0)
    p_asm.add_argument("--bake-pbr", action="store_true")
    p_asm.add_argument("--bake-size", type=int, default=256)
    p_asm.add_argument("--no-ground", action="store_true")
    p_asm.add_argument("--activate", action="store_true")
    p_asm.add_argument("--no-blender", action="store_true")
    p_asm.add_argument("--no-inspect", action="store_true")

    args = parser.parse_args(argv)
    target_root = args.project.resolve() if args.project is not None else args.root
    base_root = args.root.resolve() if args.project is not None else None
    try:
        if args.command == "status":
            out = cmd_status(target_root, base_root=base_root)
        elif args.command == "generate-voxel":
            out = generate_voxel_for_entity(
                target_root,
                entity_key=args.entity_key,
                model_slug=args.model_slug,
                style=args.style,
                style_chipset=args.style_chipset,
                prompt=args.prompt,
                blueprint_json=args.blueprint_json,
                recompile_existing=args.recompile_existing,
                use_palette_from_concept=args.use_palette_from_concept,
                activate=args.activate,
                use_blender=not args.no_blender,
                inspect=not args.no_inspect,
                max_tris=args.max_tris,
                base_root=base_root,
            )
        elif args.command == "generate-provider":
            out = generate_with_external_provider(
                target_root,
                provider=args.provider,
                entity_key=args.entity_key,
                prompt=args.prompt,
                target_tris=args.target_tris,
                activate=args.activate,
                base_root=base_root,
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
                voxel_size=args.voxel_size,
                preserve_rig=args.preserve_rig,
                activate=args.activate,
                inspect=not args.no_inspect,
                base_root=base_root,
            )
        elif args.command == "inspect":
            out = inspect_entity_model(
                target_root,
                entity_key=args.entity_key,
                glb_path=args.glb,
                blueprint_path=args.blueprint,
                max_tris=args.max_tris,
                require_symmetry=not args.no_symmetry,
                base_root=base_root,
            )
        elif args.command == "project-skin":
            out = project_voxel_skin_for_entity(
                target_root,
                entity_key=args.entity_key,
                model_slug=args.model_slug,
                texels_per_meter=args.texels_per_meter,
                route=args.route,
                painted_sheet=args.painted_sheet,
                prompt=args.prompt,
                style_brief=args.style_brief,
                execute=bool(args.execute and not args.dry_run),
                activate=args.activate,
                use_blender=not args.no_blender,
                inspect=not args.no_inspect,
                max_tris=args.max_tris,
                max_colors=args.max_colors,
            )
        elif args.command == "assemble":
            raw_parts = json.loads(args.parts_json.read_text(encoding="utf-8"))
            parts_list = raw_parts.get("parts") if isinstance(raw_parts, dict) else raw_parts
            out = assemble_split_parts(
                target_root,
                parts_list,
                entity_key=args.entity_key,
                prop_slug=args.prop_slug,
                model_slug=args.model_slug,
                target_height=args.target_height,
                target_tris=args.target_tris,
                yaw_deg=args.yaw_deg,
                voxel_size=args.voxel_size,
                bake_pbr=args.bake_pbr,
                bake_size=args.bake_size,
                grounded=not args.no_ground,
                activate=args.activate,
                use_blender=not args.no_blender,
                inspect=not args.no_inspect,
                base_root=base_root,
            )
        else:
            out = generate_starter_models(target_root, activate=args.activate, use_blender=not args.no_blender, base_root=base_root)
    except ProviderNotConfiguredError as exc:
        print(json.dumps({"ok": False, "code": "provider_not_configured", "provider": exc.provider, "required_env": exc.required_env, "error": str(exc), "hint": exc.hint}, ensure_ascii=False))
        return 2
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1

    print(json.dumps(out, indent=2, ensure_ascii=False))
    if "exit_code" in out:
        return int(out["exit_code"])
    return 0 if out.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
