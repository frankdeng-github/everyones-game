"""Regression tests for scripts/launcher.py and scripts/install_desktop_entry.py."""

import os
import sys
import time
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import install_desktop_entry
import launcher


def test_build_runtime_env_prepends_local_and_cargo_without_dupes(tmp_path: Path) -> None:
    local_bin = str(tmp_path / ".local" / "bin")
    cargo_bin = str(tmp_path / ".cargo" / "bin")
    env = launcher.build_runtime_env(
        base_env={"PATH": os.pathsep.join([cargo_bin, "/usr/bin", local_bin])},
        home=tmp_path,
    )
    parts = env["PATH"].split(os.pathsep)
    assert parts[0] == local_bin
    assert parts[1] == cargo_bin
    assert parts.count(local_bin) == 1
    assert parts.count(cargo_bin) == 1


def test_needs_rebuild_detects_missing_and_stale_artifact(tmp_path: Path) -> None:
    src_dir = tmp_path / "src"
    src_dir.mkdir()
    src_file = src_dir / "main.go"
    src_file.write_text("package main\n", encoding="utf-8")
    artifact = tmp_path / "bin" / "app"

    assert launcher.needs_rebuild(artifact, [src_dir], (".go",)) is True

    artifact.parent.mkdir(parents=True)
    artifact.write_bytes(b"bin")
    future = time.time() + 10.0
    os.utime(artifact, (future, future))
    assert launcher.needs_rebuild(artifact, [src_dir], (".go",)) is False

    even_newer = future + 10.0
    os.utime(src_file, (even_newer, even_newer))
    assert launcher.needs_rebuild(artifact, [src_dir], (".go",)) is True


def test_build_desktop_entry_has_required_fields_and_actions(tmp_path: Path) -> None:
    icon = tmp_path / "icon.png"
    content = install_desktop_entry.build_desktop_entry(tmp_path, icon)
    assert "[Desktop Entry]" in content
    assert f"Exec=/usr/bin/python3 {tmp_path}/scripts/launcher.py start" in content
    assert f"Icon={icon}" in content
    assert "Terminal=false" in content
    assert "Actions=editor;backend-only;status;stop;" in content
    for action in ("editor", "backend-only", "status", "stop"):
        assert f"[Desktop Action {action}]" in content


def test_install_desktop_files_creates_icons_and_executable_shortcut(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    desktop_dir = tmp_path / "desktop"
    apps_dir = tmp_path / "apps"
    icons_dir = tmp_path / "icons"

    paths = install_desktop_entry.install_desktop_files(
        repo_root=repo,
        desktop_dir=desktop_dir,
        applications_dir=apps_dir,
        icons_dir=icons_dir,
        regen_icon=True,
    )

    assert paths["src_icon"].is_file()
    assert paths["icon_512"].is_file()
    assert paths["icon_256"].is_file()
    with Image.open(paths["icon_512"]) as im512:
        assert im512.size == (512, 512)
    with Image.open(paths["icon_256"]) as im256:
        assert im256.size == (256, 256)

    assert paths["app_desktop"].is_file()
    assert paths["user_desktop"].is_file()
    assert os.access(paths["user_desktop"], os.X_OK)
