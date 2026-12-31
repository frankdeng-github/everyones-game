"""Deterministic regression tests for starter BGM assets and sample_project visual_profile."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "assets"))
sys.path.insert(0, str(ROOT / "tools" / "mcp"))
sys.path.insert(0, str(ROOT / "scripts"))

import audio_bridge  # noqa: E402
import everyones_game_mcp as mcp  # noqa: E402
import export_project  # noqa: E402

STARTER_BGM_IDS = ("bgm_day_grove", "bgm_night_camp", "bgm_combat_tension")


def test_starter_bgm_tracks_exist_registered_and_valid(tmp_path: Path) -> None:
    manifest_path = ROOT / "assets" / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    audio_by_name = {entry["name"]: entry for entry in manifest.get("audio", []) if "name" in entry}

    ffmpeg_bin = shutil.which("ffmpeg")

    for cue_id in STARTER_BGM_IDS:
        assert cue_id in audio_by_name, f"Missing starter BGM entry {cue_id!r} in assets/manifest.json"
        entry = audio_by_name[cue_id]
        assert entry["category"] == "bgm"
        assert entry["loop"] is True
        assert entry["format"] == "ogg"
        assert entry["path"] == f"assets/audio/{cue_id}.ogg"
        assert float(entry["duration_sec"]) >= 10.0
        assert float(entry["peak_db"]) <= 0.0
        assert float(entry["rms_db"]) > -50.0

        ogg_path = ROOT / entry["path"]
        assert ogg_path.is_file(), f"Starter BGM file missing on disk: {ogg_path}"
        raw_bytes = ogg_path.read_bytes()
        assert len(raw_bytes) > 1024, f"Starter BGM file unexpectedly small: {ogg_path}"
        assert raw_bytes[:4] == b"OggS", f"Expected Ogg container header for {ogg_path}"
        assert b"\x01vorbis" in raw_bytes[:256], f"Expected Vorbis identification header in {ogg_path}"

        if ffmpeg_bin:
            decoded_wav = tmp_path / f"{cue_id}.wav"
            proc = subprocess.run(
                [
                    ffmpeg_bin,
                    "-y",
                    "-loglevel",
                    "error",
                    "-i",
                    str(ogg_path),
                    "-ac",
                    "1",
                    "-ar",
                    "44100",
                    "-c:a",
                    "pcm_s16le",
                    str(decoded_wav),
                ],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            assert proc.returncode == 0, f"ffmpeg decode failed for {ogg_path}: {proc.stderr}"
            qa = audio_bridge.inspect_wav_bytes(decoded_wav.read_bytes())
            assert qa["silent"] is False, f"{cue_id} decoded waveform is silent: {qa}"
            assert qa["clipping"] is False, f"{cue_id} decoded waveform is clipping: {qa}"
            assert qa["duration_sec"] >= 10.0, f"{cue_id} decoded duration too short: {qa}"

    scan = audio_bridge.scan_audio(ROOT, mirli_url="http://127.0.0.1:1")
    assert scan["ok"] is True
    missing_bgm = set(STARTER_BGM_IDS) & set(scan["missing"])
    assert not missing_bgm, f"audio_bridge.scan_audio still reports missing BGM cues: {sorted(missing_bgm)}"


def test_sample_project_visual_profile_overlay_merges_and_validates(tmp_path: Path) -> None:
    base_profile = json.loads((ROOT / "data" / "visual_profile.json").read_text(encoding="utf-8"))
    overlay_path = ROOT / "sample_project" / "visual_profile.json"
    assert overlay_path.is_file(), "sample_project/visual_profile.json must exist"

    overlay = json.loads(overlay_path.read_text(encoding="utf-8"))
    assert isinstance(overlay, dict)
    assert overlay["schema_version"] == 1
    assert overlay["preset_name"] != base_profile["preset_name"]
    # Confirm clean partial overlay: base sections omitted here are inherited via deep-merge.
    assert "terrain_material" not in overlay
    assert "ecology" not in overlay
    assert mcp._validate_visual_profile_dict(overlay) == []

    sample_dir = ROOT / "sample_project"
    try:
        mcp.configure_project(sample_dir, ROOT / "data")
        got = mcp.dispatch_tool("project_get_visual_profile", {})
        assert got["ok"] is True, got
        merged = got["visual_profile"]
        assert mcp._validate_visual_profile_dict(merged) == []

        # Overlay customizations take effect
        assert merged["preset_name"] == overlay["preset_name"]
        assert merged["lighting"]["day_tint"] == overlay["lighting"]["day_tint"]
        assert merged["lighting"]["dusk_tint"] == overlay["lighting"]["dusk_tint"]
        assert merged["post_process"]["color_temperature"] == overlay["post_process"]["color_temperature"]
        assert merged["water"]["caustics_strength"] == overlay["water"]["caustics_strength"]
        assert merged["character_and_feel"]["fresnel_rim_color"] == overlay["character_and_feel"]["fresnel_rim_color"]

        # Unspecified base pack sections and sibling fields are inherited cleanly
        assert merged["lighting"]["night_tint"] == base_profile["lighting"]["night_tint"]
        assert merged["post_process"]["tonemap_mode"] == base_profile["post_process"]["tonemap_mode"]
        assert merged["terrain_material"] == base_profile["terrain_material"]
        assert merged["ecology"] == base_profile["ecology"]

        # Full schema validation (Rust voxel-schema-cli when available, python fallback otherwise)
        val = mcp.dispatch_tool("project_validate", {})
        assert val["ok"] is True, val
        assert "OK:" in val["stdout"]
    finally:
        mcp.configure_project(None, ROOT / "data")

    # Export pipeline deep-merges sample_project/visual_profile.json on top of base pack
    proj_meta = json.loads((sample_dir / "project.json").read_text(encoding="utf-8"))
    dest = tmp_path / "exported_game_data"
    export_project.materialize_game_data(
        project_dir=sample_dir,
        project_meta=proj_meta,
        dest_dir=dest,
        base_pack_dir=ROOT / "data",
        assets_dir=ROOT / "assets",
    )
    exported = json.loads((dest / "visual_profile.json").read_text(encoding="utf-8"))
    assert exported["preset_name"] == overlay["preset_name"]
    assert exported["water"]["caustics_strength"] == overlay["water"]["caustics_strength"]
    assert exported["terrain_material"] == base_profile["terrain_material"]
