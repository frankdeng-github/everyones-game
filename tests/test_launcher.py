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
    assert f"Exec=/usr/bin/python3 {tmp_path}/scripts/launcher.py workbench" in content
    assert f"Icon={icon}" in content
    assert "Terminal=false" in content
    assert "Actions=workbench;editor;play;stop;" in content
    for action in ("workbench", "editor", "play", "stop"):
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


def test_needs_rebuild_detects_web_asset_changes(tmp_path: Path) -> None:
    web_dir = tmp_path / "web"
    web_dir.mkdir()
    artifact = tmp_path / "bin" / "controlplane"
    artifact.parent.mkdir(parents=True)
    artifact.write_bytes(b"bin")
    base_time = time.time() + 10.0
    os.utime(artifact, (base_time, base_time))

    for ext in (".html", ".js", ".css", ".svg"):
        asset = web_dir / f"index{ext}"
        asset.write_text("content", encoding="utf-8")
        newer = base_time + 20.0
        os.utime(asset, (newer, newer))
        assert launcher.needs_rebuild(
            artifact, [web_dir], (".go", ".html", ".js", ".css", ".svg")
        ) is True
        older = base_time - 10.0
        os.utime(asset, (older, older))
        assert launcher.needs_rebuild(
            artifact, [web_dir], (".go", ".html", ".js", ".css", ".svg")
        ) is False


def test_cli_start_and_editor_forward_map_and_reset_save(monkeypatch) -> None:
    captured: list[dict[str, object]] = []

    def fake_launch_godot(
        editor: bool,
        addr: str,
        keep_backend: bool,
        no_build: bool,
        map_preset: str | None = None,
        reset_save: bool = False,
    ) -> int:
        captured.append(
            {
                "editor": editor,
                "addr": addr,
                "keep_backend": keep_backend,
                "no_build": no_build,
                "map_preset": map_preset,
                "reset_save": reset_save,
            }
        )
        return 0

    monkeypatch.setattr(launcher, "_launch_godot", fake_launch_godot)

    assert launcher.main(["start", "--map", "island", "--reset-save"]) == 0
    assert launcher.main(["editor", "--map", "canyon"]) == 0

    assert captured == [
        {
            "editor": False,
            "addr": launcher.DEFAULT_ADDR,
            "keep_backend": False,
            "no_build": False,
            "map_preset": "island",
            "reset_save": True,
        },
        {
            "editor": True,
            "addr": launcher.DEFAULT_ADDR,
            "keep_backend": False,
            "no_build": False,
            "map_preset": "canyon",
            "reset_save": False,
        },
    ]
