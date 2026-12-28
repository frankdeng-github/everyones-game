#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

cargo build --manifest-path rust/Cargo.toml -p voxel-gdext

if [[ ! -f "$ROOT_DIR/godot/.godot/extension_list.cfg" ]]; then
  flatpak run --filesystem="$ROOT_DIR" org.godotengine.Godot --headless --path godot --import --quit
fi

flatpak run --filesystem="$ROOT_DIR" org.godotengine.Godot --path godot
