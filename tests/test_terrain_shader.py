"""Guard terrain/water shaders against transparent-pipeline depth and sorting bugs."""

from __future__ import annotations

from pathlib import Path

GODOT = Path(__file__).resolve().parents[1] / "godot"
SHADER = GODOT / "shaders" / "voxel_terrain.gdshader"
WATER_SHADER = GODOT / "shaders" / "voxel_water.gdshader"


def _render_mode(src: str) -> str:
    return next(line for line in src.splitlines() if line.strip().startswith("render_mode"))


def test_terrain_shader_writes_depth_for_opaque_blocks() -> None:
    src = SHADER.read_text(encoding="utf-8")
    render_mode = _render_mode(src)
    if "ALPHA =" in src:
        # Writing ALPHA alone moves the material to the transparent pipeline; chunks then
        # render through each other. Alpha-scissor cutout (leaves) keeps it opaque.
        assert "ALPHA_SCISSOR_THRESHOLD" in src or "depth_prepass_alpha" in render_mode, render_mode
        assert "depth_draw_opaque" not in render_mode, render_mode


def test_terrain_shader_is_opaque_and_water_has_own_translucent_shader() -> None:
    # Regression: water shared the terrain surface/material, so seabed faces emitted after
    # the water top face were drawn un-tinted on top of the water ("floating sand strips").
    terrain = SHADER.read_text(encoding="utf-8")
    assert "ALPHA_SCISSOR_THRESHOLD" in terrain
    assert "blend_mix" not in _render_mode(terrain)
    assert "depth_prepass_alpha" not in _render_mode(terrain)

    water = WATER_SHADER.read_text(encoding="utf-8")
    water_mode = _render_mode(water)
    assert "blend_mix" in water_mode
    assert "cull_disabled" in water_mode  # surface visible from below while swimming
    assert "depth_prepass_alpha" not in water_mode
    assert "ALPHA_SCISSOR_THRESHOLD" not in water
    assert "ALPHA =" in water


def test_world_scripts_wire_dedicated_water_material() -> None:
    for rel in ("scripts/world/world_controller.gd", "runtime/world_renderer.gd"):
        src = (GODOT / rel).read_text(encoding="utf-8")
        assert 'preload("res://shaders/voxel_water.gdshader")' in src, rel
        assert "set_water_material(_water_material)" in src, rel
