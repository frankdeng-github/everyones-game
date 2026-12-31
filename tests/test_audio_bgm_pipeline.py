"""Tests for dynamic BGM specs, procedural synthesis, and MCP audio_generate_bgm."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "assets"))
sys.path.insert(0, str(ROOT / "tools" / "mcp"))

import audio_bridge  # noqa: E402
import everyones_game_mcp as mcp  # noqa: E402


def test_bgm_specs_present_and_procedural_loop_generation(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "assets").mkdir(parents=True)

    spec_ids = {s["id"] for s in audio_bridge.DEFAULT_AUDIO_SPECS}
    assert {"bgm_day_grove", "bgm_night_camp", "bgm_combat_tension"}.issubset(spec_ids)

    for cue_id in ("bgm_day_grove", "bgm_night_camp", "bgm_combat_tension"):
        res = audio_bridge.generate_audio_asset(
            repo,
            cue_id,
            category="bgm",
            duration=2.0,
            loop=True,
            provider="procedural",
            out_format="wav",
        )
        assert res["ok"] is True
        assert res["qa"]["silent"] is False
        assert res["qa"]["clipping"] is False
        assert (repo / res["path"]).is_file()

    manifest = json.loads((repo / "assets" / "manifest.json").read_text(encoding="utf-8"))
    by_name = {e["name"]: e for e in manifest["audio"]}
    assert by_name["bgm_day_grove"]["category"] == "bgm"
    assert by_name["bgm_day_grove"]["loop"] is True
    assert by_name["bgm_combat_tension"]["category"] == "bgm"


def test_mcp_audio_generate_bgm_in_project_sandbox(tmp_path: Path) -> None:
    proj = tmp_path / "bgm_proj"
    (proj / "assets").mkdir(parents=True)
    (proj / "project.json").write_text(
        json.dumps({"schema_version": 3, "id": "bgm_proj", "name": "BGM Proj"}),
        encoding="utf-8",
    )

    try:
        mcp.configure_project(proj, ROOT / "data")
        res = mcp.dispatch_tool(
            "audio_generate_bgm",
            {
                "asset_id": "bgm_day_grove",
                "duration": 2.0,
                "provider": "procedural",
                "format": "wav",
            },
        )
        assert res["ok"] is True
        assert (proj / res["path"]).is_file()
        manifest = json.loads((proj / "assets" / "manifest.json").read_text(encoding="utf-8"))
        assert any(e["name"] == "bgm_day_grove" and e["category"] == "bgm" for e in manifest["audio"])
    finally:
        mcp.configure_project(None, ROOT / "data")
