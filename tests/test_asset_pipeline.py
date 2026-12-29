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
            w, h = img.size
            assert (w == 16 and h == 24) or (sync_assets.is_power_of_two(w) and sync_assets.is_power_of_two(h) and w <= 128 and h <= 128)
    for icon in manifest.get("icons", []):
        p = ROOT / icon["path"]
        assert p.is_file()
        with Image.open(p) as img:
            w, h = img.size
            assert (w == 16 and h == 16) or (sync_assets.is_power_of_two(w) and sync_assets.is_power_of_two(h) and w <= 64 and h <= 64)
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


def test_m1_entities_maps_structures_cross_refs() -> None:
    manifest = json.loads((ROOT / "assets" / "manifest.json").read_text(encoding="utf-8"))
    sprite_names = {s["name"]: s for s in manifest["sprites"]}
    blocks = {b["key"] for b in json.loads((ROOT / "data" / "blocks.json").read_text(encoding="utf-8"))}
    biomes = {b["key"] for b in json.loads((ROOT / "data" / "biomes.json").read_text(encoding="utf-8"))}
    entities_list = json.loads((ROOT / "data" / "entities.json").read_text(encoding="utf-8"))
    entities = {e["key"] for e in entities_list}

    for ent in entities_list:
        spr = ent.get("sprite") or ("hero" if ent["key"] == "player" else "companion" if ent["key"] == "pixel_companion" else ent["key"])
        assert spr in sprite_names, f"entity {ent['key']} missing sprite {spr} in manifest.json"
        assert (ROOT / sprite_names[spr]["path"]).is_file()

    structures_dir = ROOT / "data" / "structures"
    structure_keys = set()
    for p in sorted(structures_dir.glob("*.json")):
        st = json.loads(p.read_text(encoding="utf-8"))
        structure_keys.add(st["key"])
        for blk_key in st["palette"].values():
            assert blk_key in blocks, f"structure {st['key']} references unknown block {blk_key}"

    maps_dir = ROOT / "data" / "maps"
    map_keys = set()
    for p in sorted(maps_dir.glob("*.json")):
        mp = json.loads(p.read_text(encoding="utf-8"))
        map_keys.add(mp["key"])
        for b in mp.get("enabled_biomes", []):
            assert b in biomes
        for mk in mp.get("markers", []):
            if mk.get("entity_key"):
                assert mk["entity_key"] in entities
            if mk.get("structure_key"):
                assert mk["structure_key"] in structure_keys

    wb = json.loads((ROOT / "data" / "workbench.json").read_text(encoding="utf-8"))
    assert wb["active_map"] in map_keys


def test_sync_assets_non_destructive_on_invalid_png_and_item_icon_path(tmp_path: Path) -> None:
    from PIL import Image

    repo = tmp_path / "repo"
    tex_dir = repo / "assets" / "textures" / "blocks"
    tex_dir.mkdir(parents=True)
    valid_dest = tex_dir / "stone.png"
    Image.new("RGBA", (16, 16), (100, 100, 100, 255)).save(valid_dest)
    original_bytes = valid_dest.read_bytes()

    src_bad = tmp_path / "src_bad"
    src_bad.mkdir()
    Image.new("RGBA", (15, 15), (255, 0, 0, 255)).save(src_bad / "stone.png")

    with pytest.raises(ValueError, match="Invalid textures dimensions"):
        sync_assets.sync_assets(src_bad, repo, use_pixelfixer=False)

    assert valid_dest.is_file()
    assert valid_dest.read_bytes() == original_bytes

    src_icon = tmp_path / "src_icon" / "icons"
    src_icon.mkdir(parents=True)
    Image.new("RGBA", (16, 16), (0, 255, 0, 255)).save(src_icon / "coal.png")
    manifest = sync_assets.sync_assets(tmp_path / "src_icon", repo, use_pixelfixer=False)
    assert manifest["icons"][0]["path"] == "assets/icons/items/coal.png"
    assert (repo / "assets" / "icons" / "items" / "coal.png").is_file()
