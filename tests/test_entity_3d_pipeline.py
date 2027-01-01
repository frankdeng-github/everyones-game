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


def test_blueprint_pixel_uv_pure_python_and_blender(tmp_path: Path) -> None:
    import model_inspector

    repo = _copy_repo_skeleton(tmp_path)
    tex_path = repo / "assets" / "textures" / "hero_skin.png"
    tex_path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGBA", (16, 16), (255, 0, 0, 255))
    for y in range(8, 16):
        for x in range(16):
            img.putpixel((x, y), (0, 255, 0, 255))
    img.save(tex_path)

    bp = {
        "archetype": "custom",
        "height": 1.0,
        "textures": {"skin": "assets/textures/hero_skin.png"},
        "parts": [
            {
                "name": "Body",
                "pivot": [0.0, 0.5, 0.0],
                "boxes": [
                    {
                        "center": [0.0, 0.5, 0.0],
                        "size": [0.6, 1.0, 0.6],
                        "textures": {
                            "front": {"texture": "skin", "uv_pixels": [0, 0, 16, 8]},
                            "all": "skin",
                        },
                    }
                ],
            }
        ],
    }

    out_glb = repo / "assets" / "models" / "entities" / "uv_py.glb"
    stats = entity_3d_pipeline.build_glb_pure_python(bp, out_glb, texture_root=repo)
    assert stats["ok"] is True
    gltf = _parse_glb_json(out_glb)
    assert gltf["samplers"][0]["magFilter"] == 9728
    assert len(gltf["images"]) == 1
    assert len(gltf["textures"]) == 1
    assert "TEXCOORD_0" in gltf["meshes"][0]["primitives"][0]["attributes"]

    sheet_path = tmp_path / "uv_py_sheet.png"
    rep = model_inspector.inspect_model(
        out_glb,
        blueprint_data=bp,
        texture_root=repo,
        out_sheet_path=sheet_path,
        require_symmetry=False,
    )
    assert rep["passed"] is True
    assert sheet_path.is_file()
    with Image.open(sheet_path) as sh:
        assert sh.size == (512, 560)
        # Check non-background pixels in all 4 viewports
        for qx, qy in ((128, 48 + 128), (384, 48 + 128), (128, 48 + 384), (384, 48 + 384)):
            px = sh.getpixel((qx, qy))
            assert px != (28, 32, 42)

    if shutil.which("blender"):
        bp_file = tmp_path / "bp.json"
        bp_file.write_text(json.dumps(bp), encoding="utf-8")
        bl_glb = repo / "assets" / "models" / "entities" / "uv_bl.glb"
        bl_stats = entity_3d_pipeline._run_blender(["build", str(bp_file), str(bl_glb), str(repo)])
        assert bl_stats["ok"] is True
        bl_gltf = _parse_glb_json(bl_glb)
        assert len(bl_gltf.get("textures", [])) >= 1


def test_blueprint_texture_path_traversal_rejected(tmp_path: Path) -> None:
    bp = {
        "parts": [
            {
                "name": "Body",
                "pivot": [0.0, 0.5, 0.0],
                "boxes": [{"center": [0.0, 0.5, 0.0], "size": [0.5, 1.0, 0.5], "texture": "../escape.png"}],
            }
        ]
    }
    with pytest.raises(ValueError):
        entity_3d_pipeline.build_glb_pure_python(bp, tmp_path / "bad.glb", texture_root=tmp_path)


def test_model_inspector_audit_defects(tmp_path: Path) -> None:
    import model_inspector

    # 1. Clean humanoid passes
    bp_ok = entity_3d_pipeline.build_voxel_blueprint("player", "player", 1.8)
    ok_glb = tmp_path / "ok.glb"
    entity_3d_pipeline.build_glb_pure_python(bp_ok, ok_glb)
    res_ok = model_inspector.audit_model_geometry(ok_glb, bp_ok, expected_width=0.6, expected_height=1.8)
    assert res_ok["passed"] is True

    # 2. Floating part + not grounded + bounds exceeded + symmetry warning
    bp_bad = {
        "height": 1.8,
        "parts": [
            {"name": "Torso", "pivot": [0.0, 1.0, 0.0], "boxes": [{"center": [0.0, 1.0, 0.0], "size": [0.5, 0.6, 0.3], "color": "#CCCCCC"}]},
            {"name": "Head", "pivot": [0.0, 3.0, 0.0], "boxes": [{"center": [0.0, 3.0, 0.0], "size": [0.4, 0.4, 0.4], "color": "#CCCCCC"}]},
            {"name": "ArmL", "pivot": [0.3, 1.2, 0.0], "boxes": [{"center": [0.3, 1.0, 0.0], "size": [0.15, 0.5, 0.15], "color": "#CCCCCC"}]},
        ],
    }
    bad_glb = tmp_path / "bad.glb"
    entity_3d_pipeline.build_glb_pure_python(bp_bad, bad_glb)
    res_bad = model_inspector.audit_model_geometry(bad_glb, bp_bad, expected_width=0.6, expected_height=1.8, max_triangles=10)
    codes = {d["code"] for d in res_bad["defects"]}
    assert res_bad["passed"] is False
    assert "floating_part" in codes
    assert "not_grounded" in codes
    assert "triangle_budget_exceeded" in codes
    assert "asymmetry_warning" in codes


def test_normalize_prop_model(tmp_path: Path) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    src_glb = tmp_path / "crate.glb"
    entity_3d_pipeline.build_glb_pure_python(
        {"parts": [{"name": "Crate", "pivot": [0.0, 0.5, 0.0], "boxes": [{"center": [0.0, 0.5, 0.0], "size": [1.0, 1.0, 1.0], "color": "#8B5A2B"}]}]},
        src_glb,
    )
    res = entity_3d_pipeline.normalize_prop_model(
        repo,
        prop_slug="wooden_crate",
        input_path=src_glb,
        target_height=0.9,
        target_tris=500,
    )
    assert res["ok"] is True
    assert (repo / "assets" / "models" / "props" / "wooden_crate.glb").is_file()
    assert (repo / "assets" / "models" / "props" / "wooden_crate.sheet.png").is_file()
    manifest = json.loads((repo / "assets" / "manifest.json").read_text(encoding="utf-8"))
    assert any(m["name"] == "wooden_crate" and m["style"] == "prop_3d" for m in manifest["models"])


def test_project_voxel_skin_end_to_end(tmp_path: Path) -> None:
    import shutil
    from PIL import Image, ImageDraw
    from tools.assets import model_inspector, voxel_whitebox_render

    repo = _copy_repo_skeleton(tmp_path)
    repo_root = Path(__file__).resolve().parents[1]
    entities_file = repo / "data" / "entities.json"
    entities_data = json.loads(entities_file.read_text(encoding="utf-8"))
    if not any(e.get("key") == "hero" for e in entities_data):
        entities_data.append({"key": "hero", "name": "Hero", "category": "character", "height": 1.8})
        entities_file.write_text(json.dumps(entities_data, indent=2) + "\n", encoding="utf-8")
    hero_bp_src = repo_root / "assets" / "models" / "entities" / "hero.blueprint.json"
    hero_bp_dst = repo / "assets" / "models" / "entities" / "hero.blueprint.json"
    hero_bp_dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(hero_bp_src, hero_bp_dst)
    hero_bp = json.loads(hero_bp_dst.read_text(encoding="utf-8"))

    # 1. Dry-run returns exit_code=2 with whitebox_path generated
    dry = entity_3d_pipeline.project_voxel_skin_for_entity(
        repo,
        "hero",
        texels_per_meter=32,
        execute=False,
    )
    assert dry["dry_run"] is True
    assert dry["exit_code"] == 2
    wb_path = Path(dry["whitebox_path"])
    assert wb_path.is_file()
    meta_path = Path(dry["projection_meta_path"])
    meta = json.loads(meta_path.read_text(encoding="utf-8"))

    # 2. Paint distinct colors on front/back/left/right/top panels
    painted_path = tmp_path / "hero_painted.png"
    img = Image.open(wb_path).convert("RGBA")
    draw = ImageDraw.Draw(img)
    view_colors = {
        "front": (220, 40, 40, 255),
        "back": (40, 200, 40, 255),
        "left": (40, 80, 220, 255),
        "right": (220, 200, 40, 255),
        "top": (40, 200, 220, 255),
    }
    for view_name, color in view_colors.items():
        rect = meta["views"].get(view_name)
        if rect:
            x, y, w, h = rect["x"], rect["y"], rect["w"], rect["h"]
            draw.rectangle([x + 2, y + 2, x + w - 3, y + h - 3], fill=color)
    img.save(painted_path)

    # 3. Project with use_blender=False
    res_py = entity_3d_pipeline.project_voxel_skin_for_entity(
        repo,
        "hero",
        texels_per_meter=32,
        painted_sheet=painted_path,
        use_blender=False,
        inspect=True,
    )
    assert res_py["ok"] is True
    assert res_py["exit_code"] == 0
    assert Path(res_py["skin_atlas_path"]).is_file()
    assert Path(res_py["model_path"]).is_file()
    glb_bytes = Path(res_py["model_path"]).read_bytes()
    assert b"glTF" in glb_bytes

    insp_py = model_inspector.inspect_model(
        Path(res_py["model_path"]),
        blueprint_path=Path(res_py["blueprint_path"]),
    )
    assert insp_py["passed"] is True, insp_py

    manifest = json.loads((repo / "assets" / "manifest.json").read_text(encoding="utf-8"))
    hero_entry = next(m for m in manifest["models"] if m["name"] == "hero")
    assert hero_entry["skin_texels_per_meter"] == 32
    assert hero_entry["skin_route"] == "auto"

    # 4. Also test use_blender=True when Blender is installed
    if shutil.which("blender"):
        res_bl = entity_3d_pipeline.project_voxel_skin_for_entity(
            repo,
            "hero",
            texels_per_meter=32,
            painted_sheet=painted_path,
            use_blender=True,
            inspect=True,
        )
        assert res_bl["ok"] is True
        insp_bl = model_inspector.inspect_model(
            Path(res_bl["model_path"]),
            blueprint_path=Path(res_bl["blueprint_path"]),
        )
        assert insp_bl["passed"] is True, insp_bl


def test_normalize_preserve_rig_forwarding_and_stats(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from tools.assets.phase_c_contracts import RiggedNormalizeStats

    repo = _copy_repo_skeleton(tmp_path)
    src_glb = tmp_path / "rigged_char.glb"
    bp = entity_3d_pipeline.build_voxel_blueprint("player", "player", 1.8)
    entity_3d_pipeline.build_glb_pure_python(bp, src_glb)

    captured_calls: list[list[str]] = []

    def fake_run_blender(args: list[str]) -> dict[str, object]:
        captured_calls.append(list(args))
        out_path = Path(args[2])
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(src_glb.read_bytes())
        mode = args[args.index("--preserve-rig") + 1]
        rig_preserved = mode in ("auto", "always")
        return {
            "ok": True,
            "triangles": 120,
            "triangle_count": 120,
            "vertices": 80,
            "dimensions": [0.6, 0.4, 1.8],
            "height_m": 1.8,
            "parts": ["Body"],
            "file_size_bytes": out_path.stat().st_size,
            "has_armature": True,
            "bone_count": 22,
            "animation_count": 3,
            "rig_preserved": rig_preserved,
        }

    monkeypatch.setattr(entity_3d_pipeline.shutil, "which", lambda cmd: "/usr/bin/blender" if cmd == "blender" else None)
    monkeypatch.setattr(entity_3d_pipeline, "_run_blender", fake_run_blender)

    for mode, expected_preserved in (("auto", True), ("always", True), ("never", False)):
        res = entity_3d_pipeline.normalize_model_for_entity(
            repo,
            "player",
            src_glb,
            preserve_rig=mode,
            inspect=False,
        )
        assert res["ok"] is True
        assert captured_calls[-1][0] == "normalize"
        assert "--preserve-rig" in captured_calls[-1]
        assert captured_calls[-1][captured_calls[-1].index("--preserve-rig") + 1] == mode
        bl = res
        stats = RiggedNormalizeStats(
            has_armature=bool(bl["has_armature"]),
            bone_count=int(bl["bone_count"]),
            animation_count=int(bl["animation_count"]),
            rig_preserved=bool(bl["rig_preserved"]),
            triangle_count=int(bl["triangle_count"]),
            height_m=float(bl["height_m"]),
        )
        assert stats.has_armature is True
        assert stats.bone_count == 22
        assert stats.animation_count == 3
        assert stats.rig_preserved is expected_preserved
        assert stats.triangle_count == 120
        assert stats.height_m == 1.8

    with pytest.raises(ValueError, match="Unsupported preserve_rig mode"):
        entity_3d_pipeline.normalize_model_for_entity(
            repo,
            "player",
            src_glb,
            preserve_rig="invalid",
            inspect=False,
        )


def test_normalize_cli_preserve_rig_flag(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    src_glb = tmp_path / "cli_char.glb"
    bp = entity_3d_pipeline.build_voxel_blueprint("player", "player", 1.8)
    entity_3d_pipeline.build_glb_pure_python(bp, src_glb)

    seen_modes: list[str] = []

    def fake_normalize(
        root: Path,
        entity_key: str,
        input_path: Path,
        **kwargs: object,
    ) -> dict[str, object]:
        seen_modes.append(str(kwargs["preserve_rig"]))
        return {"ok": True, "entity_key": entity_key}

    monkeypatch.setattr(entity_3d_pipeline, "normalize_model_for_entity", fake_normalize)

    rc = entity_3d_pipeline.main([
        "normalize",
        "--root",
        str(repo),
        "--entity-key",
        "player",
        "--input",
        str(src_glb),
        "--preserve-rig",
        "never",
        "--no-inspect",
    ])
    assert rc == 0
    assert seen_modes == ["never"]


def test_normalize_real_blender_rigged_glb(tmp_path: Path) -> None:
    import shutil
    import struct
    import subprocess

    if shutil.which("blender") is None:
        pytest.skip("blender not installed")

    repo = _copy_repo_skeleton(tmp_path)
    synth_glb = tmp_path / "synth_rigged.glb"
    make_script = tmp_path / "make_rig.py"
    make_script.write_text(
        """
import bpy, sys
from pathlib import Path
out = Path(sys.argv[sys.argv.index("--") + 1])
bpy.ops.wm.read_factory_settings(use_empty=True)

arm_data = bpy.data.armatures.new("HeroArmature")
arm_obj = bpy.data.objects.new("HeroArmature", arm_data)
bpy.context.collection.objects.link(arm_obj)
bpy.context.view_layer.objects.active = arm_obj
bpy.ops.object.mode_set(mode="EDIT")
b0 = arm_data.edit_bones.new("Root")
b0.head = (0, 0, 0)
b0.tail = (0, 0, 1.0)
b1 = arm_data.edit_bones.new("Spine")
b1.head = (0, 0, 1.0)
b1.tail = (0, 0, 2.0)
b1.parent = b0
bpy.ops.object.mode_set(mode="OBJECT")

bpy.ops.mesh.primitive_cube_add(size=1.0, location=(0, 0, 1.0))
mesh_obj = bpy.context.active_object
mesh_obj.name = "HeroMesh"
mesh_obj.scale = (0.5, 0.3, 1.0)
bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
mesh_obj.parent = arm_obj
mod = mesh_obj.modifiers.new(name="Armature", type="ARMATURE")
mod.object = arm_obj
vg0 = mesh_obj.vertex_groups.new(name="Root")
vg1 = mesh_obj.vertex_groups.new(name="Spine")
for v in mesh_obj.data.vertices:
    (vg0 if v.co.z < 1.0 else vg1).add([v.index], 1.0, "REPLACE")

arm_obj.animation_data_create()
for act_name, rot_z in (("Standing", 0.05), ("Sprint", 0.4), ("Sword_Slash", 1.1)):
    act = bpy.data.actions.new(name=act_name)
    arm_obj.animation_data.action = act
    pb = arm_obj.pose.bones["Spine"]
    pb.rotation_mode = "XYZ"
    pb.rotation_euler = (0.0, 0.0, 0.0)
    pb.keyframe_insert(data_path="rotation_euler", frame=1)
    pb.rotation_euler = (rot_z, 0.0, 0.0)
    pb.keyframe_insert(data_path="rotation_euler", frame=15)
    track = arm_obj.animation_data.nla_tracks.new()
    track.name = act_name
    track.strips.new(act_name, 1, act)
arm_obj.animation_data.action = None

bpy.ops.export_scene.gltf(
    filepath=str(out),
    export_format="GLB",
    export_animations=True,
    export_skins=True,
    export_apply=False,
    export_yup=True,
)
""",
        encoding="utf-8",
    )
    proc = subprocess.run(
        ["blender", "--background", "--python", str(make_script), "--", str(synth_glb)],
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stderr

    def _read_glb_json(glb_path: Path) -> dict[str, object]:
        data = glb_path.read_bytes()
        clen = struct.unpack_from("<I", data, 12)[0]
        return json.loads(data[20 : 20 + clen])

    res_auto = entity_3d_pipeline.normalize_model_for_entity(
        repo,
        "player",
        synth_glb,
        target_height=1.8,
        preserve_rig="auto",
        inspect=False,
    )
    assert res_auto["ok"] is True
    assert "Icosphere" not in res_auto["parts"]
    assert "HeroMesh" in res_auto["parts"]
    assert res_auto["triangles"] == 12
    assert abs(float(res_auto["height_m"]) - 1.8) < 0.02
    assert res_auto["has_armature"] is True
    assert res_auto["bone_count"] == 2
    assert res_auto["animation_count"] == 3
    assert res_auto["rig_preserved"] is True

    gltf_auto = _read_glb_json(repo / "assets" / "models" / "entities" / f"{res_auto['model_slug']}.glb")
    assert len(gltf_auto.get("skins", [])) == 1
    assert {a["name"] for a in gltf_auto.get("animations", [])} >= {"Standing", "Sprint", "Sword_Slash"}

    res_never = entity_3d_pipeline.normalize_model_for_entity(
        repo,
        "player",
        synth_glb,
        target_height=1.8,
        preserve_rig="never",
        inspect=False,
    )
    assert res_never["ok"] is True
    assert res_never["rig_preserved"] is False
    assert "Icosphere" not in res_never["parts"]
    assert res_never["triangles"] == 12
    assert abs(float(res_never["height_m"]) - 1.8) < 0.02

    gltf_never = _read_glb_json(repo / "assets" / "models" / "entities" / f"{res_never['model_slug']}.glb")
    assert len(gltf_never.get("skins", [])) == 0
    assert len(gltf_never.get("animations", [])) == 0


def test_project_extends_base_pack_generates_single_entity_override(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    proj = tmp_path / "overlay_proj"
    proj.mkdir(parents=True)
    (proj / "project.json").write_text(
        json.dumps({"schema_version": 3, "id": "overlay_3d", "name": "Overlay 3D", "extends_base_pack": True}),
        encoding="utf-8",
    )

    rc_st = entity_3d_pipeline.main(["status", "--root", str(repo), "--project", str(proj)])
    assert rc_st == 0
    st = json.loads(capsys.readouterr().out)
    assert "player" in st["entities"]
    assert "meadow_slime" in st["entities"]

    repo_glb = repo / "assets" / "models" / "entities" / "hero.glb"
    repo_glb_before = repo_glb.read_bytes() if repo_glb.is_file() else None

    rc_gen = entity_3d_pipeline.main([
        "generate-voxel",
        "--root",
        str(repo),
        "--project",
        str(proj),
        "--entity-key",
        "player",
        "--no-blender",
        "--no-inspect",
        "--activate",
    ])
    assert rc_gen == 0
    gen = json.loads(capsys.readouterr().out)
    assert gen["ok"] is True
    assert (proj / "assets" / "models" / "entities" / "hero.glb").is_file()
    assert (proj / "entities" / "player.json").is_file()
    # Unmodified base entities must not be duplicated into project/entities/
    assert not (proj / "entities" / "meadow_slime.json").exists()
    if repo_glb_before is None:
        assert not repo_glb.exists()
    else:
        assert repo_glb.read_bytes() == repo_glb_before


def test_all_four_style_chipsets_build_pass_audit_and_respect_specs(tmp_path: Path) -> None:
    import style_3d_blueprints

    has_blender = shutil.which("blender") is not None
    tri_counts: dict[str, int] = {}

    for chipset_id in style_3d_blueprints.STYLE_CHIPSET_IDS:
        repo = _copy_repo_skeleton(tmp_path / f"repo_{chipset_id}")
        res = entity_3d_pipeline.generate_voxel_for_entity(
            repo,
            entity_key="player",
            style="humanoid_hero",
            style_chipset=chipset_id,
            use_palette_from_concept=False,
            activate=True,
            use_blender=has_blender,
            inspect=True,
        )
        assert res["ok"] is True
        assert res["style_chipset"] == chipset_id
        assert res["inspection"]["passed"] is True, f"{chipset_id} defects: {res['inspection']['defects']}"
        tri_counts[chipset_id] = int(res["triangles"])

        bp = json.loads((repo / res["blueprint_path"]).read_text(encoding="utf-8"))
        assert bp["style_chipset"] == chipset_id
        all_boxes = [b for p in bp["parts"] for b in p.get("boxes", [])]
        if chipset_id == "crisp-minecraft-voxel":
            assert float(bp.get("default_bevel", 0.0)) == 0.0
        elif chipset_id == "cozy-storybook-lowpoly":
            shapes = {str(b.get("shape", "box")) for b in all_boxes}
            assert {"cylinder", "sphere"}.issubset(shapes)
            assert float(bp.get("default_bevel", 0.0)) > 0.0
        elif chipset_id == "dark-dungeon-voxel":
            assert any(float(b.get("metallic", 0.0)) > 0.0 for b in all_boxes)
            assert any(float(b.get("emission_strength", 0.0)) > 0.0 for b in all_boxes)
            assert any(str(b.get("shape", "")) == "wedge" for b in all_boxes)

        # Pure-Python fallback must also produce a valid GLB for every style chipset
        py_glb = tmp_path / f"{chipset_id}_py.glb"
        py_out = entity_3d_pipeline.build_glb_pure_python(bp, py_glb)
        assert py_out["ok"] is True and py_out["triangles"] > 0
        gltf = _parse_glb_json(py_glb)
        assert len(gltf["meshes"]) >= 6

        # Non-humanoid archetype (slime) also adapts cleanly to each chipset
        slime_res = entity_3d_pipeline.generate_voxel_for_entity(
            repo,
            entity_key="meadow_slime",
            style_chipset=chipset_id,
            use_palette_from_concept=False,
            activate=False,
            use_blender=False,
            inspect=True,
        )
        assert slime_res["ok"] is True
        assert slime_res["inspection"]["passed"] is True

    assert tri_counts["cozy-storybook-lowpoly"] > tri_counts["crisp-minecraft-voxel"]

    # Verify art_specs.json hex palette + unequipped flags & recompile_existing preservation
    spec_repo = _copy_repo_skeleton(tmp_path / "repo_spec")
    (spec_repo / "workspace" / "context").mkdir(parents=True, exist_ok=True)
    (spec_repo / "workspace" / "context" / "style.md").write_text(
        "# Style Bible\n\n## Style Chipset\nsunlit-cedar-voxel\n",
        encoding="utf-8",
    )
    (spec_repo / "workspace" / "context" / "art_specs.json").write_text(
        json.dumps({
            "format": "eg-art-specs",
            "version": 1,
            "items": {
                "player": {
                    "outfit_gear": "plain warm cream linen tunic, bareheaded, empty hands, no backpack",
                    "palette": "warm cream linen (#EAE0CA), warm chestnut hair (#7A4A2E), weathered slate (#4F5961)",
                }
            },
        }),
        encoding="utf-8",
    )
    res_spec = entity_3d_pipeline.generate_voxel_for_entity(
        spec_repo,
        entity_key="player",
        use_palette_from_concept=True,
        activate=True,
        use_blender=False,
        inspect=True,
    )
    assert res_spec["ok"] is True
    bp_spec = json.loads((spec_repo / res_spec["blueprint_path"]).read_text(encoding="utf-8"))
    assert bp_spec["archetype"] == "humanoid_novice"
    torso_colors = {b.get("color") for p in bp_spec["parts"] if p["name"] == "Torso" for b in p["boxes"]}
    assert "#EAE0CA" in torso_colors

    # Custom authored blueprint must be preserved untouched when recompile_existing=True
    bp_path = spec_repo / res_spec["blueprint_path"]
    bp_spec["archetype"] = "custom_sentinel"
    bp_spec["authored_by"] = "ai"
    bp_path.write_text(json.dumps(bp_spec, indent=2) + "\n", encoding="utf-8")
    res_recomp = entity_3d_pipeline.generate_voxel_for_entity(
        spec_repo,
        entity_key="player",
        recompile_existing=True,
        activate=True,
        use_blender=False,
        inspect=False,
    )
    assert res_recomp["ok"] is True
    assert res_recomp["recompiled_existing"] is True
    bp_after = json.loads(bp_path.read_text(encoding="utf-8"))
    assert bp_after["archetype"] == "custom_sentinel"
    assert bp_after["authored_by"] == "ai"


def test_cozy_lowpoly_template_respects_unequipped_guardrail():
    """Unequipped novice art_spec must suppress beanie, scarf, and metal buckle in cozy-storybook-lowpoly."""
    import style_3d_blueprints

    unequipped_spec = {
        "archetype": "unequipped novice settler (Hero)",
        "silhouette": "bareheaded with layered chestnut hair",
        "outfit_gear": "plain unbleached warm-cream linen short-sleeve tunic, thin hemp waist cord without buckle, no backpack",
        "palette": "warm cream linen (#EAE0CA), weathered slate (#4F5961), cedar brown (#8C583A), hemp tan (#9B7650)",
        "signature_props": "none, completely empty bare hands",
    }
    bp_novice = style_3d_blueprints.build_styled_humanoid_blueprint(
        1.8,
        "cozy-storybook-lowpoly",
        art_spec=unequipped_spec,
    )
    assert bp_novice["archetype"] == "humanoid_novice"
    assert bp_novice["style_chipset"] == "cozy-storybook-lowpoly"
    all_novice_boxes = [b for p in bp_novice["parts"] for b in p.get("boxes", [])]
    # No metallic belt buckle when unequipped
    assert all(float(b.get("metallic", 0.0)) == 0.0 for b in all_novice_boxes)
    # No beanie cone in Head and no draped scarf cylinder/tail in Torso
    head_shapes = {str(b.get("shape", "box")) for p in bp_novice["parts"] if p["name"] == "Head" for b in p["boxes"]}
    assert "cone" not in head_shapes
    torso_boxes = [b for p in bp_novice["parts"] if p["name"] == "Torso" for b in p["boxes"]]
    assert not any(str(b.get("shape", "")) == "cylinder" for b in torso_boxes)
    assert not any(b.get("rotation_deg") for b in torso_boxes)

    # Equipped default cozy hero must still keep cozy beanie, scarf, and copper buckle
    bp_equipped = style_3d_blueprints.build_styled_humanoid_blueprint(1.8, "cozy-storybook-lowpoly")
    assert bp_equipped["archetype"] == "humanoid_hero"
    equipped_torso = [b for p in bp_equipped["parts"] if p["name"] == "Torso" for b in p["boxes"]]
    assert any(float(b.get("metallic", 0.0)) > 0.0 for b in equipped_torso)
    assert any(str(b.get("shape", "")) == "cylinder" for b in equipped_torso)


def test_generate_voxel_emits_structured_stderr_progress_and_pure_json_stdout(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _copy_repo_skeleton(tmp_path / "repo_prog")
    rc = entity_3d_pipeline.main([
        "generate-voxel",
        "--root",
        str(repo),
        "--entity-key",
        "player",
        "--style-chipset",
        "crisp-minecraft-voxel",
        "--no-blender",
        "--activate",
    ])
    assert rc == 0
    captured = capsys.readouterr()
    out = json.loads(captured.out)
    assert out["ok"] is True
    assert out["style_chipset"] == "crisp-minecraft-voxel"
    stages: list[str] = []
    for line in captured.err.splitlines():
        if line.startswith("EG3D_PROGRESS:"):
            ev = json.loads(line[len("EG3D_PROGRESS:"):])
            stages.append(str(ev["stage"]))
            assert 0 <= int(ev["percent"]) <= 100
    assert {"blueprint", "build", "inspect", "bake_anim", "done"}.issubset(set(stages))
