---
name: character-voxel-and-rig
description: Author and validate voxel characters, skins, and entity blueprints with visual comparison cards and non-destructive iteration.
---

# Character Voxel & Rig

Produce voxel characters and articulated entities aligned with `DESIGN.md` (`Sunlit Cedar & Terracotta Fieldcraft`).

## Workflow
1. **Proposal & Reference**:
   - Create a `comparison` or `gallery` card via `workspace_upsert_card` documenting proportions, warm cedar/terracotta palette, and animation states.
2. **Candidate Generation**:
   - Check pipeline readiness with `entity_get_3d_status`.
   - Build or update voxel blueprints using `entity_upsert_blueprint_and_build` or `entity_generate_3d_voxel`.
   - Project character skins with `entity_project_voxel_skin`.
   - Store each iteration as a separate `candidate` entry in `workspace_upsert_card` (pass `expected_etag`; preserve `rejected` takes).
3. **Inspection & Godot Integration**:
   - Inspect mesh bounds and rig attachment points via `entity_inspect_3d_model`.
   - Reimport into Godot with `godot_reimport_assets` (**Engine Dev Mode only**; in **Project Mode**, use `godot_reload_project`), inspect `godot_get_scene_tree`, and capture turntables via `godot_capture_screenshot` (requires live Godot Editor bridge `:18085`; when offline, fall back to `entity_inspect_3d_model` 4-view contact sheet + `project_validate`).
4. **Verification & Acceptance**:
   - Register entity metadata with `eg_upsert_entity`.
   - Run `eg_run_verify` (**Engine Dev Mode only**; in **Project Mode**, use `project_validate`) and `godot_get_runtime_errors` to confirm zero runtime warnings.
   - Finalize delivery with `workspace_verify_delivery` before marking `accepted`.
