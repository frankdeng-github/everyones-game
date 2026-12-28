"""Deterministic regression tests for tools/assets/generate_starter_pixels.py and sync_assets.py."""

import json
import sys
from pathlib import Path
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "assets"))

import generate_starter_pixels  # noqa: E402
import sync_assets  # noqa: E402


def test_starter_assets_exist_and_valid() -> None:
    manifest = json.loads((ROOT / "assets" / "manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["textures"]) >= 14
    for tex in manifest["textures"]:
        p = ROOT / tex["path"]
        assert p.is_file()
        with Image.open(p) as img:
            assert img.size == (16, 16)
    for spr in manifest["sprites"]:
        p = ROOT / spr["path"]
        assert p.is_file()
        with Image.open(p) as img:
            assert img.size == (16, 24)
    assert (ROOT / "assets" / "LICENSE-ASSETS.md").is_file()


def test_sync_assets_imports_valid_png_and_audio(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "assets").mkdir(parents=True)
    src = tmp_path / "incoming"
    (src / "sprites").mkdir(parents=True)

    Image.new("RGBA", (16, 16), (10, 20, 30, 255)).save(src / "ruby_ore.png")
    Image.new("RGBA", (16, 24), (40, 50, 60, 255)).save(src / "sprites" / "npc.png")
    (src / "step.ogg").write_bytes(b"OggS")

    manifest = sync_assets.sync_assets(src, repo, use_pixelfixer=False)
    assert [t["name"] for t in manifest["textures"]] == ["ruby_ore"]
    assert [s["name"] for s in manifest["sprites"]] == ["npc"]
    assert [a["name"] for a in manifest["audio"]] == ["step"]
    assert (repo / "assets" / "textures" / "blocks" / "ruby_ore.png").is_file()
    assert (repo / "assets" / "sprites" / "npc.png").is_file()
    assert (repo / "assets" / "audio" / "step.ogg").is_file()


def test_sync_assets_rejects_non_power_of_two(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "assets").mkdir(parents=True)
    src = tmp_path / "incoming"
    src.mkdir(parents=True)
    Image.new("RGBA", (15, 17), (10, 20, 30, 255)).save(src / "bad_tex.png")

    with pytest.raises(ValueError, match="Invalid textures dimensions"):
        sync_assets.sync_assets(src, repo, use_pixelfixer=False)
    assert not (repo / "assets" / "textures" / "blocks" / "bad_tex.png").exists()


def test_sync_assets_invokes_pixelfixer_bin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = tmp_path / "repo"
    (repo / "assets").mkdir(parents=True)
    src = tmp_path / "incoming"
    src.mkdir(parents=True)
    Image.new("RGBA", (16, 16), (10, 20, 30, 255)).save(src / "tile.png")

    marker = tmp_path / "pixelfixer_called.txt"
    fake_bin = tmp_path / "fake_pixelfixer.sh"
    fake_bin.write_text(
        f"#!/usr/bin/env bash\necho \"$@\" > {marker}\ncp \"$2\" \"$3\"\n",
        encoding="utf-8",
    )
    fake_bin.chmod(0o755)
    monkeypatch.setenv("PIXELFIXER_BIN", str(fake_bin))

    manifest = sync_assets.sync_assets(src, repo, use_pixelfixer=True)
    assert marker.is_file()
    assert "process" in marker.read_text(encoding="utf-8")
    assert [t["name"] for t in manifest["textures"]] == ["tile"]
