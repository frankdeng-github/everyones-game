"""Tests for M5 runtime template builder and project export pipeline (cargo/godot-free)."""

from __future__ import annotations

import json
import stat
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "scripts"))

import build_runtime_template as brt  # noqa: E402
import export_project as ep  # noqa: E402


def _make_fake_repo(root: Path) -> Path:
    (root / "godot" / "runtime").mkdir(parents=True)
    (root / "godot" / "runtime" / "main_runtime.tscn").write_text("[gd_scene]\n", encoding="utf-8")
    (root / "godot" / "shaders").mkdir(parents=True)
    (root / "godot" / "shaders" / "voxel_terrain.gdshader").write_text("shader_type spatial;\n", encoding="utf-8")
    (root / "godot" / "studio").mkdir(parents=True)
    (root / "godot" / "studio" / "studio_main.tscn").write_text("[gd_scene]\n", encoding="utf-8")
    (root / "godot" / "addons" / "eg_mcp_bridge").mkdir(parents=True)
    (root / "godot" / "addons" / "eg_mcp_bridge" / "plugin.cfg").write_text("[plugin]\n", encoding="utf-8")
    (root / "godot" / "scripts").mkdir(parents=True)
    (root / "godot" / "scripts" / "verify_headless.gd").write_text("extends SceneTree\n", encoding="utf-8")
    (root / "godot" / "scripts" / "pack_game_pck.gd").write_text("extends SceneTree\n", encoding="utf-8")
    (root / "godot" / "scripts" / "verify_exported_bundle.gd").write_text("extends SceneTree\n", encoding="utf-8")

    (root / "godot" / "project.godot").write_text(
        'config_version=5\n\n[application]\nrun/main_scene="res://scenes/OurWorld.tscn"\n\n'
        '[editor_plugins]\nenabled=PackedStringArray("res://addons/eg_mcp_bridge/plugin.cfg")\n',
        encoding="utf-8",
    )
    (root / "godot" / "addons" / "voxel_runtime.gdextension").write_text(
        '[libraries]\nlinux.debug.x86_64 = "res://../rust/target/debug/libvoxel_godot.so"\n'
        'linux.release.x86_64 = "res://../rust/target/release/libvoxel_godot.so"\n',
        encoding="utf-8",
    )

    (root / "LICENSE").write_text("GNU GENERAL PUBLIC LICENSE\nEND OF TERMS AND CONDITIONS\n", encoding="utf-8")
    (root / "THIRD_PARTY_NOTICES.txt").write_text("Godot Engine MIT\n", encoding="utf-8")
    (root / "AI_DISCLOSURE.md").write_text("audiocpp-stable-audio-3-sfx\n", encoding="utf-8")

    (root / "data").mkdir(parents=True)
    (root / "data" / "blocks.json").write_text('{"base": true}\n', encoding="utf-8")
    (root / "assets").mkdir(parents=True)
    (root / "assets" / "LICENSE-ASSETS.md").write_text("Assets License\n", encoding="utf-8")
    (root / "assets" / "atlas.png").write_bytes(b"PNG")
    (root / "assets" / "concepts" / "entities").mkdir(parents=True)
    (root / "assets" / "concepts" / "entities" / "hero.png").write_bytes(b"CONCEPT")
    (root / "assets" / "models" / "entities").mkdir(parents=True)
    (root / "assets" / "models" / "entities" / "hero.glb").write_bytes(b"GLB")
    (root / "assets" / "models" / "entities" / "hero.sheet.png").write_bytes(b"SHEET")
    (root / "assets" / "models" / "entities" / "hero.blueprint.json").write_text("{}", encoding="utf-8")
    (root / "assets" / "models" / "entities" / "hero.inspect.json").write_text("{}", encoding="utf-8")
    (root / "assets" / "models" / "entities" / "hero.skin.png").write_bytes(b"SKIN")
    (root / "assets" / "models" / "entities" / "hero.whitebox.png").write_bytes(b"WHITEBOX")
    (root / "assets" / "models" / "entities" / "hero.whitebox_parts.png").write_bytes(b"WHITEBOX_PARTS")
    (root / "assets" / "models" / "entities" / "hero.painted.png").write_bytes(b"PAINTED")
    (root / "assets" / "models" / "entities" / "hero.projection.json").write_text("{}", encoding="utf-8")
    (root / "assets" / "audio").mkdir(parents=True)
    (root / "assets" / "audio" / "block_break.ogg").write_bytes(b"OGG")
    return root


def _make_fake_project(proj_dir: Path, extends_base: bool = True) -> Path:
    proj_dir.mkdir(parents=True, exist_ok=True)
    (proj_dir / "project.json").write_text(
        json.dumps(
            {
                "schema_version": 3,
                "id": "demo_game",
                "name": "Demo Game",
                "extends_base_pack": extends_base,
            }
        ),
        encoding="utf-8",
    )
    (proj_dir / "blocks.json").write_text('{"override": true}\n', encoding="utf-8")
    (proj_dir / ".studio").mkdir()
    (proj_dir / ".studio" / "editor_state.json").write_text("{}", encoding="utf-8")
    (proj_dir / ".forge").mkdir()
    (proj_dir / ".forge" / "ledger.jsonl").write_text('{"event":"test"}\n', encoding="utf-8")
    (proj_dir / ".git").mkdir()
    (proj_dir / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    (proj_dir / "workspace").mkdir()
    (proj_dir / "workspace" / "workspace.json").write_text('{"format":"eg-workspace","version":1}\n', encoding="utf-8")
    (proj_dir / "workspace" / "2026-12-30_demo").mkdir(parents=True, exist_ok=True)
    (proj_dir / "workspace" / "2026-12-30_demo" / "brief.card.json").write_text(
        '{"format":"eg-card","version":1,"template":"research","title":"Demo","items":[]}\n',
        encoding="utf-8",
    )
    return proj_dir


def test_build_runtime_template_excludes_studio_and_patches_configs(tmp_path: Path) -> None:
    fake_repo = _make_fake_repo(tmp_path / "repo")
    out_dir = tmp_path / "templates"

    platform_dir = brt.build_template(
        platform="linux-x86_64",
        profile="debug",
        out_dir=out_dir,
        skip_rust_build=True,
        init_slots=True,
        repo_root=fake_repo,
    )

    manifest = json.loads((platform_dir / "template_manifest.json").read_text(encoding="utf-8"))
    assert manifest["platform"] == "linux-x86_64"
    assert manifest["profile"] == "debug"
    assert manifest["includes_studio"] is False

    rt = platform_dir / "runtime_godot"
    proj_text = (rt / "project.godot").read_text(encoding="utf-8")
    assert 'run/main_scene="res://runtime/main_runtime.tscn"' in proj_text
    assert "[editor_plugins]" not in proj_text
    assert "eg_mcp_bridge" not in proj_text

    gdext_text = (rt / "addons" / "voxel_runtime.gdextension").read_text(encoding="utf-8")
    assert 'linux.debug.x86_64 = "res://bin/libvoxel_godot.so"' in gdext_text
    assert 'linux.release.x86_64 = "res://bin/libvoxel_godot.so"' in gdext_text

    assert (rt / "runtime" / "main_runtime.tscn").is_file()
    assert (rt / "shaders" / "voxel_terrain.gdshader").is_file()
    assert not (rt / "studio").exists()
    assert not (rt / "addons" / "eg_mcp_bridge").exists()
    assert not (rt / "scripts" / "verify_headless.gd").exists()
    assert (rt / "licenses" / "LICENSE").is_file()
    assert (rt / "licenses" / "THIRD_PARTY_NOTICES.txt").is_file()
    assert (rt / "licenses" / "AI_DISCLOSURE.md").is_file()
    assert (rt / "licenses" / "LICENSE-ASSETS.md").is_file()

    assert (out_dir / "windows-x86_64" / "README.md").is_file()
    assert (out_dir / "macos-universal" / "README.md").is_file()


def test_export_project_game_data_mode(tmp_path: Path) -> None:
    fake_repo = _make_fake_repo(tmp_path / "repo")
    templates_dir = tmp_path / "templates"
    brt.build_template(out_dir=templates_dir, skip_rust_build=True, repo_root=fake_repo)

    proj_dir = _make_fake_project(tmp_path / "proj", extends_base=True)
    export_dir = tmp_path / "export_gd"

    with patch("shutil.which", return_value=None):
        summary = ep.export_project(
            project_dir=proj_dir,
            out_dir=export_dir,
            mode="game_data",
            templates_dir=templates_dir,
            no_auto_build=True,
            repo_root=fake_repo,
        )

    assert summary["ok"] is True
    assert summary["mode"] == "game_data"
    assert summary["pck_path"] is None

    # Base pack merged, project overlaid, .studio/.git excluded, dev-only assets excluded
    assert (export_dir / "game_data" / "assets" / "atlas.png").is_file()
    assert (export_dir / "game_data" / "assets" / "models" / "entities" / "hero.glb").is_file()
    assert (export_dir / "game_data" / "assets" / "audio" / "block_break.ogg").is_file()
    assert not (export_dir / "game_data" / "assets" / "concepts").exists()
    assert not (export_dir / "game_data" / "assets" / "models" / "entities" / "hero.sheet.png").exists()
    assert not (export_dir / "game_data" / "assets" / "models" / "entities" / "hero.blueprint.json").exists()
    assert not (export_dir / "game_data" / "assets" / "models" / "entities" / "hero.inspect.json").exists()
    assert not (export_dir / "game_data" / "assets" / "models" / "entities" / "hero.skin.png").exists()
    assert not (export_dir / "game_data" / "assets" / "models" / "entities" / "hero.whitebox.png").exists()
    assert not (export_dir / "game_data" / "assets" / "models" / "entities" / "hero.whitebox_parts.png").exists()
    assert not (export_dir / "game_data" / "assets" / "models" / "entities" / "hero.painted.png").exists()
    assert not (export_dir / "game_data" / "assets" / "models" / "entities" / "hero.projection.json").exists()
    assert json.loads((export_dir / "game_data" / "blocks.json").read_text(encoding="utf-8")) == {"override": True}
    assert not (export_dir / "game_data" / ".studio").exists()
    assert not (export_dir / "game_data" / ".forge").exists()
    assert not (export_dir / "game_data" / ".git").exists()
    assert not (export_dir / "game_data" / "workspace").exists()

    for legal_name in ("LICENSE", "THIRD_PARTY_NOTICES.txt", "AI_DISCLOSURE.md", "LICENSE-ASSETS.md"):
        assert (export_dir / legal_name).is_file()
        assert (export_dir / "runtime_godot" / "licenses" / legal_name).is_file()

    launcher = export_dir / "run_demo_game.sh"
    assert launcher.is_file()
    assert launcher.stat().st_mode & stat.S_IXUSR
    assert "--project" in launcher.read_text(encoding="utf-8")

    manifest = json.loads((export_dir / "export_manifest.json").read_text(encoding="utf-8"))
    assert manifest["includes_studio"] is False
    assert manifest["pck_file"] is None
    assert set(manifest["legal_files"]) == {"LICENSE", "THIRD_PARTY_NOTICES.txt", "AI_DISCLOSURE.md", "LICENSE-ASSETS.md"}


def test_export_project_pck_mode_and_smoke_test_mocked(tmp_path: Path) -> None:
    fake_repo = _make_fake_repo(tmp_path / "repo")
    templates_dir = tmp_path / "templates"
    brt.build_template(out_dir=templates_dir, skip_rust_build=True, repo_root=fake_repo)

    proj_dir = _make_fake_project(tmp_path / "proj", extends_base=False)
    export_dir = tmp_path / "export_pck"

    calls: list[list[str]] = []

    def fake_run(cmd, env=None, check=False, **kwargs):
        calls.append(list(cmd))
        if env and "EG_PCK_OUT_PATH" in env:
            Path(env["EG_PCK_OUT_PATH"]).write_bytes(b"GDPC")
        return type("Res", (), {"returncode": 0})()

    with patch("export_project.find_godot_cmd", return_value=["godot"]), patch("subprocess.run", side_effect=fake_run), patch(
        "shutil.which", return_value=None
    ):
        summary = ep.export_project(
            project_dir=proj_dir,
            out_dir=export_dir,
            mode="pck",
            templates_dir=templates_dir,
            no_auto_build=True,
            smoke_test=True,
            repo_root=fake_repo,
        )

    assert summary["ok"] is True
    assert summary["mode"] == "pck"
    assert summary["smoke_test"] is True
    assert (export_dir / "demo_game.pck").is_file()
    assert not (export_dir / "game_data").exists()

    launcher_text = (export_dir / "run_demo_game.sh").read_text(encoding="utf-8")
    assert "--main-pack" in launcher_text
    assert any("pack_game_pck.gd" in " ".join(c) for c in calls)
    assert any("verify_exported_bundle.gd" in " ".join(c) for c in calls)


def test_export_project_no_auto_build_raises_when_missing(tmp_path: Path) -> None:
    fake_repo = _make_fake_repo(tmp_path / "repo")
    proj_dir = _make_fake_project(tmp_path / "proj")
    with patch("shutil.which", return_value=None), pytest.raises(FileNotFoundError):
        ep.export_project(
            project_dir=proj_dir,
            out_dir=tmp_path / "out",
            templates_dir=tmp_path / "empty_templates",
            no_auto_build=True,
            repo_root=fake_repo,
        )


def test_export_project_excludes_project_local_dev_assets(tmp_path: Path) -> None:
    fake_repo = _make_fake_repo(tmp_path / "repo")
    templates_dir = tmp_path / "templates"
    brt.build_template(out_dir=templates_dir, skip_rust_build=True, repo_root=fake_repo)

    proj_dir = _make_fake_project(tmp_path / "proj", extends_base=True)
    proj_models = proj_dir / "assets" / "models" / "entities"
    proj_models.mkdir(parents=True)
    (proj_models / "hero.glb").write_bytes(b"PROJ_GLB")
    for suffix in (
        ".whitebox.png",
        ".whitebox_parts.png",
        ".skin.png",
        ".painted.png",
        ".projection.json",
        ".blueprint.json",
        ".sheet.png",
        ".inspect.json",
    ):
        (proj_models / f"hero{suffix}").write_bytes(b"DEV")
    proj_concepts = proj_dir / "assets" / "concepts" / "entities"
    proj_concepts.mkdir(parents=True)
    (proj_concepts / "hero.png").write_bytes(b"CONCEPT")

    export_dir = tmp_path / "export_gd"
    with patch("shutil.which", return_value=None):
        summary = ep.export_project(
            project_dir=proj_dir,
            out_dir=export_dir,
            mode="game_data",
            templates_dir=templates_dir,
            no_auto_build=True,
            repo_root=fake_repo,
        )

    assert summary["ok"] is True
    gd = export_dir / "game_data"
    assert (gd / "assets" / "models" / "entities" / "hero.glb").read_bytes() == b"PROJ_GLB"
    assert not (gd / ".forge").exists()
    assert not (gd / "assets" / "concepts").exists()
    for suffix in (
        ".whitebox.png",
        ".whitebox_parts.png",
        ".skin.png",
        ".painted.png",
        ".projection.json",
        ".blueprint.json",
        ".sheet.png",
        ".inspect.json",
    ):
        assert not (gd / "assets" / "models" / "entities" / f"hero{suffix}").exists()


def test_validate_project_runs_cli_with_base_pack_when_extending(tmp_path: Path) -> None:
    fake_repo = _make_fake_repo(tmp_path / "repo")
    cli_bin = fake_repo / "rust" / "target" / "debug" / "voxel-schema-cli"
    cli_bin.parent.mkdir(parents=True)
    cli_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")

    proj_dir = _make_fake_project(tmp_path / "proj_base", extends_base=True)
    with patch("subprocess.run") as mock_run:
        ep.validate_project(proj_dir, repo_root=fake_repo)

    mock_run.assert_called_once_with(
        [str(cli_bin), "validate", "--project", str(proj_dir), "--base-pack", str(fake_repo / "data")],
        check=True,
    )
