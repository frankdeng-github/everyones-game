# everyones-game — Feature & Module Map

- **Stack**: `python`
- **Architecture Reference**: `docs/CONTRACT_OWNERSHIP.md` (if present)
- **Harness**: `.harness.json`, `scripts/verify.py`, `scripts/arch_guard.py`, `.arch-baseline.json`

## 板块清单与审阅台账 (Modules)

> 仅记录板块边界、对外入口、依赖红线、Review 重点与审阅状态，严禁抄写具体函数名或行号（避免漂移）。

| 板块 ID | 目录范围 | 对外入口 / 契约 | 依赖红线 | Review 重点 | 验证命令 | 上次深审 |
|---|---|---|---|---|---|---|
| `core` | `src/` | `TODO(owner)` | 严禁循环依赖 | 边界条件、错误处理、核心不变量 | `python3 scripts/verify.py --fast` | 待审 |
