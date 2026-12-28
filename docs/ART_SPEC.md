# Everyone's Game v0.1 Art Spec

- **Block Textures**: 16x16 RGBA PNGs in `assets/textures/blocks/<name>.png`, crisp nearest-neighbor pixel art.
- **Sprites**: 16x24 RGBA PNGs in `assets/sprites/` (`hero.png`, `companion.png`).
- **Manifest**: `assets/manifest.json` lists all generated textures and sprites with dimensions.
- **Generator**: `tools/assets/generate_starter_pixels.py` (deterministic Pillow script).
