# everyones-game v0.1 Art Spec

- **Block Textures**: 16x16 RGBA PNGs in `assets/textures/blocks/<name>.png`, crisp nearest-neighbor pixel art.
- **Sprites**: 16x24 RGBA PNGs in `assets/sprites/` (`hero.png`, `companion.png`).
- **Manifest**: `assets/manifest.json` lists all generated textures and sprites with dimensions.
- **Generator**: `tools/assets/generate_starter_pixels.py` (deterministic Pillow script).

## Phase A: 4-Tier Adaptive Media Router & Pixel Refinement
- **4-Tier Adaptive Media Router (`tools/assets/media_router.py`)**: Routes asset generation across Tier 0 (deterministic procedural / Pillow+NumPy), Tier 1 (local Mirli / Blender / CC0), Tier 2 (configured external image/3D providers), and Tier 3 (fallback/manual), recording every generation event in `<project>/.forge/ledger.jsonl`.
- **Pixel Refinement (`tools/assets/pixel_refine.py`)**: Uses Pillow + NumPy for deterministic post-processing (palette quantization, nearest-neighbor crispness, alpha cleanup, and tiling/seam checks).
- **Dev-Only Intermediates (Excluded from Export)**: `.forge/` (including `.forge/ledger.jsonl`), `.skin.png`, `.whitebox.png`, `.whitebox_parts.png`, `.painted.png`, and `.projection.json` are excluded from exported `game_data/` and `.pck` player bundles by `scripts/export_project.py`.

## Phase B: 32 px/m Voxel White-Box Skin Projection
- **White-Box Orthographic Sheet (`tools/assets/voxel_whitebox_render.py`)**: Renders a `32 px/m` (`DEFAULT_TEXELS_PER_METER = 32`, `4x` guide upscale) orthographic 5-view sheet (`front`, `back`, `left`, `right`, `top`) on a `#FF00FF` magenta key background (`<slug>.whitebox.png`), a part-ID mask (`<slug>.parts.png`), and projection metadata (`<slug>.projection.json`).
- **UV Atlas Back-Projection (`tools/assets/voxel_texture_projector.py`)**: Projects a painted orthographic sheet (`<slug>.painted.png` or `--painted-sheet`) back onto a power-of-two RGBA UV atlas (`<slug>.skin.png`) with `1 px` padding, OKLab palette quantization (`max_colors=32`), and nearest-neighbor glTF sampling, then builds the `.glb` via `entity_3d_pipeline.py project-skin` or MCP `entity_project_voxel_skin`.
- **Manifest Metadata**: `assets/manifest.json` records `skin_texels_per_meter`, `skin_route`, and `skin_qa_status` on the entity's model entry.

## Phase C: CC0 Rigged Characters & Armature-Safe Normalization

- **True CC0 Rigged Character Packs**: `tools/assets/cc0_asset_library.py` (`CC0_RIGGED_CATALOG`) registers CC0-1.0 rigged character packs (`quaternius-universal-character`, `quaternius-cute-monsters`, `quaternius-modular-hero`, `kenney-animated-characters`) searchable via `asset_type="character"` / `rigged_only=True`.
- **Blender `--preserve-rig` Normalization**: `entity_3d_pipeline.py` and `cc0_import_asset` support `preserve_rig` (`auto` | `always` | `never`, default `auto`), preserving `ARMATURE` objects, bone weights, and `AnimationPlayer` actions when importing rigged character GLBs while still normalizing scale, origin, and orientation.
- **OpenGame GCD Boundary**: OpenGame GCD (`opengame.io/gcd`) remains **external-doc-only** — never bundled, scraped, or ingested into engine catalogs or templates.
