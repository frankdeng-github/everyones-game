---
name: game-vfx-workflow
description: Author, tune, and visually verify particle and shader VFX aligned with Sunlit Cedar & Terracotta Fieldcraft.
---

# Game VFX Workflow

Create tactile, daylight-first VFX aligned with `DESIGN.md` (`Sunlit Cedar & Terracotta Fieldcraft`)—warm dust, terracotta sparks, and readable impact cues without neon-sci-fi clutter.

## Workflow
1. **Proposal**:
   - Define trigger, duration, palette, and target graphics terms (see `visual-polish-terminology`: Emissive Bloom, GPU Particles, Decals, Water Caustics/Foam, Fresnel Rim) in a `workspace_upsert_card` (`comparison` or `gallery` template, using `expected_etag`).
2. **Candidate & Scene Integration**:
   - Prefer tuning typed visual/atmosphere/particle/water parameters first via `eg_get_visual_profile` / `eg_upsert_visual_profile` (Engine Mode) or `project_get_visual_profile` / `project_upsert_visual_profile` (Project Mode), and reload with `godot_reload_project`.
   - Inspect `godot_get_status` and `godot_get_scene_tree`.
   - For custom scene-level nodes in Engine Dev Mode only, use `godot_add_node`, `godot_update_node_properties`, and `godot_save_scene`.
   - Generate supporting 2D sprite/texture candidates if needed via `art_scan_gaps`, `art_media_doctor`, and `art_generate_routed` (or `art_generate_via_gateway`).
3. **Review & Verification**:
   - Capture before/after frames (or `F4` 原画对比 toggle) with `godot_capture_screenshot` (requires live Godot Editor bridge `:18085`; when offline, fall back to `entity_inspect_3d_model` 4-view contact sheet + `project_validate`) and record them in `workspace_upsert_card` (preserve `rejected` takes).
   - Check `godot_get_runtime_errors` and run `eg_run_verify` (**Engine Dev Mode only**; in **Project Mode**, use `project_validate`) + `workspace_verify_delivery` before `accepted`.
