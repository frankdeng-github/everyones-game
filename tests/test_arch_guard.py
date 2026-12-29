"""Deterministic regression tests for scripts/arch_guard.py."""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import arch_guard  # noqa: E402


def _make_minimal_repo(root: Path) -> None:
    (root / "LICENSE").write_text("MIT\n", encoding="utf-8")
    (root / "assets" / "textures" / "blocks").mkdir(parents=True)
    (root / "assets" / "LICENSE-ASSETS.md").write_text("All Rights Reserved.\n", encoding="utf-8")
    (root / "assets" / "textures" / "blocks" / "dirt.png").write_bytes(b"png")
    (root / "assets" / "manifest.json").write_text(
        json.dumps({"textures": [{"name": "dirt", "path": "assets/textures/blocks/dirt.png", "size": [16, 16]}], "sprites": []}),
        encoding="utf-8",
    )
    (root / "data").mkdir()
    (root / "data" / "blocks.json").write_text(
        json.dumps([{"id": 2, "key": "dirt", "textures": {"top": "dirt", "side": "dirt", "bottom": "dirt"}}]),
        encoding="utf-8",
    )
    (root / "rust" / "crates" / "voxel-schema" / "src").mkdir(parents=True)
    (root / "rust" / "crates" / "voxel-schema" / "src" / "lib.rs").write_text("pub fn ok() {}\n", encoding="utf-8")


def test_clean_repo_passes(tmp_path: Path) -> None:
    _make_minimal_repo(tmp_path)
    assert arch_guard.check_repo(tmp_path) == []


def test_voxel_schema_rhai_extension_string_allowed(tmp_path: Path) -> None:
    _make_minimal_repo(tmp_path)
    (tmp_path / "rust" / "crates" / "voxel-schema" / "src" / "pack.rs").write_text(
        'pub fn is_script(ext: &str) -> bool { ext == "rhai" }\n', encoding="utf-8"
    )
    assert arch_guard.check_repo(tmp_path) == []


def test_rust_five_crate_boundary_violation_fails(tmp_path: Path) -> None:
    _make_minimal_repo(tmp_path)
    (tmp_path / "rust" / "crates" / "voxel-schema" / "src" / "lib.rs").write_text(
        "use voxel_core::ChunkData;\n", encoding="utf-8"
    )
    errors = arch_guard.check_repo(tmp_path)
    assert any("voxel_core" in e for e in errors)


def test_rust_five_crate_isolation_fails(tmp_path: Path) -> None:
    _make_minimal_repo(tmp_path)
    (tmp_path / "rust" / "crates" / "voxel-core" / "src").mkdir(parents=True)
    (tmp_path / "rust" / "crates" / "voxel-core" / "src" / "lib.rs").write_text(
        "use voxel_mesher::GreedyMesher;\n", encoding="utf-8"
    )
    (tmp_path / "rust" / "crates" / "voxel-mesher" / "src").mkdir(parents=True)
    (tmp_path / "rust" / "crates" / "voxel-mesher" / "src" / "lib.rs").write_text(
        "use voxel_scripting::ScriptEngine;\n", encoding="utf-8"
    )
    (tmp_path / "rust" / "crates" / "voxel-scripting" / "src").mkdir(parents=True)
    (tmp_path / "rust" / "crates" / "voxel-scripting" / "src" / "lib.rs").write_text(
        "use voxel_godot::OurWorld;\n", encoding="utf-8"
    )
    errors = arch_guard.check_repo(tmp_path)
    assert any("voxel_mesher" in e for e in errors)
    assert any("voxel_scripting" in e for e in errors)
    assert any("voxel_godot" in e for e in errors)


def test_godot_runtime_bans_studio_import(tmp_path: Path) -> None:
    _make_minimal_repo(tmp_path)
    (tmp_path / "godot" / "runtime").mkdir(parents=True)
    (tmp_path / "godot" / "runtime" / "bad.gd").write_text('const X = preload("res://studio/foo.gd")\n', encoding="utf-8")
    errors = arch_guard.check_repo(tmp_path)
    assert any("res://studio/" in e for e in errors)


def test_sample_project_json_invalid_fails(tmp_path: Path) -> None:
    _make_minimal_repo(tmp_path)
    (tmp_path / "sample_project").mkdir()
    (tmp_path / "sample_project" / "project.json").write_text("{bad json", encoding="utf-8")
    errors = arch_guard.check_repo(tmp_path)
    assert any("sample_project/project.json" in e for e in errors)


def test_missing_asset_license_fails(tmp_path: Path) -> None:
    _make_minimal_repo(tmp_path)
    (tmp_path / "assets" / "LICENSE-ASSETS.md").unlink()
    errors = arch_guard.check_repo(tmp_path)
    assert any("LICENSE-ASSETS.md" in e for e in errors)


def test_blocks_manifest_cross_ref_fails(tmp_path: Path) -> None:
    _make_minimal_repo(tmp_path)
    (tmp_path / "data" / "blocks.json").write_text(
        json.dumps([{"id": 3, "key": "stone", "textures": {"top": "stone", "side": "stone", "bottom": "stone"}}]),
        encoding="utf-8",
    )
    errors = arch_guard.check_repo(tmp_path)
    assert any("stone" in e for e in errors)


def test_godot_forbidden_pattern_fails(tmp_path: Path) -> None:
    _make_minimal_repo(tmp_path)
    (tmp_path / "godot" / "scripts").mkdir(parents=True)
    (tmp_path / "godot" / "scripts" / "bad.gd").write_text('OS.execute("ls", [])\n', encoding="utf-8")
    errors = arch_guard.check_repo(tmp_path)
    assert any("OS.execute" in e for e in errors)


def test_arch_guard_checks_icons_manifest_paths(tmp_path: Path) -> None:
    import json

    (tmp_path / "assets").mkdir()
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "blocks.json").write_text("[]\n", encoding="utf-8")
    (tmp_path / "assets" / "manifest.json").write_text(
        json.dumps({"textures": [], "sprites": [], "icons": [{"name": "coal", "path": "assets/icons/items/coal.png"}]}),
        encoding="utf-8",
    )
    errors = arch_guard.check_repo(tmp_path)
    assert any("icons entry 'coal' missing file" in e for e in errors)
