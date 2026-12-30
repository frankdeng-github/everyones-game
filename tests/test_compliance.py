"""Regression tests for release compliance, licensing, AI audio disclosure, and branding."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

STABLE_AUDIO_FILES = (
    "ambient_grove.ogg",
    "block_break.ogg",
    "block_place.ogg",
    "combat_hit.ogg",
    "interact_chime.ogg",
    "player_footstep.ogg",
)

PROCEDURAL_AUDIO_FILES = (
    "player_jump.ogg",
    "ui_click.ogg",
    "earth_break.ogg",
    "earth_place.ogg",
    "earth_step.ogg",
    "stone_break.ogg",
    "stone_place.ogg",
    "stone_step.ogg",
    "wood_break.ogg",
    "wood_place.ogg",
    "wood_step.ogg",
    "sand_break.ogg",
    "sand_place.ogg",
    "sand_step.ogg",
    "foliage_break.ogg",
    "foliage_place.ogg",
    "foliage_step.ogg",
    "water_splash.ogg",
    "water_step.ogg",
    "beacon_chime.ogg",
    "smelter_open.ogg",
    "sword_wood_hit.ogg",
    "sword_stone_hit.ogg",
    "player_hurt.ogg",
    "slime_hurt.ogg",
    "slime_attack.ogg",
    "goblin_hurt.ogg",
    "goblin_attack.ogg",
    "golem_hurt.ogg",
    "golem_attack.ogg",
)


def test_gpl3_license_is_complete() -> None:
    lic = (ROOT / "LICENSE").read_text(encoding="utf-8")
    lines = lic.splitlines()
    assert len(lines) >= 650
    assert "GNU GENERAL PUBLIC LICENSE" in lic
    assert "Version 3, 29 June 2007" in lic
    assert "END OF TERMS AND CONDITIONS" in lic


def test_third_party_notices_up_to_date_and_complete() -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "generate_third_party_notices.py"), "--check"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout

    notices = (ROOT / "THIRD_PARTY_NOTICES.txt").read_text(encoding="utf-8")
    for required in (
        "Godot Engine",
        "The FreeType Project",
        "Lee Salzman",
        "Mbed TLS",
        "MPL-2.0",
        "smartstring",
        "The Go Authors",
        "audiocpp-stable-audio-3-sfx",
    ):
        assert required in notices, f"Missing {required!r} in THIRD_PARTY_NOTICES.txt"


def test_third_party_notices_check_works_without_cargo(tmp_path: Path) -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "generate_third_party_notices.py"), "--check"],
        cwd=str(ROOT),
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    assert "OK" in proc.stdout

    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "generate_third_party_notices",
        ROOT / "scripts" / "generate_third_party_notices.py",
    )
    assert spec is not None and spec.loader is not None
    gtpn = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gtpn)

    (tmp_path / "rust").mkdir()
    (tmp_path / "rust" / "Cargo.lock").write_text(
        '[[package]]\nname = "fake_crate"\nversion = "1.2.3"\nsource = "registry+https://github.com/rust-lang/crates.io-index"\n',
        encoding="utf-8",
    )
    notices_file = tmp_path / "THIRD_PARTY_NOTICES.txt"
    notices_file.write_text(
        "SECTION 1: GODOT ENGINE\nSECTION 2: MPL-2.0\nSECTION 3: RUST THIRD-PARTY CRATES\n"
        "SECTION 4: GO STANDARD LIBRARY\nSECTION 5: AUDIO GENERATION TOOLING\n"
        "Godot Engine The FreeType Project Lee Salzman Mbed TLS The Go Authors audiocpp-stable-audio-3-sfx\n",
        encoding="utf-8",
    )
    ok, msg = gtpn.check_notices_without_cargo(tmp_path, notices_file)
    assert ok is False
    assert "fake_crate 1.2.3" in msg


def test_ai_disclosure_and_asset_license_cover_all_audio() -> None:
    ai_doc = (ROOT / "AI_DISCLOSURE.md").read_text(encoding="utf-8")
    asset_lic = (ROOT / "assets" / "LICENSE-ASSETS.md").read_text(encoding="utf-8")

    for doc in (ai_doc, asset_lic):
        assert "mirli-ai/soundbox" in doc
        assert "audiocpp-stable-audio-3-sfx" in doc
        assert "Stability AI Community License" in doc
        assert "1,000,000" in doc
        for fname in STABLE_AUDIO_FILES + PROCEDURAL_AUDIO_FILES:
            assert fname in doc, f"Missing {fname} in disclosure/license"


def test_public_branding_unified_to_everyones_game() -> None:
    proj_godot = (ROOT / "godot" / "project.godot").read_text(encoding="utf-8")
    assert 'config/name="everyones-game"' in proj_godot

    for rel in (
        "README.md",
        "godot/project.godot",
        "data/pack.json",
        "sample_project/project.json",
        "services/multiplayer/internal/gateway/web/index.html",
    ):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert "Voxel Studio" not in text, f"Found 'Voxel Studio' in {rel}"
