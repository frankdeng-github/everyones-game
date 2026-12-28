#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

python3 scripts/arch_guard.py
if python3 -m pytest --version >/dev/null 2>&1; then
  python3 -m pytest -q tests/
else
  uv run --with pytest --with pillow pytest -q tests/
fi
cargo test --manifest-path rust/Cargo.toml -p voxel-data
cargo check --manifest-path rust/Cargo.toml --workspace
