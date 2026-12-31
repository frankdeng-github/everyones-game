---
name: gameplay-visual-review
description: Conduct structured visual and runtime reviews of gameplay scenes using Godot screenshots, error checks, and comparison cards.
---

# Gameplay Visual Review

Verify that implemented gameplay, UI, and assets match `DESIGN.md` (`Sunlit Cedar & Terracotta Fieldcraft`) before acceptance.

## Workflow
1. **Capture & Inspect**:
   - Check `godot_get_status`, `godot_get_scene_tree`, `godot_get_runtime_errors`, and active visual parameters via `eg_get_visual_profile` (or `project_get_visual_profile` in Project Mode).
   - Audit all 5 visual/feel dimensions (Lighting & SSAO, Stylized PBR & Micro-Noise, Water & GPU Ecology, Tonemap/Bloom/Rim, Camera & Game Feel) across `low` / `medium` / `high` tiers before accepting changes.
   - Capture gameplay and UI states with `godot_capture_screenshot` (requires live Godot Editor bridge `:18085`; when offline, fall back to `entity_inspect_3d_model` 4-view contact sheet + `project_validate`).
2. **Card-Based Review**:
   - Fetch the active review card via `workspace_get_card` (or list all with `workspace_list_cards`).
   - Attach before/after screenshots to a `comparison` or `gallery` card via `workspace_upsert_card` with `expected_etag`.
   - Never silently overwrite prior review takes: mark failed takes `status: "rejected"` with a concrete `review_note` naming exact graphics terms (e.g., exposure overblown, SSAO halo too dark, water foam too wide).
3. **Gate Check**:
   - Run `eg_run_verify` (**Engine Dev Mode only**; in **Project Mode**, use `project_validate` + `godot_reload_project`) and `workspace_verify_delivery`.
   - Only promote to `accepted` when `integrity_verified`, `visual_approved`, and `engine_ready` are all true.
