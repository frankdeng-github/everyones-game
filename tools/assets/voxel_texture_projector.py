#!/usr/bin/env python3
"""Phase B Pillow+NumPy UV atlas back-projector for 3D voxel skins."""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools.assets.phase_b_contracts import (
    ATLAS_PADDING_PX,
    DEFAULT_TEXELS_PER_METER,
    FACE_NAMES,
    KEY_BG_HEX,
    KEY_BG_RGB,
    MIN_FACE_TILE_PX,
    ORTHO_VIEWS,
)
from tools.assets.pixel_refine import matte_key_rgba, quantize_oklab


def _parse_hex_rgb(color: str, fallback: tuple[int, int, int] = (136, 136, 136)) -> tuple[int, int, int]:
    s = str(color or "").strip().lstrip("#")
    if len(s) == 6:
        try:
            return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
        except ValueError:
            return fallback
    return fallback


def _iter_blueprint_boxes(blueprint: dict[str, Any]) -> list[dict[str, Any]]:
    boxes: list[dict[str, Any]] = []
    for part in blueprint.get("parts") or []:
        for box in part.get("boxes") or []:
            boxes.append(box)
    for box in blueprint.get("boxes") or []:
        boxes.append(box)
    return boxes


def _box_bounds(box: dict[str, Any]) -> dict[str, tuple[float, float]]:
    cx, cy, cz = [float(v) for v in box.get("center", [0.0, 0.0, 0.0])]
    sx, sy, sz = [float(v) for v in box.get("size", [0.25, 0.25, 0.25])]
    return {
        "x": (cx - sx * 0.5, cx + sx * 0.5),
        "y": (cy - sy * 0.5, cy + sy * 0.5),
        "z": (cz - sz * 0.5, cz + sz * 0.5),
    }


def _face_tile_size(box: dict[str, Any], face: str, tpm: int) -> tuple[int, int]:
    sx, sy, sz = [float(v) for v in box.get("size", [0.25, 0.25, 0.25])]
    if face in ("front", "back"):
        u_ext, v_ext = sx, sy
    elif face in ("left", "right"):
        u_ext, v_ext = sz, sy
    else:
        u_ext, v_ext = sx, sz
    pw = max(MIN_FACE_TILE_PX, int(round(u_ext * tpm)))
    ph = max(MIN_FACE_TILE_PX, int(round(v_ext * tpm)))
    return pw, ph


def _next_pow2(n: int) -> int:
    p = 1
    while p < n:
        p *= 2
    return p


def _pack_tiles(
    tiles: list[tuple[int, str, int, int]],
    pad: int = ATLAS_PADDING_PX,
) -> tuple[int, int, dict[tuple[int, str], tuple[int, int, int, int]]]:
    """Shelf-pack (box_idx, face, pw, ph) into smallest power-of-two RGBA atlas."""
    if not tiles:
        return 32, 32, {}

    sorted_tiles = sorted(tiles, key=lambda t: (-(t[3] + 2 * pad), -(t[2] + 2 * pad), t[0], t[1]))
    total_area = sum((w + 2 * pad) * (h + 2 * pad) for _, _, w, h in sorted_tiles)
    max_tile_w = max(w + 2 * pad for _, _, w, h in sorted_tiles)
    min_side = max(32, _next_pow2(max_tile_w), _next_pow2(int(np.ceil(np.sqrt(total_area)))))

    atlas_w = min_side
    while True:
        x = 0
        y = 0
        shelf_h = 0
        placements: dict[tuple[int, str], tuple[int, int, int, int]] = {}
        for box_idx, face, pw, ph in sorted_tiles:
            ow = pw + 2 * pad
            oh = ph + 2 * pad
            if x + ow > atlas_w:
                x = 0
                y += shelf_h
                shelf_h = 0
            placements[(box_idx, face)] = (x + pad, y + pad, pw, ph)
            x += ow
            if oh > shelf_h:
                shelf_h = oh
        used_h = y + shelf_h
        atlas_h = max(32, _next_pow2(used_h))
        if atlas_h <= atlas_w * 2 or atlas_w >= 4096:
            return atlas_w, atlas_h, placements
        atlas_w *= 2


def _is_magenta(rgb: np.ndarray, tol: float = 28.0) -> np.ndarray:
    key = np.array(KEY_BG_RGB, dtype=np.float32)
    dist = np.linalg.norm(rgb.astype(np.float32) - key, axis=-1)
    return dist <= tol


def _fill_nearest_valid(tile_rgb: np.ndarray, valid_mask: np.ndarray) -> np.ndarray:
    """Fill invalid pixels in a small tile from nearest valid pixel using NumPy only."""
    if np.all(valid_mask):
        return tile_rgb
    vy, vx = np.where(valid_mask)
    iy, ix = np.where(~valid_mask)
    dy = iy[:, None] - vy[None, :]
    dx = ix[:, None] - vx[None, :]
    nearest = np.argmin(dy * dy + dx * dx, axis=1)
    out = tile_rgb.copy()
    out[iy, ix] = tile_rgb[vy[nearest], vx[nearest]]
    return out


def _sample_face_from_panel(
    sheet_rgba: np.ndarray,
    mask_rgba: np.ndarray | None,
    panel: dict[str, Any],
    bounds: dict[str, tuple[float, float]],
    pw: int,
    ph: int,
) -> tuple[np.ndarray | None, bool]:
    """Sample a (ph, pw, 3) RGB tile from an orthographic ViewPanelRect."""
    axis_u = str(panel.get("axis_u", "x"))
    axis_v = str(panel.get("axis_v", "y"))
    u0, u1 = bounds.get(axis_u, (0.0, 0.25))
    v0, v1 = bounds.get(axis_v, (0.0, 0.25))

    u_min = float(panel["u_min"])
    u_max = float(panel["u_max"])
    v_min = float(panel["v_min"])
    v_max = float(panel["v_max"])
    px0 = int(panel["x"])
    py0 = int(panel["y"])
    panel_w = max(1, int(panel["w"]))
    panel_h = max(1, int(panel["h"]))

    u_span = max(1e-6, u_max - u_min)
    v_span = max(1e-6, v_max - v_min)

    us = np.linspace(u0, u1, pw, endpoint=False) + (u1 - u0) / (2.0 * pw)
    vs = np.linspace(v1, v0, ph, endpoint=False) - (v1 - v0) / (2.0 * ph)

    sx = np.clip(np.round(px0 + ((us - u_min) / u_span) * (panel_w - 1)).astype(int), 0, sheet_rgba.shape[1] - 1)
    sy = np.clip(np.round(py0 + ((v_max - vs) / v_span) * (panel_h - 1)).astype(int), 0, sheet_rgba.shape[0] - 1)

    grid_y, grid_x = np.meshgrid(sy, sx, indexing="ij")
    sampled = sheet_rgba[grid_y, grid_x]
    rgb = sampled[:, :, :3]
    alpha = sampled[:, :, 3]

    valid = (alpha > 0) & (~_is_magenta(rgb))
    if mask_rgba is not None:
        ms = mask_rgba[grid_y, grid_x]
        valid &= (ms[:, :, 3] > 0) & (~_is_magenta(ms[:, :, :3]))

    if not np.any(valid):
        return None, False

    filled = _fill_nearest_valid(rgb, valid)
    return filled, True


def _write_tile_with_bleed(
    atlas: np.ndarray,
    tile_rgb: np.ndarray,
    px: int,
    py: int,
    pw: int,
    ph: int,
    pad: int = ATLAS_PADDING_PX,
) -> None:
    atlas[py : py + ph, px : px + pw, :3] = tile_rgb
    atlas[py : py + ph, px : px + pw, 3] = 255
    if pad <= 0:
        return
    # Top and bottom bleed
    for d in range(1, pad + 1):
        atlas[py - d, px : px + pw, :3] = tile_rgb[0, :, :]
        atlas[py - d, px : px + pw, 3] = 255
        atlas[py + ph - 1 + d, px : px + pw, :3] = tile_rgb[-1, :, :]
        atlas[py + ph - 1 + d, px : px + pw, 3] = 255
    # Left and right bleed (including corners)
    for d in range(1, pad + 1):
        atlas[py - pad : py + ph + pad, px - d, :] = atlas[py - pad : py + ph + pad, px, :]
        atlas[py - pad : py + ph + pad, px + pw - 1 + d, :] = atlas[py - pad : py + ph + pad, px + pw - 1, :]


def project_sheet_to_atlas(
    blueprint: dict[str, Any],
    painted_sheet_path: Path,
    projection_meta: dict[str, Any],
    atlas_out_path: Path,
    *,
    atlas_rel_path: str,
    parts_mask_path: Path | None = None,
    texels_per_meter: int = DEFAULT_TEXELS_PER_METER,
    max_colors: int = 32,
    refine: bool = True,
) -> dict[str, Any]:
    """Back-project a painted 5-view orthographic sheet into a power-of-two RGBA UV atlas."""
    tpm = max(1, int(texels_per_meter))
    bp_out = copy.deepcopy(blueprint)
    boxes = _iter_blueprint_boxes(bp_out)

    canvas_w, canvas_h = [int(v) for v in projection_meta["canvas_size"]]
    with Image.open(painted_sheet_path) as raw_img:
        sheet_img = raw_img.convert("RGBA")
        if sheet_img.size != (canvas_w, canvas_h):
            sheet_img = sheet_img.resize((canvas_w, canvas_h), Image.Resampling.NEAREST)

    if refine:
        key_hex = str(projection_meta.get("key_bg_hex", KEY_BG_HEX))
        sheet_img, _ = matte_key_rgba(sheet_img, key_color=key_hex, tolerance=24.0, despill=True)
        sheet_img, _ = quantize_oklab(sheet_img, max_colors=max(2, int(max_colors)))

    sheet_rgba = np.array(sheet_img, dtype=np.uint8)

    mask_rgba: np.ndarray | None = None
    if parts_mask_path is not None and Path(parts_mask_path).is_file():
        with Image.open(parts_mask_path) as m_img:
            m_rgba = m_img.convert("RGBA")
            if m_rgba.size != (canvas_w, canvas_h):
                m_rgba = m_rgba.resize((canvas_w, canvas_h), Image.Resampling.NEAREST)
            mask_rgba = np.array(m_rgba, dtype=np.uint8)

    tiles_spec: list[tuple[int, str, int, int]] = []
    for box_idx, box in enumerate(boxes):
        for face in FACE_NAMES:
            pw, ph = _face_tile_size(box, face, tpm)
            tiles_spec.append((box_idx, face, pw, ph))

    atlas_w, atlas_h, placements = _pack_tiles(tiles_spec, pad=ATLAS_PADDING_PX)
    atlas = np.zeros((atlas_h, atlas_w, 4), dtype=np.uint8)

    views = projection_meta.get("views", {})
    projected_faces = 0
    occluded_fallback_faces = 0
    total_faces = len(boxes) * len(FACE_NAMES)

    for box_idx, box in enumerate(boxes):
        bounds = _box_bounds(box)
        face_tiles: dict[str, np.ndarray | None] = {}
        visible_colors: list[np.ndarray] = []

        for face in FACE_NAMES:
            px, py, pw, ph = placements[(box_idx, face)]
            if face in ORTHO_VIEWS and face in views:
                tile_rgb, ok = _sample_face_from_panel(sheet_rgba, mask_rgba, views[face], bounds, pw, ph)
                if ok and tile_rgb is not None:
                    face_tiles[face] = tile_rgb
                    visible_colors.append(tile_rgb.reshape(-1, 3))
                    projected_faces += 1
                    continue
            face_tiles[face] = None

        if visible_colors:
            fallback_rgb = np.round(np.mean(np.concatenate(visible_colors, axis=0), axis=0)).astype(np.uint8)
        else:
            fallback_rgb = np.array(_parse_hex_rgb(str(box.get("color", "#888888"))), dtype=np.uint8)

        # Ensure fallback is never magenta
        if _is_magenta(fallback_rgb.reshape(1, 3))[0]:
            fallback_rgb = np.array([136, 136, 136], dtype=np.uint8)

        uv_map: dict[str, list[int]] = {}
        for face in FACE_NAMES:
            px, py, pw, ph = placements[(box_idx, face)]
            tile_rgb = face_tiles[face]
            if tile_rgb is None:
                tile_rgb = np.broadcast_to(fallback_rgb.reshape(1, 1, 3), (ph, pw, 3)).copy()
                occluded_fallback_faces += 1
            _write_tile_with_bleed(atlas, tile_rgb, px, py, pw, ph, pad=ATLAS_PADDING_PX)
            uv_map[face] = [int(px), int(py), int(pw), int(ph)]

        box["texture"] = "skin"
        box["uv_pixels_map"] = uv_map

    bp_out.setdefault("textures", {})["skin"] = atlas_rel_path

    atlas_out_path = Path(atlas_out_path)
    atlas_out_path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(atlas, mode="RGBA").save(atlas_out_path, format="PNG")

    ratio = float(projected_faces) / float(total_faces) if total_faces > 0 else 1.0
    warnings: list[str] = []
    if total_faces > 0 and projected_faces == 0:
        warnings.append("no faces projected from painted sheet; used base color fallback")

    return {
        "ok": True,
        "atlas_path": str(atlas_out_path),
        "atlas_size": [int(atlas_w), int(atlas_h)],
        "texels_per_meter": tpm,
        "projected_faces": projected_faces,
        "total_faces": total_faces,
        "projected_face_ratio": ratio,
        "occluded_fallback_faces": occluded_fallback_faces,
        "qa_status": "pass" if projected_faces > 0 or total_faces == 0 else "warn",
        "warnings": warnings,
        "not_proven": [],
        "blueprint": bp_out,
    }


def project_voxel_skin(
    root: Path,
    entity_key: str,
    *,
    model_slug: str | None = None,
    texels_per_meter: int = DEFAULT_TEXELS_PER_METER,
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
    """End-to-end whitebox -> AI paint -> UV atlas projection -> voxel GLB pipeline."""
    from tools.assets import entity_3d_pipeline, media_router, voxel_whitebox_render

    root = Path(root)
    entities = entity_3d_pipeline._load_entities(root)
    ent = entity_3d_pipeline._find_entity(entities, entity_key)
    if ent is None:
        raise ValueError(f"Unknown entity_key: {entity_key}")

    slug = model_slug or entity_3d_pipeline._entity_model_slug(ent)
    bp_rel = f"assets/models/entities/{slug}.blueprint.json"
    bp_abs = root / bp_rel
    if bp_abs.is_file():
        blueprint = json.loads(bp_abs.read_text(encoding="utf-8"))
    else:
        blueprint = entity_3d_pipeline.build_voxel_blueprint(
            entity_key,
            str(ent.get("category", "creature")),
            float(ent.get("height", 1.6)),
            "auto",
        )

    out_dir = root / "assets" / "models" / "entities"
    out_dir.mkdir(parents=True, exist_ok=True)
    whitebox_path = out_dir / f"{slug}.whitebox.png"
    parts_mask_path = out_dir / f"{slug}.whitebox_parts.png"
    meta_path = out_dir / f"{slug}.projection.json"

    wb_res = voxel_whitebox_render.render_whitebox_sheet(
        blueprint,
        whitebox_path,
        parts_mask_path=parts_mask_path,
        meta_out_path=meta_path,
        slug=slug,
        texels_per_meter=texels_per_meter,
        include_top=include_top,
    )
    projection_meta = wb_res.get("projection_meta") or json.loads(meta_path.read_text(encoding="utf-8"))

    if painted_sheet is None and not execute:
        return {
            "ok": False,
            "entity_key": entity_key,
            "model_slug": slug,
            "dry_run": True,
            "exit_code": 2,
            "route": route,
            "texels_per_meter": texels_per_meter,
            "whitebox_path": str(whitebox_path),
            "whitebox_parts_path": str(parts_mask_path),
            "projection_meta_path": str(meta_path),
        }

    ledger_entry: dict[str, Any] = {}
    if painted_sheet is not None:
        painted_path = Path(painted_sheet)
    else:
        paint_prompt = prompt or voxel_whitebox_render.build_skin_paint_prompt(
            ent, blueprint, style_brief=style_brief, include_top=include_top
        )
        painted_path = out_dir / f"{slug}.painted.png"
        route_res = media_router.route_image(
            root,
            asset_id=f"{slug}_skin",
            prompt=paint_prompt,
            kind="voxel_skin",
            target_size=projection_meta["canvas_size"],
            route=route,
            execute=execute,
            create_art_url=create_art_url,
            reference_images=[whitebox_path],
            output_path=painted_path,
        )
        ledger_entry = route_res.get("ledger_entry", {})

    atlas_rel = f"assets/models/entities/{slug}.skin.png"
    atlas_abs = root / atlas_rel
    proj_res = project_sheet_to_atlas(
        blueprint,
        painted_path,
        projection_meta,
        atlas_abs,
        atlas_rel_path=atlas_rel,
        parts_mask_path=parts_mask_path if parts_mask_path.is_file() else None,
        texels_per_meter=texels_per_meter,
        max_colors=max_colors,
        refine=True,
    )
    updated_bp = proj_res["blueprint"]
    bp_abs.write_text(json.dumps(updated_bp, indent=2) + "\n", encoding="utf-8")

    gen_res = entity_3d_pipeline.generate_voxel_for_entity(
        root,
        entity_key,
        model_slug=slug,
        blueprint_data=updated_bp,
        activate=activate,
        use_blender=use_blender,
        inspect=inspect,
        max_tris=max_tris,
    )

    return {
        "ok": bool(gen_res.get("ok", True)),
        "entity_key": entity_key,
        "model_slug": slug,
        "dry_run": False,
        "exit_code": 0,
        "route": route,
        "texels_per_meter": texels_per_meter,
        "whitebox_path": str(whitebox_path),
        "whitebox_parts_path": str(parts_mask_path),
        "projection_meta_path": str(meta_path),
        "painted_sheet_path": str(painted_path),
        "skin_atlas_path": str(atlas_abs),
        "model_path": str(gen_res.get("model_path", "")),
        "blueprint_path": str(bp_abs),
        "sheet_path": str(gen_res.get("sheet_path", "")),
        "report_path": str(gen_res.get("report_path", "")),
        "inspection": gen_res.get("inspection", {}),
        "projection": proj_res,
        "ledger_entry": ledger_entry,
    }
