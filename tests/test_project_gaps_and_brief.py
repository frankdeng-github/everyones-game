"""Deterministic tests for checklist cards, context CRUD, chipsets, and project_scan_gaps."""

from __future__ import annotations

import json
from pathlib import Path

from tools.assets.project_gap_scanner import (
    get_voxel_chipset,
    list_voxel_chipsets,
    scan_project_gaps,
)
from tools.assets.workspace_cards import (
    MAX_CONTEXT_BYTES,
    read_context_file,
    validate_card_document,
    write_context_file,
)
from tools.mcp import everyones_game_mcp as mcp


def _minimal_checklist_card(**overrides: object) -> dict:
    card = {
        "format": "eg-card",
        "version": 1,
        "template": "checklist",
        "title": "Slice Checklist",
        "human_playtested": False,
        "brief_ref": "context/brief.md",
        "items": [
            {
                "id": "f1-check",
                "title": "F1 Core Loop",
                "brief_item_id": "F1",
                "verdict": "pass",
                "evidence": "screenshots/f1.png",
            }
        ],
    }
    card.update(overrides)
    return card


def test_checklist_card_validation() -> None:
    res = validate_card_document(_minimal_checklist_card())
    assert res["ok"] is True, res

    bad_verdict = validate_card_document(
        _minimal_checklist_card(
            items=[{"id": "f1", "brief_item_id": "F1", "verdict": "bogus"}]
        )
    )
    assert bad_verdict["ok"] is False

    bad_traversal = validate_card_document(
        _minimal_checklist_card(brief_ref="../secret.md")
    )
    assert bad_traversal["ok"] is False

    bad_evidence = validate_card_document(
        _minimal_checklist_card(
            items=[{"id": "f1", "verdict": "pass", "evidence": "/etc/passwd"}]
        )
    )
    assert bad_evidence["ok"] is False


def test_context_crud_and_guards(tmp_path: Path) -> None:
    # Missing file returns exists=False
    r0 = read_context_file(tmp_path, "brief.md")
    assert r0["ok"] is True and r0["exists"] is False

    # Disallowed file name
    bad_name = write_context_file(tmp_path, "evil.md", "hi")
    assert bad_name["ok"] is False

    # Secret prefix rejection
    bad_secret = write_context_file(tmp_path, "brief.md", "sample " + "sk-" + "0" * 12)
    assert bad_secret["ok"] is False

    # 64 KiB cap
    too_big = write_context_file(tmp_path, "brief.md", "a" * (MAX_CONTEXT_BYTES + 1))
    assert too_big["ok"] is False

    # Valid write + read
    w = write_context_file(tmp_path, "brief.md", "# Brief\n## Keep\n- F1\n## Avoid\n- Bloat\n")
    assert w["ok"] is True
    r1 = read_context_file(tmp_path, "brief.md")
    assert r1["ok"] is True and r1["exists"] is True
    assert "## Keep" in r1["content"]


def test_scan_project_gaps_stages(tmp_path: Path) -> None:
    # 1. concept
    g1 = scan_project_gaps(tmp_path)
    assert g1["stage"] == "concept"

    # 2. brief_ready
    write_context_file(tmp_path, "brief.md", "# Game\n## Keep\n- F1: Dig\n## Avoid\n- Lag\n")
    g2 = scan_project_gaps(tmp_path)
    assert g2["stage"] == "brief_ready"
    assert g2["brief"]["item_ids"] == ["F1"]

    # 3. vertical_slice (checklist covers F1, but no assets/manifest.json)
    card_path = tmp_path / "workspace" / "step1" / "check.card.json"
    card_path.parent.mkdir(parents=True, exist_ok=True)
    card_path.write_text(json.dumps(_minimal_checklist_card()), encoding="utf-8")
    g3 = scan_project_gaps(tmp_path)
    assert g3["stage"] == "vertical_slice"

    # 4. playtest_pending (assets/manifest.json exists, human_playtested=False)
    (tmp_path / "assets").mkdir(parents=True, exist_ok=True)
    (tmp_path / "assets" / "manifest.json").write_text("{}", encoding="utf-8")
    g4 = scan_project_gaps(tmp_path)
    assert g4["stage"] == "playtest_pending"

    # 5. ready_for_export (human_playtested=True)
    card_path.write_text(json.dumps(_minimal_checklist_card(human_playtested=True)), encoding="utf-8")
    g5 = scan_project_gaps(tmp_path)
    assert g5["stage"] == "ready_for_export"


def test_chipsets_graceful_and_loaded(tmp_path: Path) -> None:
    # Missing index in isolated dir
    empty = list_voxel_chipsets(tmp_path)
    assert empty == {"ok": True, "chipsets": []}
    assert get_voxel_chipset(tmp_path, "cozy-homestead")["ok"] is False

    # Traversal rejected
    assert get_voxel_chipset(tmp_path, "../etc")["ok"] is False

    # Populated index
    cdir = tmp_path / ".agents" / "skills" / "game-concept-and-brief" / "references" / "chipsets"
    cdir.mkdir(parents=True, exist_ok=True)
    (cdir / "index.json").write_text(json.dumps({"chipsets": [{"id": "cozy-homestead"}]}), encoding="utf-8")
    (cdir / "cozy-homestead.md").write_text("# Cozy Homestead\n", encoding="utf-8")

    listed = list_voxel_chipsets(tmp_path)
    assert listed["ok"] is True and len(listed["chipsets"]) == 1
    got = get_voxel_chipset(tmp_path, "cozy-homestead")
    assert got["ok"] is True and "Cozy Homestead" in got["content"]


def test_mcp_wave1_tools_sandboxed(tmp_path: Path) -> None:
    mcp.configure_project(tmp_path)
    try:
        w = mcp.dispatch_tool("workspace_put_context", {"name": "brief.md", "content": "## Keep\nF1\n## Avoid\nNone\n"})
        assert w["ok"] is True
        r = mcp.dispatch_tool("workspace_get_context", {"name": "brief.md"})
        assert r["ok"] is True and "F1" in r["content"]
        gaps = mcp.dispatch_tool("project_scan_gaps", {})
        assert gaps["ok"] is True and gaps["stage"] == "brief_ready"
        chips = mcp.dispatch_tool("workspace_list_chipsets", {})
        assert chips["ok"] is True
    finally:
        mcp.configure_project(None)
