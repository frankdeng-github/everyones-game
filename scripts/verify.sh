#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

if [[ "${1:-}" == "--full" ]]; then
  python3 scripts/arch_guard.py

  if python3 -c "import pytest, PIL, numpy" >/dev/null 2>&1; then
    python3 -m pytest -q tests/
  elif uv run --offline --with pytest --with pillow --with numpy python -c "import pytest, PIL, numpy" >/dev/null 2>&1; then
    uv run --offline --with pytest --with pillow --with numpy python -m pytest -q tests/
  else
    uv run --with pytest --with pillow --with numpy python -m pytest -q tests/
  fi

  cargo fmt --manifest-path rust/Cargo.toml --all -- --check
  cargo clippy --manifest-path rust/Cargo.toml --workspace --all-targets -- -D warnings
  cargo test --manifest-path rust/Cargo.toml --workspace
  cargo test --manifest-path rust/Cargo.toml --release -p voxel-mesher -- --ignored --nocapture bench_
  cargo build --manifest-path rust/Cargo.toml -p voxel-godot
  if [[ -f sample_project/project.json ]]; then
    cargo run --manifest-path rust/Cargo.toml -p voxel-schema --bin voxel-schema-cli -- validate --project sample_project --base-pack data
    SCHEMA_OUT="$(mktemp -d)"
    cargo run --manifest-path rust/Cargo.toml -p voxel-schema --bin voxel-schema-cli -- export-schemas --out "$SCHEMA_OUT/schemas.json"
    rm -rf "$SCHEMA_OUT"
  fi
  if [[ -f godot/.godot/extension_list.cfg ]] && grep -q "everyones_game.gdextension" godot/.godot/extension_list.cfg; then
    rm -f godot/.godot/extension_list.cfg
  fi
  flatpak run --filesystem="$ROOT_DIR" org.godotengine.Godot --headless --path godot --import --quit
  flatpak run --filesystem="$ROOT_DIR" org.godotengine.Godot --headless --path godot --script res://scripts/verify_headless.gd
  if command -v go >/dev/null 2>&1 && [[ -f services/multiplayer/go.mod ]]; then
    (cd services/multiplayer && go vet ./... && go test -race -count=1 ./...)
  fi
else
  python3 scripts/verify.py --fast
fi
