"""Deterministic gameplay balance invariants, recipe arbitrage, and MCP write-guard tests."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = REPO_ROOT / "data"
sys.path.insert(0, str(REPO_ROOT / "tools" / "mcp"))

import everyones_game_mcp as mcp


def _load_data(name: str) -> list[dict]:
    return json.loads((DATA_DIR / name).read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# 1. Base pack schema bounds & gameplay balance invariants
# ---------------------------------------------------------------------------


def test_base_pack_catalogs_pass_numeric_bounds() -> None:
    for kind in ("blocks", "items", "entities", "biomes", "recipes"):
        entries = _load_data(f"{kind}.json")
        assert entries, f"data/{kind}.json should not be empty"
        for entry in entries:
            errs = mcp._validate_catalog_entry(kind, entry)
            assert errs == [], f"{kind}:{entry.get('key')} failed validation: {errs}"


def test_combat_ttk_and_no_one_shot_invariants() -> None:
    entities = {e["key"]: e for e in _load_data("entities.json")}
    items = {i["key"]: i for i in _load_data("items.json")}

    player = entities["player"]
    assert player["max_hp"] >= 10.0

    # No baseline hostile entity may one-shot a full-HP player or outrun them wildly.
    for key, ent in entities.items():
        if ent.get("faction") != "hostile":
            continue
        assert ent["attack_damage"] > 0.0, f"hostile entity {key} must deal positive damage"
        assert ent["attack_damage"] <= player["max_hp"] * 0.6, (
            f"hostile entity {key} attack_damage ({ent['attack_damage']}) risks one-shotting "
            f"player (max_hp={player['max_hp']})"
        )
        assert ent["attack_cooldown"] >= 0.2, f"hostile entity {key} cooldown too fast"
        assert ent["aggro_range"] >= ent["attack_range"] > 0.0, f"hostile entity {key} range broken"
        assert ent["move_speed"] <= player["move_speed"] * 1.5, (
            f"hostile entity {key} move_speed ({ent['move_speed']}) prevents kiting"
        )

    # Starter sword vs early forest_goblin TTK sanity (neither 1-hit trivial nor bullet-sponge).
    wood_sword = items["wood_sword"]
    goblin = entities["forest_goblin"]
    hits_goblin = math.ceil(goblin["max_hp"] / wood_sword["attack_damage"])
    assert 2 <= hits_goblin <= 12, f"wood_sword vs forest_goblin hits={hits_goblin} out of [2, 12]"

    # Tier-2 stone_sword vs highlands stone_golem TTK sanity.
    stone_sword = items["stone_sword"]
    golem = entities["stone_golem"]
    hits_golem = math.ceil(golem["max_hp"] / stone_sword["attack_damage"])
    assert 3 <= hits_golem <= 20, f"stone_sword vs stone_golem hits={hits_golem} out of [3, 20]"


def test_tool_and_weapon_tier_progression_is_monotonic() -> None:
    items = {i["key"]: i for i in _load_data("items.json")}

    for tool in ("pickaxe", "axe", "shovel"):
        wood = items[f"wood_{tool}"]
        stone = items[f"stone_{tool}"]
        assert stone["mining_speed"] > wood["mining_speed"], f"stone_{tool} must mine faster than wood_{tool}"
        assert stone["harvest_tier"] > wood["harvest_tier"], f"stone_{tool} must have higher harvest_tier"
        assert stone["max_durability"] > wood["max_durability"], f"stone_{tool} must have higher durability"

    assert items["stone_sword"]["attack_damage"] > items["wood_sword"]["attack_damage"]
    assert items["stone_sword"]["max_durability"] > items["wood_sword"]["max_durability"]


def test_base_recipes_have_no_infinite_arbitrage() -> None:
    recipes = _load_data("recipes.json")
    assert mcp._detect_recipe_arbitrage(recipes) is None

    # Conservative 1:1 reversible conversion must be accepted.
    reversible = [
        *recipes,
        {
            "key": "repack_planks",
            "name": "Repack Planks",
            "inputs": [{"item": "planks", "count": 4}],
            "output": {"item": "oak_log", "count": 1},
        },
    ]
    assert mcp._detect_recipe_arbitrage(reversible) is None

    # 2-step infinite dupe (1 oak_log -> 4 planks -> 2 oak_log) must be caught.
    exploit = [
        *recipes,
        {
            "key": "dupe_oak",
            "name": "Dupe Oak",
            "inputs": [{"item": "planks", "count": 2}],
            "output": {"item": "oak_log", "count": 1},
        },
    ]
    err = mcp._detect_recipe_arbitrage(exploit)
    assert err is not None and "arbitrage" in err.lower()


# ---------------------------------------------------------------------------
# 2. MCP pre-write validation, drift warnings & auto-snapshot rollback
# ---------------------------------------------------------------------------


def test_mcp_upsert_blocks_invalid_numeric_values_before_disk_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    orig_entities = [{"key": "forest_goblin", "name": "Goblin", "max_hp": 16.0, "attack_cooldown": 1.1}]
    orig_items = [{"key": "wood_sword", "name": "Wood Sword", "max_stack": 1, "attack_damage": 4.0}]
    orig_blocks = [{"id": 0, "key": "air", "name": "Air"}, {"id": 1, "key": "stone", "name": "Stone", "hardness": 1.5}]
    orig_recipes = [
        {
            "key": "craft_planks",
            "name": "Planks",
            "inputs": [{"item": "oak_log", "count": 1}],
            "output": {"item": "planks", "count": 4},
        }
    ]
    (data_dir / "entities.json").write_text(json.dumps(orig_entities), encoding="utf-8")
    (data_dir / "items.json").write_text(json.dumps(orig_items), encoding="utf-8")
    (data_dir / "blocks.json").write_text(json.dumps(orig_blocks), encoding="utf-8")
    (data_dir / "recipes.json").write_text(json.dumps(orig_recipes), encoding="utf-8")

    monkeypatch.setattr(mcp, "PROJECT_ROOT", None)
    monkeypatch.setattr(mcp, "DATA_DIR", data_dir)

    for bad_entity in (
        {"key": "forest_goblin", "max_hp": -5.0},
        {"key": "forest_goblin", "attack_cooldown": 0.0},
        {"key": "forest_goblin", "move_speed": 999.0},
        {"key": "forest_goblin", "drops": [{"item": "coal", "min_count": 3, "max_count": 1, "chance": 0.5}]},
        {"key": "forest_goblin", "drops": [{"item": "coal", "min_count": 1, "max_count": 2, "chance": 1.5}]},
    ):
        res = mcp.dispatch_tool("eg_upsert_entity", bad_entity)
        assert res["ok"] is False, f"expected rejection for {bad_entity}"
    # Original entities.json must be completely untouched.
    assert json.loads((data_dir / "entities.json").read_text(encoding="utf-8")) == orig_entities

    assert mcp.dispatch_tool("eg_upsert_item", {"key": "wood_sword", "max_stack": 0})["ok"] is False
    assert mcp.dispatch_tool("eg_upsert_item", {"key": "wood_sword", "mining_speed": 0.0})["ok"] is False
    assert json.loads((data_dir / "items.json").read_text(encoding="utf-8")) == orig_items

    assert mcp.dispatch_tool("eg_upsert_block", {"key": "stone", "light_emission": 20})["ok"] is False
    assert mcp.dispatch_tool("eg_upsert_block", {"key": "stone", "hardness": -2.0})["ok"] is False
    assert json.loads((data_dir / "blocks.json").read_text(encoding="utf-8")) == orig_blocks

    bad_recipe = {
        "key": "dupe_logs",
        "name": "Dupe Logs",
        "inputs": [{"item": "planks", "count": 2}],
        "output": {"item": "oak_log", "count": 1},
    }
    res_rec = mcp.dispatch_tool("eg_upsert_recipe", bad_recipe)
    assert res_rec["ok"] is False
    assert json.loads((data_dir / "recipes.json").read_text(encoding="utf-8")) == orig_recipes


def test_mcp_project_sandbox_drift_warning_auto_snapshot_and_partial_merge(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proj = tmp_path / "proj"
    (proj / "entities").mkdir(parents=True)
    (proj / "project.json").write_text(json.dumps({"id": "test_proj", "name": "Test"}), encoding="utf-8")
    player_path = proj / "entities" / "player.json"
    orig_player = {
        "key": "player",
        "name": "Hero",
        "max_hp": 20.0,
        "move_speed": 4.32,
        "art_prompt": "keep-me-intact",
    }
    player_path.write_text(json.dumps(orig_player, indent=2), encoding="utf-8")

    monkeypatch.setattr(mcp, "PROJECT_ROOT", proj)
    monkeypatch.setattr(mcp, "BASE_PACK", DATA_DIR)

    # Small tweak (+10%): allowed without drift warning or auto-snapshot, and preserves existing fields.
    small = mcp.dispatch_tool("eg_upsert_entity", {"key": "player", "max_hp": 22.0})
    assert small["ok"] is True
    assert "drift_warnings" not in small
    assert "auto_snapshot" not in small
    saved_small = json.loads(player_path.read_text(encoding="utf-8"))
    assert saved_small["max_hp"] == 22.0
    assert saved_small["art_prompt"] == "keep-me-intact"
    assert saved_small["move_speed"] == 4.32

    # Large drift (+500%): triggers drift_warnings AND auto-snapshot BEFORE write, enabling instant rollback.
    large = mcp.dispatch_tool("eg_upsert_entity", {"key": "player", "max_hp": 132.0})
    assert large["ok"] is True
    assert len(large.get("drift_warnings", [])) == 1
    assert large["drift_warnings"][0]["field"] == "max_hp"
    assert large["drift_warnings"][0]["before"] == 22.0
    assert large["drift_warnings"][0]["after"] == 132.0
    snap_id = large.get("auto_snapshot")
    assert snap_id, "expected automatic pre-drift snapshot"

    # Rollback via the auto-snapshot restores max_hp == 22.0.
    restored = mcp.dispatch_tool("project_restore_snapshot", {"id": snap_id})
    assert restored["ok"] is True
    assert json.loads(player_path.read_text(encoding="utf-8"))["max_hp"] == 22.0

    # Invalid project_upsert_block component must be blocked before writing.
    bad_blk = mcp.dispatch_tool(
        "project_upsert_block",
        {"key": "bad_chest", "data": {"name": "Bad Chest", "components": [{"type": "container", "slots": 0, "layout_id": "x"}]}},
    )
    assert bad_blk["ok"] is False
    assert not (proj / "blocks" / "bad_chest.json").exists()


def test_python_fallback_validator_rejects_out_of_range_entity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    proj = tmp_path / "proj"
    (proj / "entities").mkdir(parents=True)
    (proj / "project.json").write_text(json.dumps({"id": "bad_vals", "name": "Bad Vals"}), encoding="utf-8")
    (proj / "entities" / "broken_mob.json").write_text(
        json.dumps({"key": "broken_mob", "name": "Broken", "max_hp": -10.0, "move_speed": 2.0, "width": 0.6, "height": 1.6}),
        encoding="utf-8",
    )
    monkeypatch.setattr(mcp, "PROJECT_ROOT", proj)
    monkeypatch.setattr(mcp, "_voxel_schema_cli_cmd", lambda _subargs: None)

    res = mcp.dispatch_tool("project_validate", {})
    assert res["ok"] is False
    assert res["validator"] == "python_fallback"
    assert "max_hp" in res["error"]
