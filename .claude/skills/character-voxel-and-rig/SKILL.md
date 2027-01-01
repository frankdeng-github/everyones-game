---
name: character-voxel-and-rig
description: Author and validate voxel characters, skins, and entity blueprints with visual comparison cards and non-destructive iteration.
---

# Character Voxel & Rig

Produce articulated 3D characters and entities aligned with the project's active Style Bible (`workspace/context/style.md`).

## Supported Style Chipsets & Blender Blueprint Primitives
`entity_upsert_blueprint_and_build` and `entity_generate_3d_voxel` support all 4 Style Chipsets via Blender 5.3 (`tools/assets/blender_voxel_builder.py`):
- **`sunlit-cedar-voxel`** (暖阳雪松体素): 1:2.5 chunky layered matte cuboids (`shape: "box"`, `bevel: 0`), warm cedar/terracotta/linen palette.
- **`crisp-minecraft-voxel`** (经典像素方块 MC风): strict 90° orthogonal 1:2.2 cuboids (`bevel: 0`), crisp 2nd-layer hair/cuff overlays, vivid high-contrast palette.
- **`cozy-storybook-lowpoly`** (温馨绘本低模): 1:2.4 soft chamfered & rounded low-poly using `default_bevel`, `bevel`, `bevel_segments`, `shape: "cylinder" | "cone" | "sphere" | "capsule"`, `top_scale`, `rotation_deg`, pastel-warm gouache palette.
- **`dark-dungeon-voxel`** (暗黑地牢体素): 1:2.6 sturdy armored silhouette using `shape: "wedge"` pauldrons/crests, light `bevel`, `metallic` (0.35–0.55) forged iron plates, and restrained glowing rune inlays (`emission`, `emission_strength: 1.8..2.4`).

## Workflow
1. **Proposal & Reference**:
   - Read `workspace/context/style.md` and `workspace/context/art_specs.json` (via `art_get_prompt_spec`) first so geometry and palette match the active style.
   - Create a `comparison` or `gallery` card via `workspace_upsert_card` documenting proportions, palette, and animation states.
2. **Candidate Generation**:
   - Check pipeline readiness with `entity_get_3d_status`.
   - Author or refine blueprints via `entity_upsert_blueprint_and_build` (preferred for custom designs) or `entity_generate_3d_voxel(entity_key, style_chipset=...)` / `recompile_existing=True` (never overwrite custom blueprints silently without preserving intent).
   - Project character skins with `entity_project_voxel_skin`.
   - Store each iteration as a separate `candidate` entry in `workspace_upsert_card` (pass `expected_etag`; preserve `rejected` takes).
3. **Inspection & Godot Integration**:
   - Inspect mesh bounds and rig attachment points via `entity_inspect_3d_model`.
   - Reimport into Godot with `godot_reimport_assets` (**Engine Dev Mode only**; in **Project Mode**, use `godot_reload_project`), inspect `godot_get_scene_tree`, and capture turntables via `godot_capture_screenshot` (requires live Godot Editor bridge `:18085`; when offline, fall back to `entity_inspect_3d_model` 4-view contact sheet + `project_validate`).
4. **Verification & Acceptance**:
   - Register entity metadata with `eg_upsert_entity`.
   - Run `eg_run_verify` (**Engine Dev Mode only**; in **Project Mode**, use `project_validate`) and `godot_get_runtime_errors` to confirm zero runtime warnings.
   - Finalize delivery with `workspace_verify_delivery` before marking `accepted`.
5. **Custom Animations & Action Pipeline**:
   - Inspect available model parts and existing clips first with `entity_list_animations(entity_key)`.
   - Author or override keyframe clips (`jump`, `wave`, `mine`, `sit`, `celebrate`, `dash`, etc.) via `entity_upsert_animation(entity_key, clip_id, clip)` — this validates safe ranges, writes `assets/models/entities/<slug>.animations.json` (project overlay in Project Mode), and bakes standard glTF 2.0 `animations` directly into `<slug>.glb` for both Web 3D preview and Godot `AnimationPlayer`.
   - Coordinate conventions (`+Y` up, `+Z` front, `+X` character-left): `rotation_deg: [rx, ry, rz]` in XYZ order. On hanging limbs (`ArmL`, `ArmR`, `LegL`, `LegR`), negative `rx` swings forward/up (`-90` = forward, `-150` = overhead) and positive `rx` swings backward; `ArmL` positive `rz` and `ArmR` negative `rz` flare arms outward. On `Root`, `position: [dx, dy, dz]` shifts the whole character (`dy > 0` lifts off ground) and `scale: [sx, sy, sz]` adds squash/stretch.
   - Remove custom clips or revert overrides with `entity_delete_animation(entity_key, clip_id)`.
