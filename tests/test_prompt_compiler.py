"""Unit tests for tools/assets/prompt_compiler.py, create_art_bridge integration, and 6 art_* MCP tools."""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "assets"))
sys.path.insert(0, str(ROOT / "tools" / "mcp"))

import create_art_bridge  # noqa: E402
import everyones_game_mcp as mcp  # noqa: E402
import prompt_compiler  # noqa: E402


def test_style_chipsets_list_and_get() -> None:
    listed = prompt_compiler.list_style_chipsets(ROOT)
    assert listed["ok"] is True
    ids = [c["id"] for c in listed["chipsets"]]
    assert ids == [
        "sunlit-cedar-voxel",
        "crisp-minecraft-voxel",
        "cozy-storybook-lowpoly",
        "dark-dungeon-voxel",
    ]
    for cid in ids:
        got = prompt_compiler.get_style_chipset(cid, ROOT)
        assert got["ok"] is True
        assert got["parsed"]["chipset_id"] == cid

    bad = prompt_compiler.get_style_chipset("../evil", ROOT)
    assert bad["ok"] is False


def test_parse_style_markdown_structured_and_legacy_freeform() -> None:
    legacy = "# Visual & Audio Style\n\n- Crisp 16x16 pixel-art textures with warm copper and slate tones.\n"
    parsed = prompt_compiler.parse_style_markdown(legacy, repo_root=ROOT)
    assert parsed["chipset_id"] == "sunlit-cedar-voxel"
    assert "Crisp 16x16 pixel-art" in parsed["art_direction"]
    assert parsed["palette"]  # filled from default chipset

    structured = prompt_compiler.render_style_markdown("dark-dungeon-voxel", repo_root=ROOT)
    parsed2 = prompt_compiler.parse_style_markdown(structured, repo_root=ROOT)
    assert parsed2["chipset_id"] == "dark-dungeon-voxel"
    assert "obsidian" in parsed2["palette"].lower()


def test_apply_style_chipset_and_upsert_spec_with_secret_guard(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()

    applied = prompt_compiler.apply_style_chipset(proj, "cozy-storybook-lowpoly", repo_root=ROOT)
    assert applied["ok"] is True
    assert (proj / "workspace" / "context" / "style.md").is_file()

    with pytest.raises(ValueError, match="Secret-like"):
        prompt_compiler.apply_style_chipset(
            proj,
            "sunlit-cedar-voxel",
            overrides={"art_direction": "sk-secret123456789"},
            repo_root=ROOT,
        )

    with pytest.raises(ValueError, match="Secret-like"):
        prompt_compiler.upsert_art_spec(
            proj,
            "player",
            {"archetype": "AIzaSyFakeSecretToken12345"},
            repo_root=ROOT,
        )

    # Repo starter specs are inherited in project mode, and project overrides win
    res = prompt_compiler.upsert_art_spec(
        proj,
        "player",
        {"archetype": "emerald forest ranger", "view_mode": "single_3d"},
        repo_root=ROOT,
    )
    assert res["ok"] is True
    assert "emerald forest ranger" in res["compiled"]["prompt"]
    assert (proj / "workspace" / "context" / "art_specs.json").is_file()


def test_compile_prompt_all_3d_view_modes_and_manual_override(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()

    single = prompt_compiler.compile_prompt(proj, "player", kind="entity_concept", view_mode="single_3d", repo_root=ROOT)
    assert single["aspect_ratio"] == "1:1"
    assert single["pipeline_compatibility"]["single_image_3d"] is True
    assert single["warnings"] == []
    assert "Single isolated full-body 3D game character" in single["prompt"]

    turn = prompt_compiler.compile_prompt(proj, "player", kind="entity_concept", view_mode="turnaround_sheet", repo_root=ROOT)
    assert turn["aspect_ratio"] == "16:9"
    assert turn["pipeline_compatibility"]["single_image_3d"] is False
    assert len(turn["warnings"]) == 1
    assert "Orthographic 3-view character turnaround" in turn["prompt"]

    wb = prompt_compiler.compile_prompt(proj, "player", kind="entity_concept", view_mode="whitebox_paint", repo_root=ROOT)
    assert wb["aspect_ratio"] == "16:9"
    assert wb["pipeline_compatibility"]["whitebox_projection"] is True
    assert "#FF00FF" in wb["prompt"]

    manual = prompt_compiler.compile_prompt(
        proj,
        "player",
        kind="entity_concept",
        spec_override={"manual_override": True, "custom_prompt": "my exact hand-crafted prompt"},
        repo_root=ROOT,
    )
    assert manual["manual_override"] is True
    assert manual["prompt"] == "my exact hand-crafted prompt"
    assert "Single isolated full-body 3D game character" in manual["compiled_auto_prompt"]


def test_create_art_bridge_aspect_ratio_follows_view_mode(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "repo"
    shutil.copytree(ROOT / "data", repo / "data")
    shutil.copytree(ROOT / "assets", repo / "assets")
    shutil.copytree(ROOT / "workspace", repo / "workspace")

    captured: list[dict] = []

    def fake_http_json(_url: str, method: str = "GET", payload: dict | None = None, timeout: float = 30.0):
        if payload:
            captured.append(payload)
        return {"job": {"id": "job-test"}}

    monkeypatch.setattr(create_art_bridge, "_http_json", fake_http_json)

    create_art_bridge.enqueue_assets(repo, "http://127.0.0.1:43215", asset_ids=["concept_hero"], view_mode="turnaround_sheet")
    assert captured[-1]["items"][0]["aspectRatio"] == "16:9"

    create_art_bridge.enqueue_assets(repo, "http://127.0.0.1:43215", asset_ids=["concept_hero"], view_mode="single_3d")
    assert captured[-1]["items"][0]["aspectRatio"] == "1:1"


def test_art_prompt_mcp_tools_in_project_and_engine_mode(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    proj.mkdir()

    # Engine mode
    mcp.configure_project(None)
    listed = mcp.dispatch_tool("art_list_style_chipsets", {})
    assert listed["ok"] is True
    assert len(listed["chipsets"]) == 4

    # Project mode
    mcp.configure_project(proj)
    try:
        listed_tools = mcp.handle_rpc_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        names = {t["name"] for t in listed_tools["result"]["tools"]}
        for tname in (
            "art_list_style_chipsets",
            "art_get_style_chipset",
            "art_apply_style_chipset",
            "art_get_prompt_spec",
            "art_upsert_prompt_spec",
            "art_compile_prompt",
        ):
            assert tname in names

        app = mcp.dispatch_tool("art_apply_style_chipset", {"chipset_id": "dark-dungeon-voxel"})
        assert app["ok"] is True
        up = mcp.dispatch_tool("art_upsert_prompt_spec", {"asset_id": "hero", "spec": {"archetype": "dungeon knight"}})
        assert up["ok"] is True
        comp = mcp.dispatch_tool("art_compile_prompt", {"asset_id": "hero", "view_mode": "single_3d"})
        assert comp["ok"] is True
        assert "dungeon knight" in comp["prompt"]
    finally:
        mcp.configure_project(None)
