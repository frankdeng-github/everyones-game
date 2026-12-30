"""Unit tests for tools/assets/entity_anim_pipeline.py and MCP animation tools."""

from __future__ import annotations

import json
import math
import shutil
import struct
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "assets"))
sys.path.insert(0, str(ROOT / "tools" / "mcp"))

import entity_3d_pipeline  # noqa: E402
import entity_anim_pipeline  # noqa: E402
import everyones_game_mcp  # noqa: E402


def _copy_repo_skeleton(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    shutil.copytree(ROOT / "data", repo / "data")
    shutil.copytree(ROOT / "assets", repo / "assets")
    return repo


def _read_glb_json(glb_path: Path) -> dict:
    raw = glb_path.read_bytes()
    clen = struct.unpack_from("<I", raw, 12)[0]
    return json.loads(raw[20 : 20 + clen])


def test_builtin_clips_include_jump_swim_tread_and_filter_by_model_parts(tmp_path: Path) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    hero_list = entity_anim_pipeline.list_entity_animations(repo, "player")
    assert hero_list["ok"] is True
    ids = [c["id"] for c in hero_list["clips"]]
    assert ids[:7] == ["idle", "walk", "jump", "swim", "tread", "attack", "hurt"]
    jump_clip = next(c for c in hero_list["clips"] if c["id"] == "jump")
    assert "Root" in jump_clip["tracks"]
    assert "ArmL" in jump_clip["tracks"]
    assert "LegL" in jump_clip["tracks"]

    swim_clip = next(c for c in hero_list["clips"] if c["id"] == "swim")
    assert swim_clip["loop"] is True
    assert "Root" in swim_clip["tracks"] and "Head" in swim_clip["tracks"]
    assert "ArmL" in swim_clip["tracks"] and "LegR" in swim_clip["tracks"]
    assert swim_clip["tracks"]["Root"][0]["rotation_deg"][0] >= 65.0
    assert swim_clip["tracks"]["Head"][0]["rotation_deg"][0] <= -40.0

    tread_clip = next(c for c in hero_list["clips"] if c["id"] == "tread")
    assert tread_clip["loop"] is True
    assert "Root" in tread_clip["tracks"] and "ArmL" in tread_clip["tracks"] and "LegL" in tread_clip["tracks"]

    slime_list = entity_anim_pipeline.list_entity_animations(repo, "meadow_slime")
    slime_jump = next(c for c in slime_list["clips"] if c["id"] == "jump")
    assert "Root" in slime_jump["tracks"]
    assert "LegL" not in slime_jump["tracks"]
    slime_swim = next(c for c in slime_list["clips"] if c["id"] == "swim")
    assert "Root" in slime_swim["tracks"]
    assert "LegL" not in slime_swim["tracks"]


def test_validate_clip_rejects_bad_ranges_and_unknown_parts() -> None:
    with pytest.raises(ValueError, match="clip_id"):
        entity_anim_pipeline.validate_and_normalize_clip("Bad-ID!", {"duration": 1.0, "tracks": {"Root": [{"t": 0, "position": [0, 0, 0]}]}})

    with pytest.raises(ValueError, match="duration"):
        entity_anim_pipeline.validate_and_normalize_clip("wave", {"duration": 0.01, "tracks": {"Root": [{"t": 0, "position": [0, 0, 0]}]}})

    with pytest.raises(ValueError, match="non-decreasing"):
        entity_anim_pipeline.validate_and_normalize_clip(
            "wave",
            {
                "duration": 1.0,
                "tracks": {"ArmR": [{"t": 0.5, "rotation_deg": [0, 0, 0]}, {"t": 0.2, "rotation_deg": [-90, 0, 0]}]},
            },
        )

    with pytest.raises(ValueError, match="safe range"):
        entity_anim_pipeline.validate_and_normalize_clip(
            "wave",
            {"duration": 1.0, "tracks": {"ArmR": [{"t": 0.0, "rotation_deg": [999, 0, 0]}]}},
        )

    with pytest.raises(ValueError, match="match model nodes"):
        entity_anim_pipeline.validate_and_normalize_clip(
            "wave",
            {"duration": 1.0, "tracks": {"Tail": [{"t": 0.0, "rotation_deg": [15, 0, 0]}]}},
            allowed_parts=["Root", "Head", "Torso"],
        )


def test_project_sandbox_upsert_bake_delete_and_rebake_on_model_rebuild(tmp_path: Path) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    proj = tmp_path / "proj_anim"
    proj.mkdir(parents=True)
    (proj / "project.json").write_text(
        json.dumps({"schema_version": 3, "id": "proj_anim", "name": "Proj Anim", "extends_base_pack": True}),
        encoding="utf-8",
    )

    repo_glb = repo / "assets" / "models" / "entities" / "hero.glb"
    repo_glb_before = repo_glb.read_bytes()

    wave_clip = {
        "label": "挥手",
        "category": "emote",
        "duration": 0.8,
        "loop": True,
        "tracks": {
            "ArmR": [
                {"t": 0.0, "rotation_deg": [0, 0, 0], "easing": "ease_out"},
                {"t": 0.25, "rotation_deg": [-145, 0, -24], "easing": "ease_in_out"},
                {"t": 0.5, "rotation_deg": [-145, 0, -6], "easing": "ease_in_out"},
                {"t": 0.8, "rotation_deg": [0, 0, 0]},
            ],
            "Head": [
                {"t": 0.0, "rotation_deg": [0, 0, 0], "easing": "ease_in_out"},
                {"t": 0.4, "rotation_deg": [0, 10, 6], "easing": "ease_in_out"},
                {"t": 0.8, "rotation_deg": [0, 0, 0]},
            ],
        },
    }

    res = entity_anim_pipeline.upsert_entity_animation(proj, "player", "wave", wave_clip, base_root=repo)
    assert res["ok"] is True
    assert res["baked"] is True
    assert "wave" in res["baked_clips"]
    assert (proj / "assets" / "models" / "entities" / "hero.animations.json").is_file()
    proj_glb = proj / "assets" / "models" / "entities" / "hero.glb"
    assert proj_glb.is_file()
    assert repo_glb.read_bytes() == repo_glb_before

    gltf = _read_glb_json(proj_glb)
    anim_names = [a["name"] for a in gltf.get("animations", [])]
    assert "wave" in anim_names
    wave_anim = next(a for a in gltf["animations"] if a["name"] == "wave")
    # Every time input accessor must have valid min/max per glTF 2.0 spec
    for sampler in wave_anim["samplers"]:
        in_acc = gltf["accessors"][sampler["input"]]
        assert "min" in in_acc and "max" in in_acc
        assert in_acc["min"][0] == pytest.approx(0.0, abs=1e-4)
        assert in_acc["max"][0] == pytest.approx(0.8, abs=1e-4)

    # Rebuilding voxel model preserves baked custom animations automatically
    rebuild = entity_3d_pipeline.generate_voxel_for_entity(
        proj,
        entity_key="player",
        use_blender=False,
        inspect=False,
        base_root=repo,
    )
    assert rebuild["ok"] is True
    assert "wave" in rebuild.get("baked_animations", [])
    gltf_rebuilt = _read_glb_json(proj_glb)
    assert "wave" in [a["name"] for a in gltf_rebuilt.get("animations", [])]

    # Deleting custom clip removes it from .animations.json and baked GLB
    del_res = entity_anim_pipeline.delete_entity_animation(proj, "player", "wave", base_root=repo)
    assert del_res["ok"] is True
    assert del_res["existed"] is True
    assert "wave" not in del_res["baked_clips"]
    gltf_after = _read_glb_json(proj_glb)
    assert "wave" not in [a["name"] for a in gltf_after.get("animations", [])]


def test_euler_xyz_quat_is_unit_length() -> None:
    q = entity_anim_pipeline._euler_xyz_deg_to_quat(-95.0, 12.0, -22.0)
    norm = math.sqrt(sum(c * c for c in q))
    assert norm == pytest.approx(1.0, abs=1e-6)


def test_mcp_animation_tools_project_sandbox(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    proj = tmp_path / "mcp_anim_proj"
    proj.mkdir(parents=True)
    (proj / "project.json").write_text(
        json.dumps({"schema_version": 3, "id": "mcp_anim", "name": "MCP Anim", "extends_base_pack": True}),
        encoding="utf-8",
    )
    monkeypatch.setattr(everyones_game_mcp, "PROJECT_ROOT", proj)

    listed = everyones_game_mcp.dispatch_tool("entity_list_animations", {"entity_key": "player"})
    assert listed["ok"] is True
    assert any(c["id"] == "jump" for c in listed["clips"])

    up = everyones_game_mcp.dispatch_tool(
        "entity_upsert_animation",
        {
            "entity_key": "player",
            "clip_id": "cheer",
            "clip": {
                "label": "欢呼",
                "category": "emote",
                "duration": 0.6,
                "loop": True,
                "tracks": {
                    "ArmL": [{"t": 0.0, "rotation_deg": [-150, 0, 18]}, {"t": 0.6, "rotation_deg": [-150, 0, 18]}],
                    "ArmR": [{"t": 0.0, "rotation_deg": [-150, 0, -18]}, {"t": 0.6, "rotation_deg": [-150, 0, -18]}],
                },
            },
        },
    )
    assert up["ok"] is True
    assert up["baked"] is True
    assert (proj / "assets" / "models" / "entities" / "hero.glb").is_file()

    deleted = everyones_game_mcp.dispatch_tool("entity_delete_animation", {"entity_key": "player", "clip_id": "cheer"})
    assert deleted["ok"] is True
    assert deleted["existed"] is True
