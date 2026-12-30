# everyones-game v0.1 Art Spec

- **Block Textures**: 16x16 RGBA PNGs in `assets/textures/blocks/<name>.png`, crisp nearest-neighbor pixel art.
- **Sprites**: 16x24 RGBA PNGs in `assets/sprites/` (`hero.png`, `companion.png`).
- **Manifest**: `assets/manifest.json` lists all generated textures and sprites with dimensions.
- **Generator**: `tools/assets/generate_starter_pixels.py` (deterministic Pillow script).

## Phase A: 4-Tier Adaptive Media Router & Pixel Refinement
- **4-Tier Adaptive Media Router (`tools/assets/media_router.py`)**: Routes asset generation across Tier 0 (deterministic procedural / Pillow+NumPy), Tier 1 (local Mirli / Blender / CC0), Tier 2 (configured external image/3D providers), and Tier 3 (fallback/manual), recording every generation event in `<project>/.forge/ledger.jsonl`.
- **Pixel Refinement (`tools/assets/pixel_refine.py`)**: Uses Pillow + NumPy for deterministic post-processing (palette quantization, nearest-neighbor crispness, alpha cleanup, and tiling/seam checks).
- **Dev-Only Intermediates (Excluded from Export)**: `.forge/` (including `.forge/ledger.jsonl`), `.skin.png`, `.whitebox.png`, `.whitebox_parts.png`, `.painted.png`, and `.projection.json` are excluded from exported `game_data/` and `.pck` player bundles by `scripts/export_project.py`.
