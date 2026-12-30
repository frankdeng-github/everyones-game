#!/usr/bin/env python3
"""Tests for tools/assets/pixel_refine.py."""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

import numpy as np
from PIL import Image

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools.assets.phase_a_contracts import EXIT_ERROR, EXIT_OK
from tools.assets.pixel_refine import (
    invert_pixel_grid,
    main,
    matte_key_rgba,
    quantize_oklab,
    refine_pixel_asset,
)


def _to_png_bytes(img: Image.Image) -> bytes:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_matte_key_auto_white_and_magenta() -> None:
    for bg in ((255, 255, 255, 255), (255, 0, 255, 255)):
        arr = np.full((16, 16, 4), bg, dtype=np.uint8)
        arr[4:12, 4:12] = (30, 120, 200, 255)
        # Enclosed interior pixel matching bg should NOT be keyed (BFS border-connected)
        arr[7:9, 7:9] = bg
        out, info = matte_key_rgba(Image.fromarray(arr, mode="RGBA"), key_color="auto")
        out_arr = np.array(out)
        assert out_arr[0, 0, 3] == 0
        assert tuple(out_arr[0, 0, :3]) == (0, 0, 0)
        assert out_arr[5, 5, 3] == 255
        assert out_arr[7, 7, 3] == 255
        assert info["transparent_ratio"] > 0.5


def test_matte_key_despill_reduces_green_edge() -> None:
    arr = np.full((10, 10, 4), (0, 255, 0, 255), dtype=np.uint8)
    arr[3:7, 3:7] = (40, 215, 40, 255)
    out, _ = matte_key_rgba(
        Image.fromarray(arr, mode="RGBA"),
        key_color="#00FF00",
        tolerance=30.0,
        despill=True,
    )
    out_arr = np.array(out)
    # Edge pixel at (3, 3) should have green channel clamped <= (R + B) // 2 = 40
    assert out_arr[3, 3, 1] <= 40


def test_invert_pixel_grid_solid_and_upscaled() -> None:
    solid = Image.new("RGBA", (32, 32), (10, 20, 30, 255))
    out_solid, info_solid = invert_pixel_grid(solid, target_size=(8, 8))
    assert out_solid.size == (8, 8)
    assert info_solid["detected_cell_px"] >= 1
    assert not np.isnan(info_solid["grid_confidence"])

    # Create 8x8 checkerboard upscaled 4x to 32x32
    small = np.zeros((8, 8, 4), dtype=np.uint8)
    for y in range(8):
        for x in range(8):
            small[y, x] = (200, 50, 50, 255) if (x + y) % 2 == 0 else (50, 50, 200, 255)
    up = np.repeat(np.repeat(small, 4, axis=0), 4, axis=1)
    out_up, info_up = invert_pixel_grid(Image.fromarray(up, mode="RGBA"), target_size=(8, 8))
    assert out_up.size == (8, 8)
    assert info_up["detected_cell_px"] in (3, 4, 5)
    assert np.array_equal(np.array(out_up), small)


def test_quantize_oklab_uniform_palette_and_accents() -> None:
    # Uniform 1-color image
    solid = Image.new("RGBA", (8, 8), (120, 80, 40, 255))
    out_solid, info_solid = quantize_oklab(solid, max_colors=8)
    assert info_solid["unique_colors"] == 1
    assert out_solid.getpixel((0, 0)) == (120, 80, 40, 255)

    # Palette mapping
    grad = np.zeros((8, 8, 4), dtype=np.uint8)
    grad[:, :4] = (250, 10, 10, 255)
    grad[:, 4:] = (10, 10, 250, 255)
    out_pal, info_pal = quantize_oklab(
        Image.fromarray(grad, mode="RGBA"),
        palette_hex=["#FF0000", "#0000FF"],
    )
    assert info_pal["unique_colors"] == 2
    out_arr = np.array(out_pal)
    assert tuple(out_arr[0, 0, :3]) == (255, 0, 0)
    assert tuple(out_arr[0, 7, :3]) == (0, 0, 255)

    # Small high-contrast accent protection (<2% area)
    scene = np.zeros((16, 16, 4), dtype=np.uint8)
    for y in range(16):
        for x in range(16):
            scene[y, x] = (40 + x * 2, 40 + y * 2, 50, 255)
    # 1 pixel (<0.4%) bright yellow accent
    scene[0, 0] = (255, 255, 0, 255)
    out_acc, _ = quantize_oklab(
        Image.fromarray(scene, mode="RGBA"),
        max_colors=4,
        protect_small_accents=True,
    )
    assert np.array(out_acc)[0, 0, :3].tolist() == [255, 255, 0]


def test_refine_pixel_asset_kinds() -> None:
    # entity_concept: thumbnail fit, no keying
    concept = Image.new("RGBA", (64, 32), (255, 255, 255, 255))
    c_bytes, c_qa = refine_pixel_asset(_to_png_bytes(concept), (32, 32), "entity_concept")
    c_img = Image.open(io.BytesIO(c_bytes))
    assert c_img.size == (32, 16)
    assert c_qa["qa_status"] == "pass"
    assert c_qa["exit_code"] == EXIT_OK
    assert c_qa["transparent_ratio"] == 0.0

    # block_texture: no keying
    block = Image.new("RGBA", (32, 32), (255, 255, 255, 255))
    b_bytes, b_qa = refine_pixel_asset(_to_png_bytes(block), (16, 16), "block_texture")
    assert Image.open(io.BytesIO(b_bytes)).size == (16, 16)
    assert b_qa["transparent_ratio"] == 0.0

    # item_icon: keying + grid + OKLab
    arr = np.full((32, 32, 4), (255, 0, 255, 255), dtype=np.uint8)
    arr[8:24, 8:24] = (20, 180, 90, 255)
    i_bytes, i_qa = refine_pixel_asset(
        _to_png_bytes(Image.fromarray(arr, mode="RGBA")),
        (16, 16),
        "item_icon",
    )
    assert Image.open(io.BytesIO(i_bytes)).size == (16, 16)
    assert i_qa["transparent_ratio"] > 0.5
    assert i_qa["exit_code"] == EXIT_OK


def test_cli_refine_and_error_exit(tmp_path: Path, capsys) -> None:
    inp = tmp_path / "in.png"
    out = tmp_path / "out.png"
    arr = np.full((16, 16, 4), (255, 255, 255, 255), dtype=np.uint8)
    arr[4:12, 4:12] = (10, 100, 200, 255)
    Image.fromarray(arr, mode="RGBA").save(inp)

    rc = main(
        [
            "refine",
            "--input",
            str(inp),
            "--output",
            str(out),
            "--size",
            "8x8",
            "--kind",
            "entity_sprite",
        ]
    )
    assert rc == EXIT_OK
    assert out.exists()
    qa = json.loads(capsys.readouterr().out)
    assert qa["target_size"] == [8, 8]

    rc_err = main(
        [
            "refine",
            "--input",
            str(tmp_path / "missing.png"),
            "--output",
            str(out),
            "--size",
            "8x8",
            "--kind",
            "item_icon",
        ]
    )
    assert rc_err == EXIT_ERROR
