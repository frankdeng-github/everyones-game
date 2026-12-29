"""Tests for tools/assets/entity_3d_pipeline.py and providers_3d.py."""

from __future__ import annotations

import json
import shutil
import struct
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "assets"))

import entity_3d_pipeline
import providers_3d


def _copy_repo_skeleton(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    shutil.copytree(ROOT / "data", repo / "data")
    shutil.copytree(ROOT / "assets", repo / "assets")
    return repo


def _parse_glb_json(glb_path: Path) -> dict[str, Any]:
    raw = glb_path.read_bytes()
    assert raw[:4] == b"glTF"
    magic, version, length = struct.unpack("<III", raw[:12])
    assert magic == 0x46546C67
    assert version == 2
    assert length == len(raw)
    json_len, json_type = struct.unpack("<II", raw[12:20])
    assert json_type == 0x4E4F534A
    return json.loads(raw[20 : 20 + json_len].decode("utf-8"))


def test_status_reports_all_providers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    for var in ("TRIPO_API_KEY", "MESHY_API_KEY", "HUNYUAN3D_API_URL", "TRELLIS_API_URL"):
        monkeypatch.delenv(var, raising=False)

    st = entity_3d_pipeline.cmd_status(repo)
    assert st["ok"] is True
    by_id = {p["id"]: p for p in st["providers"]}
    assert by_id["local_voxel_blender"]["configured"] is True
    for ext_id in ("tripo3d", "meshy", "hunyuan3d", "trellis"):
        assert by_id[ext_id]["configured"] is False
        assert len(by_id[ext_id]["required_env"]) == 1
    assert "player" in st["entities"]


def test_generate_voxel_no_blender_writes_valid_glb_and_manifest(tmp_path: Path) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    res = entity_3d_pipeline.generate_voxel_for_entity(
        repo,
        entity_key="player",
        use_palette_from_concept=False,
        activate=True,
        use_blender=False,
    )
    assert res["ok"] is True
    glb_path = repo / "assets" / "models" / "entities" / "hero.glb"
    assert glb_path.is_file()
    gltf = _parse_glb_json(glb_path)
    node_names = {n["name"] for n in gltf["nodes"]}
    assert {"Root", "Torso", "Head", "ArmL", "ArmR", "LegL", "LegR"}.issubset(node_names)

    manifest = json.loads((repo / "assets" / "manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["textures"]) >= 14
    assert len(manifest["sprites"]) >= 6
    assert any(m["name"] == "hero" for m in manifest["models"])


def test_blender_generate_and_normalize(tmp_path: Path) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    has_blender = shutil.which("blender") is not None
    res = entity_3d_pipeline.generate_voxel_for_entity(
        repo,
        entity_key="meadow_slime",
        use_palette_from_concept=False,
        activate=True,
        use_blender=True,
    )
    assert res["ok"] is True
    assert res["source"] == ("local_voxel_blender" if has_blender else "local_voxel_python")
    glb_path = repo / "assets" / "models" / "entities" / "slime.glb"
    assert glb_path.is_file()
    gltf = _parse_glb_json(glb_path)
    assert len(gltf["meshes"]) >= 2

    norm = entity_3d_pipeline.normalize_model_for_entity(
        repo,
        entity_key="meadow_slime",
        input_path=glb_path,
        target_height=1.2,
        target_tris=200,
        yaw_deg=90.0,
    )
    assert norm["ok"] is True
    if has_blender:
        assert norm["dimensions"][2] == pytest.approx(1.2, abs=0.05)
    else:
        assert norm["file_size_bytes"] > 0
        _parse_glb_json(glb_path)


def test_external_provider_unconfigured_and_mocked_http(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    monkeypatch.delenv("TRIPO_API_KEY", raising=False)
    with pytest.raises(providers_3d.ProviderNotConfiguredError):
        entity_3d_pipeline.generate_with_external_provider(repo, "tripo3d", "player")

    # Build a valid sample .glb to return from a mocked Hunyuan3D HTTP service
    sample_glb = tmp_path / "sample.glb"
    entity_3d_pipeline.build_glb_pure_python(
        entity_3d_pipeline.build_voxel_blueprint("player", "player", 1.8),
        sample_glb,
    )
    sample_bytes = sample_glb.read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_POST(self) -> None:
            if self.path == "/generate":
                self.send_response(200)
                self.send_header("Content-Type", "model/gltf-binary")
                self.end_headers()
                self.wfile.write(sample_bytes)
                return
            self.send_response(404)
            self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    host, port = srv.server_address
    monkeypatch.setenv("HUNYUAN3D_API_URL", f"http://{host}:{port}")
    try:
        out = entity_3d_pipeline.generate_with_external_provider(repo, "hunyuan3d", "player", activate=True)
        assert out["ok"] is True
        assert (repo / "assets" / "models" / "entities" / "hero.glb").is_file()
    finally:
        srv.shutdown()


def test_concept_palette_extraction(tmp_path: Path) -> None:
    img_path = tmp_path / "concept.png"
    img = Image.new("RGBA", (64, 64), (255, 255, 255, 255))
    for y in range(6, 22):
        for x in range(20, 44):
            img.putpixel((x, y), (200, 40, 40, 255))
    for y in range(24, 44):
        for x in range(20, 44):
            img.putpixel((x, y), (40, 120, 200, 255))
    for y in range(46, 60):
        for x in range(20, 44):
            img.putpixel((x, y), (50, 50, 50, 255))
    img.save(img_path)

    pal = entity_3d_pipeline.extract_palette_from_image(
        img_path,
        {"head": "#ffffff", "torso": "#ffffff", "legs": "#ffffff", "accent": "#111111", "eye": "#000000"},
    )
    assert pal["head"] == "#c82828"
    assert pal["torso"] == "#2878c8"
    assert pal["legs"] == "#323232"


def test_project_flag_sandboxes_3d_pipeline(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    repo = tmp_path / "repo"
    (repo / "assets").mkdir(parents=True)
    proj = tmp_path / "my_project"
    (proj / "entities").mkdir(parents=True)
    (proj / "entities" / "slime_king.json").write_text(
        json.dumps({"key": "slime_king", "name": "Slime King", "model": "slime_king"}),
        encoding="utf-8",
    )

    rc = entity_3d_pipeline.main(
        ["generate-voxel", "--root", str(repo), "--project", str(proj), "--entity-key", "slime_king", "--no-blender", "--activate"]
    )
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert (proj / "assets" / "models" / "entities" / "slime_king.glb").is_file()
    assert (proj / "assets" / "manifest.json").is_file()
    updated_ent = json.loads((proj / "entities" / "slime_king.json").read_text(encoding="utf-8"))
    assert updated_ent["model"] == "slime_king"
    assert not (repo / "assets" / "models" / "entities" / "slime_king.glb").exists()
    assert not (repo / "assets" / "manifest.json").exists()
