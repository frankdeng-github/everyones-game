---
name: game-level-design
description: Design biomes, maps, structures, and interactive trigger graphs with snapshot safety and headless verification.
---

# Game Level Design

Author playable spaces, biomes, and structures following `DESIGN.md` (`Sunlit Cedar & Terracotta Fieldcraft`).

## Workflow
1. **Snapshot Before Edits**:
   - In project mode, inspect `project_get_manifest` and `project_get_schemas`, then create a restore point via `project_create_snapshot` (`project_list_snapshots` / `project_restore_snapshot` for rollback).
2. **Proposal & Layout**:
   - Document layout goals and sightlines in `workspace_upsert_card` (`expected_etag` required on updates).
3. **Implementation**:
   - Author world data via `eg_upsert_biome`, `eg_upsert_map`, and `eg_upsert_structure`.
   - In project mode, wire interactive spaces with `project_upsert_block`, `project_upsert_container`, `project_upsert_trigger_graph`, and `project_write_rhai_script`.
   - Adjust scene nodes with `godot_add_node`, `godot_update_node_properties`, `godot_delete_node`, and `godot_save_scene` (**Engine Dev Mode only**; in **Project Mode**, author maps/structures via `eg_get_catalog`, `eg_upsert_*`, `project_upsert_*`, `workspace_*`).
4. **Verification**:
   - Reload via `godot_reload_project`, capture views with `godot_capture_screenshot` (requires live Godot Editor bridge `:18085`; when offline, fall back to `entity_inspect_3d_model` 4-view contact sheet + `project_validate`), and check `godot_get_runtime_errors`.
   - Run `project_validate` (**Project Mode**) / `eg_run_verify` (**Engine Dev Mode only**) and `workspace_verify_delivery` before promoting to `accepted`.
