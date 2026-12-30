---
name: game-vfx-workflow
description: Author, tune, and visually verify particle and shader VFX aligned with Sunlit Cedar & Terracotta Fieldcraft.
---

# Game VFX Workflow

Create tactile, daylight-first VFX aligned with `DESIGN.md` (`Sunlit Cedar & Terracotta Fieldcraft`)—warm dust, terracotta sparks, and readable impact cues without neon-sci-fi clutter.

## Workflow
1. **Proposal**:
   - Define trigger, duration, and palette in a `workspace_upsert_card` (`comparison` or `gallery` template, using `expected_etag`).
2. **Candidate & Scene Integration**:
   - Inspect `godot_get_status` and `godot_get_scene_tree`.
   - Add or tune VFX nodes via `godot_add_node`, `godot_update_node_properties`, and `godot_save_scene`.
   - Generate supporting 2D sprite/texture candidates if needed via `art_scan_gaps`, `art_media_doctor`, and `art_generate_routed` (or `art_generate_via_gateway`).
3. **Review & Verification**:
   - Capture before/after frames with `godot_capture_screenshot` and record them in `workspace_upsert_card` (preserve `rejected` takes).
   - Check `godot_get_runtime_errors` and run `eg_run_verify` + `workspace_verify_delivery` before `accepted`.
