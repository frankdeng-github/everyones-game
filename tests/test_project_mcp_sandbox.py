import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "tools" / "mcp"))

import everyones_game_mcp as mcp


class TestProjectMcpSandbox(unittest.TestCase):
    def setUp(self) -> None:
        self._orig_project = mcp.PROJECT_ROOT
        self._orig_base = mcp.BASE_PACK

    def tearDown(self) -> None:
        mcp.PROJECT_ROOT = self._orig_project
        mcp.BASE_PACK = self._orig_base

    def test_project_isolation_and_tools_list(self) -> None:
        mcp.configure_project(None)
        resp_legacy = mcp.handle_rpc_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        self.assertEqual(len(resp_legacy["result"]["tools"]), 47)

        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            proj.mkdir()
            (proj / "items.json").write_text("[]", encoding="utf-8")
            mcp.configure_project(proj)

            resp_proj = mcp.handle_rpc_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
            names = {t["name"] for t in resp_proj["result"]["tools"]}
            self.assertIn("project_get_manifest", names)
            self.assertIn("project_get_visual_profile", names)
            self.assertIn("project_upsert_visual_profile", names)
            self.assertIn("audio_generate_bgm", names)
            self.assertIn("entity_list_animations", names)
            self.assertIn("entity_upsert_animation", names)
            self.assertIn("entity_delete_animation", names)
            self.assertIn("entity_assemble_parts", names)
            self.assertIn("project_validate", names)
            self.assertIn("godot_reload_project", names)
            self.assertIn("workspace_list_cards", names)
            self.assertIn("workspace_get_card", names)
            self.assertIn("workspace_upsert_card", names)
            self.assertIn("workspace_verify_delivery", names)
            self.assertGreater(len(names), 31)

            for engine_tool in (
                "godot_add_node",
                "godot_update_node_properties",
                "godot_delete_node",
                "godot_save_scene",
                "godot_reimport_assets",
                "eg_run_verify",
            ):
                self.assertNotIn(engine_tool, names)
                blocked = mcp.dispatch_tool(engine_tool, {})
                self.assertFalse(blocked["ok"])
                self.assertIn("disabled in project sandbox mode", blocked["error"])

            res = mcp.dispatch_tool("eg_upsert_item", {"key": "sandbox_gem", "name": "Sandbox Gem"})
            self.assertTrue(res["ok"], msg=res)
            gem_file = proj / "items" / "sandbox_gem.json"
            self.assertTrue(gem_file.is_file())
            gem_data = json.loads(gem_file.read_text(encoding="utf-8"))
            self.assertEqual(gem_data["key"], "sandbox_gem")
            self.assertEqual(gem_data["name"], "Sandbox Gem")

    def test_project_catalog_merges_base_pack_and_sample_project(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            sample_proj = Path(tmp) / "sample_project"
            (sample_proj / "blocks").mkdir(parents=True)
            (sample_proj / "project.json").write_text(
                json.dumps({"name": "sample_project", "extends_base_pack": True}),
                encoding="utf-8",
            )
            (sample_proj / "blocks" / "smelter.json").write_text(
                json.dumps({"key": "smelter", "name": "Smelter"}),
                encoding="utf-8",
            )
            mcp.configure_project(sample_proj)
            res = mcp.dispatch_tool("eg_get_catalog", {"kind": "blocks"})
            self.assertTrue(res["ok"], msg=res)
            blocks = res["data"]
            keys = {b.get("key") for b in blocks if isinstance(b, dict)}
            self.assertIn("smelter", keys)
            base_blocks = json.loads((REPO_ROOT / "data" / "blocks.json").read_text(encoding="utf-8"))
            base_keys = {b.get("key") for b in base_blocks if isinstance(b, dict)}
            self.assertTrue(base_keys.issubset(keys))

    def test_path_traversal_and_symlink_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            outside = Path(tmp) / "outside"
            proj.mkdir()
            outside.mkdir()
            (outside / "secret.txt").write_text("secret", encoding="utf-8")
            (proj / "escape_link").symlink_to(outside)

            with self.assertRaises(ValueError):
                mcp._resolve_in_project(proj, "../outside/secret.txt")
            with self.assertRaises(ValueError):
                mcp._resolve_in_project(proj, str(outside / "secret.txt"))
            with self.assertRaises(ValueError):
                mcp._resolve_in_project(proj, "escape_link/secret.txt")

            ok_path = mcp._resolve_in_project(proj, "blocks/stone.json")
            self.assertEqual(ok_path, proj.resolve() / "blocks" / "stone.json")

    def test_project_upserts_and_rhai_script(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            proj.mkdir()
            mcp.configure_project(proj)

            b = mcp.dispatch_tool("project_upsert_block", {"key": "glow_stone", "data": {"name": "Glow Stone"}})
            self.assertTrue(b["ok"], msg=b)
            self.assertTrue((proj / "blocks" / "glow_stone.json").exists())

            c = mcp.dispatch_tool("project_upsert_container", {"id": "chest_small", "data": {"slots": 9}})
            self.assertTrue(c["ok"], msg=c)
            self.assertTrue((proj / "containers" / "chest_small.json").exists())

            g = mcp.dispatch_tool("project_upsert_trigger_graph", {"key": "door_open", "data": {"nodes": []}})
            self.assertTrue(g["ok"], msg=g)
            self.assertTrue((proj / "graphs" / "door_open.json").exists())

            s = mcp.dispatch_tool("project_write_rhai_script", {"name": "on_use", "content": "let x = 1;\n"})
            self.assertTrue(s["ok"], msg=s)
            self.assertEqual((proj / "scripts" / "on_use.rhai").read_text(encoding="utf-8"), "let x = 1;\n")

            bad_audio = mcp.dispatch_tool("audio_generate_sfx", {"asset_id": "../bad", "provider": "procedural"})
            self.assertFalse(bad_audio["ok"])

            ok_audio = mcp.dispatch_tool(
                "audio_generate_sfx",
                {"asset_id": "test_beep", "provider": "procedural", "duration": 0.15, "format": "wav"},
            )
            self.assertTrue(ok_audio["ok"], msg=ok_audio)
            self.assertTrue((proj / "assets" / "audio" / "test_beep.wav").is_file())
            self.assertTrue((proj / "assets" / "manifest.json").is_file())

    def test_project_validate_sample_project(self) -> None:
        sample = REPO_ROOT / "sample_project"
        mcp.configure_project(sample, REPO_ROOT / "data")
        manifest = mcp.dispatch_tool("project_get_manifest", {})
        self.assertTrue(manifest["ok"], msg=manifest)
        res = mcp.dispatch_tool("project_validate", {})
        self.assertTrue(res["ok"], msg=res)
        self.assertIn("OK:", res["stdout"])

    def test_project_validate_python_fallback_without_cargo(self) -> None:
        sample = REPO_ROOT / "sample_project"
        mcp.configure_project(sample, REPO_ROOT / "data")
        orig_cmd = mcp._voxel_schema_cli_cmd
        mcp._voxel_schema_cli_cmd = lambda _subargs: None
        try:
            res = mcp.dispatch_tool("project_validate", {})
            self.assertTrue(res["ok"], msg=res)
            self.assertEqual(res.get("validator"), "python_fallback")
            self.assertIn("OK:", res["stdout"])

            with tempfile.TemporaryDirectory() as tmp:
                broken = Path(tmp) / "broken_proj"
                (broken / "blocks").mkdir(parents=True)
                (broken / "project.json").write_text('{"id": "broken", "name": "Broken"}', encoding="utf-8")
                (broken / "blocks" / "broken.json").write_text("{not valid json", encoding="utf-8")
                mcp.configure_project(broken, REPO_ROOT / "data")
                bad = mcp.dispatch_tool("project_validate", {})
                self.assertFalse(bad["ok"], msg=bad)
                self.assertEqual(bad.get("validator"), "python_fallback")
        finally:
            mcp._voxel_schema_cli_cmd = orig_cmd

    def test_snapshot_and_byte_exact_restore(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            shutil.copytree(
                REPO_ROOT / "sample_project",
                proj,
                ignore=shutil.ignore_patterns(".studio", ".forge"),
            )
            mcp.configure_project(proj)

            target_script = proj / "scripts" / "test_snap.rhai"
            original_bytes = b"fn hello() { 42 }\n"
            target_script.write_bytes(original_bytes)

            created = mcp.dispatch_tool("project_create_snapshot", {"id": "snap_1", "label": "before edit"})
            self.assertTrue(created["ok"], msg=created)

            listed = mcp.dispatch_tool("project_list_snapshots", {})
            self.assertTrue(listed["ok"], msg=listed)
            self.assertEqual([s["id"] for s in listed["snapshots"]], ["snap_1"])

            target_script.write_bytes(b"corrupted\n")
            (proj / "extra_file.txt").write_text("remove me", encoding="utf-8")

            restored = mcp.dispatch_tool("project_restore_snapshot", {"id": "snap_1"})
            self.assertTrue(restored["ok"], msg=restored)
            self.assertEqual(target_script.read_bytes(), original_bytes)
            self.assertFalse((proj / "extra_file.txt").exists())

    def test_project_export_validation_and_subprocess(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            proj.mkdir()
            mcp.configure_project(proj)

            bad = mcp.dispatch_tool("project_export", {"out_dir": "relative/path"})
            self.assertFalse(bad["ok"])

            bad_mode = mcp.dispatch_tool("project_export", {"out_dir": str(Path(tmp) / "dist"), "mode": "invalid"})
            self.assertFalse(bad_mode["ok"])

            out_dir = str(Path(tmp) / "dist")
            fake_proc = mock.Mock(returncode=0, stdout='{"ok": true}', stderr="")
            with mock.patch.object(mcp.subprocess, "run", return_value=fake_proc) as run_mock:
                res = mcp.dispatch_tool(
                    "project_export",
                    {"out_dir": out_dir, "mode": "pck", "platform": "linux-x86_64", "smoke_test": True},
                )
            self.assertTrue(res["ok"], msg=res)
            cmd = run_mock.call_args[0][0]
            self.assertIn(str(REPO_ROOT / "scripts" / "export_project.py"), cmd)
            self.assertIn("--smoke-test", cmd)
            self.assertIn(out_dir, cmd)

    def test_mcp_blueprint_build_and_inspect_returns_image_content(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            (proj / "entities").mkdir(parents=True)
            (proj / "entities" / "slime_king.json").write_text(
                json.dumps({"key": "slime_king", "name": "Slime King", "model": "slime_king", "height": 1.0, "width": 0.9}),
                encoding="utf-8",
            )
            mcp.configure_project(proj)
            bp = {
                "archetype": "slime_cube",
                "height": 1.0,
                "parts": [{"name": "Torso", "pivot": [0.0, 0.5, 0.0], "boxes": [{"center": [0.0, 0.5, 0.0], "size": [0.8, 0.9, 0.8], "color": "#55CC66"}]}],
            }
            resp = mcp.handle_rpc_request({
                "jsonrpc": "2.0",
                "id": 99,
                "method": "tools/call",
                "params": {
                    "name": "entity_upsert_blueprint_and_build",
                    "arguments": {"entity_key": "slime_king", "blueprint": bp, "use_blender": False, "include_image": True},
                },
            })
            self.assertFalse(resp["result"]["isError"])
            content = resp["result"]["content"]
            self.assertEqual(len(content), 2)
            self.assertEqual(content[0]["type"], "text")
            body = json.loads(content[0]["text"])
            self.assertTrue(body["ok"])
            self.assertTrue(body["inspection"]["passed"])
            self.assertEqual(content[1]["type"], "image")
            self.assertEqual(content[1]["mimeType"], "image/png")
            self.assertTrue(len(content[1]["data"]) > 100)

    def test_art_media_doctor_respects_project_root(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            proj.mkdir()
            orig_proj = mcp.PROJECT_ROOT
            mcp.PROJECT_ROOT = proj
            try:
                doc = mcp.dispatch_tool("art_media_doctor", {"create_art_url": "http://127.0.0.1:1"})
                self.assertTrue(doc["ok"], msg=doc)
                self.assertIn("routes", doc["result"])
            finally:
                mcp.PROJECT_ROOT = orig_proj

    def test_entity_project_voxel_skin_sandbox_dry_run_and_traversal(self) -> None:
        import shutil

        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            (proj / "data").mkdir(parents=True)
            (proj / "assets" / "models" / "entities").mkdir(parents=True)
            repo_root = Path(__file__).resolve().parents[1]
            shutil.copy2(repo_root / "data" / "entities.json", proj / "data" / "entities.json")
            ent_file = proj / "data" / "entities.json"
            ent_data = json.loads(ent_file.read_text(encoding="utf-8"))
            if not any(e.get("key") == "hero" for e in ent_data):
                ent_data.append({"key": "hero", "name": "Hero", "category": "character", "height": 1.8})
                ent_file.write_text(json.dumps(ent_data, indent=2) + "\n", encoding="utf-8")
            shutil.copy2(
                repo_root / "assets" / "models" / "entities" / "hero.blueprint.json",
                proj / "assets" / "models" / "entities" / "hero.blueprint.json",
            )
            orig_proj = mcp.PROJECT_ROOT
            mcp.PROJECT_ROOT = proj
            try:
                dry = mcp.dispatch_tool(
                    "entity_project_voxel_skin",
                    {"entity_key": "hero", "execute": False, "include_image": True},
                )
                self.assertTrue(dry.get("dry_run"), msg=dry)
                self.assertEqual(dry["exit_code"], 2)
                self.assertTrue(Path(dry["whitebox_path"]).is_file())
                self.assertEqual(dry.get("_mcp_image_path"), dry["whitebox_path"])

                # Path traversal must be rejected
                with self.assertRaises(ValueError):
                    mcp.dispatch_tool(
                        "entity_project_voxel_skin",
                        {"entity_key": "hero", "painted_sheet_path": "../../etc/passwd"},
                    )
            finally:
                mcp.PROJECT_ROOT = orig_proj

    def test_cc0_import_asset_forwards_preserve_rig_in_project_sandbox(self) -> None:
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "proj"
            proj.mkdir()
            orig_proj = mcp.PROJECT_ROOT
            mcp.configure_project(proj)
            try:
                fake_proc = mock.Mock(returncode=0, stdout='{"ok": true}', stderr="")
                with mock.patch.object(mcp.subprocess, "run", return_value=fake_proc) as run_mock:
                    res = mcp.dispatch_tool(
                        "cc0_import_asset",
                        {"source": "local_catalog", "asset_id": "local_hero", "entity_key": "hero", "preserve_rig": "never"},
                    )
                self.assertTrue(res["ok"], msg=res)
                cmd = run_mock.call_args[0][0]
                self.assertIn("--project", cmd)
                self.assertIn(str(proj.resolve()), cmd)
                self.assertIn("--preserve-rig", cmd)
                self.assertEqual(cmd[cmd.index("--preserve-rig") + 1], "never")
            finally:
                mcp.PROJECT_ROOT = orig_proj


if __name__ == "__main__":
    unittest.main()
