#!/usr/bin/env python3
"""Pillow+NumPy orthographic white-box renderer for Phase B voxel skin projection."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFont

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools.assets.phase_b_contracts import (
    DEFAULT_GUIDE_UPSCALE,
    DEFAULT_TEXELS_PER_METER,
    KEY_BG_HEX,
    KEY_BG_RGB,
    ProjectionMeta,
    ViewPanelRect,
)

# Distinct high-contrast signal colors for parts mask (never #FF00FF).
_PART_SIGNAL_PALETTE: tuple[tuple[int, int, int], ...] = (
    (255, 64, 64),
    (64, 224, 96),
    (64, 144, 255),
    (255, 208, 48),
    (64, 224, 224),
    (255, 128, 32),
    (160, 96, 255),
    (180, 240, 64),
    (255, 128, 176),
    (96, 192, 160),
)

_EDGE_DARK_RGB = np.array([24, 24, 28], dtype=np.uint8)


def _parse_hex_rgb(hex_color: str | None, default: tuple[int, int, int] = (200, 200, 200)) -> tuple[int, int, int]:
    if not hex_color:
        return default
    s = hex_color.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return default
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return default


def _rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    return f"#{rgb[0]:02X}{rgb[1]:02X}{rgb[2]:02X}"


def _extract_boxes(blueprint: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Flatten Y-up parts[].boxes[] into normalized box records and part->hex color map."""
    boxes: list[dict[str, Any]] = []
    part_colors: dict[str, str] = {}
    parts = blueprint.get("parts") or []
    for p_idx, part in enumerate(parts):
        if not isinstance(part, dict):
            continue
        part_name = str(part.get("name") or f"part_{p_idx}")
        if part_name not in part_colors:
            sig_rgb = _PART_SIGNAL_PALETTE[len(part_colors) % len(_PART_SIGNAL_PALETTE)]
            part_colors[part_name] = _rgb_to_hex(sig_rgb)
        part_rgb = _parse_hex_rgb(part_colors[part_name])
        for box in part.get("boxes") or []:
            if not isinstance(box, dict):
                continue
            center = box.get("center") or [0.0, 0.0, 0.0]
            size = box.get("size") or [0.2, 0.2, 0.2]
            cx, cy, cz = float(center[0]), float(center[1]), float(center[2])
            hx, hy, hz = abs(float(size[0])) * 0.5, abs(float(size[1])) * 0.5, abs(float(size[2])) * 0.5
            boxes.append(
                {
                    "part_name": part_name,
                    "part_rgb": part_rgb,
                    "base_rgb": _parse_hex_rgb(box.get("color")),
                    "x0": cx - hx,
                    "x1": cx + hx,
                    "y0": cy - hy,
                    "y1": cy + hy,
                    "z0": cz - hz,
                    "z1": cz + hz,
                }
            )
    return boxes, part_colors


def _compute_bbox(boxes: list[dict[str, Any]]) -> tuple[list[float], list[float]]:
    if not boxes:
        return [0.0, 0.0, 0.0], [1.0, 1.0, 1.0]
    min_x = min(b["x0"] for b in boxes)
    min_y = min(b["y0"] for b in boxes)
    min_z = min(b["z0"] for b in boxes)
    max_x = max(b["x1"] for b in boxes)
    max_y = max(b["y1"] for b in boxes)
    max_z = max(b["z1"] for b in boxes)
    return [min_x, min_y, min_z], [max_x, max_y, max_z]


def _view_spec(view: str, bbox_min: list[float], bbox_max: list[float]) -> dict[str, Any]:
    """Return orthographic axis mapping and bounds for a named view."""
    x0, y0, z0 = bbox_min
    x1, y1, z1 = bbox_max
    if view == "front":
        return {"axis_u": "x", "axis_v": "y", "u_min": x0, "u_max": x1, "v_min": y0, "v_max": y1}
    if view == "back":
        return {"axis_u": "-x", "axis_v": "y", "u_min": -x1, "u_max": -x0, "v_min": y0, "v_max": y1}
    if view == "left":
        return {"axis_u": "z", "axis_v": "y", "u_min": z0, "u_max": z1, "v_min": y0, "v_max": y1}
    if view == "right":
        return {"axis_u": "-z", "axis_v": "y", "u_min": -z1, "u_max": -z0, "v_min": y0, "v_max": y1}
    if view == "top":
        return {"axis_u": "x", "axis_v": "-z", "u_min": x0, "u_max": x1, "v_min": -z1, "v_max": -z0}
    raise ValueError(f"Unsupported orthographic view: {view}")


def _box_uv_depth(box: dict[str, Any], view: str) -> tuple[float, float, float, float, float]:
    """Return (u0, u1, v0, v1, depth) for a box in the given orthographic view."""
    if view == "front":
        return box["x0"], box["x1"], box["y0"], box["y1"], box["z1"]
    if view == "back":
        return -box["x1"], -box["x0"], box["y0"], box["y1"], -box["z0"]
    if view == "left":
        return box["z0"], box["z1"], box["y0"], box["y1"], -box["x0"]
    if view == "right":
        return -box["z1"], -box["z0"], box["y0"], box["y1"], box["x1"]
    if view == "top":
        return box["x0"], box["x1"], -box["z1"], -box["z0"], box["y1"]
    raise ValueError(f"Unsupported orthographic view: {view}")


def _rasterize_view(
    boxes: list[dict[str, Any]],
    view: str,
    u_min: float,
    u_max: float,
    v_min: float,
    v_max: float,
    w: int,
    h: int,
    px_per_m: float,
) -> tuple[np.ndarray, np.ndarray]:
    """Z-buffered orthographic rasterizer in pure NumPy.

    Returns (whitebox_rgb, parts_rgb) uint8 arrays of shape (h, w, 3).
    """
    bg = np.array(KEY_BG_RGB, dtype=np.uint8)
    whitebox = np.empty((h, w, 3), dtype=np.uint8)
    whitebox[:, :] = bg
    parts = np.empty((h, w, 3), dtype=np.uint8)
    parts[:, :] = bg

    depth_buf = np.full((h, w), -np.inf, dtype=np.float32)
    box_id_buf = np.full((h, w), -1, dtype=np.int32)

    for bid, box in enumerate(boxes):
        u0, u1, v0, v1, depth = _box_uv_depth(box, view)
        px0 = max(0, int(math.floor((u0 - u_min) * px_per_m)))
        px1 = min(w, int(math.ceil((u1 - u_min) * px_per_m)))
        # Image y=0 is top (v_max), y=h is bottom (v_min).
        py0 = max(0, int(math.floor((v_max - v1) * px_per_m)))
        py1 = min(h, int(math.ceil((v_max - v0) * px_per_m)))
        if px1 <= px0 or py1 <= py0:
            continue

        region_depth = depth_buf[py0:py1, px0:px1]
        mask = depth > region_depth
        if not np.any(mask):
            continue

        region_depth[mask] = depth
        box_id_buf[py0:py1, px0:px1][mask] = bid
        whitebox[py0:py1, px0:px1][mask] = box["base_rgb"]
        parts[py0:py1, px0:px1][mask] = box["part_rgb"]

    # Crisp 1px dark structural edge lines along box_id boundaries.
    fg = box_id_buf >= 0
    edge = np.zeros((h, w), dtype=bool)
    if h > 1:
        diff_v = box_id_buf[:-1, :] != box_id_buf[1:, :]
        edge[:-1, :] |= diff_v & fg[:-1, :]
        edge[1:, :] |= diff_v & fg[1:, :]
    if w > 1:
        diff_h = box_id_buf[:, :-1] != box_id_buf[:, 1:]
        edge[:, :-1] |= diff_h & fg[:, :-1]
        edge[:, 1:] |= diff_h & fg[:, 1:]
    # Outer border of foreground touching canvas edge.
    edge[0, :] |= fg[0, :]
    edge[-1, :] |= fg[-1, :]
    edge[:, 0] |= fg[:, 0]
    edge[:, -1] |= fg[:, -1]

    whitebox[edge] = _EDGE_DARK_RGB
    return whitebox, parts


def render_whitebox_sheet(
    blueprint: dict[str, Any],
    output_sheet_path: Path,
    *,
    parts_mask_path: Path | None = None,
    meta_out_path: Path | None = None,
    slug: str = "entity",
    texels_per_meter: int = DEFAULT_TEXELS_PER_METER,
    guide_upscale: int = DEFAULT_GUIDE_UPSCALE,
    include_top: bool = True,
) -> dict[str, Any]:
    """Render orthographic white-box sheet, optional parts mask, and ProjectionMeta."""
    boxes, part_colors = _extract_boxes(blueprint)
    bbox_min, bbox_max = _compute_bbox(boxes)
    px_per_m = float(texels_per_meter * guide_upscale)

    view_names = ["front", "back", "left", "right"]
    if include_top:
        view_names.append("top")

    margin = 16
    label_h = 18
    gap = 16

    panels: list[tuple[str, dict[str, Any], int, int]] = []
    for vname in view_names:
        spec = _view_spec(vname, bbox_min, bbox_max)
        pw = max(1, int(math.ceil((spec["u_max"] - spec["u_min"]) * px_per_m)))
        ph = max(1, int(math.ceil((spec["v_max"] - spec["v_min"]) * px_per_m)))
        panels.append((vname, spec, pw, ph))

    canvas_w = margin * 2 + sum(pw for _, _, pw, _ in panels) + gap * (len(panels) - 1)
    max_ph = max(ph for _, _, _, ph in panels)
    canvas_h = margin * 2 + label_h + max_ph

    wb_canvas = np.empty((canvas_h, canvas_w, 3), dtype=np.uint8)
    wb_canvas[:, :] = KEY_BG_RGB
    parts_canvas = np.empty((canvas_h, canvas_w, 3), dtype=np.uint8)
    parts_canvas[:, :] = KEY_BG_RGB

    views_meta: dict[str, ViewPanelRect] = {}
    cur_x = margin
    panel_y_base = margin + label_h

    for vname, spec, pw, ph in panels:
        py = panel_y_base + (max_ph - ph)
        wb_panel, parts_panel = _rasterize_view(
            boxes,
            vname,
            spec["u_min"],
            spec["u_max"],
            spec["v_min"],
            spec["v_max"],
            pw,
            ph,
            px_per_m,
        )
        wb_canvas[py : py + ph, cur_x : cur_x + pw] = wb_panel
        parts_canvas[py : py + ph, cur_x : cur_x + pw] = parts_panel

        views_meta[vname] = ViewPanelRect(
            x=cur_x,
            y=py,
            w=pw,
            h=ph,
            view=vname,
            axis_u=spec["axis_u"],
            axis_v=spec["axis_v"],
            u_min=float(spec["u_min"]),
            u_max=float(spec["u_max"]),
            v_min=float(spec["v_min"]),
            v_max=float(spec["v_max"]),
            px_per_m=px_per_m,
        )
        cur_x += pw + gap

    wb_img = Image.fromarray(wb_canvas, mode="RGB")
    draw = ImageDraw.Draw(wb_img)
    font = ImageFont.load_default()
    for vname, rect in views_meta.items():
        draw.text((rect["x"], margin), vname.upper(), fill=(16, 16, 20), font=font)

    out_path = Path(output_sheet_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    wb_img.save(out_path)

    if parts_mask_path is not None:
        pm_path = Path(parts_mask_path)
        pm_path.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(parts_canvas, mode="RGB").save(pm_path)

    meta: ProjectionMeta = {
        "version": 1,
        "slug": slug,
        "texels_per_meter": int(texels_per_meter),
        "guide_upscale": int(guide_upscale),
        "canvas_size": [int(canvas_w), int(canvas_h)],
        "key_bg_hex": KEY_BG_HEX,
        "bbox_min": [float(v) for v in bbox_min],
        "bbox_max": [float(v) for v in bbox_max],
        "views": views_meta,
        "part_colors": part_colors,
    }

    if meta_out_path is not None:
        m_path = Path(meta_out_path)
        m_path.parent.mkdir(parents=True, exist_ok=True)
        m_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    return dict(meta)


def build_skin_paint_prompt(
    entity_meta: dict[str, Any],
    blueprint: dict[str, Any],
    *,
    style_brief: str | None = None,
    include_top: bool = True,
) -> str:
    """Build a shadowless orthographic albedo skin-painting prompt."""
    name = str(entity_meta.get("name") or entity_meta.get("slug") or blueprint.get("archetype") or "entity")
    archetype = str(blueprint.get("archetype") or entity_meta.get("archetype") or "voxel_character")
    parts = [str(p.get("name")) for p in (blueprint.get("parts") or []) if isinstance(p, dict) and p.get("name")]
    views = "front, back, left, right, top" if include_top else "front, back, left, right"
    brief = (style_brief or entity_meta.get("style_brief") or "crisp hand-painted matte cloth, worn leather, and brushed metal").strip()

    lines = [
        f"Paint flat, shadowless albedo surface textures onto the orthographic white-box reference sheet for '{name}' ({archetype}).",
        f"Panels ({views}) are aligned to exact pixel coordinates on a {KEY_BG_HEX} magenta key background.",
        f"Material & surface direction: {brief}.",
        f"Parts to detail consistently across all views: {', '.join(parts) if parts else 'all visible voxel parts'}.",
        "Strict rules: preserve the exact 1:1 silhouette, panel positions, and 4/5-view alignment; "
        "zero perspective distortion, zero cast shadows, zero ambient occlusion, zero rim lighting; "
        "keep the #FF00FF background untouched for UV atlas baking.",
    ]
    return "\n".join(lines)


def _cmd_render(args: argparse.Namespace) -> int:
    bp = json.loads(Path(args.blueprint).read_text(encoding="utf-8"))
    meta = render_whitebox_sheet(
        bp,
        Path(args.output),
        parts_mask_path=Path(args.parts_mask) if args.parts_mask else None,
        meta_out_path=Path(args.meta_out) if args.meta_out else None,
        slug=args.slug,
        texels_per_meter=args.texels_per_meter,
        guide_upscale=args.guide_upscale,
        include_top=not args.no_top,
    )
    print(json.dumps(meta, indent=2))
    return 0


def _cmd_prompt(args: argparse.Namespace) -> int:
    bp = json.loads(Path(args.blueprint).read_text(encoding="utf-8"))
    entity_meta = json.loads(Path(args.entity_meta).read_text(encoding="utf-8")) if args.entity_meta else {"slug": args.slug}
    prompt = build_skin_paint_prompt(
        entity_meta,
        bp,
        style_brief=args.style_brief,
        include_top=not args.no_top,
    )
    print(prompt)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Phase B orthographic white-box voxel renderer.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_render = sub.add_parser("render", help="Render white-box sheet, parts mask, and projection meta.")
    p_render.add_argument("blueprint", help="Path to *.blueprint.json")
    p_render.add_argument("-o", "--output", required=True, help="Output <slug>.whitebox.png path")
    p_render.add_argument("--parts-mask", help="Optional <slug>.whitebox_parts.png path")
    p_render.add_argument("--meta-out", help="Optional <slug>.projection.json path")
    p_render.add_argument("--slug", default="entity")
    p_render.add_argument("--texels-per-meter", type=int, default=DEFAULT_TEXELS_PER_METER)
    p_render.add_argument("--guide-upscale", type=int, default=DEFAULT_GUIDE_UPSCALE)
    p_render.add_argument("--no-top", action="store_true")
    p_render.set_defaults(func=_cmd_render)

    p_prompt = sub.add_parser("prompt", help="Build shadowless albedo skin-painting prompt.")
    p_prompt.add_argument("blueprint", help="Path to *.blueprint.json")
    p_prompt.add_argument("--entity-meta", help="Optional entity metadata JSON path")
    p_prompt.add_argument("--slug", default="entity")
    p_prompt.add_argument("--style-brief", default=None)
    p_prompt.add_argument("--no-top", action="store_true")
    p_prompt.set_defaults(func=_cmd_prompt)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
