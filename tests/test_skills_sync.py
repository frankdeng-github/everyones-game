"""Tests for scripts/sync_skills.py and 9-skill parity."""

from __future__ import annotations

import re
import shutil
from pathlib import Path

from scripts.sync_skills import check_skills, main, sync_skills
from tools.assets.wave1_workspace_contracts import ENGINE_ONLY_MCP_TOOLS, SKILL_NAMES
from tools.mcp import everyones_game_mcp as mcp

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_repo_skills_match_contracts_and_parity() -> None:
    errors = check_skills(REPO_ROOT)
    assert errors == [], f"Unexpected skill sync errors: {errors}"
    for name in SKILL_NAMES:
        assert (REPO_ROOT / ".agents" / "skills" / name / "SKILL.md").is_file()
        assert (REPO_ROOT / ".claude" / "skills" / name / "SKILL.md").is_file()
    assert main(["--check", "--root", str(REPO_ROOT)]) == 0


def test_sync_skills_check_fails_on_drift_in_tmp_path(tmp_path: Path) -> None:
    shutil.copytree(REPO_ROOT / ".agents", tmp_path / ".agents")
    sync_skills(tmp_path)
    assert check_skills(tmp_path) == []

    # Introduce content drift in .claude/skills
    target = tmp_path / ".claude" / "skills" / SKILL_NAMES[0] / "SKILL.md"
    target.write_text(target.read_text(encoding="utf-8") + "\n# drift\n", encoding="utf-8")

    errors = check_skills(tmp_path)
    assert any("content drift" in err for err in errors)
    assert main(["--check", "--root", str(tmp_path)]) == 1

    # Re-syncing repairs drift and removes stale files
    stale = tmp_path / ".claude" / "skills" / "stale-skill" / "SKILL.md"
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_text("stale", encoding="utf-8")

    sync_skills(tmp_path)
    assert not stale.exists()
    assert check_skills(tmp_path) == []


def test_skills_mcp_tool_reachability(tmp_path: Path) -> None:
    tool_prefixes = (
        "eg_",
        "godot_",
        "art_",
        "audio_",
        "cc0_",
        "entity_",
        "media_",
        "project_",
        "workspace_",
    )
    all_mcp_tools = {t["name"] for t in [*mcp.TOOL_SPECS, *mcp.PROJECT_TOOL_SPECS]}
    backtick_re = re.compile(r"`([a-z0-9_]+)`")

    for name in SKILL_NAMES:
        text = (REPO_ROOT / ".agents" / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
        for token in backtick_re.findall(text):
            if token.startswith(tool_prefixes):
                assert token in all_mcp_tools, f"Skill {name!r} references unknown MCP tool {token!r}"

    audio_text = (REPO_ROOT / ".agents" / "skills" / "game-audio-workflow" / "SKILL.md").read_text(
        encoding="utf-8"
    )
    assert "cc0_import_asset" not in audio_text
    assert "cc0_search_assets" not in audio_text

    mcp.configure_project(tmp_path)
    try:
        listed = mcp.handle_rpc_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert listed is not None
        listed_names = {t["name"] for t in listed["result"]["tools"]}
        expected_project_tools = {
            t["name"]
            for t in mcp.PROJECT_TOOL_SPECS
            if t["name"].startswith(("workspace_", "project_"))
        }
        assert expected_project_tools.issubset(listed_names)
        for engine_tool in ENGINE_ONLY_MCP_TOOLS:
            assert engine_tool not in listed_names
            res = mcp.dispatch_tool(engine_tool, {})
            assert res["ok"] is False
            assert "disabled in project sandbox mode" in res["error"]
    finally:
        mcp.configure_project(None)
