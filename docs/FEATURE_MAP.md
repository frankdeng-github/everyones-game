# everyones-game — Feature & Module Map

- **Stack**: `rust`
- **Architecture Reference**: `docs/CONTRACT_OWNERSHIP.md`
- **Harness**: `.harness.json`, `scripts/verify.py`, `scripts/arch_guard.py`, `.arch-baseline.json`

## 板块清单与审阅台账 (Modules)

> 仅记录板块边界、对外入口、依赖红线、Review 重点与审阅状态，严禁抄写具体函数名或行号（避免漂移）。

| 板块 ID | 目录范围 | 对外入口 / 契约 | 依赖红线 | Review 重点 | 验证命令 | 上次深审 |
|---|---|---|---|---|---|---|
| `voxel-data` | `rust/crates/voxel-data/` | 方块/配方/道具注册表与 `.egmc` 编解码 | 严禁依赖 `voxel-core` / `voxel-sim` / `voxel-gdext` / `godot` | CRC32 校验、跨版本兼容、确定性反序列化 | `cargo test --manifest-path rust/Cargo.toml -p voxel-data` | 待审 |
| `voxel-core` | `rust/crates/voxel-core/` | 调色板 Chunk、地形生成、Greedy Meshing + AO、DDA 射线 | 严禁依赖 `voxel-sim` / `voxel-gdext` / `godot` | 负坐标取模、CCW 法线朝向、AO 角落权重 | `cargo test --manifest-path rust/Cargo.toml -p voxel-core` | 待审 |
| `voxel-sim` | `rust/crates/voxel-sim/` | 20Hz 模拟、后台线程池、异步 `.egmc` 存取、同伴 AI | 严禁依赖 `voxel-gdext` / `godot` | 破坏/放置库存一致性、脏邻块刷新、异步落盘安全 | `cargo test --manifest-path rust/Cargo.toml -p voxel-sim` | 待审 |
| `voxel-gdext` | `rust/crates/voxel-gdext/` | 薄 GDExtension 桥接（`OurWorld` 节点、限流网格上传） | 唯一允许引入 `godot`；严禁 `rand::` / `tokio::` / `std::fs::write` | 主线程上传预算、无模拟规则泄漏 | `cargo check --manifest-path rust/Cargo.toml -p voxel-gdext` | 待审 |
| `godot` | `godot/scenes/`, `godot/scripts/` | `OurWorld.tscn`、玩家控制、HUD、无头冒烟脚本 | 严禁 `OS.execute` / `voxel_sim`；仅调用 `OurWorld` 与监听信号 | 3P 射线可达性、热键栏/同伴状态同步、存档路径隔离 | `./scripts/verify.sh --full` | 待审 |
| `tools-assets` | `tools/`, `assets/`, `data/`, `scripts/` | 素材同步管线、`blocks.json` ↔ `manifest.json` 交叉校验 | 严禁硬编码 `/tmp/`；必须保留 `LICENSE-ASSETS.md` | 2 的幂尺寸校验、JSON 交叉引用完整性 | `python3 scripts/arch_guard.py` | 待审 |
