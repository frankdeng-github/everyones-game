# everyones-game — Feature & Module Map

- **Stack**: `rust` (6-crate workspace) + `godot` (4.7/4.8) + `go` (multiplayer control plane)
- **Architecture Reference**: `docs/CONTRACT_OWNERSHIP.md`
- **Harness**: `.harness.json`, `scripts/verify.py`, `scripts/arch_guard.py`, `.arch-baseline.json`

## 板块清单与审阅台账 (Modules)

> 仅记录板块边界、对外入口、依赖红线、Review 重点与审阅状态，严禁抄写具体函数名或行号（避免漂移）。

| 板块 ID | 目录范围 | 对外入口 / 契约 | 依赖红线 | Review 重点 | 验证命令 | 上次深审 |
|---|---|---|---|---|---|---|
| `voxel-data` | `rust/crates/voxel-data/` | `ResourceId`、标签、数据组件、数据包、`.egr` Region、`DataFixer` | 严禁依赖其他任何 Rust Crate 或 `godot` | CRC32 校验、跨版本迁移、标签环检测 | `cargo test --manifest-path rust/Cargo.toml -p voxel-data` | 已验收 |
| `voxel-world` | `rust/crates/voxel-world/` | `ChunkData`、`DimensionId`、地形、DDA 射线、`Aabb` 碰撞 | 严禁依赖 `voxel-protocol` / `voxel-server` / `voxel-client` / `godot` / 网格化 | 负坐标取模、逐轴碰撞防穿模 | `cargo test --manifest-path rust/Cargo.toml -p voxel-world` | 已验收 |
| `voxel-protocol` | `rust/crates/voxel-protocol/` | `ClientPacket` / `ServerPacket`、`LocalTransport::pair()` | 严禁依赖 `voxel-server` / `voxel-client` / `voxel-gdext` / `godot` | 零拷贝引用、协议版本一致性 | `cargo check --manifest-path rust/Cargo.toml -p voxel-protocol` | 已验收 |
| `voxel-server` | `rust/crates/voxel-server/` | 20 TPS `IntegratedServer`、`ChunkTicketManager`、异步 `.egr` I/O、指令树 | 严禁依赖 `voxel-client` / `voxel-gdext` / `godot` / 网格化 | 票据卸载收敛、指令校验、同伴 AI | `cargo test --manifest-path rust/Cargo.toml -p voxel-server` | 已验收 |
| `voxel-client` | `rust/crates/voxel-client/` | `ClientWorld` 缓存、多线程 `GreedyMesher` + AO、客户端 DDA | 严禁依赖 `voxel-server` / `voxel-gdext` / `godot` | `< 2.0 ms/chunk` 基准、邻块重网格化 | `cargo test --manifest-path rust/Cargo.toml -p voxel-client` | 已验收 |
| `voxel-gdext` | `rust/crates/voxel-gdext/` | 薄 GDExtension 桥接（`OurWorld` 节点、指令/数据包接口、限流上传） | 唯一允许引入 `godot`；严禁 `rand::` / `tokio::` / `std::fs::write` | 主线程上传预算、卸载节点释放 | `cargo check --manifest-path rust/Cargo.toml -p voxel-gdext` | 已验收 |
| `godot` | `godot/scenes/`, `godot/scripts/` | `OurWorld.tscn`、玩家控制、HUD（含 `/` 指令栏）、无头 E2E | 严禁 `OS.execute` / `voxel_sim` / `voxel_server` | `/` 指令同步、信标光源、存读档恢复 | `./scripts/verify.sh --full` | 已验收 |
| `multiplayer-cp` | `services/multiplayer/` | Go 标准库多人控制面（节点注册、大厅调度、签名票据） | 零第三方依赖；严禁嵌入体素模拟规则 | `-race` 并发安全、HMAC 票据防篡改 | `cd services/multiplayer && go test -race ./...` | 已验收 |
| `tools-assets` | `tools/`, `assets/`, `data/`, `scripts/` | 素材同步管线、`blocks.json` ↔ `manifest.json` 交叉校验 | 严禁硬编码 `/tmp/`；必须保留 `LICENSE-ASSETS.md` | 2 的幂尺寸校验、JSON 交叉引用完整性 | `python3 scripts/arch_guard.py` | 已验收 |
