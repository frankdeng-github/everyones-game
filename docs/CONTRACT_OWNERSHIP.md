# Everyone's Game v0.2 Contract Ownership

## Milestone 1 (Active)
- `voxel-data` (`rust/crates/voxel-data/*`, `data/*`): Data-driven schemas, `ResourceId`, `TagRegistry`, `DataComponentMap`, `DataPackLoader`, `.egr` `RegionStore`, `WorldMetaSave`, `DataFixer`.

## Milestone 2/3 Frozen 6-Crate Ownership Matrix

| Crate / Layer | Owned Paths | Forbidden Dependencies |
|---|---|---|
| `voxel-data` | `rust/crates/voxel-data/*`, `data/*` | `voxel-world`, `voxel-protocol`, `voxel-server`, `voxel-client`, `voxel-gdext`, `godot` |
| `voxel-world` | `rust/crates/voxel-world/*` | `voxel-protocol`, `voxel-server`, `voxel-client`, `voxel-gdext`, `godot` |
| `voxel-protocol` | `rust/crates/voxel-protocol/*` | `voxel-server`, `voxel-client`, `voxel-gdext`, `godot` |
| `voxel-server` | `rust/crates/voxel-server/*` | `voxel-client`, `voxel-gdext`, `godot` |
| `voxel-client` | `rust/crates/voxel-client/*` | `voxel-server`, `voxel-gdext`, `godot` |
| `voxel-gdext` | `rust/crates/voxel-gdext/*` | `rand::`, `tokio::`, `std::fs::write` (thin bridge only) |
| `godot` | `godot/scenes/*`, `godot/scripts/*`, `godot/project.godot` | `OS.execute`, direct simulation rules or chunk persistence |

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
