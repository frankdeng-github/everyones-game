#!/usr/bin/env python3
"""Offline unit tests for tools/assets/voxel_texture_projector.py."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import numpy as np
from PIL import Image

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools.assets.phase_b_contracts import ATLAS_PADDING_PX, FACE_NAMES, KEY_BG_RGB, MIN_FACE_TILE_PX
from tools.assets.voxel_texture_projector import project_sheet_to_atlas, project_voxel_skin


def _is_pow2(n: int) -> bool:
    return n > 0 and (n & (n - 1)) == 0


def _make_synthetic_blueprint() -> dict[str, Any]:
    return {
        "archetype": "test_box",
        "parts": [
            {
                "name": "Body",
                "pivot": [0.0, 0.5, 0.0],
                "boxes": [
                    {
                        "center": [0.0, 0.5, 0.0],
                        "size": [0.5, 0.5, 0.5],
                        "color": "#4488CC",
                    },
                    {
                        "center": [0.0, 0.9, 0.0],
                        "size": [0.06, 0.06, 0.06],
                        "color": "#CC8844",
                    },
                ],
            }
        ],
    }


def _make_synthetic_sheet_and_meta(tmp_path: Path) -> tuple[Path, dict[str, Any]]:
    # 5 panels of 64x64 arranged horizontally in a 320x64 canvas with #FF00FF background
    canvas_w, canvas_h = 320, 64
    arr = np.zeros((canvas_h, canvas_w, 4), dtype=np.uint8)
    arr[:, :, :3] = KEY_BG_RGB
    arr[:, :, 3] = 255

    panel_colors = {
        "front": (220, 40, 40),
        "back": (40, 200, 40),
        "left": (40, 80, 220),
        "right": (220, 200, 40),
        "top": (40, 200, 200),
    }

    views: dict[str, Any] = {}
    for idx, (view, rgb) in enumerate(panel_colors.items()):
        x0 = idx * 64
        # Paint inner 48x48 of the 64x64 panel so border remains #FF00FF magenta
        arr[8:56, x0 + 8 : x0 + 56, :3] = rgb
        axis_u = "z" if view in ("left", "right") else "x"
        axis_v = "z" if view == "top" else "y"
        views[view] = {
            "x": x0,
            "y": 0,
            "w": 64,
            "h": 64,
            "view": view,
            "axis_u": axis_u,
            "axis_v": axis_v,
            "u_min": -0.5,
            "u_max": 0.5,
            "v_min": 0.0 if axis_v == "y" else -0.5,
            "v_max": 1.0 if axis_v == "y" else 0.5,
            "px_per_m": 64.0,
        }

    sheet_path = tmp_path / "painted_sheet.png"
    Image.fromarray(arr, mode="RGBA").save(sheet_path, format="PNG")

    meta = {
        "version": 1,
        "slug": "test_box",
        "texels_per_meter": 32,
        "guide_upscale": 4,
        "canvas_size": [canvas_w, canvas_h],
        "key_bg_hex": "#FF00FF",
        "bbox_min": [-0.25, 0.25, -0.25],
        "bbox_max": [0.25, 0.93, 0.25],
        "views": views,
        "part_colors": {"Body": "#4488CC"},
    }
    return sheet_path, meta


def test_project_sheet_to_atlas_pow2_bleed_and_no_magenta(tmp_path: Path) -> None:
    bp = _make_synthetic_blueprint()
    sheet_path, meta = _make_synthetic_sheet_and_meta(tmp_path)
    atlas_out = tmp_path / "test_box.skin.png"

    res = project_sheet_to_atlas(
        bp,
        sheet_path,
        meta,
        atlas_out,
        atlas_rel_path="assets/models/entities/test_box.skin.png",
        texels_per_meter=32,
        max_colors=16,
        refine=True,
    )

    assert res["ok"] is True
    assert atlas_out.is_file()
    aw, ah = res["atlas_size"]
    assert _is_pow2(aw) and _is_pow2(ah)
    assert res["total_faces"] == 12
    assert res["projected_faces"] > 0
    assert res["occluded_fallback_faces"] >= 2  # at least bottom faces

    out_bp = res["blueprint"]
    assert out_bp["textures"]["skin"] == "assets/models/entities/test_box.skin.png"

    with Image.open(atlas_out) as img:
        atlas_arr = np.array(img.convert("RGBA"), dtype=np.uint8)
    assert atlas_arr.shape[:2] == (ah, aw)

    for box in out_bp["parts"][0]["boxes"]:
        assert box["texture"] == "skin"
        uv_map = box["uv_pixels_map"]
        assert set(uv_map.keys()) == set(FACE_NAMES)
        for face, rect in uv_map.items():
            px, py, pw, ph = rect
            assert pw >= MIN_FACE_TILE_PX and ph >= MIN_FACE_TILE_PX
            tile = atlas_arr[py : py + ph, px : px + pw]
            # Zero transparent holes
            assert np.all(tile[:, :, 3] == 255), f"transparent pixel in {face}"
            # Zero magenta leakage
            is_mag = (tile[:, :, 0] > 230) & (tile[:, :, 1] < 25) & (tile[:, :, 2] > 230)
            assert not np.any(is_mag), f"magenta leakage in {face}"
            # 1px bleed padding around tile is opaque and matches edge
            pad_slice = atlas_arr[py - ATLAS_PADDING_PX : py + ph + ATLAS_PADDING_PX, px - ATLAS_PADDING_PX : px + pw + ATLAS_PADDING_PX]
            assert np.all(pad_slice[:, :, 3] == 255), f"bleed padding transparent in {face}"


def test_project_voxel_skin_dry_run_exit_code_2(tmp_path: Path, monkeypatch: Any) -> None:
    wb_mod = ModuleType("tools.assets.voxel_whitebox_render")

    def fake_render_whitebox_sheet(
        blueprint: dict[str, Any],
        output_sheet_path: Path,
        *,
        parts_mask_path: Path | None = None,
        meta_out_path: Path | None = None,
        slug: str = "entity",
        texels_per_meter: int = 32,
        guide_upscale: int = 4,
        include_top: bool = True,
    ) -> dict[str, Any]:
        del blueprint, slug, texels_per_meter, guide_upscale, include_top
        output_sheet_path.parent.mkdir(parents=True, exist_ok=True)
        Image.new("RGBA", (64, 64), (255, 0, 255, 255)).save(output_sheet_path)
        if parts_mask_path is not None:
            Image.new("RGBA", (64, 64), (255, 0, 255, 255)).save(parts_mask_path)
        meta = {"version": 1, "canvas_size": [64, 64], "views": {}}
        if meta_out_path is not None:
            meta_out_path.write_text(json.dumps(meta), encoding="utf-8")
        return {"ok": True, "projection_meta": meta}

    wb_mod.render_whitebox_sheet = fake_render_whitebox_sheet  # type: ignore[attr-defined]
    wb_mod.build_skin_paint_prompt = lambda *a, **kw: "paint"  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "tools.assets.voxel_whitebox_render", wb_mod)

    from tools.assets import entity_3d_pipeline

    monkeypatch.setattr(
        entity_3d_pipeline,
        "_load_entities",
        lambda root: [{"key": "slime_green", "category": "creature", "height": 1.0}],
    )
    monkeypatch.setattr(
        entity_3d_pipeline,
        "_find_entity",
        lambda entities, key: entities[0] if key == "slime_green" else None,
    )

    res = project_voxel_skin(tmp_path, "slime_green", execute=False, painted_sheet=None)
    assert res["dry_run"] is True
    assert res["exit_code"] == 2
    assert Path(res["whitebox_path"]).is_file()
