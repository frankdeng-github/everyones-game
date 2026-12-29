#!/usr/bin/env python3
"""Build a pure runtime Godot template (no studio/editor plugins) for Everyone's Game."""

from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def default_out_dir() -> Path:
    xdg = os.environ.get("XDG_CACHE_HOME", "").strip()
    base = Path(xdg) if xdg else Path.home() / ".cache"
    return base / "everyones-game" / "templates"


def patch_project_godot(text: str) -> str:
    """Set main_scene to runtime and strip [editor_plugins] / eg_mcp_bridge."""
    out_lines: list[str] = []
    in_editor_plugins = False
    replaced_main_scene = False

    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if stripped == "[editor_plugins]":
                in_editor_plugins = True
                continue
            else:
                in_editor_plugins = False

        if in_editor_plugins:
            continue

        if "eg_mcp_bridge" in line:
            continue

        if stripped.startswith("run/main_scene="):
            out_lines.append('run/main_scene="res://runtime/main_runtime.tscn"')
            replaced_main_scene = True
            continue

        out_lines.append(line)

    if not replaced_main_scene:
        out_lines.append('run/main_scene="res://runtime/main_runtime.tscn"')

    return "\n".join(out_lines).rstrip() + "\n"


def patch_gdextension(text: str) -> str:
    """Point linux.debug.x86_64 and linux.release.x86_64 to res://bin/libvoxel_godot.so."""
    text = re.sub(
        r'^linux\.debug\.x86_64\s*=.*$',
        'linux.debug.x86_64 = "res://bin/libvoxel_godot.so"',
        text,
        flags=re.MULTILINE,
    )
    text = re.sub(
        r'^linux\.release\.x86_64\s*=.*$',
        'linux.release.x86_64 = "res://bin/libvoxel_godot.so"',
        text,
        flags=re.MULTILINE,
    )
    return text


def _copy_tree(src: Path, dst: Path) -> None:
    if not src.exists():
        return
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(
        src,
        dst,
        ignore=shutil.ignore_patterns(".godot", "*.uid", "__pycache__"),
    )


def build_template(
    platform: str = "linux-x86_64",
    profile: str = "debug",
    out_dir: Path | None = None,
    skip_rust_build: bool = False,
    init_slots: bool = False,
    repo_root: Path = REPO_ROOT,
) -> Path:
    if out_dir is None:
        out_dir = default_out_dir()
    out_dir = Path(out_dir)

    if not skip_rust_build and platform == "linux-x86_64":
        cmd = ["cargo", "build", "--manifest-path", str(repo_root / "rust" / "Cargo.toml"), "-p", "voxel-godot"]
        if profile == "release":
            cmd.append("--release")
        subprocess.run(cmd, check=True)

    platform_dir = out_dir / platform
    runtime_godot = platform_dir / "runtime_godot"
    if runtime_godot.exists():
        shutil.rmtree(runtime_godot)
    runtime_godot.mkdir(parents=True, exist_ok=True)

    godot_src = repo_root / "godot"

    # 1. Patched project.godot
    proj_godot_src = godot_src / "project.godot"
    (runtime_godot / "project.godot").write_text(
        patch_project_godot(proj_godot_src.read_text(encoding="utf-8")),
        encoding="utf-8",
    )

    # 2. Patched addons/voxel_runtime.gdextension
    addons_dir = runtime_godot / "addons"
    addons_dir.mkdir(parents=True, exist_ok=True)
    gdext_src = godot_src / "addons" / "voxel_runtime.gdextension"
    (addons_dir / "voxel_runtime.gdextension").write_text(
        patch_gdextension(gdext_src.read_text(encoding="utf-8")),
        encoding="utf-8",
    )

    # 3. Native library bin/libvoxel_godot.so
    bin_dir = runtime_godot / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    lib_src = repo_root / "rust" / "target" / profile / "libvoxel_godot.so"
    if lib_src.exists():
        shutil.copy2(lib_src, bin_dir / "libvoxel_godot.so")
    elif not skip_rust_build:
        raise FileNotFoundError(f"Expected built library at {lib_src}")

    # 4. Copy runtime/ and shaders/ (strictly excluding studio/, eg_mcp_bridge/, verify_*.gd)
    _copy_tree(godot_src / "runtime", runtime_godot / "runtime")
    _copy_tree(godot_src / "shaders", runtime_godot / "shaders")

    # 4b. Copy compliance & legal notices into runtime_godot/licenses/
    licenses_dir = runtime_godot / "licenses"
    licenses_dir.mkdir(parents=True, exist_ok=True)
    for src_rel, dst_name in (
        ("LICENSE", "LICENSE"),
        ("THIRD_PARTY_NOTICES.txt", "THIRD_PARTY_NOTICES.txt"),
        ("AI_DISCLOSURE.md", "AI_DISCLOSURE.md"),
        ("assets/LICENSE-ASSETS.md", "LICENSE-ASSETS.md"),
        ("assets/CC0_ATTRIBUTION.md", "CC0_ATTRIBUTION.md"),
    ):
        src_p = repo_root / src_rel
        if src_p.is_file():
            shutil.copy2(src_p, licenses_dir / dst_name)

    # 5. Collect manifest files
    files = sorted(
        p.relative_to(runtime_godot).as_posix()
        for p in runtime_godot.rglob("*")
        if p.is_file()
    )

    manifest = {
        "platform": platform,
        "profile": profile,
        "built_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "includes_studio": False,
        "files": files,
    }
    (platform_dir / "template_manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n",
        encoding="utf-8",
    )

    # 6. Optional cross-platform slot placeholders
    if init_slots:
        for slot, desc in [
            ("windows-x86_64", "Windows x86_64 runtime template slot (voxel_godot.dll + Godot 4.x export template)."),
            ("macos-universal", "macOS universal runtime template slot (libvoxel_godot.dylib + Godot 4.x export template)."),
        ]:
            slot_dir = out_dir / slot
            slot_dir.mkdir(parents=True, exist_ok=True)
            (slot_dir / "README.md").write_text(f"# {slot}\n\n{desc}\n", encoding="utf-8")

    return platform_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build pure runtime Godot template.")
    parser.add_argument("--platform", default="linux-x86_64")
    parser.add_argument("--profile", choices=("debug", "release"), default="debug")
    parser.add_argument("--out-dir", type=Path, default=None)
    parser.add_argument("--skip-rust-build", action="store_true")
    parser.add_argument("--init-slots", action="store_true")
    args = parser.parse_args(argv)

    platform_dir = build_template(
        platform=args.platform,
        profile=args.profile,
        out_dir=args.out_dir,
        skip_rust_build=args.skip_rust_build,
        init_slots=args.init_slots,
    )
    print(json.dumps({"ok": True, "platform": args.platform, "profile": args.profile, "template_dir": str(platform_dir)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
