# everyones-game — Feature & Module Map

- **Stack**: `rust` (5-crate workspace) + `godot` (4.7/4.8) + `go` (multiplayer control plane)
- **Architecture Reference**: `docs/CONTRACT_OWNERSHIP.md`
- **Harness**: `.harness.json`, `scripts/verify.py`, `scripts/arch_guard.py`, `.arch-baseline.json`

## 板块清单与审阅台账 (Modules)

> 仅记录板块边界、对外入口、依赖红线、Review 重点与审阅状态，严禁抄写具体函数名或行号（避免漂移）。

| 板块 ID | 目录范围 | 对外入口 / 契约 | 依赖红线 | Review 重点 | 验证命令 | 上次深审 |
|---|---|---|---|---|---|---|
| `voxel-schema` | `rust/crates/voxel-schema/` | `ResourceId`、标签、数据组件、数据包、`.egr` Region、`DataFixer`、`voxel-schema-cli` | 严禁依赖其他任何 Rust Crate、`godot` 或 `rhai` | CRC32 校验、跨版本迁移、标签环检测 | `cargo test --manifest-path rust/Cargo.toml -p voxel-schema` | 已验收 |
| `voxel-core` | `rust/crates/voxel-core/` | `ChunkData`、`DimensionId`、地形、DDA 射线、`Aabb` 碰撞、C/S 协议、20 TPS `IntegratedServer`、`ClientWorld` | 严禁依赖 `voxel-mesher` / `voxel-scripting` / `voxel-godot` / `godot` / `GreedyMesher` / `ChunkMeshData` | 负坐标取模、逐轴碰撞、票据卸载收敛、指令校验 | `cargo test --manifest-path rust/Cargo.toml -p voxel-core` | 已验收 |
| `voxel-mesher` | `rust/crates/voxel-mesher/` | 多线程 `GreedyMesher` + AO、`ChunkMeshData` | 严禁依赖 `voxel-scripting` / `voxel-godot` / `godot` | `< 2.0 ms/chunk` 基准、邻块重网格化 | `cargo test --manifest-path rust/Cargo.toml -p voxel-mesher` | 已验收 |
| `voxel-scripting` | `rust/crates/voxel-scripting/` | Rhai 脚本运行时与沙箱钩子 | 严禁依赖 `voxel-mesher` / `voxel-godot` / `godot` | 脚本沙箱隔离、热重载 | `cargo test --manifest-path rust/Cargo.toml -p voxel-scripting` | 已验收 |
| `voxel-godot` | `rust/crates/voxel-godot/` | 薄 GDExtension 桥接（`OurWorld` 节点、`libvoxel_godot.so`、`godot/addons/voxel_runtime.gdextension`） | 唯一允许引入 `godot`；严禁 `rand::` / `tokio::` / `std::fs::write` | 主线程上传预算、卸载节点释放 | `cargo check --manifest-path rust/Cargo.toml -p voxel-godot` | 已验收 |
| `godot` | `godot/scenes/`, `godot/scripts/`, `godot/runtime/`, `godot/studio/` | `OurWorld.tscn`、`main_runtime.tscn`、`main_window.tscn`、玩家控制（Rust AABB）、HUD（含 `/` 指令栏与动态容器 UI）、Studio UI（ProjectHub/Inspector/Viewport/GraphEditor/AiDock）、无头 E2E | 严禁 `OS.execute` / `voxel_sim` / `voxel_server`；`godot/runtime/` 严禁 `res://studio/` | `/` 指令同步、RID 零节点渲染、热重载、存读档恢复、Studio 表单/触发器往返与 SSE | `./scripts/verify.sh --full` | 已验收 |
| `multiplayer-cp` | `services/multiplayer/` | Go 标准库多人控制面（节点注册、大厅调度、签名票据） | 零第三方依赖；严禁嵌入体素模拟规则 | `-race` 并发安全、HMAC 票据防篡改 | `cd services/multiplayer && go test -race ./...` | 已验收 |
| `tools-assets` | `tools/`, `assets/`, `data/`, `scripts/` | 素材同步管线、`blocks.json` ↔ `manifest.json` 交叉校验 | 严禁硬编码 `/tmp/`；必须保留 `LICENSE-ASSETS.md` | 2 的幂尺寸校验、JSON 交叉引用完整性 | `python3 scripts/arch_guard.py` | 已验收 |

- **M5 Export & Multiplayer**: `StudioExportDialog` (`godot/studio/export_dialog/export_dialog.gd`), `StudioApiClient.get_export_templates` / `export_project`, `services/multiplayer/` (Go control plane), and `godot/runtime/multiplayer_client.gd`.
- **Wave 1–3 Skills & Studio AI Bridge**: `.agents/skills/` (production routing, character/audio/UI/VFX/level/visual review, `workspace-authoring`, `feature-handoff`), `<project>/workspace/` cards & delivery manifest, Go `workspacecards` + dual-mode diff + Fresh-Chat Handoff, Web Review Board (`/#cards`), and Godot `AiDockPanel` (`StudioApiClient` route builders, `file_activity` `[R]/[W]` bar, `handoff_recommended` banner, and `OS.shell_open` review board bridge).
