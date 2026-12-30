#!/usr/bin/env python3
"""Offline tests for tools/assets/voxel_whitebox_render.py."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools.assets.phase_b_contracts import KEY_BG_HEX, KEY_BG_RGB
from tools.assets.voxel_whitebox_render import (
    build_skin_paint_prompt,
    main,
    render_whitebox_sheet,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
HERO_BP_PATH = REPO_ROOT / "assets" / "models" / "entities" / "hero.blueprint.json"
SLIME_BP_PATH = REPO_ROOT / "assets" / "models" / "entities" / "slime.blueprint.json"


class TestVoxelWhiteboxRender(unittest.TestCase):
    def test_hero_and_slime_render_and_meta(self) -> None:
        for bp_path, slug in ((HERO_BP_PATH, "hero"), (SLIME_BP_PATH, "slime")):
            blueprint = json.loads(bp_path.read_text(encoding="utf-8"))
            with tempfile.TemporaryDirectory() as tmpdir:
                tmp = Path(tmpdir)
                wb_path = tmp / f"{slug}.whitebox.png"
                parts_path = tmp / f"{slug}.whitebox_parts.png"
                meta_path = tmp / f"{slug}.projection.json"

                meta = render_whitebox_sheet(
                    blueprint,
                    wb_path,
                    parts_mask_path=parts_path,
                    meta_out_path=meta_path,
                    slug=slug,
                    texels_per_meter=32,
                    guide_upscale=4,
                    include_top=True,
                )

                self.assertTrue(wb_path.is_file())
                self.assertTrue(parts_path.is_file())
                self.assertTrue(meta_path.is_file())
                self.assertEqual(meta["slug"], slug)
                self.assertEqual(meta["key_bg_hex"], KEY_BG_HEX)
                self.assertEqual(set(meta["views"].keys()), {"front", "back", "left", "right", "top"})

                wb_img = Image.open(wb_path)
                parts_img = Image.open(parts_path)
                self.assertEqual(list(wb_img.size), meta["canvas_size"])
                self.assertEqual(list(parts_img.size), meta["canvas_size"])

                # Verify exact panel transforms and non-empty foreground in each panel.
                wb_arr = np.asarray(wb_img)
                parts_arr = np.asarray(parts_img)
                for vname, rect in meta["views"].items():
                    self.assertEqual(rect["px_per_m"], 128.0)
                    self.assertGreater(rect["w"], 0)
                    self.assertGreater(rect["h"], 0)
                    panel_wb = wb_arr[rect["y"] : rect["y"] + rect["h"], rect["x"] : rect["x"] + rect["w"]]
                    self.assertTrue(
                        np.any(np.any(panel_wb != KEY_BG_RGB, axis=-1)),
                        f"{slug} view {vname} has no foreground pixels",
                    )

                # Verify parts mask has unique signal colors for parts present.
                unique_colors = {tuple(int(c) for c in px) for px in parts_arr.reshape(-1, 3)}
                unique_colors.discard(KEY_BG_RGB)
                self.assertGreaterEqual(len(unique_colors), 2)

    def test_include_top_false(self) -> None:
        blueprint = json.loads(SLIME_BP_PATH.read_text(encoding="utf-8"))
        with tempfile.TemporaryDirectory() as tmpdir:
            wb_path = Path(tmpdir) / "slime.whitebox.png"
            meta = render_whitebox_sheet(blueprint, wb_path, slug="slime", include_top=False)
            self.assertEqual(set(meta["views"].keys()), {"front", "back", "left", "right"})

    def test_z_buffer_occlusion(self) -> None:
        blueprint = {
            "archetype": "occlusion_test",
            "parts": [
                {
                    "name": "FrontPart",
                    "boxes": [{"center": [0.0, 0.5, 0.2], "size": [0.5, 0.5, 0.1], "color": "#FF0000"}],
                },
                {
                    "name": "BackPart",
                    "boxes": [{"center": [0.0, 0.5, -0.2], "size": [0.5, 0.5, 0.1], "color": "#0000FF"}],
                },
            ],
        }
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            wb_path = tmp / "occ.whitebox.png"
            parts_path = tmp / "occ.whitebox_parts.png"
            meta = render_whitebox_sheet(
                blueprint, wb_path, parts_mask_path=parts_path, slug="occ", include_top=False
            )
            wb_arr = np.asarray(Image.open(wb_path))

            front_rect = meta["views"]["front"]
            fx = front_rect["x"] + front_rect["w"] // 2
            fy = front_rect["y"] + front_rect["h"] // 2
            self.assertEqual(tuple(int(c) for c in wb_arr[fy, fx]), (255, 0, 0))

            back_rect = meta["views"]["back"]
            bx = back_rect["x"] + back_rect["w"] // 2
            by = back_rect["y"] + back_rect["h"] // 2
            self.assertEqual(tuple(int(c) for c in wb_arr[by, bx]), (0, 0, 255))

    def test_build_skin_paint_prompt_and_cli(self) -> None:
        blueprint = json.loads(HERO_BP_PATH.read_text(encoding="utf-8"))
        prompt = build_skin_paint_prompt({"name": "Hero"}, blueprint, style_brief="weathered linen and bronze")
        self.assertTrue(len(prompt) > 40)
        self.assertIn("shadowless", prompt.lower())
        self.assertIn("perspective", prompt.lower())
        self.assertIn(KEY_BG_HEX, prompt)

        with tempfile.TemporaryDirectory() as tmpdir:
            tmp = Path(tmpdir)
            wb_path = tmp / "hero.whitebox.png"
            rc_render = main(["render", str(HERO_BP_PATH), "-o", str(wb_path), "--slug", "hero"])
            self.assertEqual(rc_render, 0)
            self.assertTrue(wb_path.is_file())

            rc_prompt = main(["prompt", str(HERO_BP_PATH), "--slug", "hero"])
            self.assertEqual(rc_prompt, 0)


if __name__ == "__main__":
    unittest.main()
