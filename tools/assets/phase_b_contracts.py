#!/usr/bin/env python3
"""Frozen Phase B contracts for 3D voxel white-box orthographic skin projection (32 px/m).

Read-only during Phase B Wave 1 & Wave 2 parallel execution. Canonical signatures:
- voxel_whitebox_render.render_whitebox_sheet(
      blueprint, output_sheet_path, *, parts_mask_path=None, meta_out_path=None,
      slug="entity", texels_per_meter=32, guide_upscale=4, include_top=True
  ) -> dict[str, Any]
- voxel_whitebox_render.build_skin_paint_prompt(
      entity_meta, blueprint, *, style_brief=None, include_top=True
  ) -> str
- voxel_texture_projector.project_sheet_to_atlas(
      blueprint, painted_sheet_path, projection_meta, atlas_out_path, *,
      atlas_rel_path, parts_mask_path=None, texels_per_meter=32, max_colors=32, refine=True
  ) -> dict[str, Any]
- voxel_texture_projector.project_voxel_skin(
      root, entity_key, *, model_slug=None, texels_per_meter=32, route="auto",
      painted_sheet=None, prompt=None, style_brief=None, execute=False,
      activate=False, use_blender=True, inspect=True, max_tris=3000,
      max_colors=32, include_top=True, create_art_url=None
  ) -> dict[str, Any]
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, TypedDict

DEFAULT_TEXELS_PER_METER = 32
DEFAULT_GUIDE_UPSCALE = 4
MIN_FACE_TILE_PX = 4
ATLAS_PADDING_PX = 1
KEY_BG_RGB: tuple[int, int, int] = (255, 0, 255)
KEY_BG_HEX = "#FF00FF"
ORTHO_VIEWS: tuple[str, ...] = ("front", "back", "left", "right", "top")
FACE_NAMES: tuple[str, ...] = ("front", "back", "left", "right", "top", "bottom")


class ViewPanelRect(TypedDict):
    x: int
    y: int
    w: int
    h: int
    view: str
    axis_u: str
    axis_v: str
    u_min: float
    u_max: float
    v_min: float
    v_max: float
    px_per_m: float


class ProjectionMeta(TypedDict):
    version: int
    slug: str
    texels_per_meter: int
    guide_upscale: int
    canvas_size: list[int]
    key_bg_hex: str
    bbox_min: list[float]
    bbox_max: list[float]
    views: dict[str, ViewPanelRect]
    part_colors: dict[str, str]


class AtlasProjectionResult(TypedDict, total=False):
    ok: bool
    atlas_path: str
    atlas_size: list[int]
    texels_per_meter: int
    projected_faces: int
    total_faces: int
    projected_face_ratio: float
    occluded_fallback_faces: int
    qa_status: str
    warnings: list[str]
    not_proven: list[str]
    blueprint: dict[str, Any]


class ProjectVoxelSkinResult(TypedDict, total=False):
    ok: bool
    entity_key: str
    model_slug: str
    dry_run: bool
    exit_code: int
    route: str
    texels_per_meter: int
    whitebox_path: str
    whitebox_parts_path: str
    projection_meta_path: str
    painted_sheet_path: str
    skin_atlas_path: str
    model_path: str
    blueprint_path: str
    sheet_path: str
    report_path: str
    inspection: dict[str, Any]
    projection: dict[str, Any]
    ledger_entry: dict[str, Any]
    error: str


class WhiteboxRenderModule(Protocol):
    def render_whitebox_sheet(
        self,
        blueprint: dict[str, Any],
        output_sheet_path: Path,
        *,
        parts_mask_path: Path | None = None,
        meta_out_path: Path | None = None,
        slug: str = "entity",
        texels_per_meter: int = DEFAULT_TEXELS_PER_METER,
        guide_upscale: int = DEFAULT_GUIDE_UPSCALE,
        include_top: bool = True,
    ) -> dict[str, Any]: ...

    def build_skin_paint_prompt(
        self,
        entity_meta: dict[str, Any],
        blueprint: dict[str, Any],
        *,
        style_brief: str | None = None,
        include_top: bool = True,
    ) -> str: ...


class TextureProjectorModule(Protocol):
    def project_sheet_to_atlas(
        self,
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
    ) -> dict[str, Any]: ...

    def project_voxel_skin(
        self,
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
    ) -> dict[str, Any]: ...
