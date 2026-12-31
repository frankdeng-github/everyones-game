import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "tools" / "mcp"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import everyones_game_mcp as mcp
import install_mcp_config as installer


class TestEveryonesGameMcp(unittest.TestCase):
    def test_tools_list_has_all_31_tools(self) -> None:
        resp = mcp.handle_rpc_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        self.assertIsNotNone(resp)
        tools = resp["result"]["tools"]
        names = {t["name"] for t in tools}
        self.assertEqual(len(tools), 47)
        self.assertIn("eg_get_visual_profile", names)
        self.assertIn("eg_upsert_visual_profile", names)
        self.assertIn("audio_generate_bgm", names)
        self.assertIn("entity_get_3d_status", names)
        self.assertIn("entity_generate_3d_voxel", names)
        self.assertIn("entity_inspect_3d_model", names)
        self.assertIn("entity_upsert_blueprint_and_build", names)
        self.assertIn("entity_assemble_parts", names)
        self.assertIn("entity_list_animations", names)
        self.assertIn("entity_upsert_animation", names)
        self.assertIn("entity_delete_animation", names)
        self.assertIn("cc0_search_assets", names)
        self.assertIn("cc0_import_asset", names)
        expected = {
            "eg_get_catalog",
            "eg_upsert_block",
            "eg_upsert_item",
            "eg_upsert_recipe",
            "eg_upsert_entity",
            "eg_upsert_biome",
            "eg_upsert_map",
            "eg_upsert_structure",
            "eg_get_visual_profile",
            "eg_upsert_visual_profile",
            "eg_run_verify",
            "art_scan_gaps",
            "art_enqueue_create_art",
            "art_sync_create_art",
            "art_generate_via_gateway",
            "art_media_doctor",
            "art_generate_routed",
            "art_list_style_chipsets",
            "art_get_style_chipset",
            "art_apply_style_chipset",
            "art_get_prompt_spec",
            "art_upsert_prompt_spec",
            "art_compile_prompt",
            "entity_get_3d_status",
            "entity_generate_3d_voxel",
            "entity_inspect_3d_model",
            "entity_upsert_blueprint_and_build",
            "entity_project_voxel_skin",
            "entity_assemble_parts",
            "entity_list_animations",
            "entity_upsert_animation",
            "entity_delete_animation",
            "cc0_search_assets",
            "cc0_import_asset",
            "audio_get_status",
            "audio_scan_gaps",
            "audio_generate_sfx",
            "audio_generate_bgm",
            "godot_get_status",
            "godot_get_scene_tree",
            "godot_get_runtime_errors",
            "godot_add_node",
            "godot_update_node_properties",
            "godot_delete_node",
            "godot_save_scene",
            "godot_reimport_assets",
            "godot_capture_screenshot",
        }
        self.assertEqual(names, expected)

    def test_framing_roundtrip_content_length_and_newline(self) -> None:
        payload = {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {}}
        raw = json.dumps(payload).encode("utf-8")

        cl_stream = io.BytesIO(f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii") + raw)
        msg_cl, framing_cl = mcp._read_message(cl_stream)
        self.assertEqual(framing_cl, "content-length")
        self.assertEqual(msg_cl["id"], 2)

        nl_stream = io.BytesIO(raw + b"\n")
        msg_nl, framing_nl = mcp._read_message(nl_stream)
        self.assertEqual(framing_nl, "newline")
        self.assertEqual(msg_nl["id"], 2)

    def test_eg_get_catalog_reads_blocks(self) -> None:
        resp = mcp.handle_rpc_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "eg_get_catalog", "arguments": {"kind": "blocks"}},
            }
        )
        self.assertFalse(resp["result"]["isError"])
        body = json.loads(resp["result"]["content"][0]["text"])
        self.assertTrue(body["ok"])
        self.assertEqual(body["kind"], "blocks")

    def test_godot_status_headless_fallback(self) -> None:
        res = mcp.dispatch_tool("godot_get_status", {})
        self.assertTrue(res["ok"])

    def test_art_scan_gaps_invokes_scan_subcommand(self) -> None:
        res = mcp.dispatch_tool("art_scan_gaps", {})
        self.assertTrue(res["ok"], msg=res)
        self.assertIsInstance(res.get("result", {}).get("items"), list)

    def test_eg_upsert_uses_key_field_and_block_id(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_data = Path(tmp)
            (tmp_data / "items.json").write_text("[]", encoding="utf-8")
            (tmp_data / "blocks.json").write_text(
                '[{"id":0,"key":"air","name":"Air"}]', encoding="utf-8"
            )
            orig_data_dir = mcp.DATA_DIR
            mcp.DATA_DIR = tmp_data
            try:
                ins = mcp.dispatch_tool("eg_upsert_item", {"key": "glow_orb", "name": "Glow Orb"})
                self.assertTrue(ins["ok"])
                self.assertEqual(ins["action"], "inserted")

                upd = mcp.dispatch_tool("eg_upsert_item", {"id": "glow_orb", "name": "Glow Orb v2"})
                self.assertTrue(upd["ok"])
                self.assertEqual(upd["action"], "updated")

                items = json.loads((tmp_data / "items.json").read_text(encoding="utf-8"))
                self.assertEqual(len(items), 1)
                self.assertEqual(items[0]["key"], "glow_orb")
                self.assertEqual(items[0]["name"], "Glow Orb v2")

                blk = mcp.dispatch_tool("eg_upsert_block", {"key": "lantern", "name": "Lantern"})
                self.assertTrue(blk["ok"])
                blocks = json.loads((tmp_data / "blocks.json").read_text(encoding="utf-8"))
                self.assertEqual(blocks[1]["id"], 1)
                self.assertEqual(blocks[1]["key"], "lantern")
            finally:
                mcp.DATA_DIR = orig_data_dir

    def test_godot_headless_fallback_routing(self) -> None:
        calls: list[tuple[str, dict]] = []
        orig_tcp = mcp._godot_tcp_request
        orig_op = mcp._godot_headless_op
        orig_reimport = mcp._godot_headless_reimport
        mcp._godot_tcp_request = lambda op, args=None: None
        mcp._godot_headless_op = lambda op, args=None: calls.append((op, dict(args or {}))) or {"ok": True, "mode": "headless", "op": op}
        mcp._godot_headless_reimport = lambda: calls.append(("reimport", {})) or {"ok": True, "mode": "headless"}
        try:
            for tool_name, tool_args, expected_op in [
                ("godot_get_scene_tree", {"scene_path": "res://scenes/OurWorld.tscn"}, "scene_tree"),
                ("godot_add_node", {"node_type": "Node3D", "node_name": "Marker"}, "add_node"),
                ("godot_update_node_properties", {"node_path": "Marker", "properties": {"visible": False}}, "update_node"),
                ("godot_delete_node", {"node_path": "Marker"}, "delete_node"),
                ("godot_save_scene", {}, "save_scene"),
                ("godot_get_runtime_errors", {}, "errors"),
                ("godot_reimport_assets", {}, "reimport"),
            ]:
                res = mcp.dispatch_tool(tool_name, tool_args)
                self.assertTrue(res["ok"], msg=res)
                self.assertEqual(calls[-1][0], expected_op)
        finally:
            mcp._godot_tcp_request = orig_tcp
            mcp._godot_headless_op = orig_op
            mcp._godot_headless_reimport = orig_reimport


class TestInstallMcpConfig(unittest.TestCase):
    def test_default_antigravity_config_uses_global_config_dir(self) -> None:
        src = (REPO_ROOT / "scripts" / "install_mcp_config.py").read_text(encoding="utf-8")
        self.assertIn('Path.home() / ".gemini" / "config" / "mcp_config.json"', src)

    def test_dry_run_and_idempotent_backup(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            ag_path = tmp_dir / "mcp_config.json"
            codex_path = tmp_dir / "config.toml"
            ag_path.write_text('{"mcpServers": {"other": {"command": "echo"}}}\n', encoding="utf-8")
            codex_path.write_text('[mcp_servers.other]\ncommand = "echo"\n', encoding="utf-8")

            rc = installer.main(
                ["--dry-run", "--antigravity-config", str(ag_path), "--codex-config", str(codex_path)]
            )
            self.assertEqual(rc, 0)
            self.assertFalse(ag_path.with_suffix(".json.bak").exists())

            rc = installer.main(["--antigravity-config", str(ag_path), "--codex-config", str(codex_path)])
            self.assertEqual(rc, 0)
            self.assertTrue(ag_path.with_suffix(".json.bak").exists())
            self.assertTrue(codex_path.with_suffix(".toml.bak").exists())

            ag_data = json.loads(ag_path.read_text(encoding="utf-8"))
            self.assertIn("other", ag_data["mcpServers"])
            self.assertIn("everyones-game", ag_data["mcpServers"])

            toml_text = codex_path.read_text(encoding="utf-8")
            self.assertEqual(toml_text.count("[mcp_servers.everyones-game]"), 1)


if __name__ == "__main__":
    unittest.main()


def test_upsert_named_file_rejects_path_traversal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(mcp, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(mcp, "DATA_DIR", tmp_path / "data")
    res = mcp.dispatch_tool("eg_upsert_map", {"key": "../escape", "data": {"name": "bad"}})
    assert res["ok"] is False
    assert not (tmp_path / "escape.json").exists()

    ok_res = mcp.dispatch_tool("eg_upsert_map", {"id": "starter_town", "data": {"id": "starter_town", "name": "Town"}})
    assert ok_res["ok"] is True
    saved = json.loads((tmp_path / "data" / "maps" / "starter_town.json").read_text(encoding="utf-8"))
    assert saved["key"] == "starter_town"
    assert "id" not in saved


def test_upsert_catalog_entry_rust_key_schema(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    (data_dir / "items.json").write_text("[]\n", encoding="utf-8")
    (data_dir / "blocks.json").write_text('[{"id": 1, "key": "dirt"}]\n', encoding="utf-8")
    monkeypatch.setattr(mcp, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(mcp, "DATA_DIR", data_dir)

    mcp.dispatch_tool("eg_upsert_item", {"id": "ruby", "name": "Ruby"})
    items = json.loads((data_dir / "items.json").read_text(encoding="utf-8"))
    assert items[0]["key"] == "ruby"
    assert "id" not in items[0]

    mcp.dispatch_tool("eg_upsert_block", {"id": "ruby_block", "name": "Ruby Block"})
    blocks = json.loads((data_dir / "blocks.json").read_text(encoding="utf-8"))
    assert blocks[1]["key"] == "ruby_block"
    assert isinstance(blocks[1]["id"], int) and blocks[1]["id"] == 2


def test_read_message_case_insensitive_headers() -> None:
    import io

    body = b'{"jsonrpc":"2.0","id":1,"method":"ping"}'
    raw = b"Content-Type: application/json\r\ncontent-length: " + str(len(body)).encode() + b"\r\n\r\n" + body
    msg, framing = mcp._read_message(io.BytesIO(raw))
    assert framing == "content-length"
    assert msg == {"jsonrpc": "2.0", "id": 1, "method": "ping"}


def test_art_media_doctor_and_routed_dry_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    names = {spec["name"] for spec in mcp.TOOL_SPECS}
    assert "art_media_doctor" in names
    assert "art_generate_routed" in names

    proj = tmp_path / "proj"
    (proj / "blocks").mkdir(parents=True)
    (proj / "blocks" / "stone.json").write_text(
        json.dumps({"key": "stone", "name": "Stone", "textures": {"top": "stone_top"}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(mcp, "PROJECT_ROOT", proj)
    for k in ("EG_CREATE_ART_URL", "CREATE_ART_URL", "GEMINI_API_KEY", "OPENAI_API_KEY", "EG_CODEX_BIN", "EG_AGY_BIN"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-" + "0" * 16)
    monkeypatch.setenv("EG_CREATE_ART_URL", "http://127.0.0.1:1")

    doc = mcp.dispatch_tool("art_media_doctor", {"create_art_url": "http://127.0.0.1:1"})
    assert doc["ok"], doc
    assert "routes" in doc["result"]

    dry = mcp.dispatch_tool(
        "art_generate_routed",
        {"asset_id": "stone_top", "route": "auto"},
    )
    assert dry["returncode"] == 2
    assert dry["result"]["dry_run"] is True


def test_entity_project_voxel_skin_schema() -> None:
    specs = {spec["name"]: spec for spec in mcp.TOOL_SPECS}
    assert "entity_project_voxel_skin" in specs
    props = specs["entity_project_voxel_skin"]["inputSchema"]["properties"]
    for key in ("entity_key", "texels_per_meter", "route", "painted_sheet_path", "execute", "activate", "use_blender", "include_image"):
        assert key in props


def test_cc0_import_asset_schema_and_preserve_rig_dispatch(monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess
    from unittest import mock

    specs = {spec["name"]: spec for spec in mcp.TOOL_SPECS}
    props = specs["cc0_import_asset"]["inputSchema"]["properties"]
    assert "preserve_rig" in props
    assert props["preserve_rig"]["enum"] == ["auto", "always", "never"]
    assert props["preserve_rig"]["default"] == "auto"

    fake_proc = mock.Mock(returncode=0, stdout='{"ok": true}', stderr="")
    with mock.patch.object(subprocess, "run", return_value=fake_proc) as run_mock:
        res = mcp.dispatch_tool(
            "cc0_import_asset",
            {"source": "local_catalog", "asset_id": "local_hero", "entity_key": "hero", "preserve_rig": "always"},
        )
    assert res["ok"] is True
    cmd = run_mock.call_args[0][0]
    assert "--preserve-rig" in cmd
    assert cmd[cmd.index("--preserve-rig") + 1] == "always"


def test_cc0_search_assets_schema_and_rigged_dispatch() -> None:
    import subprocess
    from unittest import mock

    specs = {spec["name"]: spec for spec in mcp.TOOL_SPECS}
    props = specs["cc0_search_assets"]["inputSchema"]["properties"]
    assert "asset_type" in props
    assert "rigged_only" in props
    assert "rigged_catalog" in props["source"]["enum"]

    fake_proc = mock.Mock(returncode=0, stdout='{"ok": true, "items": []}', stderr="")
    with mock.patch.object(subprocess, "run", return_value=fake_proc) as run_mock:
        res = mcp.dispatch_tool(
            "cc0_search_assets",
            {"query": "hero", "source": "rigged_catalog", "asset_type": "character", "rigged_only": True},
        )
    assert res["ok"] is True
    cmd = run_mock.call_args[0][0]
    assert "--asset-type" in cmd
    assert cmd[cmd.index("--asset-type") + 1] == "character"
    assert "--rigged-only" in cmd


def test_cc0_import_asset_schema_includes_rigged_sources() -> None:
    specs = {spec["name"]: spec for spec in mcp.TOOL_SPECS}
    src_enum = specs["cc0_import_asset"]["inputSchema"]["properties"]["source"]["enum"]
    assert "rigged_catalog" in src_enum
    assert "quaternius" in src_enum
    imp_props = specs["cc0_import_asset"]["inputSchema"]["properties"]
    assert "hdri" in imp_props["kind"]["enum"]
    assert "hdri_slug" in imp_props
    assert "hdri_resolution" in imp_props
    search_props = specs["cc0_search_assets"]["inputSchema"]["properties"]
    assert "hdri" in search_props["kind"]["enum"]
    assert "entity_assemble_parts" in specs
    asm_props = specs["entity_assemble_parts"]["inputSchema"]["properties"]
    for k in ("parts", "entity_key", "prop_slug", "bake_pbr", "target_height", "target_tris"):
        assert k in asm_props
