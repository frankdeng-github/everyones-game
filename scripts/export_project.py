#!/usr/bin/env python3
"""Export an Everyone's Game project into a standalone runtime bundle (game_data or PCK)."""

from __future__ import annotations

import argparse
import datetime
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from build_runtime_template import build_template, default_out_dir

REPO_ROOT = Path(__file__).resolve().parent.parent
EXCLUDED_PROJECT_DIRS = {".studio", ".forge", ".git", ".jj", "target", "__pycache__", "workspace"}
EXCLUDED_ASSET_DIRS = {"concepts", "__pycache__"}
EXCLUDED_ASSET_SUFFIXES = (
    ".sheet.png",
    ".blueprint.json",
    ".inspect.json",
    ".skin.png",
    ".whitebox.png",
    ".whitebox_parts.png",
    ".painted.png",
    ".projection.json",
)
LEGAL_FILES = (
    ("LICENSE", "LICENSE"),
    ("THIRD_PARTY_NOTICES.txt", "THIRD_PARTY_NOTICES.txt"),
    ("AI_DISCLOSURE.md", "AI_DISCLOSURE.md"),
    ("assets/LICENSE-ASSETS.md", "LICENSE-ASSETS.md"),
    ("assets/CC0_ATTRIBUTION.md", "CC0_ATTRIBUTION.md"),
)


def find_godot_cmd(filesystem_paths: list[Path] | None = None) -> list[str]:
    """Return the command prefix to invoke Godot."""
    env_bin = os.environ.get("GODOT_BIN", "").strip()
    if env_bin:
        return [env_bin]
    for name in ("godot", "godot4"):
        found = shutil.which(name)
        if found:
            return [found]
    if shutil.which("flatpak"):
        probe = subprocess.run(
            ["flatpak", "info", "org.godotengine.Godot"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if probe.returncode == 0:
            cmd = ["flatpak", "run"]
            for p in filesystem_paths or []:
                cmd.append(f"--filesystem={p.resolve()}")
            cmd.append("org.godotengine.Godot")
            return cmd
    raise RuntimeError("Godot binary not found (checked GODOT_BIN, godot, godot4, flatpak org.godotengine.Godot)")


def validate_project(project_dir: Path, repo_root: Path = REPO_ROOT) -> dict:
    """Validate <project_dir>/project.json and optionally run voxel-schema-cli validate."""
    proj_json_path = project_dir / "project.json"
    if not proj_json_path.is_file():
        raise FileNotFoundError(f"Missing project.json in {project_dir}")

    data = json.loads(proj_json_path.read_text(encoding="utf-8"))
    for key in ("id", "name"):
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise ValueError(f"project.json missing non-empty '{key}'")

    # Run voxel-schema-cli validate if prebuilt binary or cargo exists
    prebuilt = repo_root / "rust" / "target" / "debug" / "voxel-schema-cli"
    prebuilt_rel = repo_root / "rust" / "target" / "release" / "voxel-schema-cli"
    cli_bin = prebuilt if prebuilt.is_file() else (prebuilt_rel if prebuilt_rel.is_file() else None)

    base_pack_args = ["--base-pack", str(repo_root / "data")] if data.get("extends_base_pack", False) else []
    if cli_bin is not None:
        subprocess.run([str(cli_bin), "validate", "--project", str(project_dir), *base_pack_args], check=True)
    elif shutil.which("cargo") and (repo_root / "rust" / "Cargo.toml").is_file():
        subprocess.run(
            [
                "cargo",
                "run",
                "--quiet",
                "--manifest-path",
                str(repo_root / "rust" / "Cargo.toml"),
                "-p",
                "voxel-schema",
                "--bin",
                "voxel-schema-cli",
                "--",
                "validate",
                "--project",
                str(project_dir),
                *base_pack_args,
            ],
            check=True,
        )

    return data


def _overlay_copy(
    src: Path,
    dst: Path,
    exclude_names: set[str] | None = None,
    exclude_suffixes: tuple[str, ...] = (),
) -> None:
    """Recursively copy src into dst, overwriting existing files."""
    if not src.exists():
        return
    exclude = exclude_names or set()
    for root, dirs, files in os.walk(src):
        dirs[:] = [d for d in dirs if d not in exclude]
        rel_root = Path(root).relative_to(src)
        target_root = dst / rel_root
        target_root.mkdir(parents=True, exist_ok=True)
        for fname in files:
            if exclude_suffixes and fname.endswith(exclude_suffixes):
                continue
            shutil.copy2(Path(root) / fname, target_root / fname)


def _copy_legal_files(repo_root: Path, dest_dir: Path) -> list[str]:
    """Copy existing legal/compliance files into dest_dir and return copied filenames."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for src_rel, dst_name in LEGAL_FILES:
        src_p = repo_root / src_rel
        if src_p.is_file():
            shutil.copy2(src_p, dest_dir / dst_name)
            copied.append(dst_name)
    return sorted(copied)


def materialize_game_data(
    project_dir: Path,
    project_meta: dict,
    dest_dir: Path,
    base_pack_dir: Path,
    assets_dir: Path,
) -> Path:
    """Materialize merged game_data/ into dest_dir."""
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)

    if project_meta.get("extends_base_pack", False):
        _overlay_copy(base_pack_dir, dest_dir)
        if assets_dir.exists():
            _overlay_copy(
                assets_dir,
                dest_dir / "assets",
                exclude_names=EXCLUDED_ASSET_DIRS,
                exclude_suffixes=EXCLUDED_ASSET_SUFFIXES,
            )

    _overlay_copy(
        project_dir,
        dest_dir,
        exclude_names=EXCLUDED_PROJECT_DIRS | {"assets"},
        exclude_suffixes=EXCLUDED_ASSET_SUFFIXES,
    )
    proj_assets = project_dir / "assets"
    if proj_assets.exists():
        _overlay_copy(
            proj_assets,
            dest_dir / "assets",
            exclude_names=EXCLUDED_ASSET_DIRS,
            exclude_suffixes=EXCLUDED_ASSET_SUFFIXES,
        )

    # Deep-merge base + project visual_profile.json so partial project overlays
    # retain base defaults in exported standalone bundles.
    base_vp = base_pack_dir / "visual_profile.json"
    proj_vp = project_dir / "visual_profile.json"
    if project_meta.get("extends_base_pack", False) and base_vp.is_file() and proj_vp.is_file():
        def _deep_merge(a: dict, b: dict) -> dict:
            out = dict(a)
            for k, v in b.items():
                if isinstance(out.get(k), dict) and isinstance(v, dict):
                    out[k] = _deep_merge(out[k], v)
                else:
                    out[k] = v
            return out

        merged_vp = _deep_merge(
            json.loads(base_vp.read_text(encoding="utf-8")),
            json.loads(proj_vp.read_text(encoding="utf-8")),
        )
        (dest_dir / "visual_profile.json").write_text(
            json.dumps(merged_vp, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    return dest_dir


def _write_launcher(launcher_path: Path, mode: str, project_id: str) -> None:
    if mode == "pck":
        exec_line = f'exec "$GODOT_BIN" --path "$BUNDLE_DIR/runtime_godot" --main-pack "$BUNDLE_DIR/{project_id}.pck" "$@"'
    else:
        exec_line = 'exec "$GODOT_BIN" --path "$BUNDLE_DIR/runtime_godot" -- --project "$BUNDLE_DIR/game_data" "$@"'

    script = f"""#!/usr/bin/env bash
set -euo pipefail
BUNDLE_DIR="$(cd "$(dirname "${{BASH_SOURCE[0]}}")" && pwd)"
GODOT_BIN="${{GODOT_BIN:-}}"
if [[ -z "$GODOT_BIN" ]]; then
  if command -v godot >/dev/null 2>&1; then
    GODOT_BIN="$(command -v godot)"
  elif command -v godot4 >/dev/null 2>&1; then
    GODOT_BIN="$(command -v godot4)"
  elif command -v flatpak >/dev/null 2>&1 && flatpak info org.godotengine.Godot >/dev/null 2>&1; then
    exec flatpak run --filesystem="$BUNDLE_DIR" org.godotengine.Godot --path "$BUNDLE_DIR/runtime_godot" {"--main-pack \"$BUNDLE_DIR/" + project_id + ".pck\"" if mode == "pck" else "-- --project \"$BUNDLE_DIR/game_data\""} "$@"
  else
    echo "Error: Godot binary not found (set GODOT_BIN or install godot/godot4)." >&2
    exit 1
  fi
fi
{exec_line}
"""
    launcher_path.write_text(script, encoding="utf-8")
    launcher_path.chmod(launcher_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def export_project(
    project_dir: Path,
    out_dir: Path,
    mode: str = "game_data",
    platform: str = "linux-x86_64",
    base_pack_dir: Path | None = None,
    assets_dir: Path | None = None,
    templates_dir: Path | None = None,
    no_auto_build: bool = False,
    smoke_test: bool = False,
    repo_root: Path = REPO_ROOT,
) -> dict:
    project_dir = Path(project_dir).resolve()
    out_dir = Path(out_dir).resolve()
    base_pack_dir = Path(base_pack_dir) if base_pack_dir else (repo_root / "data")
    assets_dir = Path(assets_dir) if assets_dir else (repo_root / "assets")
    templates_dir = Path(templates_dir) if templates_dir else default_out_dir()

    project_meta = validate_project(project_dir, repo_root=repo_root)
    project_id = project_meta["id"]
    project_name = project_meta["name"]

    # Ensure runtime template exists
    platform_template_dir = templates_dir / platform
    runtime_template = platform_template_dir / "runtime_godot"
    if not runtime_template.is_dir():
        if no_auto_build:
            raise FileNotFoundError(f"Runtime template missing at {runtime_template} and --no-auto-build is set")
        build_template(platform=platform, out_dir=templates_dir, repo_root=repo_root)

    out_dir.mkdir(parents=True, exist_ok=True)
    bundle_runtime = out_dir / "runtime_godot"
    if bundle_runtime.exists():
        shutil.rmtree(bundle_runtime)
    shutil.copytree(runtime_template, bundle_runtime)

    pck_path: Path | None = None
    if mode == "game_data":
        materialize_game_data(project_dir, project_meta, out_dir / "game_data", base_pack_dir, assets_dir)
    elif mode == "pck":
        pck_path = out_dir / f"{project_id}.pck"
        with tempfile.TemporaryDirectory(prefix="eg_pck_stage_") as tmp_stage:
            staged_dir = Path(tmp_stage) / "game_data"
            materialize_game_data(project_dir, project_meta, staged_dir, base_pack_dir, assets_dir)
            pack_script = repo_root / "godot" / "scripts" / "pack_game_pck.gd"
            godot_cmd = find_godot_cmd([bundle_runtime, staged_dir, out_dir, pack_script.parent])
            env = os.environ.copy()
            env["EG_PCK_SRC_DIR"] = str(staged_dir)
            env["EG_PCK_OUT_PATH"] = str(pck_path)
            subprocess.run(
                [*godot_cmd, "--headless", "--path", str(bundle_runtime), "--script", str(pack_script)],
                env=env,
                check=True,
            )
    else:
        raise ValueError(f"Unsupported mode: {mode}")

    launcher_path = out_dir / f"run_{project_id}.sh"
    _write_launcher(launcher_path, mode=mode, project_id=project_id)
    legal_files = _copy_legal_files(repo_root, out_dir)
    _copy_legal_files(repo_root, bundle_runtime / "licenses")

    smoke_passed: bool | None = None
    if smoke_test:
        verify_script = repo_root / "godot" / "scripts" / "verify_exported_bundle.gd"
        godot_cmd = find_godot_cmd([out_dir, verify_script.parent])
        godot_meta_dir = bundle_runtime / ".godot"
        godot_meta_dir.mkdir(parents=True, exist_ok=True)
        (godot_meta_dir / "extension_list.cfg").write_text("res://addons/voxel_runtime.gdextension\n", encoding="utf-8")
        cmd = [*godot_cmd, "--headless", "--path", str(bundle_runtime)]
        if mode == "pck":
            cmd.extend(["--main-pack", str(pck_path)])
        cmd.extend(["--script", str(verify_script)])
        if mode == "game_data":
            cmd.extend(["--", "--project", str(out_dir / "game_data")])
        subprocess.run(cmd, check=True)
        smoke_passed = True

    manifest = {
        "ok": True,
        "project_id": project_id,
        "project_name": project_name,
        "mode": mode,
        "platform": platform,
        "exported_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "includes_studio": False,
        "pck_file": pck_path.name if pck_path else None,
        "launcher": launcher_path.name,
        "legal_files": legal_files,
    }
    (out_dir / "export_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "project_id": project_id,
        "mode": mode,
        "platform": platform,
        "export_dir": str(out_dir),
        "launcher": str(launcher_path),
        "pck_path": str(pck_path) if pck_path else None,
        "smoke_test": smoke_passed,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export Everyone's Game project.")
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--mode", choices=("game_data", "pck"), default="game_data")
    parser.add_argument("--platform", default="linux-x86_64")
    parser.add_argument("--base-pack", type=Path, default=None)
    parser.add_argument("--assets-dir", type=Path, default=None)
    parser.add_argument("--templates-dir", type=Path, default=None)
    parser.add_argument("--no-auto-build", action="store_true")
    parser.add_argument("--smoke-test", action="store_true")
    args = parser.parse_args(argv)

    summary = export_project(
        project_dir=args.project,
        out_dir=args.out,
        mode=args.mode,
        platform=args.platform,
        base_pack_dir=args.base_pack,
        assets_dir=args.assets_dir,
        templates_dir=args.templates_dir,
        no_auto_build=args.no_auto_build,
        smoke_test=args.smoke_test,
    )
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
