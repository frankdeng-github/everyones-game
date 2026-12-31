# everyones-game — 5-Crate Architecture

> **Status**: 5-Crate architecture (`voxel-schema`, `voxel-core`, `voxel-mesher`, `voxel-scripting`, `voxel-godot`).

## 1. Schema Plane (`data/*.json`, `data/tags/*.json` + `voxel-schema`)

All JSON files use `#[serde(deny_unknown_fields)]`.

### `ResourceId`, `TagRegistry`, `DataComponentMap`, `DataPackLoader`
- `ResourceId` (`<namespace>:<path>`, default namespace `everyones_game`): deserialization accepts short keys (`"oak_log"`) and normalizes to `"everyones_game:oak_log"`; serialization and saves always emit full `"ns:path"`.
- `TagRegistry` (`data/tags/{blocks,items,biomes,entities}.json`): supports nested `#namespace:tag` expansion with cycle detection. Recipe inputs support both exact items and `#tag` references.
- `DataComponentMap` / `ItemStack`: sparse per-stack `BTreeMap<ResourceId, DataComponentValue>` with strict stacking equality (`item` + `components`).
- `DataPackLoader::load(base_dir, overlay_dirs)`: deterministic multi-pack overlay preserving sequential runtime block IDs.

### `.egr` Region Storage & `DataFixer`
- Region files: `dimensions/<ns>/<path>/regions/r.<rx>.<ry>.<rz>.egr` (`8×4×8 = 256` chunks per region, `EGRG` header + 256-slot `(offset, len, crc32)` table + atomic `.egr.tmp` → `sync_all()` → `rename()`).
- Chunk v2 payload (`EGC2`): `ResourceId` string palette + RLE + optional `light` & `state_meta` extension sections + trailing IEEE CRC32.
- World metadata: `world_meta.json` (`WorldMetaSave` with `schema_version = 2`, seed, tick_count, player, companions, beacons, camp_stockpile).
- `DataFixer`: migrates `v1 -> v2` `world_meta.json` and provides read-only fallback/migration from legacy `chunk_<x>_<y>_<z>.egmc`.

---

## 2. 5-Crate Contracts

### `voxel-core` (simulation, world, physics, protocol; NO meshing, NO scripting, NO Godot)
- `DimensionId(ResourceId)` (default `everyones_game:overworld`), `DimChunkPos { dim, pos }`.
- `ChunkData`, `TerrainGenerator`, `raycast_voxel`, `phys::Aabb`, `sweep_aabb`.
- `protocol` (`ClientPacket` / `ServerPacket` / `PROTOCOL_VERSION`), `IntegratedServer`, `ChunkTicketManager`, `ClientWorld`.

### `voxel-mesher` (pure Rust greedy mesher; NO scripting, NO Godot)
- Multi-threaded `GreedyMesher` + AO, `ChunkMeshData`.

### `voxel-scripting` (Rhai scripting runtime; NO meshing, NO Godot)
- Sandboxed Rhai script engine & world hooks.

### `voxel-godot` (`OurWorld` Node3D; ONLY crate importing `godot 0.5.6`)
- Thin GDExtension bridge (`libvoxel_godot.so`, `godot/addons/voxel_runtime.gdextension`).
- `ClientPacket` / `ServerPacket` (zero-copy `Arc<ChunkData>` on `LocalTransport::pair()`, `BlockDelta`, `WorldSnapshot`, `RunCommand` / `CommandOutput`).
- `ClientTransport` / `ServerTransport` traits.

### `voxel-server` (replaces `voxel-sim` server; NO meshing, NO Godot)
- `IntegratedServer`: 20 TPS authoritative loop, `DimensionWorld` map, `ChunkTicketManager` (load/unload tickets), async `RegionStore` I/O, `CommandDispatcher` (`/tp`, `/give`, `/setblock`, `/save`, `/companion`, `/dim`, `/help`), `CompanionBrain`.

### `voxel-client` (pure Rust client; NO server, NO Godot)
- `GreedyMesher` (moved from `voxel-core`, keeping `< 2.0 ms/chunk` release budget), `MeshPool`, `ClientWorld` (read-only chunk cache, neighbor re-meshing, client-side DDA raycast, unload queue).

### `voxel-gdext` (`OurWorld` Node3D; ONLY crate importing `godot 0.5.6`)
- Connects `IntegratedServer` ↔ `LocalTransport` ↔ `ClientWorld`, throttles GPU mesh uploads (`<= 4 chunks/frame`), frees unloaded chunk nodes, and exposes `execute_command` + `command_output` signal.

---

## 3. M1 Project API, Snapshot & Project-Sandboxed AI/MCP Contracts

### Project API & Snapshots
- **Project Directory Layout**: A self-contained project `<project>/` holds `blocks/*.json`, `entities/*.json`, `items/*.json`, and `assets/` (including `assets/manifest.json`, `assets/textures/blocks/`, `assets/sprites/`, `assets/concepts/entities/`, `assets/models/entities/`).
- **Snapshot Contract**: Project snapshots capture immutable point-in-time copies of project metadata, definitions (`blocks/`, `entities/`), and `assets/` without mutating repo-level `data/` or `assets/`.

### Project-Sandboxed AI / Asset Pipelines / Godot MCP Bridge
- **Asset Pipelines (`--project <path>`)**: `tools/assets/create_art_bridge.py` and `tools/assets/entity_3d_pipeline.py` accept optional `--project <path>`. When provided, all scanning, enqueueing, syncing, 2D/3D generation, and `manifest.json` updates are strictly sandboxed under `<project>/` (`<project>/assets/`, `<project>/blocks/`, `<project>/entities/`) without touching repo-level `assets/` or `data/`. When omitted, default `--root` behavior is preserved.
- **Godot Editor Bridge (`reload_project`)**: `godot/addons/eg_mcp_bridge/plugin.gd` & `bridge_ops.gd` expose `reload_project` (`args: {project_path?: string}`), which triggers `EditorFileSystem.scan()` and, if the edited scene root (or descendant `OurWorld`) implements `init_project`, invokes hot reload and returns `{ok: true, op: "reload_project", project_path, reloaded_world}`.

---

## 4. M2 Standalone Runtime Shell & RID-Only Rendering
- **Self-Contained `godot/runtime/`**: `main_runtime.tscn` with `VoxelWorldBridge`, `RuntimeWorldRenderer` (`world_renderer.gd`), `RuntimePlayerController` (`player_controller.gd`), and `RuntimeHudAndMenus` (`hud_and_menus.gd`). Zero `res://studio/` imports, zero `OS.execute`, zero hardcoded `/tmp/`.
- **RID-Only Rendering & Rust AABB Physics**: `VoxelWorldBridge` renders chunks via `RenderingServer` RIDs (`get_chunk_node_count() == 0`). Player movement in both `RuntimePlayerController` and `PlayerController` steps through `move_player_aabb(pos, 0.7, 1.75, delta_move)` when available.
- **Hot-Reload**: `RuntimeWorldRenderer` and `WorldController` connect to `project_reloaded` to rebuild `Texture2DArray` on `_terrain_material` live.

---

## 5. M3 Godot Native Studio Workbench & AI Dock
- **Studio Shell (`godot/studio/main_window.{tscn,gd}`)**: Docks `ProjectHubPanel`, `ViewportPanel`, `InspectorPanel`, and `AiDockPanel` with a top Studio toolbar (project badge, Switch Project, Hot Reload, Run Validate, Play Runtime notice, Export M5 placeholder) and defaults to `sample_project`.
- **Editor Bridge & Schema-Driven Inspector**: `EditorToolBridge` exposes `export_schemas_json()` (all 10 `voxel-schema` types) and `SchemaFormBuilder` builds/round-trips JSON forms without `OS.execute`.
- **RID Studio Viewport & AI SSE Dock**: `ViewportPanel` uses RID-only chunk rendering (`get_chunk_node_count() == 0`) with box brush + undo/redo; `AiDockPanel` + `StudioApiClient` stream SSE updates for sector generation.
- **Launcher & Headless E2E**: `python3 scripts/launcher.py studio` starts the Go backend and opens `res://studio/main_window.tscn`; `godot/scripts/verify_studio_headless.gd` verifies the Studio shell, schemas, RID viewport, and SSE parsing headlessly.

---

## 6. M4 Trigger Graph, Rhai Scripting & Dynamic Container HUD
- **Graph & Rhai Editor (`godot/studio/graph_editor/graph_editor_panel.gd`)**: Docks in `main_window.tscn` (`CenterTabs`: `3D 视口` | `触发器与脚本`), providing native `GraphEdit`/`GraphNode` editing for `TriggerGraphDef` JSON, split `CodeEdit` for Rhai scripts, and live validation via `VoxelWorldBridge.validate_trigger_graph_json` / `validate_rhai_script`.

---

## 7. Wave 1–3 Studio AI Workbench, Workspace Cards & Handoff
- **Wave 1–3 Skills (`.agents/skills/`)**: Production routing (`3d-production-routing`), character voxel & rig (`character-voxel-and-rig`), audio/UI/VFX/level/visual review workflows, `workspace-authoring` (ETag optimistic locking, candidate/accepted separation), and `feature-handoff`.
- **Workspace Cards & Delivery Manifest (`<project>/workspace/`)**: File-backed review cards and delivery manifests stored under `<project>/workspace/` with candidate vs. accepted separation.
- **Go Backend (`workspacecards`, Dual-Mode Diff & Fresh-Chat Handoff)**: Exposes `/api/v1/projects/{id}/workspace/cards`, `/api/v1/projects/{id}/ai/sessions/{session_id}/activity`, `/api/v1/projects/{id}/ai/sessions/{session_id}/handoff`, `/api/v1/projects/{id}/ai/chat/abort`, and `/api/v1/projects/export/templates`, plus dual-mode diff and Fresh-Chat Handoff.
- **Web Review Board (`/#cards`)**: Browser-based review board for inspecting workspace cards, diffs, and delivery manifests.
- **Godot Studio `AiDockPanel` Integration (`godot/studio/ai_dock/ai_dock_panel.gd` & `studio_api_client.gd`)**: Top utility bar with card count badge (`评审卡: --` via `list_workspace_cards`), `打开评审板` (`OS.shell_open(get_web_cards_url())`), `交接新会话` (`create_handoff`), `[R]/[W]` recent file activity bar (`file_activity` SSE), and hidden-by-default `handoff_recommended` banner (`立即交接` / `忽略`).
- **Dynamic Runtime Container HUD (`godot/runtime/hud_and_menus.gd`)**: `RuntimeHudAndMenus.open_container_from_schema(container_json)` dynamically builds `cols × rows` container slots from `ContainerManager.snapshot_json` / `ContainerLayoutDef` and handles `world_bridge.ui_event` (`toast`, `open_container`) without any `res://studio/` imports.


## M0–M5 Architecture Summary

- **M0 (5-Crate Foundation & Arch Guard)**: `voxel-schema`, `voxel-core`, `voxel-mesher`, `voxel-scripting`, `voxel-godot` with strict dependency boundaries enforced by `scripts/arch_guard.py`.
- **M1 (Project Hub & Schema Inspector)**: `studio_daemon` HTTP API (`/api/v1/projects`), `ProjectHubPanel`, `SchemaFormBuilder`, and `InspectorPanel` for schema-driven editing.
- **M2 (RID Viewport & Brush Tools)**: `ViewportPanel` with `VoxelWorldBridge` RID chunk rendering, brush box/undo/redo, and hot reload.
- **M3 (AI Dock & SSE Streaming)**: `StudioApiClient` SSE streaming (`/api/v1/projects/{id}/ai/chat/stream`), snapshots/restore, and `AiDockPanel`.
- **M4 (Trigger Graph, Rhai & Dynamic Runtime HUD)**: `GraphEditorPanel` with DAG validation, Rhai script validation, and `RuntimeHudAndMenus` dynamic container slots.
- **M5 (Export & Multiplayer Control Plane)**: `StudioExportDialog` (`game_data` / `pck` export), `services/multiplayer/` Go stdlib-only lobby/node registry/signed join tickets, and `godot/runtime/multiplayer_client.gd`.

---

## 7. Local AI Audio Pipeline (Mirli + Stable Audio 3.0 SFX & `RuntimeAudioManager`)
- **Asset Bridge (`tools/assets/audio_bridge.py`)**: Connects to local Mirli (`mirli-ai/soundbox`) HTTP API (`http://127.0.0.1:17494`, MCP at `http://127.0.0.1:17494/mcp`) running `audiocpp-stable-audio-3-sfx`, plus a deterministic pure-Python procedural transient synthesizer for sub-20ms attack layers (`hybrid_mirli_procedural`, `mirli_stable_audio_3`, `procedural_sfx`).
- **QA & Manifest (`assets/manifest.json["audio"]`)**: Trims leading silence, normalizes peak/RMS, crossfades ambient loops, exports `.ogg` (Vorbis via `ffmpeg`) or `.wav`, and registers cues in `assets/manifest.json` (with `--project` sandboxing).
- **MCP Tools (`tools/mcp/everyones_game_mcp.py`)**: Exposes `audio_get_status`, `audio_scan_gaps`, and `audio_generate_sfx`.
- **Godot Runtime (`godot/runtime/audio_manager.gd`)**: Sibling `RuntimeAudioManager` node (never a child of `OurWorld` / `VoxelWorldBridge`) loading `.ogg`/`.wav` cues from `assets/manifest.json`, wrapping SFX in `AudioStreamRandomizer` (pitch/volume jitter + no-repeat), and playing 2D/3D/ambient audio.

---

## 7. 3D Model Blueprint UV, 4-View Inspection & CC0 Asset Library
- **Pixel-Textured Voxel Blueprints**: `tools/assets/blender_voxel_builder.py` and pure-Python `entity_3d_pipeline.py` support `textures` maps, per-box/per-face `texture`, `uv` `[u0, v0, u1, v1]`, and `uv_pixels` `[px, py, pw, ph]` with nearest-neighbor (`9728`) glTF samplers.
- **Zero-GPU 4-View Inspection (`tools/assets/model_inspector.py`)**: Every generated or normalized `.glb` can be audited for structural defects (`floating_part`, `not_grounded`, `bounds_exceeded`, `off_center_xz`, `triangle_budget_exceeded`, `asymmetry_warning`, `missing_texture_file`, `invalid_uv`) and rendered to a 4-view (`FRONT +Z`, `RIGHT +X`, `BACK -Z`, `ISO 45`) `.sheet.png` contact sheet.
- **CC0 Asset Library (`tools/assets/cc0_asset_library.py`)**: Searches and imports CC0 3D models and textures from Poly Haven, ambientCG, Kenney, and local catalogs, normalizing 3D models into `assets/models/entities/` or `assets/models/props/` and recording attribution in `assets/CC0_ATTRIBUTION.md`.

---

## 8. Phase A Adaptive Media Router, Provenance Ledger & Pixel Refinement
- **4-Tier Adaptive Media Router (`tools/assets/media_router.py`)**: Selects generation backends across Tier 0 (deterministic procedural / Pillow+NumPy), Tier 1 (local Mirli / Blender / CC0), Tier 2 (external providers), and Tier 3 (fallback), logging provenance to `<project>/.forge/ledger.jsonl`.
- **Pillow + NumPy Pixel Refinement (`tools/assets/pixel_refine.py`)**: Deterministic palette, alpha, and nearest-neighbor refinement for pixel-art textures and sprites.
- **Export Exclusion**: `scripts/export_project.py` excludes `.forge/` and dev-only intermediates (`.skin.png`, `.whitebox.png`, `.whitebox_parts.png`, `.painted.png`, `.projection.json`) from exported `game_data/` and `.pck` bundles.
- **OpenGame GCD (`opengame.io/gcd`) Legal Boundary**: Excluded from this repository, runtime templates, plugins, and engine asset catalogs; usable only externally by creators in independent closed-source games.

---

## 9. Phase B 32 px/m Voxel Skin Projection Pipeline
- **White-Box & UV Atlas Projection**: `tools/assets/voxel_whitebox_render.py` renders `32 px/m` orthographic reference sheets (`front`, `back`, `left`, `right`, `top`), `tools/assets/voxel_texture_projector.py` back-projects painted sheets into a power-of-two `.skin.png` UV atlas, and `tools/assets/entity_3d_pipeline.py` (`project_voxel_skin_for_entity` / `project-skin` CLI) integrates atlas projection with `.glb` generation, `model_inspector.py` QA, and `assets/manifest.json` metadata (`skin_texels_per_meter`, `skin_route`, `skin_qa_status`).
- **Project-Sandboxed MCP Tool**: `tools/mcp/everyones_game_mcp.py` exposes `entity_project_voxel_skin` with `_resolve_in_project` path-traversal validation for `painted_sheet_path`.

## Phase C: CC0 Rigged Characters & Godot `AnimationPlayer` Dual-Mode

- **Armature-Safe Normalization**: `tools/assets/entity_3d_pipeline.py` and `tools/assets/cc0_asset_library.py` support `preserve_rig` (`auto` | `always` | `never`, default `auto`) and `CC0_RIGGED_CATALOG`, exposed via MCP `cc0_import_asset`.
- **Godot `EntityModelLoader` Dual-Mode**: `EntityModelLoader` inspects imported GLBs for an `AnimationPlayer` and maps embedded clips to canonical states (`idle`, `walk`, `run`, `jump`, `attack`, `hurt`), falling back to procedural transform animation when no rigged clips are present.
- **OpenGame GCD Boundary**: OpenGame GCD (`opengame.io/gcd`) remains **external-doc-only** and is never bundled or ingested into the repository.

---

## 10. Visual Polish Pipeline, Live Tuning, GPU Ecology, Game Feel & Dynamic BGM (PR #69)

- **Schema & Project Overlay (`VisualProfileDef`, `data/visual_profile.json`)**:
  - `rust/crates/voxel-schema/src/visual_profile.rs` defines the strict `#[serde(deny_unknown_fields)]` `VisualProfileDef` schema (`schema_version = 1`, `quality_tier`: `low` | `medium` | `high`) spanning `lighting`, `post_process`, `terrain_material`, `water`, `ecology`, and `character_and_feel`.
  - `DataPackLoader` (`pack.rs`) deep-merges base `data/visual_profile.json` with optional `<project>/visual_profile.json` overlays; `voxel-godot` (`VoxelWorldBridge` & `EditorToolBridge`) exposes the merged profile JSON to Godot, `scripts/export_project.py` materializes the merged profile into exported bundles, and `tools/mcp/everyones_game_mcp.py` exposes `eg_get_visual_profile` / `eg_upsert_visual_profile` and `project_get_visual_profile` / `project_upsert_visual_profile`.
- **Unified `VisualEnvironmentController` (`godot/runtime/visual_environment_controller.gd`)**:
  - Shared runtime controller across `godot/scenes/OurWorld.tscn`, `godot/runtime/main_runtime.tscn`, and Studio `ViewportPanel` (`godot/studio/viewport_tools/viewport_panel.gd`), with zero `res://studio/` imports and safe headless Dummy-renderer degradation.
  - Drives day/dusk/night sky & directional sun lighting, AgX/ACES/Filmic/Linear tone mapping, color grading, emissive Bloom, SSAO, optional SSIL/SDFGI Global Illumination, distance & volumetric fog, and per-user quality overrides (`user://graphics_settings.json`).
  - Supports CC0 equirectangular HDRI sky panoramas (`lighting.sky_mode = "hdri_panorama"` + `lighting.hdri_path`, sourced via `tools/assets/cc0_asset_library.py` / Poly Haven CC0 catalogs).
- **Stylized Voxel PBR, Micro-Normal & Water Shaders (`godot/shaders/`)**:
  - `voxel_terrain.gdshader`: Preserves crisp 16×16 nearest-neighbor pixel edges while applying a per-layer `material_lut` (`roughness`, `metallic`, `specular`, `foliage_wind`, `foliage_sss`, `noise_scale`), analytical tangent-free pixel micro-normals (`block_normals`), macro/micro world-space noise variation, foliage wind sway + backlight SSS, and emissive output for light-emitting blocks.
  - `voxel_water.gdshader`: Stylized water 3-piece with vertex waves, shallow/deep tinting, animated caustics, depth foam fade, and Fresnel sky reflection.
- **Live `VisualTuningPanel` (`godot/runtime/visual_tuning_panel.gd`)**:
  - Runtime tuning drawer with quality tier switcher, bypass-polish A/B toggle, reset, and direct save to `visual_profile.json`; bound in-game to `F4` (`hud_controller.gd` / `hud_and_menus.gd`) and docked in Studio Viewport (`viewport_panel.gd`).
- **GPU Ecology (`godot/runtime/`)**:
  - `FoliageInstancer` (`foliage_instancer.gd` + `foliage_wind.gdshader`): Deterministic `MultiMeshInstance3D` grass tufts and wildflowers around the active anchor with root-pinned vertex wind sway and backlight SSS.
  - `AtmosphereParticles` (`atmosphere_particles.gd`): `GPUParticles3D` daytime sunlit dust motes and nocturnal emissive fireflies synced to daylight and quality tier.
  - `SurfaceDecalPool` (`surface_decal_pool.gd`): Ring-buffer `Decal` pool for footprints (`sand`/`dirt`/`grass`) and impact marks.
- **Entity Silhouette, Game Feel, Dialogue DoF & Split-Parts 3D Assembly**:
  - `EntityModelLoader` (`godot/scripts/entities/entity_model_loader.gd` + `godot/shaders/entity_rim.gdshader`) layers additive Fresnel rim highlights, Squash & Stretch deformation, and keyword-driven Secondary Motion (`hat`, `cape`, `tail`, `ear`, `scarf`, etc.) over multi-part voxel blueprints and split-parts 3D assemblies (`entity_3d_pipeline.py` & `blender_voxel_builder.py` named Y-up `parts[]` hierarchies validated by `model_inspector.py`).
  - Client-visual Hit Stop & micro-screen-shake (`godot/scripts/player/player_controller.gd` & `godot/runtime/player_controller.gd`, presentation-only — never freezes the 20 TPS `IntegratedServer`), camera damping, and optional NPC dialogue Depth of Field (`dof_in_dialogue_enabled`).
- **Terminology & Layered Tuning Skill (`.agents/skills/visual-polish-terminology/SKILL.md`)**:
  - Maps 5 visual/feel dimensions (25 standard graphics terms) directly to `visual_profile.json` fields for single-dimension MCP patches and before/after comparison card reviews.
- **Dynamic BGM Crossfading (`godot/runtime/audio_manager.gd`, `tools/assets/audio_bridge.py`)**:
  - `RuntimeAudioManager` manages dual crossfading BGM channels with persisted `bgm_volume` settings, transitioning smoothly between `bgm_day_grove`, `bgm_night_camp`, and `bgm_combat_tension` (with a 10 s combat hold timer).
  - `tools/assets/audio_bridge.py` defines loopable BGM starter specs and a deterministic procedural musical loop fallback synthesizer, exposed via MCP `audio_generate_bgm`.
