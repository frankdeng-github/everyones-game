"""Tests for visual_profile MCP tools and export deep-merge behavior."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "mcp"))
sys.path.insert(0, str(ROOT / "scripts"))

import everyones_game_mcp as mcp  # noqa: E402
import export_project  # noqa: E402


def test_engine_get_visual_profile_reads_base_pack() -> None:
    mcp.configure_project(None, ROOT / "data")
    res = mcp.dispatch_tool("eg_get_visual_profile", {})
    assert res["ok"] is True
    vp = res["visual_profile"]
    assert vp["preset_name"] == "sunlit_cedar"
    assert vp["quality_tier"] == "medium"
    assert vp["post_process"]["tonemap_mode"] == "agx"


def test_project_visual_profile_sandbox_patch_and_validation(tmp_path: Path) -> None:
    proj = tmp_path / "demo_proj"
    proj.mkdir()
    (proj / "project.json").write_text(
        json.dumps(
            {
                "schema_version": 3,
                "id": "demo_proj",
                "name": "Demo",
                "extends_base_pack": True,
            }
        ),
        encoding="utf-8",
    )

    try:
        mcp.configure_project(proj, ROOT / "data")
        got = mcp.dispatch_tool("project_get_visual_profile", {})
        assert got["ok"] is True
        assert got["project_sandbox"] is True
        assert got["visual_profile"]["preset_name"] == "sunlit_cedar"

        # Invalid unknown field rejected
        bad = mcp.dispatch_tool(
            "project_upsert_visual_profile",
            {"patch": {"post_process": {"magic_unknown_flag": True}}},
        )
        assert bad["ok"] is False

        # Out-of-range value rejected
        bad_range = mcp.dispatch_tool(
            "project_upsert_visual_profile",
            {"patch": {"character_and_feel": {"hit_stop_ms": 500.0}}},
        )
        assert bad_range["ok"] is False

        # Invalid weather enum rejected
        bad_weather = mcp.dispatch_tool(
            "project_upsert_visual_profile",
            {"patch": {"weather": {"default_weather": "blizzard"}}},
        )
        assert bad_weather["ok"] is False

        # Valid patch merges and writes inside project sandbox only
        updated = mcp.dispatch_tool(
            "project_upsert_visual_profile",
            {
                "patch": {
                    "quality_tier": "high",
                    "water": {"caustics_strength": 0.62},
                    "character_and_feel": {"hit_stop_ms": 55.0},
                    "weather": {
                        "default_weather": "rain",
                        "cloud_coverage": 0.65,
                        "wet_ground_gloss": 0.72,
                    },
                }
            },
        )
        assert updated["ok"] is True
        assert (proj / "visual_profile.json").is_file()
        saved = json.loads((proj / "visual_profile.json").read_text(encoding="utf-8"))
        assert saved["quality_tier"] == "high"
        assert saved["water"]["caustics_strength"] == 0.62
        assert saved["post_process"]["tonemap_mode"] == "agx"
        assert saved["weather"]["default_weather"] == "rain"
        assert saved["weather"]["cloud_coverage"] == 0.65
    finally:
        mcp.configure_project(None, ROOT / "data")


def test_export_materialize_deep_merges_partial_visual_profile(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()
    proj_meta = {
        "schema_version": 3,
        "id": "proj",
        "name": "Proj",
        "extends_base_pack": True,
    }
    (proj / "project.json").write_text(json.dumps(proj_meta), encoding="utf-8")
    (proj / "visual_profile.json").write_text(
        json.dumps({"water": {"wave_amplitude": 0.09}}),
        encoding="utf-8",
    )

    dest = tmp_path / "out_game_data"
    export_project.materialize_game_data(
        project_dir=proj,
        project_meta=proj_meta,
        dest_dir=dest,
        base_pack_dir=ROOT / "data",
        assets_dir=ROOT / "assets",
    )
    merged = json.loads((dest / "visual_profile.json").read_text(encoding="utf-8"))
    assert merged["water"]["wave_amplitude"] == 0.09
    assert merged["post_process"]["tonemap_mode"] == "agx"
    assert merged["terrain_material"]["pbr_enabled"] is True
