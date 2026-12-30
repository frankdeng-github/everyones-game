#!/usr/bin/env python3
"""Declarative keyframe animation pipeline & glTF 2.0 (.glb) baker for Everyone's Game entities.

Allows AI agents and creators to inspect, author, validate, and delete keyframe action clips
(stored in `assets/models/entities/<slug>.animations.json`) and bake them directly into
standard glTF 2.0 `animations` inside `<slug>.glb` for native Godot `AnimationPlayer` playback
and Web 3D preview.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import shutil
import struct
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from sync_assets import atomic_write_bytes, load_manifest, save_manifest  # noqa: E402

SCHEMA_VERSION = 1
_CLIP_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_NODE_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$")
VALID_CATEGORIES = ("locomotion", "combat", "emote", "interact", "custom")
VALID_EASINGS = ("linear", "ease_in", "ease_out", "ease_in_out", "step")
BUILTIN_CLIP_ORDER = ("idle", "walk", "jump", "swim", "tread", "attack", "hurt")
SAMPLE_FPS = 24.0

COORDINATE_HINTS: dict[str, str] = {
    "axes": "+Y up, +Z model front, +X character-left (right-handed glTF / Godot).",
    "rotation_deg": "[rx, ry, rz] degrees applied in XYZ order (Rx -> Ry -> Rz).",
    "limb_signs": (
        "Hanging limbs (ArmL, ArmR, LegL, LegR): negative rx swings forward/up (-90 = straight forward, -150 = overhead), "
        "positive rx swings backward. ArmL positive rz flares outward (+X); ArmR negative rz flares outward (-X)."
    ),
    "torso_head_signs": "Torso/Head: positive rx leans/nods forward, negative rx leans back; positive ry turns left.",
    "root_signs": "Root: position [dx, dy, dz] shifts whole character (dy > 0 jumps upward); scale [sx, sy, sz] for squash/stretch.",
}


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


def _load_entities(root: Path, base_root: Path | None = None) -> list[dict[str, Any]]:
    import entity_3d_pipeline

    return entity_3d_pipeline._load_entities(root, base_root=base_root)


def _resolve_entity(root: Path, entity_key: str, base_root: Path | None = None) -> tuple[dict[str, Any], str]:
    import entity_3d_pipeline

    entities = _load_entities(root, base_root=base_root)
    ent = entity_3d_pipeline._find_entity(entities, entity_key)
    if ent is None:
        raise ValueError(f"Unknown entity_key: {entity_key}")
    slug = entity_3d_pipeline._entity_model_slug(ent)
    return ent, slug


def _parse_glb(raw: bytes) -> tuple[dict[str, Any], bytearray]:
    if len(raw) < 20 or raw[:4] != b"glTF":
        raise ValueError("Invalid GLB magic header")
    offset = 12
    gltf_json: dict[str, Any] | None = None
    bin_buf = bytearray()
    while offset + 8 <= len(raw):
        chunk_len, chunk_type = struct.unpack_from("<II", raw, offset)
        chunk_start = offset + 8
        chunk_end = chunk_start + chunk_len
        if chunk_end > len(raw):
            raise ValueError("Truncated GLB chunk")
        if chunk_type == 0x4E4F534A:
            gltf_json = json.loads(raw[chunk_start:chunk_end].decode("utf-8"))
        elif chunk_type == 0x004E4942:
            bin_buf = bytearray(raw[chunk_start:chunk_end])
        offset = chunk_end
    if gltf_json is None:
        raise ValueError("GLB missing JSON chunk")
    return gltf_json, bin_buf


def _pack_glb(gltf_json: dict[str, Any], bin_buf: bytearray) -> bytes:
    while len(bin_buf) % 4 != 0:
        bin_buf.append(0)
    if gltf_json.get("buffers"):
        gltf_json["buffers"][0]["byteLength"] = len(bin_buf)
    elif len(bin_buf) > 0:
        gltf_json["buffers"] = [{"byteLength": len(bin_buf)}]

    json_bytes = json.dumps(gltf_json, separators=(",", ":")).encode("utf-8")
    while len(json_bytes) % 4 != 0:
        json_bytes += b" "

    total_len = 12 + 8 + len(json_bytes) + (8 + len(bin_buf) if len(bin_buf) > 0 else 0)
    out = bytearray()
    out.extend(struct.pack("<III", 0x46546C67, 2, total_len))
    out.extend(struct.pack("<II", len(json_bytes), 0x4E4F534A))
    out.extend(json_bytes)
    if len(bin_buf) > 0:
        out.extend(struct.pack("<II", len(bin_buf), 0x004E4942))
        out.extend(bin_buf)
    return bytes(out)


def read_glb_node_names(glb_path: Path | None) -> list[str]:
    if glb_path is None or not glb_path.is_file():
        return []
    try:
        gltf_json, _ = _parse_glb(glb_path.read_bytes())
    except Exception:
        return []
    names: list[str] = []
    seen: set[str] = set()
    for node in gltf_json.get("nodes") or []:
        n = str(node.get("name") or "").strip()
        if n and n not in seen:
            seen.add(n)
            names.append(n)
    return names


def _resolve_glb_path(root: Path, slug: str, base_root: Path | None = None) -> tuple[Path | None, str]:
    rel = f"assets/models/entities/{slug}.glb"
    proj_cand = root / rel
    if proj_cand.is_file():
        return proj_cand, ("project" if _effective_base_root(root, base_root) is not None else "base")
    eff_base = _effective_base_root(root, base_root)
    if eff_base is not None:
        base_cand = eff_base / rel
        if base_cand.is_file():
            return base_cand, "base"
    return None, "missing"


def get_builtin_clips(parts: list[str] | None = None, height: float = 1.8) -> dict[str, dict[str, Any]]:
    """Return expressive built-in keyframe clips filtered to the model's existing node names."""
    h_scale = max(0.5, min(2.2, float(height or 1.8) / 1.8))
    jump_launch_y = round(0.34 * h_scale, 3)
    jump_h = round(0.58 * h_scale, 3)
    jump_fall_y = round(0.04 * h_scale, 3)
    crouch_y = round(-0.10 * h_scale, 3)
    land_y = round(-0.09 * h_scale, 3)
    idle_bob = round(0.025 * h_scale, 4)
    walk_bob = round(0.04 * h_scale, 4)
    swim_y = round(0.72 * h_scale, 3)
    swim_z = round(-0.52 * h_scale, 3)
    swim_bob = round(0.05 * h_scale, 3)
    tread_bob = round(0.09 * h_scale, 3)

    raw_clips: dict[str, dict[str, Any]] = {
        "idle": {
            "id": "idle",
            "label": "待机",
            "category": "locomotion",
            "duration": 1.8,
            "loop": True,
            "source": "builtin",
            "tracks": {
                "Root": [
                    {"t": 0.0, "position": [0.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.9, "position": [0.0, idle_bob, 0.0], "easing": "ease_in_out"},
                    {"t": 1.8, "position": [0.0, 0.0, 0.0]},
                ],
                "Head": [
                    {"t": 0.0, "rotation_deg": [0.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.45, "rotation_deg": [0.0, 5.0, 0.0], "easing": "ease_in_out"},
                    {"t": 1.35, "rotation_deg": [0.0, -5.0, 0.0], "easing": "ease_in_out"},
                    {"t": 1.8, "rotation_deg": [0.0, 0.0, 0.0]},
                ],
                "ArmL": [
                    {"t": 0.0, "rotation_deg": [0.0, 0.0, 2.0], "easing": "ease_in_out"},
                    {"t": 0.9, "rotation_deg": [-2.0, 0.0, 4.0], "easing": "ease_in_out"},
                    {"t": 1.8, "rotation_deg": [0.0, 0.0, 2.0]},
                ],
                "ArmR": [
                    {"t": 0.0, "rotation_deg": [0.0, 0.0, -2.0], "easing": "ease_in_out"},
                    {"t": 0.9, "rotation_deg": [-2.0, 0.0, -4.0], "easing": "ease_in_out"},
                    {"t": 1.8, "rotation_deg": [0.0, 0.0, -2.0]},
                ],
            },
        },
        "walk": {
            "id": "walk",
            "label": "行走",
            "category": "locomotion",
            "duration": 0.78,
            "loop": True,
            "source": "builtin",
            "tracks": {
                "Root": [
                    {"t": 0.0, "position": [0.0, 0.0, 0.0], "easing": "ease_out"},
                    {"t": 0.195, "position": [0.0, walk_bob, 0.0], "easing": "ease_in"},
                    {"t": 0.39, "position": [0.0, 0.0, 0.0], "easing": "ease_out"},
                    {"t": 0.585, "position": [0.0, walk_bob, 0.0], "easing": "ease_in"},
                    {"t": 0.78, "position": [0.0, 0.0, 0.0]},
                ],
                "Torso": [
                    {"t": 0.0, "rotation_deg": [4.0, 0.0, 0.0]},
                    {"t": 0.78, "rotation_deg": [4.0, 0.0, 0.0]},
                ],
                "ArmL": [
                    {"t": 0.0, "rotation_deg": [0.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.195, "rotation_deg": [-34.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.39, "rotation_deg": [0.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.585, "rotation_deg": [34.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.78, "rotation_deg": [0.0, 0.0, 0.0]},
                ],
                "ArmR": [
                    {"t": 0.0, "rotation_deg": [0.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.195, "rotation_deg": [34.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.39, "rotation_deg": [0.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.585, "rotation_deg": [-34.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.78, "rotation_deg": [0.0, 0.0, 0.0]},
                ],
                "LegL": [
                    {"t": 0.0, "rotation_deg": [0.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.195, "rotation_deg": [37.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.39, "rotation_deg": [0.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.585, "rotation_deg": [-37.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.78, "rotation_deg": [0.0, 0.0, 0.0]},
                ],
                "LegR": [
                    {"t": 0.0, "rotation_deg": [0.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.195, "rotation_deg": [-37.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.39, "rotation_deg": [0.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.585, "rotation_deg": [37.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.78, "rotation_deg": [0.0, 0.0, 0.0]},
                ],
            },
        },
        "jump": {
            "id": "jump",
            "label": "跳跃",
            "category": "locomotion",
            "duration": 0.72,
            "loop": True,
            "source": "builtin",
            "tracks": {
                "Root": [
                    {"t": 0.0, "position": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0], "easing": "ease_out"},
                    {"t": 0.08, "position": [0.0, crouch_y, 0.0], "scale": [1.12, 0.86, 1.12], "easing": "ease_out"},
                    {"t": 0.17, "position": [0.0, jump_launch_y, 0.0], "scale": [0.91, 1.11, 0.91], "easing": "ease_out"},
                    {"t": 0.33, "position": [0.0, jump_h, 0.0], "scale": [0.97, 1.04, 0.97], "easing": "ease_in_out"},
                    {"t": 0.54, "position": [0.0, jump_fall_y, 0.0], "scale": [0.96, 1.04, 0.96], "easing": "ease_in"},
                    {"t": 0.60, "position": [0.0, land_y, 0.0], "scale": [1.13, 0.86, 1.13], "easing": "ease_out"},
                    {"t": 0.72, "position": [0.0, 0.0, 0.0], "scale": [1.0, 1.0, 1.0]},
                ],
                "Torso": [
                    {"t": 0.0, "rotation_deg": [0.0, 0.0, 0.0], "easing": "ease_out"},
                    {"t": 0.08, "rotation_deg": [18.0, -10.0, 0.0], "easing": "ease_out"},
                    {"t": 0.17, "rotation_deg": [-10.0, 14.0, 7.0], "easing": "ease_out"},
                    {"t": 0.33, "rotation_deg": [-9.0, 13.0, 6.0], "easing": "ease_in_out"},
                    {"t": 0.50, "rotation_deg": [8.0, 4.0, 2.0], "easing": "ease_in"},
                    {"t": 0.60, "rotation_deg": [16.0, 0.0, 0.0], "easing": "ease_out"},
                    {"t": 0.72, "rotation_deg": [0.0, 0.0, 0.0]},
                ],
                "Head": [
                    {"t": 0.0, "rotation_deg": [0.0, 0.0, 0.0], "easing": "ease_out"},
                    {"t": 0.08, "rotation_deg": [-6.0, 8.0, 0.0], "easing": "ease_out"},
                    {"t": 0.17, "rotation_deg": [-14.0, -10.0, -4.0], "easing": "ease_out"},
                    {"t": 0.33, "rotation_deg": [-12.0, -10.0, -4.0], "easing": "ease_in_out"},
                    {"t": 0.50, "rotation_deg": [8.0, -2.0, 0.0], "easing": "ease_in"},
                    {"t": 0.60, "rotation_deg": [6.0, 0.0, 0.0], "easing": "ease_out"},
                    {"t": 0.72, "rotation_deg": [0.0, 0.0, 0.0]},
                ],
                "ArmR": [
                    {"t": 0.0, "rotation_deg": [0.0, 0.0, -2.0], "easing": "ease_out"},
                    {"t": 0.08, "rotation_deg": [42.0, 0.0, -8.0], "easing": "ease_out"},
                    {"t": 0.17, "rotation_deg": [-164.0, 8.0, -14.0], "easing": "ease_out"},
                    {"t": 0.33, "rotation_deg": [-160.0, 8.0, -16.0], "easing": "ease_in_out"},
                    {"t": 0.50, "rotation_deg": [-68.0, 0.0, -34.0], "easing": "ease_in"},
                    {"t": 0.60, "rotation_deg": [28.0, 0.0, -14.0], "easing": "ease_out"},
                    {"t": 0.72, "rotation_deg": [0.0, 0.0, -2.0]},
                ],
                "ArmL": [
                    {"t": 0.0, "rotation_deg": [0.0, 0.0, 2.0], "easing": "ease_out"},
                    {"t": 0.08, "rotation_deg": [-30.0, 0.0, 10.0], "easing": "ease_out"},
                    {"t": 0.17, "rotation_deg": [46.0, 0.0, 36.0], "easing": "ease_out"},
                    {"t": 0.33, "rotation_deg": [42.0, 0.0, 38.0], "easing": "ease_in_out"},
                    {"t": 0.50, "rotation_deg": [-26.0, 0.0, 44.0], "easing": "ease_in"},
                    {"t": 0.60, "rotation_deg": [22.0, 0.0, 16.0], "easing": "ease_out"},
                    {"t": 0.72, "rotation_deg": [0.0, 0.0, 2.0]},
                ],
                "LegL": [
                    {"t": 0.0, "rotation_deg": [0.0, 0.0, 0.0], "easing": "ease_out"},
                    {"t": 0.08, "rotation_deg": [-22.0, 0.0, 0.0], "easing": "ease_out"},
                    {"t": 0.17, "rotation_deg": [-68.0, 0.0, 4.0], "easing": "ease_out"},
                    {"t": 0.33, "rotation_deg": [-64.0, 0.0, 4.0], "easing": "ease_in_out"},
                    {"t": 0.50, "rotation_deg": [-22.0, 0.0, 2.0], "easing": "ease_in"},
                    {"t": 0.60, "rotation_deg": [-16.0, 0.0, 0.0], "easing": "ease_out"},
                    {"t": 0.72, "rotation_deg": [0.0, 0.0, 0.0]},
                ],
                "LegR": [
                    {"t": 0.0, "rotation_deg": [0.0, 0.0, 0.0], "easing": "ease_out"},
                    {"t": 0.08, "rotation_deg": [20.0, 0.0, 0.0], "easing": "ease_out"},
                    {"t": 0.17, "rotation_deg": [44.0, 0.0, -4.0], "easing": "ease_out"},
                    {"t": 0.33, "rotation_deg": [40.0, 0.0, -4.0], "easing": "ease_in_out"},
                    {"t": 0.50, "rotation_deg": [18.0, 0.0, -2.0], "easing": "ease_in"},
                    {"t": 0.60, "rotation_deg": [14.0, 0.0, 0.0], "easing": "ease_out"},
                    {"t": 0.72, "rotation_deg": [0.0, 0.0, 0.0]},
                ],
            },
        },
        "swim": {
            "id": "swim",
            "label": "游泳",
            "category": "locomotion",
            "duration": 0.96,
            "loop": True,
            "source": "builtin",
            "tracks": {
                "Root": [
                    {"t": 0.0, "position": [0.0, swim_y, swim_z], "rotation_deg": [74.0, 0.0, -4.0], "easing": "ease_in_out"},
                    {"t": 0.24, "position": [0.0, round(swim_y + swim_bob, 3), swim_z], "rotation_deg": [76.0, 0.0, 4.0], "easing": "ease_in_out"},
                    {"t": 0.48, "position": [0.0, swim_y, swim_z], "rotation_deg": [74.0, 0.0, -4.0], "easing": "ease_in_out"},
                    {"t": 0.72, "position": [0.0, round(swim_y + swim_bob, 3), swim_z], "rotation_deg": [76.0, 0.0, 4.0], "easing": "ease_in_out"},
                    {"t": 0.96, "position": [0.0, swim_y, swim_z], "rotation_deg": [74.0, 0.0, -4.0]},
                ],
                "Head": [
                    {"t": 0.0, "rotation_deg": [-54.0, -6.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.48, "rotation_deg": [-50.0, 6.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.96, "rotation_deg": [-54.0, -6.0, 0.0]},
                ],
                "Torso": [
                    {"t": 0.0, "rotation_deg": [0.0, -6.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.48, "rotation_deg": [0.0, 6.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.96, "rotation_deg": [0.0, -6.0, 0.0]},
                ],
                "ArmL": [
                    {"t": 0.0, "rotation_deg": [-156.0, 0.0, 18.0], "easing": "ease_in_out"},
                    {"t": 0.24, "rotation_deg": [-82.0, 0.0, 52.0], "easing": "ease_in_out"},
                    {"t": 0.48, "rotation_deg": [-14.0, 0.0, 26.0], "easing": "ease_in_out"},
                    {"t": 0.72, "rotation_deg": [-92.0, 0.0, 16.0], "easing": "ease_in_out"},
                    {"t": 0.96, "rotation_deg": [-156.0, 0.0, 18.0]},
                ],
                "ArmR": [
                    {"t": 0.0, "rotation_deg": [-14.0, 0.0, -26.0], "easing": "ease_in_out"},
                    {"t": 0.24, "rotation_deg": [-92.0, 0.0, -16.0], "easing": "ease_in_out"},
                    {"t": 0.48, "rotation_deg": [-156.0, 0.0, -18.0], "easing": "ease_in_out"},
                    {"t": 0.72, "rotation_deg": [-82.0, 0.0, -52.0], "easing": "ease_in_out"},
                    {"t": 0.96, "rotation_deg": [-14.0, 0.0, -26.0]},
                ],
                "LegL": [
                    {"t": 0.0, "rotation_deg": [26.0, 0.0, 4.0], "easing": "ease_in_out"},
                    {"t": 0.24, "rotation_deg": [-24.0, 0.0, 4.0], "easing": "ease_in_out"},
                    {"t": 0.48, "rotation_deg": [26.0, 0.0, 4.0], "easing": "ease_in_out"},
                    {"t": 0.72, "rotation_deg": [-24.0, 0.0, 4.0], "easing": "ease_in_out"},
                    {"t": 0.96, "rotation_deg": [26.0, 0.0, 4.0]},
                ],
                "LegR": [
                    {"t": 0.0, "rotation_deg": [-24.0, 0.0, -4.0], "easing": "ease_in_out"},
                    {"t": 0.24, "rotation_deg": [26.0, 0.0, -4.0], "easing": "ease_in_out"},
                    {"t": 0.48, "rotation_deg": [-24.0, 0.0, -4.0], "easing": "ease_in_out"},
                    {"t": 0.72, "rotation_deg": [26.0, 0.0, -4.0], "easing": "ease_in_out"},
                    {"t": 0.96, "rotation_deg": [-24.0, 0.0, -4.0]},
                ],
            },
        },
        "tread": {
            "id": "tread",
            "label": "漂浮",
            "category": "locomotion",
            "duration": 1.6,
            "loop": True,
            "source": "builtin",
            "tracks": {
                "Root": [
                    {"t": 0.0, "position": [0.0, 0.0, 0.0], "rotation_deg": [-6.0, 0.0, -2.5], "easing": "ease_in_out"},
                    {"t": 0.4, "position": [0.0, tread_bob, 0.0], "rotation_deg": [-3.0, 0.0, 2.5], "easing": "ease_in_out"},
                    {"t": 0.8, "position": [0.0, round(tread_bob * 0.25, 3), 0.0], "rotation_deg": [-6.0, 0.0, -2.5], "easing": "ease_in_out"},
                    {"t": 1.2, "position": [0.0, round(tread_bob * 0.85, 3), 0.0], "rotation_deg": [-3.0, 0.0, 2.5], "easing": "ease_in_out"},
                    {"t": 1.6, "position": [0.0, 0.0, 0.0], "rotation_deg": [-6.0, 0.0, -2.5]},
                ],
                "Head": [
                    {"t": 0.0, "rotation_deg": [5.0, -4.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.8, "rotation_deg": [3.0, 5.0, 0.0], "easing": "ease_in_out"},
                    {"t": 1.6, "rotation_deg": [5.0, -4.0, 0.0]},
                ],
                "Torso": [
                    {"t": 0.0, "rotation_deg": [-4.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.8, "rotation_deg": [-2.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 1.6, "rotation_deg": [-4.0, 0.0, 0.0]},
                ],
                "ArmL": [
                    {"t": 0.0, "rotation_deg": [-24.0, 0.0, 50.0], "easing": "ease_in_out"},
                    {"t": 0.4, "rotation_deg": [-40.0, 0.0, 68.0], "easing": "ease_in_out"},
                    {"t": 0.8, "rotation_deg": [-18.0, 0.0, 44.0], "easing": "ease_in_out"},
                    {"t": 1.2, "rotation_deg": [-38.0, 0.0, 64.0], "easing": "ease_in_out"},
                    {"t": 1.6, "rotation_deg": [-24.0, 0.0, 50.0]},
                ],
                "ArmR": [
                    {"t": 0.0, "rotation_deg": [-18.0, 0.0, -44.0], "easing": "ease_in_out"},
                    {"t": 0.4, "rotation_deg": [-38.0, 0.0, -64.0], "easing": "ease_in_out"},
                    {"t": 0.8, "rotation_deg": [-24.0, 0.0, -50.0], "easing": "ease_in_out"},
                    {"t": 1.2, "rotation_deg": [-40.0, 0.0, -68.0], "easing": "ease_in_out"},
                    {"t": 1.6, "rotation_deg": [-18.0, 0.0, -44.0]},
                ],
                "LegL": [
                    {"t": 0.0, "rotation_deg": [-22.0, 0.0, 6.0], "easing": "ease_in_out"},
                    {"t": 0.4, "rotation_deg": [18.0, 0.0, 4.0], "easing": "ease_in_out"},
                    {"t": 0.8, "rotation_deg": [-22.0, 0.0, 6.0], "easing": "ease_in_out"},
                    {"t": 1.2, "rotation_deg": [18.0, 0.0, 4.0], "easing": "ease_in_out"},
                    {"t": 1.6, "rotation_deg": [-22.0, 0.0, 6.0]},
                ],
                "LegR": [
                    {"t": 0.0, "rotation_deg": [18.0, 0.0, -4.0], "easing": "ease_in_out"},
                    {"t": 0.4, "rotation_deg": [-22.0, 0.0, -6.0], "easing": "ease_in_out"},
                    {"t": 0.8, "rotation_deg": [18.0, 0.0, -4.0], "easing": "ease_in_out"},
                    {"t": 1.2, "rotation_deg": [-22.0, 0.0, -6.0], "easing": "ease_in_out"},
                    {"t": 1.6, "rotation_deg": [18.0, 0.0, -4.0]},
                ],
            },
        },
        "attack": {
            "id": "attack",
            "label": "攻击",
            "category": "combat",
            "duration": 0.48,
            "loop": True,
            "source": "builtin",
            "tracks": {
                "Torso": [
                    {"t": 0.0, "rotation_deg": [0.0, 0.0, 0.0], "easing": "ease_out"},
                    {"t": 0.14, "rotation_deg": [-8.0, -16.0, 0.0], "easing": "ease_in"},
                    {"t": 0.28, "rotation_deg": [14.0, 14.0, 0.0], "easing": "ease_out"},
                    {"t": 0.48, "rotation_deg": [0.0, 0.0, 0.0]},
                ],
                "ArmR": [
                    {"t": 0.0, "rotation_deg": [0.0, 0.0, 0.0], "easing": "ease_out"},
                    {"t": 0.14, "rotation_deg": [-122.0, 0.0, -10.0], "easing": "ease_in"},
                    {"t": 0.28, "rotation_deg": [-22.0, 12.0, -4.0], "easing": "ease_out"},
                    {"t": 0.48, "rotation_deg": [0.0, 0.0, 0.0]},
                ],
                "ArmL": [
                    {"t": 0.0, "rotation_deg": [0.0, 0.0, 0.0], "easing": "ease_out"},
                    {"t": 0.14, "rotation_deg": [18.0, 0.0, 10.0], "easing": "ease_in"},
                    {"t": 0.28, "rotation_deg": [30.0, 0.0, 14.0], "easing": "ease_out"},
                    {"t": 0.48, "rotation_deg": [0.0, 0.0, 0.0]},
                ],
            },
        },
        "hurt": {
            "id": "hurt",
            "label": "受击",
            "category": "combat",
            "duration": 0.42,
            "loop": True,
            "source": "builtin",
            "fx": {"hurt_flash": True},
            "tracks": {
                "Root": [
                    {"t": 0.0, "position": [0.0, 0.0, 0.0], "easing": "ease_out"},
                    {"t": 0.12, "position": [0.0, 0.03, -0.08], "easing": "ease_in_out"},
                    {"t": 0.42, "position": [0.0, 0.0, 0.0]},
                ],
                "Torso": [
                    {"t": 0.0, "rotation_deg": [0.0, 0.0, 0.0], "easing": "ease_out"},
                    {"t": 0.12, "rotation_deg": [-18.0, 0.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.42, "rotation_deg": [0.0, 0.0, 0.0]},
                ],
                "Head": [
                    {"t": 0.0, "rotation_deg": [0.0, 0.0, 0.0], "easing": "ease_out"},
                    {"t": 0.12, "rotation_deg": [-14.0, 10.0, 0.0], "easing": "ease_in_out"},
                    {"t": 0.42, "rotation_deg": [0.0, 0.0, 0.0]},
                ],
                "ArmL": [
                    {"t": 0.0, "rotation_deg": [0.0, 0.0, 0.0], "easing": "ease_out"},
                    {"t": 0.12, "rotation_deg": [-25.0, 0.0, 26.0], "easing": "ease_in_out"},
                    {"t": 0.42, "rotation_deg": [0.0, 0.0, 0.0]},
                ],
                "ArmR": [
                    {"t": 0.0, "rotation_deg": [0.0, 0.0, 0.0], "easing": "ease_out"},
                    {"t": 0.12, "rotation_deg": [-25.0, 0.0, -26.0], "easing": "ease_in_out"},
                    {"t": 0.42, "rotation_deg": [0.0, 0.0, 0.0]},
                ],
            },
        },
    }

    if parts:
        part_set = set(parts)
        for clip in raw_clips.values():
            filtered = {p: kfs for p, kfs in clip["tracks"].items() if p in part_set}
            if filtered:
                clip["tracks"] = filtered
    return raw_clips


def _coerce_vec3(val: Any, name: str, lo: float, hi: float) -> list[float]:
    if not isinstance(val, (list, tuple)) or len(val) != 3:
        raise ValueError(f"{name} must be a 3-element number array")
    out: list[float] = []
    for item in val:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ValueError(f"{name} elements must be numbers")
        f = float(item)
        if not math.isfinite(f) or f < lo or f > hi:
            raise ValueError(f"{name} value {f} out of safe range [{lo}, {hi}]")
        out.append(round(f, 5))
    return out


def validate_and_normalize_clip(
    clip_id: str,
    raw_clip: dict[str, Any],
    allowed_parts: list[str] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    cid = str(clip_id or raw_clip.get("id") or "").strip().lower()
    if not _CLIP_ID_RE.fullmatch(cid):
        raise ValueError(f"Invalid clip_id {cid!r}: must match ^[a-z][a-z0-9_]{{0,39}}$")
    if not isinstance(raw_clip, dict):
        raise ValueError("clip payload must be a JSON object")

    raw_dur = raw_clip.get("duration")
    if isinstance(raw_dur, bool) or not isinstance(raw_dur, (int, float)):
        raise ValueError("clip.duration must be a number in [0.08, 12.0]")
    duration = float(raw_dur)
    if not math.isfinite(duration) or duration < 0.08 or duration > 12.0:
        raise ValueError(f"clip.duration {duration} out of range [0.08, 12.0]")

    label = str(raw_clip.get("label") or cid).strip()[:40] or cid
    category = str(raw_clip.get("category") or "custom").strip().lower()
    if category not in VALID_CATEGORIES:
        raise ValueError(f"clip.category {category!r} must be one of {VALID_CATEGORIES}")
    loop = bool(raw_clip.get("loop", True))

    raw_tracks = raw_clip.get("tracks")
    if not isinstance(raw_tracks, dict) or not raw_tracks:
        raise ValueError("clip.tracks must be a non-empty object mapping part name -> keyframe array")

    warnings: list[str] = []
    allowed_set = set(allowed_parts) if allowed_parts else None
    norm_tracks: dict[str, list[dict[str, Any]]] = {}
    matched_parts = 0

    for part_name, raw_kfs in raw_tracks.items():
        pname = str(part_name or "").strip()
        if not _NODE_NAME_RE.fullmatch(pname):
            raise ValueError(f"Invalid part name in tracks: {part_name!r}")
        if allowed_set is not None:
            if pname in allowed_set:
                matched_parts += 1
            else:
                warnings.append(f"Part '{pname}' not found in model nodes {sorted(allowed_set)}; track will be ignored on bake")
        if not isinstance(raw_kfs, list) or len(raw_kfs) < 1:
            raise ValueError(f"Track '{pname}' must contain at least 1 keyframe")
        if len(raw_kfs) > 128:
            raise ValueError(f"Track '{pname}' exceeds maximum 128 keyframes")

        prev_t = -1.0
        norm_kfs: list[dict[str, Any]] = []
        for idx, kf in enumerate(raw_kfs):
            if not isinstance(kf, dict):
                raise ValueError(f"Track '{pname}' keyframe[{idx}] must be an object")
            raw_t = kf.get("t")
            if isinstance(raw_t, bool) or not isinstance(raw_t, (int, float)):
                raise ValueError(f"Track '{pname}' keyframe[{idx}].t must be a number")
            t_val = float(raw_t)
            if not math.isfinite(t_val) or t_val < 0.0 or t_val > duration + 1e-4:
                raise ValueError(f"Track '{pname}' keyframe[{idx}].t={t_val} out of [0, {duration}]")
            t_val = min(t_val, duration)
            if t_val < prev_t - 1e-6:
                raise ValueError(f"Track '{pname}' keyframes must have non-decreasing t")
            prev_t = t_val

            easing = str(kf.get("easing") or "linear").strip().lower()
            if easing not in VALID_EASINGS:
                raise ValueError(f"Track '{pname}' keyframe[{idx}].easing {easing!r} must be one of {VALID_EASINGS}")

            entry: dict[str, Any] = {"t": round(t_val, 5)}
            if kf.get("position") is not None:
                entry["position"] = _coerce_vec3(kf["position"], f"{pname}[{idx}].position", -3.0, 3.0)
            if kf.get("rotation_deg") is not None:
                entry["rotation_deg"] = _coerce_vec3(kf["rotation_deg"], f"{pname}[{idx}].rotation_deg", -360.0, 360.0)
            if kf.get("scale") is not None:
                entry["scale"] = _coerce_vec3(kf["scale"], f"{pname}[{idx}].scale", 0.25, 2.5)
            if "position" not in entry and "rotation_deg" not in entry and "scale" not in entry:
                raise ValueError(f"Track '{pname}' keyframe[{idx}] must set at least one of position, rotation_deg, scale")
            if easing != "linear":
                entry["easing"] = easing
            norm_kfs.append(entry)
        norm_tracks[pname] = norm_kfs

    if allowed_set is not None and matched_parts == 0:
        raise ValueError(
            f"None of the track parts {sorted(norm_tracks.keys())} match model nodes {sorted(allowed_set)}"
        )

    out: dict[str, Any] = {
        "id": cid,
        "label": label,
        "category": category,
        "duration": round(duration, 5),
        "loop": loop,
        "tracks": norm_tracks,
    }
    raw_fx = raw_clip.get("fx")
    if isinstance(raw_fx, dict):
        fx_clean: dict[str, Any] = {}
        if "hurt_flash" in raw_fx:
            fx_clean["hurt_flash"] = bool(raw_fx["hurt_flash"])
        if fx_clean:
            out["fx"] = fx_clean
    desc = str(raw_clip.get("description") or "").strip()
    if desc:
        out["description"] = desc[:240]
    return out, warnings


def _read_anim_file(root: Path, slug: str) -> dict[str, dict[str, Any]]:
    path = root / "assets" / "models" / "entities" / f"{slug}.animations.json"
    if not path.is_file():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    raw_clips = doc.get("clips") if isinstance(doc, dict) else None
    if not isinstance(raw_clips, dict):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for cid, val in raw_clips.items():
        if isinstance(val, dict):
            item = dict(val)
            item.setdefault("id", str(cid))
            out[str(cid)] = item
    return out


def _write_anim_file(root: Path, slug: str, clips: dict[str, dict[str, Any]]) -> Path:
    path = root / "assets" / "models" / "entities" / f"{slug}.animations.json"
    doc = {
        "schema_version": SCHEMA_VERSION,
        "clips": {k: clips[k] for k in sorted(clips.keys())},
    }
    atomic_write_bytes(path, (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    return path


def _load_authored_clips(root: Path, slug: str, base_root: Path | None = None) -> tuple[dict[str, dict[str, Any]], set[str], set[str]]:
    eff_base = _effective_base_root(root, base_root)
    base_clips: dict[str, dict[str, Any]] = {}
    if eff_base is not None:
        base_clips = _read_anim_file(eff_base, slug)
    proj_clips = _read_anim_file(root, slug)
    merged = dict(base_clips)
    merged.update(proj_clips)
    return merged, set(base_clips.keys()), set(proj_clips.keys())


def _apply_easing(u: float, easing: str) -> float:
    u = max(0.0, min(1.0, u))
    if easing == "step":
        return 0.0 if u < 1.0 else 1.0
    if easing == "ease_in":
        return u * u
    if easing == "ease_out":
        return 1.0 - (1.0 - u) * (1.0 - u)
    if easing == "ease_in_out":
        return 2.0 * u * u if u < 0.5 else 1.0 - ((-2.0 * u + 2.0) ** 2) / 2.0
    return u


def _eval_vec3_channel(kfs: list[dict[str, Any]], field: str, default_val: list[float], t: float) -> list[float]:
    filtered = [(float(k["t"]), k[field], str(k.get("easing") or "linear")) for k in kfs if field in k]
    if not filtered:
        return list(default_val)
    if t <= filtered[0][0] or len(filtered) == 1:
        return list(filtered[0][1])
    if t >= filtered[-1][0]:
        return list(filtered[-1][1])
    for i in range(len(filtered) - 1):
        t0, v0, ease0 = filtered[i]
        t1, v1, _ = filtered[i + 1]
        if t0 <= t <= t1:
            span = t1 - t0
            if span <= 1e-8:
                return list(v1)
            u = _apply_easing((t - t0) / span, ease0)
            return [v0[j] + (v1[j] - v0[j]) * u for j in range(3)]
    return list(filtered[-1][1])


def _euler_xyz_deg_to_quat(rx_deg: float, ry_deg: float, rz_deg: float) -> list[float]:
    """Convert Euler XYZ degrees (Rz * Ry * Rx) to unit quaternion [x, y, z, w]."""
    hx = math.radians(rx_deg) * 0.5
    hy = math.radians(ry_deg) * 0.5
    hz = math.radians(rz_deg) * 0.5
    cx, sx = math.cos(hx), math.sin(hx)
    cy, sy = math.cos(hy), math.sin(hy)
    cz, sz = math.cos(hz), math.sin(hz)
    # q = qz * qy * qx
    x = sx * cy * cz - cx * sy * sz
    y = cx * sy * cz + sx * cy * sz
    z = cx * cy * sz - sx * sy * cz
    w = cx * cy * cz + sx * sy * sz
    norm = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    return [x / norm, y / norm, z / norm, w / norm]


def _quat_mul(a: list[float], b: list[float]) -> list[float]:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    x = aw * bx + ax * bw + ay * bz - az * by
    y = aw * by - ax * bz + ay * bw + az * bx
    z = aw * bz + ax * by - ay * bx + az * bw
    w = aw * bw - ax * bx - ay * by - az * bz
    norm = math.sqrt(x * x + y * y + z * z + w * w) or 1.0
    return [x / norm, y / norm, z / norm, w / norm]


def _sample_times(kfs: list[dict[str, Any]], duration: float) -> list[float]:
    pts = {0.0, round(duration, 5)}
    for kf in kfs:
        pts.add(round(float(kf["t"]), 5))
    steps = max(2, int(math.ceil(duration * SAMPLE_FPS)))
    for i in range(1, steps):
        pts.add(round((duration * i) / steps, 5))
    return sorted(pts)


def bake_animations_into_glb(src_glb: Path, clips: dict[str, dict[str, Any]], dst_glb: Path) -> dict[str, Any]:
    """Bake declarative keyframe clips into standard glTF 2.0 `animations` inside a .glb file."""
    gltf_json, bin_buf = _parse_glb(src_glb.read_bytes())
    nodes = gltf_json.get("nodes") or []
    node_by_name: dict[str, int] = {}
    for idx, node in enumerate(nodes):
        n = str(node.get("name") or "").strip()
        if n and n not in node_by_name:
            node_by_name[n] = idx

    buffer_views: list[dict[str, Any]] = list(gltf_json.get("bufferViews") or [])
    accessors: list[dict[str, Any]] = list(gltf_json.get("accessors") or [])

    extras = gltf_json.get("extras")
    if not isinstance(extras, dict):
        extras = {}
    prev_baked = set(extras.get("eg_baked_animations") or [])

    existing_anims = [
        a for a in (gltf_json.get("animations") or [])
        if str(a.get("name") or "") not in prev_baked and str(a.get("name") or "") not in clips
    ]

    def _append_f32_accessor(values: list[float], acc_type: str, include_minmax: bool = False) -> int:
        while len(bin_buf) % 4 != 0:
            bin_buf.append(0)
        offset = len(bin_buf)
        raw = struct.pack(f"<{len(values)}f", *values)
        bin_buf.extend(raw)
        bv_idx = len(buffer_views)
        buffer_views.append({"buffer": 0, "byteOffset": offset, "byteLength": len(raw)})
        comps = {"SCALAR": 1, "VEC3": 3, "VEC4": 4}[acc_type]
        count = len(values) // comps
        acc: dict[str, Any] = {
            "bufferView": bv_idx,
            "componentType": 5126,
            "count": count,
            "type": acc_type,
        }
        if include_minmax and count > 0:
            acc["min"] = [min(values[c::comps]) for c in range(comps)]
            acc["max"] = [max(values[c::comps]) for c in range(comps)]
        acc_idx = len(accessors)
        accessors.append(acc)
        return acc_idx

    baked_names: list[str] = []
    new_anims: list[dict[str, Any]] = list(existing_anims)

    for cid in sorted(clips.keys()):
        clip = clips[cid]
        duration = float(clip.get("duration", 1.0))
        tracks = clip.get("tracks") or {}
        samplers: list[dict[str, Any]] = []
        channels: list[dict[str, Any]] = []

        for pname, kfs in tracks.items():
            node_idx = node_by_name.get(pname)
            if node_idx is None or not kfs:
                continue
            node = nodes[node_idx]
            if "matrix" in node:
                continue
            base_t = [float(v) for v in (node.get("translation") or [0.0, 0.0, 0.0])]
            base_q = [float(v) for v in (node.get("rotation") or [0.0, 0.0, 0.0, 1.0])]
            base_s = [float(v) for v in (node.get("scale") or [1.0, 1.0, 1.0])]

            times = _sample_times(kfs, duration)
            t_acc = _append_f32_accessor(times, "SCALAR", include_minmax=True)

            has_pos = any("position" in k for k in kfs)
            has_rot = any("rotation_deg" in k for k in kfs)
            has_scl = any("scale" in k for k in kfs)

            if has_pos:
                pos_vals: list[float] = []
                for t in times:
                    dp = _eval_vec3_channel(kfs, "position", [0.0, 0.0, 0.0], t)
                    pos_vals.extend((base_t[0] + dp[0], base_t[1] + dp[1], base_t[2] + dp[2]))
                v_acc = _append_f32_accessor(pos_vals, "VEC3")
                s_idx = len(samplers)
                samplers.append({"input": t_acc, "interpolation": "LINEAR", "output": v_acc})
                channels.append({"sampler": s_idx, "target": {"node": node_idx, "path": "translation"}})

            if has_rot:
                rot_vals: list[float] = []
                prev_q: list[float] | None = None
                for t in times:
                    dr = _eval_vec3_channel(kfs, "rotation_deg", [0.0, 0.0, 0.0], t)
                    q = _quat_mul(base_q, _euler_xyz_deg_to_quat(dr[0], dr[1], dr[2]))
                    if prev_q is not None:
                        dot = sum(q[j] * prev_q[j] for j in range(4))
                        if dot < 0.0:
                            q = [-c for c in q]
                    prev_q = q
                    rot_vals.extend(q)
                v_acc = _append_f32_accessor(rot_vals, "VEC4")
                s_idx = len(samplers)
                samplers.append({"input": t_acc, "interpolation": "LINEAR", "output": v_acc})
                channels.append({"sampler": s_idx, "target": {"node": node_idx, "path": "rotation"}})

            if has_scl:
                scl_vals: list[float] = []
                for t in times:
                    ds = _eval_vec3_channel(kfs, "scale", [1.0, 1.0, 1.0], t)
                    scl_vals.extend((base_s[0] * ds[0], base_s[1] * ds[1], base_s[2] * ds[2]))
                v_acc = _append_f32_accessor(scl_vals, "VEC3")
                s_idx = len(samplers)
                samplers.append({"input": t_acc, "interpolation": "LINEAR", "output": v_acc})
                channels.append({"sampler": s_idx, "target": {"node": node_idx, "path": "scale"}})

        if channels:
            new_anims.append({"name": cid, "samplers": samplers, "channels": channels})
            baked_names.append(cid)

    gltf_json["bufferViews"] = buffer_views
    gltf_json["accessors"] = accessors
    if new_anims:
        gltf_json["animations"] = new_anims
    else:
        gltf_json.pop("animations", None)

    if baked_names:
        extras["eg_baked_animations"] = baked_names
    else:
        extras.pop("eg_baked_animations", None)
    if extras:
        gltf_json["extras"] = extras
    else:
        gltf_json.pop("extras", None)

    atomic_write_bytes(dst_glb, _pack_glb(gltf_json, bin_buf))
    return {
        "ok": True,
        "baked_clips": baked_names,
        "animation_count": len(new_anims),
    }


def _update_manifest_animations(root: Path, slug: str, rel_model: str, clip_ids: list[str]) -> None:
    manifest = load_manifest(root)
    models = list(manifest.get("models") or [])
    found = False
    for entry in models:
        if entry.get("name") == slug:
            entry["animations"] = sorted(clip_ids)
            found = True
            break
    if not found:
        models.append({
            "name": slug,
            "path": rel_model,
            "format": "glb",
            "style": "voxel_animated",
            "source": "animation_bake",
            "animations": sorted(clip_ids),
        })
    manifest["models"] = models
    save_manifest(root, manifest)


def list_entity_animations(
    root: Path,
    entity_key: str,
    base_root: Path | None = None,
) -> dict[str, Any]:
    ent, slug = _resolve_entity(root, entity_key, base_root=base_root)
    glb_path, glb_scope = _resolve_glb_path(root, slug, base_root=base_root)
    parts = read_glb_node_names(glb_path)
    height = float(ent.get("height") or 1.8)
    builtins = get_builtin_clips(parts or None, height=height)
    authored, base_ids, proj_ids = _load_authored_clips(root, slug, base_root=base_root)

    eff_base = _effective_base_root(root, base_root)
    merged: dict[str, dict[str, Any]] = {}
    for cid, clip in builtins.items():
        merged[cid] = dict(clip)
    for cid, clip in authored.items():
        item = dict(clip)
        item["id"] = cid
        if cid in proj_ids:
            item["source"] = "project" if eff_base is not None else "custom"
        elif cid in base_ids:
            item["source"] = "base_custom"
        else:
            item["source"] = "custom"
        item["overrides_builtin"] = cid in builtins
        merged[cid] = item

    ordered_ids = [cid for cid in BUILTIN_CLIP_ORDER if cid in merged] + sorted(
        cid for cid in merged.keys() if cid not in BUILTIN_CLIP_ORDER
    )
    clips_list = [merged[cid] for cid in ordered_ids]

    return {
        "ok": True,
        "entity_key": str(ent.get("key") or entity_key),
        "entity_name": str(ent.get("name") or entity_key),
        "model_slug": slug,
        "height": height,
        "has_model": glb_path is not None,
        "model_scope": glb_scope,
        "parts": parts,
        "clips": clips_list,
        "custom_clip_ids": sorted(authored.keys()),
        "coordinate_hints": COORDINATE_HINTS,
    }


def upsert_entity_animation(
    root: Path,
    entity_key: str,
    clip_id: str,
    raw_clip: dict[str, Any],
    *,
    bake: bool = True,
    base_root: Path | None = None,
) -> dict[str, Any]:
    ent, slug = _resolve_entity(root, entity_key, base_root=base_root)
    glb_path, _ = _resolve_glb_path(root, slug, base_root=base_root)
    parts = read_glb_node_names(glb_path)

    norm_clip, warnings = validate_and_normalize_clip(clip_id, raw_clip, allowed_parts=parts or None)
    cid = norm_clip["id"]

    # Read current root's own animation file (plus base custom clips if project overrides)
    proj_clips = _read_anim_file(root, slug)
    proj_clips[cid] = norm_clip
    anim_path = _write_anim_file(root, slug, proj_clips)

    baked_info: dict[str, Any] = {"ok": False, "baked_clips": [], "animation_count": 0}
    model_rel = f"assets/models/entities/{slug}.glb"
    if bake and glb_path is not None:
        authored, _, _ = _load_authored_clips(root, slug, base_root=base_root)
        dst_glb = root / model_rel
        # Always bake from project GLB if already present, else copy base GLB into project sandbox
        src_glb = dst_glb if dst_glb.is_file() else glb_path
        baked_info = bake_animations_into_glb(src_glb, authored, dst_glb)
        _update_manifest_animations(root, slug, model_rel, baked_info["baked_clips"])

    return {
        "ok": True,
        "entity_key": str(ent.get("key") or entity_key),
        "model_slug": slug,
        "clip": norm_clip,
        "warnings": warnings,
        "animations_path": str(anim_path.relative_to(root)),
        "baked": bool(baked_info.get("ok")),
        "baked_clips": baked_info.get("baked_clips", []),
        "animation_count": baked_info.get("animation_count", 0),
        "model_path": model_rel if glb_path is not None else "",
    }


def delete_entity_animation(
    root: Path,
    entity_key: str,
    clip_id: str,
    *,
    bake: bool = True,
    base_root: Path | None = None,
) -> dict[str, Any]:
    ent, slug = _resolve_entity(root, entity_key, base_root=base_root)
    cid = str(clip_id or "").strip().lower()
    if not _CLIP_ID_RE.fullmatch(cid):
        raise ValueError(f"Invalid clip_id: {clip_id!r}")

    proj_clips = _read_anim_file(root, slug)
    existed = cid in proj_clips
    if existed:
        del proj_clips[cid]
        _write_anim_file(root, slug, proj_clips)

    glb_path, _ = _resolve_glb_path(root, slug, base_root=base_root)
    model_rel = f"assets/models/entities/{slug}.glb"
    baked_info: dict[str, Any] = {"ok": False, "baked_clips": [], "animation_count": 0}
    if bake and glb_path is not None:
        dst_glb = root / model_rel
        if dst_glb.is_file():
            authored, _, _ = _load_authored_clips(root, slug, base_root=base_root)
            baked_info = bake_animations_into_glb(dst_glb, authored, dst_glb)
            _update_manifest_animations(root, slug, model_rel, baked_info["baked_clips"])

    return {
        "ok": True,
        "entity_key": str(ent.get("key") or entity_key),
        "model_slug": slug,
        "deleted": cid,
        "existed": existed,
        "baked_clips": baked_info.get("baked_clips", []),
    }


def rebake_entity_animations_if_present(
    root: Path,
    slug: str,
    glb_path: Path,
    base_root: Path | None = None,
) -> dict[str, Any] | None:
    """Re-bake existing authored animations after a model rebuild or normalize."""
    if not glb_path.is_file():
        return None
    authored, _, _ = _load_authored_clips(root, slug, base_root=base_root)
    if not authored:
        return None
    res = bake_animations_into_glb(glb_path, authored, glb_path)
    _update_manifest_animations(root, slug, f"assets/models/entities/{slug}.glb", res["baked_clips"])
    return res


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Declarative entity animation pipeline and glTF 2.0 baker.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list")
    p_list.add_argument("--root", type=Path, default=ROOT)
    p_list.add_argument("--project", type=Path, default=None)
    p_list.add_argument("--entity-key", required=True)

    p_up = sub.add_parser("upsert")
    p_up.add_argument("--root", type=Path, default=ROOT)
    p_up.add_argument("--project", type=Path, default=None)
    p_up.add_argument("--entity-key", required=True)
    p_up.add_argument("--clip-id", required=True)
    p_up.add_argument("--clip-json", required=True)
    p_up.add_argument("--no-bake", action="store_true")

    p_del = sub.add_parser("delete")
    p_del.add_argument("--root", type=Path, default=ROOT)
    p_del.add_argument("--project", type=Path, default=None)
    p_del.add_argument("--entity-key", required=True)
    p_del.add_argument("--clip-id", required=True)
    p_del.add_argument("--no-bake", action="store_true")

    p_bake = sub.add_parser("bake")
    p_bake.add_argument("--root", type=Path, default=ROOT)
    p_bake.add_argument("--project", type=Path, default=None)
    p_bake.add_argument("--entity-key", required=True)

    args = parser.parse_args(argv)
    target_root = args.project.resolve() if args.project is not None else args.root
    base_root = args.root.resolve() if args.project is not None else None
    try:
        if args.command == "list":
            out = list_entity_animations(target_root, args.entity_key, base_root=base_root)
        elif args.command == "upsert":
            clip_obj = json.loads(args.clip_json)
            out = upsert_entity_animation(
                target_root,
                args.entity_key,
                args.clip_id,
                clip_obj,
                bake=not args.no_bake,
                base_root=base_root,
            )
        elif args.command == "delete":
            out = delete_entity_animation(
                target_root,
                args.entity_key,
                args.clip_id,
                bake=not args.no_bake,
                base_root=base_root,
            )
        else:
            ent, slug = _resolve_entity(target_root, args.entity_key, base_root=base_root)
            glb_path, _ = _resolve_glb_path(target_root, slug, base_root=base_root)
            if glb_path is None:
                raise FileNotFoundError(f"Model .glb not found for entity '{args.entity_key}' ({slug}.glb)")
            authored, _, _ = _load_authored_clips(target_root, slug, base_root=base_root)
            dst_glb = target_root / "assets" / "models" / "entities" / f"{slug}.glb"
            if not dst_glb.is_file() and glb_path != dst_glb:
                dst_glb.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(glb_path, dst_glb)
            res = bake_animations_into_glb(dst_glb, authored, dst_glb)
            _update_manifest_animations(target_root, slug, f"assets/models/entities/{slug}.glb", res["baked_clips"])
            out = {"ok": True, "entity_key": str(ent.get("key") or args.entity_key), "model_slug": slug, **res}
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1

    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
