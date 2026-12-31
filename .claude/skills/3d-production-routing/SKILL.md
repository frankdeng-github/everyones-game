---
name: 3d-production-routing
description: Route 3D asset, prop, and block-entity production across CC0 import, procedural voxel generation, and blueprint builds with candidate/accepted separation.
---

# 3D Production Routing

Route 3D asset creation for `everyones-game` (`Sunlit Cedar & Terracotta Fieldcraft` in `DESIGN.md`) through deterministic quality gates without silent overwrites.

## Lifecycle Separation
1. **Proposal**: Define the target prop, silhouette, palette, and collision bounds in a `workspace_upsert_card` (`gallery` or `comparison` template) with `expected_etag` optimistic locking.
2. **Candidate**:
   - Search existing CC0 assets first via `cc0_search_assets` (supports `kind`: `model`, `texture`, `hdri`, `all`) and import candidates with `cc0_import_asset`.
   - For Poly Haven CC0 HDRI skies, search with `cc0_search_assets` (`kind: "hdri"`, `source: "polyhaven"`) and import with `cc0_import_asset` (`kind: "hdri"`, `hdri_slug`, `hdri_resolution: "1k"|"2k"`). Apply the returned `visual_profile_patch` (`lighting.sky_mode = "hdri_panorama"` + `lighting.hdri_path`) via `eg_upsert_visual_profile` (Engine Mode) or `project_upsert_visual_profile` (Project Mode).
   - For external multi-part 3D assets (`.glb`/`.obj`/`.fbx`), assemble parts into a single normalized `.glb` via `entity_assemble_parts` with per-part `{name, path, offset, rotation_deg, scale, parent}` socket transforms. Preserve canonical names (`Torso`, `Head`, `ArmL`, `ArmR`, `LegL`, `LegR`, plus secondary-motion parts such as `Hat`, `Cape`, `Tail`, `Weapon`) so Godot `EntityModelLoader` procedural animation and secondary motion work out of the box; pass `bake_pbr: true` to bake combined AO & Normal maps.
   - For custom voxel/3D models, check `entity_get_3d_status` and generate candidates via `entity_generate_3d_voxel` or `entity_upsert_blueprint_and_build`.
   - Record every take as a `candidate` item in `workspace_upsert_card`; never delete or silently overwrite prior takes.
3. **Review & Rejection**:
   - Inspect geometry and scale using `entity_inspect_3d_model` (4-view contact sheet) and `godot_capture_screenshot` (requires live Godot Editor bridge `:18085`; when offline, fall back to `entity_inspect_3d_model` + `project_validate`).
   - Mark rejected takes `status: "rejected"` with a `review_note`; keep them in the card history.
4. **Implemented & Verified**:
   - Register the accepted asset via `eg_upsert_block` / `eg_upsert_entity` (or `project_upsert_block` in project mode).
   - Reimport with `godot_reimport_assets` (**Engine Dev Mode only**; in **Project Mode**, use `godot_reload_project`), verify with `eg_run_verify` (**Engine Dev Mode only**) / `project_validate` (**Project Mode**), and run `workspace_verify_delivery`.
5. **Accepted**: Only after `workspace_verify_delivery` passes (`visual_approved` + `engine_ready`) may the item be promoted to `accepted` / `integrated`.
