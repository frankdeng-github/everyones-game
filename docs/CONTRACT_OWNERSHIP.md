# everyones-game — 5-Crate Contract Ownership

## 5-Crate Ownership Matrix

| Crate / Layer | Owned Paths | Forbidden Dependencies |
|---|---|---|
| `voxel-schema` | `rust/crates/voxel-schema/*`, `data/*`, `sample_project/*` | `voxel-core`, `voxel-mesher`, `voxel-scripting`, `voxel-godot`, `godot`, `rhai` |
| `voxel-core` | `rust/crates/voxel-core/*` | `voxel-mesher`, `voxel-scripting`, `voxel-godot`, `godot`, `GreedyMesher`, `ChunkMeshData` |
| `voxel-mesher` | `rust/crates/voxel-mesher/*` | `voxel-scripting`, `voxel-godot`, `godot` |
| `voxel-scripting` | `rust/crates/voxel-scripting/*` | `voxel-mesher`, `voxel-godot`, `godot` |
| `voxel-godot` | `rust/crates/voxel-godot/*` | `rand::`, `tokio::`, `std::fs::write` (thin bridge only) |
| `godot` | `godot/scenes/*`, `godot/scripts/*`, `godot/runtime/*`, `godot/studio/*`, `godot/project.godot` | `OS.execute`, direct simulation rules or chunk persistence; `godot/runtime/` bans `res://studio/` |

## M1 Phase 1 Parallel Ownership (Workbench Entities & Maps)
- **Frozen Phase 0 Contracts (Read-Only in Phase 1)**: `rust/crates/voxel-data/*`, `data/*`, `assets/*`, `rust/crates/voxel-world/Cargo.toml`, `tests/test_asset_pipeline.py`.
- `preview` (`feat/m1-preview`): `rust/crates/voxel-world/src/{preview.rs,bin/map_preview.rs,terrain.rs,lib.rs}`, `rust/crates/voxel-world/tests/voxel_world_tests.rs`.
- `backend` (`feat/m1-backend`): `services/multiplayer/internal/{protocol/types.go,registry/store*.go,gateway/server.go,gateway/workbench*.go}`.
- `frontend` (`feat/m1-frontend`): `services/multiplayer/internal/gateway/web/{index.html,styles.css,app.js}`.
- `launcher` (`feat/m1-launcher`): `scripts/launcher.py`, `tests/test_launcher.py`.

## M2 Phase 1 Parallel Ownership (Map Presets & Structures 3D Runtime)
- **Frozen Phase 0 Contracts (Read-Only in Phase 1)**: `rust/crates/voxel-data/*`, `rust/crates/voxel-protocol/*`, `data/*`, `assets/*`.
- `world` (`feat/m2-world`): `rust/crates/voxel-world/src/{structure.rs,terrain.rs,lib.rs}`, `rust/crates/voxel-world/tests/voxel_world_tests.rs`.
- `server` (`feat/m2-server`): `rust/crates/voxel-server/src/{gen_pool.rs,server.rs,commands.rs}`, `rust/crates/voxel-server/tests/voxel_server_tests.rs`.
- `godot` (`feat/m2-godot`): `rust/crates/voxel-gdext/src/world_node.rs`, `godot/scripts/{world/world_controller.gd,ui/hud_controller.gd,verify_headless.gd}`.

## M3 Phase 1 Parallel Ownership (Entities, AI, Combat & Dynamic Sprites)
- **Frozen Phase 0 Contracts (Read-Only in Phase 1)**: `rust/crates/voxel-data/*`, `rust/crates/voxel-protocol/*`, `data/*`, `assets/*`.
- `m3-server` (`feat/m3-server`): `rust/crates/voxel-server/src/{entities.rs,lib.rs,server.rs,commands.rs}`, `rust/crates/voxel-server/tests/voxel_server_tests.rs`.
- `m3-godot-world` (`feat/m3-godot-world`): `godot/scripts/entities/entity_visual.gd`, `godot/scripts/{world/world_controller.gd,player/player_controller.gd}`, `godot/project.godot`.
- `m3-godot-hud` (`feat/m3-godot-hud`): `godot/scripts/ui/{hud_controller.gd,ui_catalog.gd}`, `godot/scripts/verify_headless.gd`.

## M4 Phase 1 Parallel Ownership (All-Sector AI + CreateArt Bridge + Godot MCP)
- **Frozen Phase 0 Contracts (Read-Only in Phase 1)**: `assets/manifest.json`, `tools/assets/generate_starter_pixels.py`, `tests/test_asset_pipeline.py`, `data/*`, `scripts/arch_guard.py`, `scripts/verify*.py`.
- `art-bridge` (`feat/m4-art-bridge`): `tools/assets/create_art_bridge.py`, `tools/assets/sync_assets.py`, `tests/test_create_art_bridge.py`.
- `godot-mcp` (`feat/m4-godot-mcp`): `godot/addons/eg_mcp_bridge/*`, `godot/project.godot`, `tools/mcp/everyones_game_mcp.py`, `.mcp.json`, `scripts/install_mcp_config.py`, `tests/test_mcp_server.py`.
- `wb-backend` (`feat/m4-wb-backend`): `services/multiplayer/internal/gateway/workbench.go`, `services/multiplayer/internal/gateway/workbench_ai.go`, `services/multiplayer/internal/gateway/workbench_test.go`.
- `wb-ui` (`feat/m4-wb-ui`): `services/multiplayer/internal/gateway/web/{index.html,styles.css,app.js}`, `godot/scripts/ui/ui_catalog.gd`.

## M1 Phase 1 Parallel Ownership (Project API, Snapshot & Project-Sandboxed AI/MCP)
- **Frozen Phase 0 Contracts**: `sample_project/*`, `rust/crates/voxel-schema/*`, `scripts/arch_guard.py`.
- `assets-bridge-docs` (`feat/m1-assets-bridge`): `tools/assets/{create_art_bridge.py,entity_3d_pipeline.py}`, `tests/{test_create_art_bridge.py,test_entity_3d_pipeline.py}`, `godot/addons/eg_mcp_bridge/{plugin.gd,bridge_ops.gd}`, `docs/{CONTRACT_OWNERSHIP.md,ARCHITECTURE.md}`.
- `wb-project-api`: `services/multiplayer/internal/gateway/*` (Project API, Snapshot endpoints, project-scoped workbench).
- `mcp-sandbox`: `tools/mcp/everyones_game_mcp.py`, `tests/test_mcp_server.py` (Project-sandboxed MCP tools & `reload_project` bridge client).

## M2 Phase 1 Parallel Ownership (Runtime Shell, RID Rendering & Rust AABB)
- `m2-runtime-ui` (`feat/m2-runtime-ui`): `godot/runtime/*`, `godot/scripts/player/player_controller.gd`, `godot/scripts/world/world_controller.gd`, `godot/scripts/verify_headless.gd`, `docs/{ARCHITECTURE.md,CONTRACT_OWNERSHIP.md,FEATURE_MAP.md}`.

## M3 Phase 1 Parallel Ownership (Godot Native Studio Workbench & AI Dock)
- `m3-rust-editor-bridge` (`feat/m3-rust-editor-bridge`): `rust/crates/voxel-godot/src/editor_bridge.rs`, `rust/crates/voxel-godot/src/lib.rs`, `rust/crates/voxel-schema/*`.
- `m3-studio-project-schema` (`feat/m3-studio-project-schema`): `godot/studio/project_hub/*`, `godot/studio/inspector/*`, `godot/studio/net/*`.
- `m3-studio-viewport` (`feat/m3-studio-viewport`): `godot/studio/viewport/*`.
- `m3-studio-ai-dock` (`feat/m3-studio-ai-dock`): `godot/studio/ai_dock/*`.
- `m3-studio-shell-tests` (`feat/m3-studio-shell-tests`): `godot/studio/main_window.{tscn,gd}`, `godot/scripts/verify_studio_headless.gd`, `scripts/launcher.py`, `tests/test_launcher.py`, `docs/{ARCHITECTURE.md,CONTRACT_OWNERSHIP.md,FEATURE_MAP.md}`.

## M4 Phase 1 Parallel Ownership (Trigger Graph, Rhai Editor & Dynamic Container HUD)
- `m4-studio-graph-hud` (`feat/m4-studio-graph-hud`): `godot/studio/graph_editor/**`, `godot/studio/main_window.{tscn,gd}`, `godot/runtime/hud_and_menus.gd`, `godot/scripts/verify_studio_headless.gd`, `docs/{ARCHITECTURE.md,CONTRACT_OWNERSHIP.md,FEATURE_MAP.md}`.


## M5 Ownership
- `godot/studio/export_dialog/export_dialog.gd` (`StudioExportDialog`) — Studio export UI (`game_data` / `pck`).
- `services/multiplayer/` — Go stdlib-only multiplayer control plane (lobby, node registry, signed join tickets).
- `godot/runtime/multiplayer_client.gd` — Runtime multiplayer client.

## Phase A Parallel Ownership (Media Router, Pixel Refine & Bridge Integration)
- **Frozen Phase 0 Contracts (Read-Only in Phase 1)**: `tools/assets/phase_a_contracts.py`, `tools/assets/sync_assets.py`, `assets/manifest.json`, `data/*`, `scripts/arch_guard.py`, `scripts/verify.py`, `scripts/verify.sh`.
- **Wave 1**:
  - `pixel-refine` (`feat/phase-a-pixel-refine`): `tools/assets/pixel_refine.py`, `tests/test_pixel_refine.py`
  - `media-router` (`feat/phase-a-media-router`): `tools/assets/media_router.py`, `tests/test_media_router.py`
  - `export-docs` (`feat/phase-a-export-docs`): `scripts/export_project.py`, `tests/test_export_pipeline.py`, `docs/ART_SPEC.md`, `docs/ARCHITECTURE.md`, `assets/LICENSE-ASSETS.md`, `AI_DISCLOSURE.md`
- **Wave 2 (Branched from Merged Wave 1)**:
  - `bridge-mcp` (`feat/phase-a-bridge-mcp`): `tools/assets/create_art_bridge.py`, `tests/test_create_art_bridge.py`, `tools/mcp/everyones_game_mcp.py`, `tests/test_mcp_server.py`, `tests/test_project_mcp_sandbox.py`

## Phase B Parallel Ownership (3D Voxel White-Box Orthographic Skin Projection)
- **Frozen Phase 0 Contracts (Read-Only in Phase B)**: `tools/assets/phase_b_contracts.py`, `tools/assets/phase_a_contracts.py`, `tools/assets/pixel_refine.py`, `tools/assets/media_router.py`, `tools/assets/blender_voxel_builder.py`, `tools/assets/model_inspector.py`.
- **Wave 1**:
  - `whitebox-renderer` (`feat/phase-b-whitebox-renderer`): `tools/assets/voxel_whitebox_render.py`, `tests/test_voxel_whitebox_render.py`
  - `atlas-projector` (`feat/phase-b-atlas-projector`): `tools/assets/voxel_texture_projector.py`, `tests/test_voxel_texture_projector.py`
- **Wave 2 (Branched from Merged Wave 1)**:
  - `pipeline-mcp-b` (`feat/phase-b-pipeline-mcp`): `tools/assets/entity_3d_pipeline.py`, `tests/test_entity_3d_pipeline.py`, `tools/mcp/everyones_game_mcp.py`, `tests/test_mcp_server.py`, `tests/test_project_mcp_sandbox.py`, `docs/ART_SPEC.md`, `docs/ARCHITECTURE.md`


## Phase C Parallel Ownership (CC0 Rigged Characters, Armature Normalization & Godot AnimationPlayer)

### Frozen Read-Only Contracts (Do NOT edit in Phase 1)
- `tools/assets/phase_c_contracts.py` (`PRESERVE_RIG_MODES`, `DEFAULT_PRESERVE_RIG`, `CANONICAL_ANIM_STATES`, `ANIM_CLIP_PATTERNS`, `CC0_RIGGED_PACK_IDS`, `RiggedNormalizeStats`)
- `tools/assets/model_inspector.py`
- `godot/scripts/entities/entity_visual.gd`
- `godot/scripts/companions/companion_visual.gd`
- `godot/scripts/player/player_controller.gd`
- `scripts/arch_guard.py`

### Wave 1
- **`blender-rig`**:
  - `tools/assets/blender_voxel_builder.py`
  - `tools/assets/entity_3d_pipeline.py`
  - `tests/test_entity_3d_pipeline.py`
- **`godot-anim`**:
  - `godot/scripts/entities/entity_model_loader.gd`
  - `godot/scripts/verify_headless.gd`

### Wave 2 (after Wave 1 merge)
- **`cc0-mcp-docs`**:
  - `tools/assets/cc0_asset_library.py`
  - `tests/test_cc0_asset_library.py`
  - `tools/mcp/everyones_game_mcp.py`
  - `tests/test_mcp_server.py`
  - `tests/test_project_mcp_sandbox.py`
  - `docs/ART_SPEC.md`
  - `docs/ARCHITECTURE.md`
  - `assets/LICENSE-ASSETS.md`


## Phase D Hardening (End-to-End Rigged 3D, Blender/Godot Verification & CC0 Coherence)
- `tools/assets/blender_voxel_builder.py` & `tests/test_entity_3d_pipeline.py`: exclude `glTF_not_exported` helper meshes, enforce `export_animations=False, export_skins=False` when `--preserve-rig never`, and add real Blender rigged `.glb` E2E test.
- `godot/scripts/entities/entity_model_loader.gd` & `godot/scripts/verify_headless.gd`: add `ANIM_CLIP_PATTERNS` synonym resolution (`resolve_clip_name`), `load_model_from_path`, 0.15s crossfade, bidirectional `walk`/`run` fallback, and duplicate-instance headless verification.
- `tools/assets/cc0_asset_library.py`, `tools/mcp/everyones_game_mcp.py`, `tests/test_cc0_asset_library.py`, `tests/test_mcp_server.py`: align `rigged_catalog` search/import, `local_catalog` rigged metadata, and MCP `cc0_search_assets` filters.

## Wave 1 Parallel Ownership (Skills, Workspace Cards, Delivery Manifest & Export Guards)

### Frozen Read-Only Contracts (Do NOT edit in Phase 1)
- `tools/assets/wave1_workspace_contracts.py`
- `.gitignore`

### Phase 1 Parallel Workers
- **`w1-skills-docs` (`feat/w1-skills-docs`)**:
  - `.agents/skills/**`, `.claude/skills/**`, `scripts/sync_skills.py`, `docs/processes/*`, `memory/MEMORY.md`, `scripts/generate_third_party_notices.py`, `THIRD_PARTY_NOTICES.txt`, `tests/test_skills_sync.py`
- **`w1-cards-delivery` (`feat/w1-cards-delivery`)**:
  - `tools/assets/workspace_cards.py`, `tools/assets/delivery_manifest.py`, `tools/mcp/everyones_game_mcp.py`, `sample_project/workspace/**`, `tests/test_workspace_cards_and_delivery.py`, `tests/test_project_mcp_sandbox.py`
- **`w1-export-guards` (`feat/w1-export-guards`)**:
  - `scripts/export_project.py`, `scripts/verify.py`, `scripts/arch_guard.py`, `tests/test_export_pipeline.py`

## Wave 2 Parallel Ownership (Go Workspace Cards, File Activity/Diff & Fresh-Chat Handoff)

### Frozen Read-Only Contracts (Do NOT edit in Phase 1)
- `services/multiplayer/internal/workspacecards/contracts.go`
- `services/multiplayer/internal/workbenchai/wave2_types.go`
- `services/multiplayer/go.mod`

### Phase 1 Parallel Workers
- **`w2-cards` (`feat/w2-cards`)**:
  - `services/multiplayer/internal/workspacecards/{schema.go,delivery.go,service.go,service_test.go}`
- **`w2-activity` (`feat/w2-activity`)**:
  - `services/multiplayer/internal/workbenchai/parsers/{parsers.go,parsers_test.go}`, `services/multiplayer/internal/workbenchai/{file_activity.go,file_activity_test.go}`
- **`w2-handoff` (`feat/w2-handoff`)**:
  - `services/multiplayer/internal/workbenchai/{handoff.go,handoff_test.go,project_ai.go,project_ai_test.go}`

## Wave 3 Parallel Ownership (Web Review Board, File Activity/Handoff UI & Godot Studio Integration)

### Frozen Read-Only Contracts (Do NOT edit in Phase 1)
- `services/multiplayer/internal/gateway/web/js/state.js`
- `services/multiplayer/go.mod`

### Phase 1 Parallel Workers
- **`w3-cards` (`feat/w3-cards`)**:
  - `services/multiplayer/internal/gateway/web/js/cards.js`, `services/multiplayer/internal/gateway/web/cards.css`
- **`w3-activity` (`feat/w3-activity`)**:
  - `services/multiplayer/internal/gateway/web/js/activity.js`, `services/multiplayer/internal/gateway/web/activity.css`, `services/multiplayer/internal/gateway/web/js/ai.js`
- **`w3-godot` (`feat/w3-godot`)**:
  - `godot/studio/studio_api_client.gd`, `godot/studio/ai_dock/ai_dock_panel.gd`, `godot/scripts/verify_studio_headless.gd`, `docs/ARCHITECTURE.md`, `docs/FEATURE_MAP.md`

## Project Sandbox & Skill Routing Ownership
- **Frozen Phase 0 Contracts (Read-Only in Phase 1)**:
  - `services/multiplayer/internal/config/config.go`
  - `services/multiplayer/internal/workbenchai/contracts.go`
  - `tools/assets/wave1_workspace_contracts.py`
  - `docs/CONTRACT_OWNERSHIP.md`
- **Phase 1 Parallel Workers**:
  - `go-ai-sandbox` (`feat/sandbox-go-ai`): `services/multiplayer/internal/workbenchai/{ai.go,ai_test.go,project_ai.go,project_ai_test.go,skills.go,skills_test.go}`
  - `go-gateway-web` (`feat/sandbox-go-web`): `services/multiplayer/internal/gateway/{server.go,workbench_test.go}`, `services/multiplayer/internal/workbench/{workbench.go,workbench_3d.go,workbench_test.go}`, `services/multiplayer/internal/gateway/web/{index.html,app.js,styles.css,js/{state.js,ai.js,catalog.js,entity3d.js,map.js,structure.js,art.js,sprite.js}}`, `scripts/launcher.py`, `tests/test_launcher.py`
  - `mcp-and-skills` (`feat/sandbox-mcp-skills`): `tools/mcp/everyones_game_mcp.py`, `tests/{test_project_mcp_sandbox.py,test_mcp_server.py,test_skills_sync.py}`, `.agents/skills/*/SKILL.md`, `.claude/skills/*/SKILL.md`, `scripts/sync_skills.py`
  - `godot-studio-fix` (`feat/sandbox-godot-studio`): `godot/studio/{ai_dock/ai_dock_panel.gd,studio_api_client.gd}`, `godot/scripts/verify_studio_headless.gd`

## Ponytail Audit Remediation Ownership

Phase 1 parallel `/swarm` slices for `ponytail-audit` remediation (`contract/ponytail-audit-fixes`):

- `audit-go`: `services/multiplayer/` (activity snapshot paths, `ClaudeParser` `FileOps`, `HandleLine` decomposition, `project_ai.go` 409 lock / stderr / SSE ping, `workspacecards/service.go` mutex, `RestoreSnapshot` atomicity, `handleExportProject` path containment, `main.go` ticker shutdown).
- `audit-py-mcp`: `tools/mcp_server/` and `scripts/export_project.py` (`validate_project` with `extends_base_pack`, `create_art_bridge.py` `generate_single` decomposition, `godot_bridge.py` / `catalog_ops.py` / `asset_ops.py` complexity reduction).
- `audit-py-assets`: `tools/assets/` (`entity_3d_pipeline.py` <-> `voxel_texture_projector.py` import cycle elimination, `material_pipeline.py` & `mesh_pipeline.py` complexity reduction).
- `audit-rust`: `crates/` (`voxel-mesher` / `voxel-core` / `voxel-godot` complexity reduction).
- `audit-godot`: `godot/studio/` (`studio_context.gd` `base_pack_path` preservation, `main_window.gd` `_on_project_mutated`, `viewport_panel.gd` `base_pack.is_empty()`, `inspector_panel.gd` `refresh_catalog` & `request_ai_help`).

## Voxel Brief, Chipsets, Checklist & Gap Guidance Ownership

Phase 1 parallel `/swarm` slices (`contract/brief-chipsets-gaps`):

- **Frozen Phase 0 Contracts (Read-Only in Phase 1)**:
  - `tools/assets/wave1_workspace_contracts.py`
  - `services/multiplayer/internal/workspacecards/contracts.go`
  - `services/multiplayer/internal/workbenchai/contracts.go`
  - `docs/CONTRACT_OWNERSHIP.md`
- **Phase 1 Exclusive Writable Slices**:
  - `brief-skills` (`feat/brief-skills`): `.agents/skills/game-concept-and-brief/**`, `.agents/skills/feature-handoff/SKILL.md`, `.agents/skills/workspace-authoring/SKILL.md`, `.claude/skills/**`, `sample_project/workspace/context/brief.md`, `sample_project/workspace/2026-12-30_smelter-hub/handover.card.json`.
  - `brief-py-mcp` (`feat/brief-py-mcp`): `tools/assets/workspace_cards.py`, `tools/assets/project_gap_scanner.py`, `tools/mcp/everyones_game_mcp.py`, `tests/test_project_gaps_and_brief.py`, `tests/test_skills_sync.py`.
  - `brief-go` (`feat/brief-go`): `services/multiplayer/internal/workspacecards/{schema.go,service.go,gaps.go,service_test.go}`, `services/multiplayer/internal/workbenchai/{handoff.go,skills.go,skills_test.go,handoff_test.go}`.
  - `brief-web-godot` (`feat/brief-web-godot`): `services/multiplayer/internal/gateway/web/{cards.css,js/{cards.js,state.js}}`, `godot/studio/{studio_api_client.gd,ai_dock/ai_dock_panel.gd}`, `godot/scripts/verify_studio_headless.gd`.
