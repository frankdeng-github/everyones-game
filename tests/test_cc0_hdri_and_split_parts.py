"""Tests for Poly Haven CC0 HDRI search/import and External 3D Split-Parts Assembly & PBR Baking."""

from __future__ import annotations

import json
import shutil
import struct
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from unittest import mock

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "assets"))
sys.path.insert(0, str(ROOT / "tools" / "mcp"))

import cc0_asset_library
import entity_3d_pipeline
import everyones_game_mcp as mcp
import model_inspector


def _parse_glb_json(glb_path: Path) -> dict[str, Any]:
    raw = glb_path.read_bytes()
    assert raw[:4] == b"glTF"
    magic, version, total_len = struct.unpack_from("<III", raw, 0)
    assert magic == 0x46546C67
    assert version == 2
    assert total_len == len(raw)
    json_len, json_type = struct.unpack_from("<II", raw, 12)
    assert json_type == 0x4E4F534A
    return json.loads(raw[20 : 20 + json_len].decode("utf-8"))


def _make_part_glb(path: Path, part_name: str, size: list[float], color: str = "#8C583A") -> Path:
    """Build a small single-box .glb whose base rests on y=0 in its local scene space."""
    sy = float(size[1])
    bp = {
        "parts": [
            {
                "name": part_name,
                "pivot": [0.0, sy * 0.5, 0.0],
                "boxes": [
                    {
                        "center": [0.0, sy * 0.5, 0.0],
                        "size": size,
                        "color": color,
                    }
                ],
            }
        ]
    }
    entity_3d_pipeline.build_glb_pure_python(bp, path)
    return path


def test_polyhaven_hdri_search_mocked_and_offline_fallback() -> None:
    server_addr: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            if self.path == "/ph/assets?type=hdris":
                body = json.dumps(
                    {
                        "sunlit_meadow_sky": {
                            "name": "Sunlit Meadow Sky",
                            "categories": ["skies", "outdoor"],
                            "tags": ["sky", "meadow", "warm", "day"],
                            "authors": {"Greg Zaal": 1},
                        },
                        "starry_camp_night": {
                            "name": "Starry Camp Night",
                            "categories": ["night", "stars"],
                            "tags": ["night", "camp", "stars"],
                            "authors": {"Jarod Guest": 1},
                        },
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
            elif self.path in ("/ph/assets?type=models", "/ph/assets?type=textures"):
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(b"{}")
            else:
                self.send_response(404)
                self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    host, port = srv.server_address
    base = f"http://{host}:{port}"
    server_addr.append(base)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    try:
        res_hdri = cc0_asset_library.search_cc0_assets(
            "meadow", kind="hdri", source="polyhaven", polyhaven_base=f"{base}/ph"
        )
        assert res_hdri["ok"] is True
        assert res_hdri["count"] == 1
        item = res_hdri["items"][0]
        assert item["asset_id"] == "sunlit_meadow_sky"
        assert item["kind"] == "hdri"
        assert item["license"] == "CC0-1.0"
        assert "1k" in item["resolutions"]

        res_all = cc0_asset_library.search_cc0_assets(
            "starry", kind="all", source="polyhaven", polyhaven_base=f"{base}/ph"
        )
        assert res_all["ok"] is True
        assert any(it["asset_id"] == "starry_camp_night" and it["kind"] == "hdri" for it in res_all["items"])
    finally:
        srv.shutdown()

    # Built-in offline fallback when Poly Haven API is unreachable
    offline = cc0_asset_library.search_cc0_assets(
        "sunset", kind="hdri", source="polyhaven", polyhaven_base="http://127.0.0.1:1"
    )
    assert offline["ok"] is True
    assert offline["count"] >= 1
    assert offline["items"][0]["kind"] == "hdri"
    assert offline["items"][0]["offline_fallback"] is True
    assert any("offline HDRI metadata fallback" in w for w in offline["warnings"])

    # Direct callable mocking hook (zero sockets)
    hook_res = cc0_asset_library.search_cc0_assets(
        "cedar",
        kind="hdri",
        source="polyhaven",
        http_get_json=lambda _url: {
            "cedar_dusk_01": {
                "name": "Cedar Dusk 01",
                "categories": ["skies"],
                "tags": ["cedar", "dusk"],
                "authors": {"PolyHaven": 1},
            }
        },
    )
    assert hook_res["count"] == 1
    assert hook_res["items"][0]["asset_id"] == "cedar_dusk_01"


def test_polyhaven_hdri_import_manifest_attribution_and_visual_profile_patch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    hdr_1k_bytes = b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y 2 +X 2\n" + b"\x80\x80\x80\x80" * 4
    exr_2k_bytes = b"\x76\x2f\x31\x01FAKE_EXR_2K_PAYLOAD"
    server_addr: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            base = server_addr[0]
            if self.path == "/ph/files/sunflowers_puresky":
                body = json.dumps(
                    {
                        "hdri": {
                            "1k": {"hdr": {"url": f"{base}/dl/sunflowers_1k.hdr"}},
                            "2k": {"exr": {"url": f"{base}/dl/sunflowers_2k.exr"}},
                        }
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/dl/sunflowers_1k.hdr":
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.end_headers()
                self.wfile.write(hdr_1k_bytes)
            elif self.path == "/dl/sunflowers_2k.exr":
                self.send_response(200)
                self.send_header("Content-Type", "application/octet-stream")
                self.end_headers()
                self.wfile.write(exr_2k_bytes)
            else:
                self.send_response(404)
                self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    host, port = srv.server_address
    base = f"http://{host}:{port}"
    server_addr.append(base)
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    try:
        proj = tmp_path / "proj"
        (proj / "assets").mkdir(parents=True)
        # Seed pre-existing manifest entry to ensure importing HDRI preserves other sections.
        (proj / "assets" / "manifest.json").write_text(
            json.dumps({"textures": [{"name": "existing_tex", "path": "assets/textures/blocks/existing_tex.png"}], "sprites": []}),
            encoding="utf-8",
        )

        # 1k .hdr import
        res_1k = cc0_asset_library.import_cc0_asset(
            proj,
            source="polyhaven",
            asset_id="sunflowers_puresky",
            kind="hdri",
            hdri_slug="meadow_day_1k",
            hdri_resolution="1k",
            polyhaven_base=f"{base}/ph",
        )
        assert res_1k["ok"] is True
        assert res_1k["hdri_path"] == "assets/hdri/meadow_day_1k.hdr"
        assert res_1k["resolution"] == "1k"
        assert (proj / "assets" / "hdri" / "meadow_day_1k.hdr").read_bytes() == hdr_1k_bytes
        assert res_1k["visual_profile_patch"] == {
            "lighting": {
                "sky_mode": "hdri_panorama",
                "hdri_path": "assets/hdri/meadow_day_1k.hdr",
            }
        }

        # 2k .exr import
        res_2k = cc0_asset_library.import_cc0_asset(
            proj,
            source="polyhaven",
            asset_id="sunflowers_puresky",
            kind="hdri",
            hdri_slug="meadow_day_2k",
            hdri_resolution="2k",
            polyhaven_base=f"{base}/ph",
        )
        assert res_2k["ok"] is True
        assert res_2k["hdri_path"] == "assets/hdri/meadow_day_2k.exr"
        assert res_2k["resolution"] == "2k"
        assert (proj / "assets" / "hdri" / "meadow_day_2k.exr").read_bytes() == exr_2k_bytes

        manifest = json.loads((proj / "assets" / "manifest.json").read_text(encoding="utf-8"))
        assert any(t["name"] == "existing_tex" for t in manifest["textures"])
        hdri_by_name = {h["name"]: h for h in manifest["hdri"]}
        assert hdri_by_name["meadow_day_1k"]["license"] == "CC0-1.0"
        assert hdri_by_name["meadow_day_1k"]["resolution"] == "1k"
        assert hdri_by_name["meadow_day_2k"]["license"] == "CC0-1.0"
        assert hdri_by_name["meadow_day_2k"]["resolution"] == "2k"

        attr_text = (proj / "assets" / "CC0_ATTRIBUTION.md").read_text(encoding="utf-8")
        assert "| hdri | meadow_day_1k |" in attr_text
        assert "| hdri | meadow_day_2k |" in attr_text
        assert "CC0-1.0" in attr_text

        # Verify visual_profile_patch applies cleanly via project_upsert_visual_profile MCP tool
        orig_proj = mcp.PROJECT_ROOT
        orig_base = mcp.BASE_PACK
        mcp.configure_project(proj, ROOT / "data")
        try:
            up = mcp.dispatch_tool("project_upsert_visual_profile", {"patch": res_1k["visual_profile_patch"]})
            assert up["ok"] is True, up
            assert up["visual_profile"]["lighting"]["sky_mode"] == "hdri_panorama"
            assert up["visual_profile"]["lighting"]["hdri_path"] == "assets/hdri/meadow_day_1k.hdr"
        finally:
            mcp.PROJECT_ROOT = orig_proj
            mcp.BASE_PACK = orig_base
    finally:
        srv.shutdown()


def test_assemble_split_parts_pure_python_and_blender(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    (proj / "entities").mkdir(parents=True)
    (proj / "assets" / "parts").mkdir(parents=True)
    (proj / "entities" / "scout.json").write_text(
        json.dumps({"key": "scout", "name": "Scout", "model": "scout", "height": 1.6, "width": 0.7}),
        encoding="utf-8",
    )

    torso_glb = _make_part_glb(proj / "assets" / "parts" / "torso.glb", "Torso", [0.48, 1.0, 0.30], "#3C6E9C")
    head_glb = _make_part_glb(proj / "assets" / "parts" / "head.glb", "Head", [0.40, 0.40, 0.40], "#F0C49A")
    hat_glb = _make_part_glb(proj / "assets" / "parts" / "hat.glb", "Hat", [0.56, 0.20, 0.56], "#C85A32")

    parts_spec = [
        {"name": "Torso", "path": str(torso_glb), "offset": [0.0, 0.0, 0.0], "parent": "Root"},
        {"name": "Head", "path": str(head_glb), "offset": [0.0, 1.0, 0.0], "parent": "Torso"},
        {"name": "Hat", "path": str(hat_glb), "offset": [0.0, 0.4, 0.0], "rotation_deg": [0.0, 15.0, 0.0], "parent": "Head"},
    ]

    # 1. Pure-Python combiner fallback with derived PBR maps
    res_py = entity_3d_pipeline.assemble_split_parts(
        proj,
        parts_spec,
        entity_key="scout",
        target_height=1.6,
        bake_pbr=True,
        bake_size=64,
        activate=True,
        use_blender=False,
        inspect=True,
    )
    assert res_py["ok"] is True, res_py
    assert res_py["source"] == "split_parts_python"
    assert res_py["pbr_baked"] is True
    assert res_py["inspection"]["passed"] is True, res_py["inspection"]
    out_glb = proj / "assets" / "models" / "entities" / "scout.glb"
    assert out_glb.is_file()
    assert Path(res_py["sheet_path"]).is_file()

    gltf_py = _parse_glb_json(out_glb)
    nodes_by_name = {n["name"]: (idx, n) for idx, n in enumerate(gltf_py["nodes"])}
    assert {"Root", "Torso", "Head", "Hat"}.issubset(nodes_by_name.keys())
    torso_idx, torso_node = nodes_by_name["Torso"]
    head_idx, head_node = nodes_by_name["Head"]
    hat_idx, _ = nodes_by_name["Hat"]
    assert head_idx in torso_node.get("children", [])
    assert hat_idx in head_node.get("children", [])
    assert any("normalTexture" in m and "occlusionTexture" in m for m in gltf_py.get("materials", []))

    geom_py = model_inspector.load_glb_geometry(out_glb)
    assert set(geom_py["parts"]) == {"Torso", "Head", "Hat"}
    assert geom_py["bounds_min"][1] == pytest.approx(0.0, abs=0.02)
    assert geom_py["dimensions"][1] == pytest.approx(1.6, abs=0.05)

    manifest = json.loads((proj / "assets" / "manifest.json").read_text(encoding="utf-8"))
    scout_entry = next(m for m in manifest["models"] if m["name"] == "scout")
    assert scout_entry["pbr_baked"] is True
    assert set(scout_entry["parts"]) == {"Torso", "Head", "Hat"}

    # 2. Cycle detection must fail fast
    with pytest.raises(ValueError, match="Cycle detected"):
        entity_3d_pipeline.assemble_split_parts(
            proj,
            [
                {"name": "Torso", "path": str(torso_glb), "parent": "Head"},
                {"name": "Head", "path": str(head_glb), "parent": "Torso"},
            ],
            prop_slug="bad_cycle",
            use_blender=False,
        )

    # 3. Headless Blender path + Cycles AO/Normal PBR bake when Blender is installed
    if shutil.which("blender"):
        res_bl = entity_3d_pipeline.assemble_split_parts(
            proj,
            parts_spec,
            prop_slug="scout_blender_pbr",
            target_height=1.6,
            bake_pbr=True,
            bake_size=64,
            use_blender=True,
            inspect=True,
        )
        assert res_bl["ok"] is True, res_bl
        assert res_bl["source"] == "split_parts_blender"
        assert res_bl["pbr_baked"] is True
        assert res_bl["inspection"]["passed"] is True, res_bl["inspection"]
        bl_glb = proj / "assets" / "models" / "props" / "scout_blender_pbr.glb"
        assert bl_glb.is_file()
        gltf_bl = _parse_glb_json(bl_glb)
        bl_nodes = {n["name"]: (idx, n) for idx, n in enumerate(gltf_bl["nodes"])}
        assert {"Root", "Torso", "Head", "Hat"}.issubset(bl_nodes.keys())
        assert bl_nodes["Head"][0] in bl_nodes["Torso"][1].get("children", [])
        assert bl_nodes["Hat"][0] in bl_nodes["Head"][1].get("children", [])
        assert any("normalTexture" in m and "occlusionTexture" in m for m in gltf_bl.get("materials", []))
        geom_bl = model_inspector.load_glb_geometry(bl_glb)
        assert geom_bl["bounds_min"][1] == pytest.approx(0.0, abs=0.02)
        assert geom_bl["dimensions"][1] == pytest.approx(1.6, abs=0.05)


def test_mcp_entity_assemble_parts_and_project_sandbox_traversal(tmp_path: Path) -> None:
    proj = tmp_path / "proj"
    outside = tmp_path / "outside"
    (proj / "entities").mkdir(parents=True)
    (proj / "assets" / "parts").mkdir(parents=True)
    outside.mkdir(parents=True)

    (proj / "entities" / "ranger.json").write_text(
        json.dumps({"key": "ranger", "name": "Ranger", "model": "ranger", "height": 1.4, "width": 0.7}),
        encoding="utf-8",
    )
    _make_part_glb(proj / "assets" / "parts" / "torso.glb", "Torso", [0.46, 0.9, 0.28], "#2F6D80")
    _make_part_glb(proj / "assets" / "parts" / "head.glb", "Head", [0.40, 0.5, 0.40], "#F0C49A")
    outside_glb = _make_part_glb(outside / "secret.glb", "Secret", [0.5, 0.5, 0.5], "#FF0000")
    (proj / "assets" / "escape_link").symlink_to(outside)

    orig_proj = mcp.PROJECT_ROOT
    orig_base = mcp.BASE_PACK
    mcp.configure_project(proj, ROOT / "data")
    try:
        # Valid Project Mode assembly via JSON-RPC returning inline 4-view contact sheet image
        resp = mcp.handle_rpc_request(
            {
                "jsonrpc": "2.0",
                "id": 42,
                "method": "tools/call",
                "params": {
                    "name": "entity_assemble_parts",
                    "arguments": {
                        "entity_key": "ranger",
                        "parts": [
                            {"name": "Torso", "path": "assets/parts/torso.glb", "offset": [0.0, 0.0, 0.0]},
                            {"name": "Head", "path": "assets/parts/head.glb", "offset": [0.0, 0.9, 0.0], "parent": "Torso"},
                        ],
                        "target_height": 1.4,
                        "use_blender": False,
                        "include_image": True,
                    },
                },
            }
        )
        assert resp is not None
        assert resp["result"]["isError"] is False, resp
        content = resp["result"]["content"]
        assert len(content) == 2
        body = json.loads(content[0]["text"])
        assert body["ok"] is True
        assert body["inspection"]["passed"] is True
        assert set(body["parts"]) == {"Torso", "Head"}
        assert content[1]["type"] == "image"
        assert content[1]["mimeType"] == "image/png"
        assert (proj / "assets" / "models" / "entities" / "ranger.glb").is_file()

        # Path traversal rejections (../, absolute path, symlink escape)
        for bad_path in ("../outside/secret.glb", str(outside_glb), "assets/escape_link/secret.glb"):
            with pytest.raises(ValueError):
                mcp.dispatch_tool(
                    "entity_assemble_parts",
                    {
                        "entity_key": "ranger",
                        "parts": [{"name": "Torso", "path": bad_path}],
                        "use_blender": False,
                    },
                )
            rpc_err = mcp.handle_rpc_request(
                {
                    "jsonrpc": "2.0",
                    "id": 43,
                    "method": "tools/call",
                    "params": {
                        "name": "entity_assemble_parts",
                        "arguments": {
                            "entity_key": "ranger",
                            "parts": [{"name": "Torso", "path": bad_path}],
                            "use_blender": False,
                        },
                    },
                }
            )
            assert rpc_err is not None
            assert rpc_err["result"]["isError"] is True
    finally:
        mcp.PROJECT_ROOT = orig_proj
        mcp.BASE_PACK = orig_base


def test_mcp_cc0_hdri_dispatch_forwards_cli_flags() -> None:
    fake_proc = mock.Mock(returncode=0, stdout='{"ok": true, "kind": "hdri"}', stderr="")
    with mock.patch.object(subprocess, "run", return_value=fake_proc) as run_mock:
        res_s = mcp.dispatch_tool(
            "cc0_search_assets",
            {"query": "sunset", "kind": "hdri", "source": "polyhaven"},
        )
    assert res_s["ok"] is True
    cmd_s = run_mock.call_args[0][0]
    assert cmd_s[cmd_s.index("--kind") + 1] == "hdri"

    with mock.patch.object(subprocess, "run", return_value=fake_proc) as run_mock:
        res_i = mcp.dispatch_tool(
            "cc0_import_asset",
            {
                "source": "polyhaven",
                "asset_id": "kloppenheim_06_puresky",
                "kind": "hdri",
                "hdri_slug": "golden_sky",
                "hdri_resolution": "2k",
            },
        )
    assert res_i["ok"] is True
    cmd_i = run_mock.call_args[0][0]
    assert cmd_i[cmd_i.index("--kind") + 1] == "hdri"
    assert cmd_i[cmd_i.index("--hdri-slug") + 1] == "golden_sky"
    assert cmd_i[cmd_i.index("--hdri-resolution") + 1] == "2k"
