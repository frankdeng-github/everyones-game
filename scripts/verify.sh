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

if [[ "${1:-}" == "--full" ]]; then
  cargo fmt --manifest-path rust/Cargo.toml --all -- --check
  cargo clippy --manifest-path rust/Cargo.toml --workspace --all-targets -- -D warnings
  cargo test --manifest-path rust/Cargo.toml --workspace
  cargo test --manifest-path rust/Cargo.toml --release -p voxel-client -- --ignored --nocapture bench_
  cargo build --manifest-path rust/Cargo.toml -p voxel-gdext
  flatpak run --filesystem="$ROOT_DIR" org.godotengine.Godot --headless --path godot --import --quit
  flatpak run --filesystem="$ROOT_DIR" org.godotengine.Godot --headless --path godot --script res://scripts/verify_headless.gd
  if command -v go >/dev/null 2>&1 && [[ -f services/multiplayer/go.mod ]]; then
    (cd services/multiplayer && go vet ./... && go test -race -count=1 ./...)
  fi
else
  cargo test --manifest-path rust/Cargo.toml -p voxel-data
  cargo check --manifest-path rust/Cargo.toml --workspace
fi
