"""Offline tests for tools/assets/cc0_asset_library.py."""

from __future__ import annotations

import io
import json
import shutil
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "assets"))

import cc0_asset_library
import entity_3d_pipeline


def _make_sample_glb(path: Path) -> bytes:
    bp = {
        "parts": [
            {
                "name": "Crate",
                "pivot": [0.0, 0.5, 0.0],
                "boxes": [{"center": [0.0, 0.5, 0.0], "size": [0.8, 1.0, 0.8], "color": "#9C6644"}],
            }
        ]
    }
    entity_3d_pipeline.build_glb_pure_python(bp, path)
    return path.read_bytes()


def _make_zip_bytes(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def test_kenney_and_local_catalog_search_offline(tmp_path: Path) -> None:
    res_k = cc0_asset_library.search_cc0_assets("nature", kind="model", source="kenney")
    assert res_k["ok"] is True
    assert any(i["asset_id"] == "kenney_nature_kit" for i in res_k["items"])

    local_dir = tmp_path / "local_cc0"
    local_dir.mkdir()
    _make_sample_glb(local_dir / "oak_barrel.glb")
    res_l = cc0_asset_library.search_cc0_assets("barrel", kind="model", source="local_catalog", local_catalog_dir=local_dir)
    assert res_l["ok"] is True
    assert len(res_l["items"]) == 1
    assert res_l["items"][0]["asset_id"] == "oak_barrel.glb"


def test_mocked_polyhaven_and_ambientcg_import_sandboxed(tmp_path: Path) -> None:
    glb_bytes = _make_sample_glb(tmp_path / "ph_crate.glb")
    tex_img = Image.new("RGBA", (32, 32), (120, 90, 60, 255))
    tex_buf = io.BytesIO()
    tex_img.save(tex_buf, format="PNG")
    acg_zip = _make_zip_bytes({"Wood01_1K_Color.png": tex_buf.getvalue()})

    server_addr: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            base = server_addr[0]
            if self.path == "/ph/assets?type=models":
                body = json.dumps({"wooden_crate_01": {"name": "Wooden Crate 01", "categories": ["props"], "tags": ["crate", "wood"], "authors": {"PolyHaven": 1}}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/ph/files/wooden_crate_01":
                body = json.dumps({"gltf": {"1k": {"gltf": {"url": f"{base}/dl/crate.glb"}}}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/dl/crate.glb":
                self.send_response(200)
                self.send_header("Content-Type", "model/gltf-binary")
                self.end_headers()
                self.wfile.write(glb_bytes)
            elif self.path.startswith("/acg/full_json"):
                if "id=Wood01" in self.path:
                    body = json.dumps({
                        "foundAssets": [{
                            "assetId": "Wood01",
                            "downloadFolders": {"default": {"downloadFiletypeCategories": {"ZIP": {"downloads": [{"attribute": "1K-PNG", "downloadLink": f"{base}/dl/wood01.zip"}]}}}},
                        }]
                    }).encode()
                else:
                    body = json.dumps({"foundAssets": [{"assetId": "Wood01", "category": "Wood", "tags": ["wood"]}]}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/dl/wood01.zip":
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.end_headers()
                self.wfile.write(acg_zip)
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

        sr = cc0_asset_library.search_cc0_assets("crate", kind="model", source="polyhaven", polyhaven_base=f"{base}/ph")
        assert sr["count"] == 1
        assert sr["items"][0]["asset_id"] == "wooden_crate_01"

        imp_m = cc0_asset_library.import_cc0_asset(
            proj,
            source="polyhaven",
            asset_id="wooden_crate_01",
            kind="model",
            prop_slug="cc0_crate",
            target_height=1.0,
            polyhaven_base=f"{base}/ph",
        )
        assert imp_m["ok"] is True
        assert (proj / "assets" / "models" / "props" / "cc0_crate.glb").is_file()
        assert (proj / "assets" / "models" / "props" / "cc0_crate.sheet.png").is_file()
        assert (proj / "assets" / "CC0_ATTRIBUTION.md").is_file()

        imp_t = cc0_asset_library.import_cc0_asset(
            proj,
            source="ambientcg",
            asset_id="Wood01",
            kind="texture",
            texture_slug="cc0_wood",
            texture_size=16,
            ambientcg_base=f"{base}/acg",
        )
        assert imp_t["ok"] is True
        tex_out = proj / "assets" / "textures" / "blocks" / "cc0_wood.png"
        assert tex_out.is_file()
        with Image.open(tex_out) as im:
            assert im.size == (16, 16)

        manifest = json.loads((proj / "assets" / "manifest.json").read_text(encoding="utf-8"))
        assert any(m["name"] == "cc0_crate" and m["license"] == "CC0-1.0" for m in manifest["models"])
        assert any(t["name"] == "cc0_wood" and t["license"] == "CC0-1.0" for t in manifest["textures"])
        attr_text = (proj / "assets" / "CC0_ATTRIBUTION.md").read_text(encoding="utf-8")
        assert "cc0_crate" in attr_text and "cc0_wood" in attr_text
    finally:
        srv.shutdown()


def test_zip_slip_rejected(tmp_path: Path) -> None:
    bad_zip = _make_zip_bytes({"../../evil.txt": b"pwn"})
    with pytest.raises(ValueError, match="Unsafe zip member"):
        cc0_asset_library._safe_extract_zip(bad_zip, tmp_path / "dest")


def test_cc0_rigged_catalog_matches_phase_c_contracts() -> None:
    from tools.assets.phase_c_contracts import CC0_RIGGED_PACK_IDS

    ids = [entry["asset_id"] for entry in cc0_asset_library.CC0_RIGGED_CATALOG]
    for pack_id in CC0_RIGGED_PACK_IDS:
        assert pack_id in ids
    for entry in cc0_asset_library.CC0_RIGGED_CATALOG:
        assert entry["license"] == "CC0-1.0"
        assert entry["rigged"] is True
        assert entry["asset_type"] == "character"
        assert entry["kind"] == "model"


def test_search_cc0_assets_rigged_and_character_filter(tmp_path: Path) -> None:
    res = cc0_asset_library.search_cc0_assets(
        "character",
        kind="model",
        source="all",
        asset_type="character",
        rigged_only=True,
        local_catalog_dir=tmp_path,
        polyhaven_base="http://127.0.0.1:1",
        ambientcg_base="http://127.0.0.1:1",
    )
    assert res["ok"] is True
    assert res["count"] >= 2
    for item in res["items"]:
        assert item.get("asset_type") == "character"
        assert item.get("rigged") is True


def test_import_cc0_asset_forwards_preserve_rig(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    loc = tmp_path / "local_cc0"
    loc.mkdir()
    glb = loc / "hero.glb"
    glb.write_bytes(b"glTF-dummy")
    (loc / "catalog.json").write_text(
        json.dumps([
            {
                "asset_id": "local_hero",
                "name": "Local Hero",
                "kind": "model",
                "file_path": str(glb),
                "license": "CC0-1.0",
                "author": "Test",
            }
        ]),
        encoding="utf-8",
    )

    captured: dict[str, object] = {}

    def fake_normalize(root: Path, **kwargs: object) -> dict[str, object]:
        captured["kwargs"] = kwargs
        return {"ok": True, "model_slug": "hero", "asset": str(root / "assets" / "models" / "entities" / "hero.glb"), "inspection": {"passed": True}}

    monkeypatch.setattr(cc0_asset_library.entity_3d_pipeline, "normalize_model_for_entity", fake_normalize)

    out = cc0_asset_library.import_cc0_asset(
        tmp_path,
        source="local_catalog",
        asset_id="local_hero",
        kind="model",
        entity_key="hero",
        preserve_rig="always",
        inspect=False,
        local_catalog_dir=loc,
    )
    assert out["ok"] is True
    assert captured["kwargs"]["preserve_rig"] == "always"

    with pytest.raises(ValueError, match="Unsupported preserve_rig"):
        cc0_asset_library.import_cc0_asset(
            tmp_path,
            source="local_catalog",
            asset_id="local_hero",
            kind="model",
            entity_key="hero",
            preserve_rig="invalid_mode",
            local_catalog_dir=loc,
        )


def test_local_catalog_preserves_rigged_and_asset_type_filters(tmp_path: Path) -> None:
    loc = tmp_path / "local_cc0"
    loc.mkdir()
    (loc / "hero.glb").write_bytes(b"glTF-hero")
    (loc / "crate.glb").write_bytes(b"glTF-crate")
    (loc / "catalog.json").write_text(
        json.dumps([
            {
                "asset_id": "local_rigged_hero",
                "name": "Local Rigged Hero",
                "kind": "model",
                "rigged": True,
                "asset_type": "character",
                "file_path": str(loc / "hero.glb"),
            },
            {
                "asset_id": "local_crate",
                "name": "Local Crate",
                "kind": "model",
                "rigged": False,
                "asset_type": "prop",
                "file_path": str(loc / "crate.glb"),
            },
        ]),
        encoding="utf-8",
    )
    res = cc0_asset_library.search_cc0_assets(
        "",
        source="local_catalog",
        asset_type="character",
        rigged_only=True,
        local_catalog_dir=loc,
    )
    assert res["ok"] is True
    assert res["count"] == 1
    assert res["items"][0]["asset_id"] == "local_rigged_hero"


def test_rigged_catalog_import_guidance_and_local_fallback(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError, match="manual download") as exc_q:
        cc0_asset_library.import_cc0_asset(
            tmp_path,
            source="quaternius",
            asset_id="quaternius-universal-character",
            local_catalog_dir=tmp_path / "empty_loc",
        )
    assert "quaternius.com" in str(exc_q.value)

    with pytest.raises(ValueError, match="manual download") as exc_k:
        cc0_asset_library.import_cc0_asset(
            tmp_path,
            source="kenney",
            asset_id="kenney-animated-characters",
            local_catalog_dir=tmp_path / "empty_loc",
        )
    assert "kenney.nl" in str(exc_k.value)

    loc = tmp_path / "loc_rig"
    loc.mkdir()
    glb = loc / "uni.glb"
    glb.write_bytes(b"glTF-uni")
    (loc / "catalog.json").write_text(
        json.dumps([{"asset_id": "quaternius-universal-character", "kind": "model", "file_path": str(glb)}]),
        encoding="utf-8",
    )
    captured: dict[str, object] = {}

    def fake_normalize(root: Path, **kwargs: object) -> dict[str, object]:
        captured["kwargs"] = kwargs
        return {"ok": True, "model_slug": "hero", "asset": str(root / "assets" / "models" / "entities" / "hero.glb")}

    monkeypatch.setattr(cc0_asset_library.entity_3d_pipeline, "normalize_model_for_entity", fake_normalize)
    out = cc0_asset_library.import_cc0_asset(
        tmp_path,
        source="rigged_catalog",
        asset_id="quaternius-universal-character",
        entity_key="hero",
        preserve_rig="always",
        inspect=False,
        local_catalog_dir=loc,
    )
    assert out["ok"] is True
    assert captured["kwargs"]["preserve_rig"] == "always"


def test_search_cli_rigged_only_and_asset_type(capsys: pytest.CaptureFixture[str]) -> None:
    rc = cc0_asset_library.main([
        "search",
        "--query",
        "hero",
        "--source",
        "rigged_catalog",
        "--asset-type",
        "character",
        "--rigged-only",
    ])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["count"] >= 1


def test_import_cli_rigged_catalog_source_choices(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    rc_miss = cc0_asset_library.main([
        "import",
        "--source",
        "rigged_catalog",
        "--asset-id",
        "quaternius-universal-character",
        "--root",
        str(tmp_path),
        "--local-catalog",
        str(tmp_path / "empty"),
    ])
    assert rc_miss == 1
    err_payload = json.loads(capsys.readouterr().out)
    assert err_payload["ok"] is False
    assert "manual download" in err_payload["error"]

    loc = tmp_path / "loc_cli"
    loc.mkdir()
    glb = loc / "uni.glb"
    glb.write_bytes(b"glTF-uni")
    (loc / "catalog.json").write_text(
        json.dumps([{"asset_id": "quaternius-universal-character", "kind": "model", "file_path": str(glb)}]),
        encoding="utf-8",
    )

    monkeypatch.setattr(
        cc0_asset_library.entity_3d_pipeline,
        "normalize_model_for_entity",
        lambda root, **kwargs: {"ok": True, "model_slug": "hero", "asset": str(root / "assets" / "models" / "entities" / "hero.glb")},
    )
    rc_ok = cc0_asset_library.main([
        "import",
        "--source",
        "rigged_catalog",
        "--asset-id",
        "quaternius-universal-character",
        "--root",
        str(tmp_path),
        "--entity-key",
        "hero",
        "--no-inspect",
        "--local-catalog",
        str(loc),
    ])
    assert rc_ok == 0
    ok_payload = json.loads(capsys.readouterr().out)
    assert ok_payload["ok"] is True
