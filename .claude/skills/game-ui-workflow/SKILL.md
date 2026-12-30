---
name: game-ui-workflow
description: Build and review player-facing UI adhering to Sunlit Cedar & Terracotta Fieldcraft tokens, typography, and motion rules.
---

# Game UI Workflow

Design and verify UI scenes strictly against `DESIGN.md` (`Sunlit Cedar & Terracotta Fieldcraft`).

## Design Tokens & Rules
- **Palette**: Warm Parchment `#F4EFE6`, Deep Cedar Espresso `#2B241D`, Planed Cedar Slot `#3B3127`, Terracotta `#C85A32`, Moss Sage `#5B7A5E`, Sunlit Amber `#D49B38`.
- **Anti-Cliché**: Zero neon-cyan/purple gradients, zero dark-glassmorphism blur slabs, zero programmer jargon (`FPS`, `Chunks`, `Tick`, `snake_case` IDs) on player-facing surfaces.
- **Motion**: `0ms` instant snap for `100+/day` actions (hotbar `1-9`, crosshair); `140ms` ease-out enter / `100ms` ease-in exit for modals; `0.97` press scale; zero perpetual idle loops.

## Workflow
1. **Proposal & Mockup**:
   - Record UI proposals and `comparison` screenshots in `workspace_upsert_card` (`expected_etag` for updates; keep `rejected` takes).
2. **Scene Authoring**:
   - Inspect `godot_get_scene_tree` and `godot_get_status`.
   - Edit UI nodes via `godot_add_node`, `godot_update_node_properties`, `godot_delete_node`, and `godot_save_scene` (**Engine Dev Mode only**; in **Project Mode**, author data/UI configs via `eg_get_catalog`, `eg_upsert_*`, `project_upsert_*`, `workspace_*`, and reload with `godot_reload_project`).
3. **Visual & Runtime Verification**:
   - Capture screenshots with `godot_capture_screenshot` (requires live Godot Editor bridge `:18085`; when offline, fall back to `entity_inspect_3d_model` 4-view contact sheet + `project_validate`) and check `godot_get_runtime_errors`.
   - Run `eg_run_verify` (**Engine Dev Mode only**; in **Project Mode**, use `project_validate`) and `workspace_verify_delivery` before marking `accepted`.
