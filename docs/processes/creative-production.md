# Creative Production Process

`everyones-game` follows the **Sunlit Cedar & Terracotta Fieldcraft** design system (`DESIGN.md`) and separates creative exploration from engine integration.

## 1. Five-Stage Lifecycle
1. **Proposal**: Define scope, palette, and acceptance criteria in a workspace card (`workspace_upsert_card`) before generating assets.
2. **Candidate**: Generate or import multiple takes (`art_generate_routed`, `art_generate_via_gateway`, `entity_generate_3d_voxel`, `entity_upsert_blueprint_and_build`, `audio_generate_sfx`, `cc0_import_asset`) and record each as `status: "candidate"`.
3. **Implemented**: Wire the chosen candidate into the catalog/project (`eg_upsert_*` or `project_upsert_*`) and reimport into Godot (`godot_reimport_assets`, `godot_reload_project`).
4. **Verified**: Capture visual/runtime evidence (`godot_capture_screenshot`, `godot_get_runtime_errors`, `eg_run_verify`, `project_validate`) and run `workspace_verify_delivery`.
5. **Accepted**: Promote to `accepted` / `integrated` only after `workspace_verify_delivery` reports `integrity_verified`, `visual_approved`, and `engine_ready`.

## 2. Non-Destructive Rules
- **Preserve Rejected Takes**: Mark failed takes `status: "rejected"` with a `review_note`; never delete or overwrite them.
- **No Silent Overwrites**: Always pass `expected_etag` to `workspace_upsert_card` and take a `project_create_snapshot` before risky project-mode edits.
