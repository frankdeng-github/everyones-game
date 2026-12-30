"""Guard the terrain shader against the transparent-pipeline depth bug."""

from __future__ import annotations

from pathlib import Path

SHADER = Path(__file__).resolve().parents[1] / "godot" / "shaders" / "voxel_terrain.gdshader"


def test_terrain_shader_writes_depth_for_opaque_blocks() -> None:
    src = SHADER.read_text(encoding="utf-8")
    render_mode = next(line for line in src.splitlines() if line.strip().startswith("render_mode"))
    if "ALPHA =" in src:
        # Writing ALPHA moves the material to the transparent pipeline; without a depth
        # prepass, chunks render through each other (trunks visible through cliffs).
        assert "depth_prepass_alpha" in render_mode, render_mode
        assert "depth_draw_opaque" not in render_mode, render_mode
