#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

python3 scripts/arch_guard.py
cargo test --manifest-path rust/Cargo.toml -p voxel-data
cargo check --manifest-path rust/Cargo.toml --workspace
