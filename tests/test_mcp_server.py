import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "tools" / "mcp"))
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import everyones_game_mcp as mcp  # noqa: E402
import install_mcp_config as installer  # noqa: E402


class TestEveryonesGameMcp(unittest.TestCase):
    def test_tools_list_has_all_22_tools(self) -> None:
        resp = mcp.handle_rpc_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        self.assertIsNotNone(resp)
        tools = resp["result"]["tools"]
        names = {t["name"] for t in tools}
        self.assertEqual(len(tools), 22)
        expected = {
            "eg_get_catalog",
            "eg_upsert_block",
            "eg_upsert_item",
            "eg_upsert_recipe",
            "eg_upsert_entity",
            "eg_upsert_biome",
            "eg_upsert_map",
            "eg_upsert_structure",
            "eg_run_verify",
            "art_scan_gaps",
            "art_enqueue_create_art",
            "art_sync_create_art",
            "art_generate_via_gateway",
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


class TestInstallMcpConfig(unittest.TestCase):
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
