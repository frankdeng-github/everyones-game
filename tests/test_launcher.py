"""Regression tests for scripts/launcher.py and scripts/install_desktop_entry.py."""

import os
import sys
import time
from pathlib import Path

import pytest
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
    assert f'Exec="/usr/bin/python3" "{tmp_path}/scripts/launcher.py" workbench' in content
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


def test_cmd_workbench_respects_lock(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import fcntl
    import argparse

    lock_file = tmp_path / "startup.lock"
    monkeypatch.setattr(launcher, "STATE_DIR", tmp_path)
    monkeypatch.setattr(launcher, "LOCK_FILE", lock_file)
    monkeypatch.setattr(launcher, "notify", lambda *_a, **_kw: None)

    called = False

    def _fail_if_called(*_a: object, **_kw: object) -> None:
        nonlocal called
        called = True

    monkeypatch.setattr(launcher, "ensure_backend", _fail_if_called)

    fh = lock_file.open("w", encoding="utf-8")
    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        rc = launcher.cmd_workbench(argparse.Namespace(addr="127.0.0.1:18080", no_build=True))
        assert rc == 0
        assert called is False
    finally:
        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        fh.close()


def test_install_mcp_config_handles_null_json_and_toml_comments(tmp_path: Path) -> None:
    import json
    import tomllib
    import install_mcp_config

    json_cfg = tmp_path / "mcp_config.json"
    json_cfg.write_text('{"mcpServers": null}\n', encoding="utf-8")
    install_mcp_config.upsert_json_mcp_config(json_cfg)
    loaded_json = json.loads(json_cfg.read_text(encoding="utf-8"))
    assert isinstance(loaded_json["mcpServers"], dict)
    assert "everyones-game" in loaded_json["mcpServers"]

    toml_cfg = tmp_path / "config.toml"
    toml_cfg.write_text(
        '[mcp_servers.everyones-game] # trailing comment\n'
        'command = "old"\n'
        '[mcp_servers.everyones-game.env]\n'
        'FOO = "bar"\n'
        '[other_section]\n'
        'x = 1\n',
        encoding="utf-8",
    )
    install_mcp_config.upsert_codex_toml_config(toml_cfg)
    parsed = tomllib.loads(toml_cfg.read_text(encoding="utf-8"))
    assert parsed["mcp_servers"]["everyones-game"]["command"] == "python3"
    assert "env" not in parsed["mcp_servers"]["everyones-game"]
    assert parsed["other_section"]["x"] == 1


def test_open_browser_prefers_flatpak_chrome_dev_over_default(monkeypatch) -> None:
    spawned: list[list[str]] = []

    def fake_which(cmd: str, path: str | None = None) -> str | None:
        if cmd in ("flatpak", "gio", "xdg-open", "google-chrome"):
            return f"/usr/bin/{cmd}"
        return None

    monkeypatch.setattr(launcher.shutil, "which", fake_which)
    monkeypatch.setattr(launcher, "_has_flatpak_app", lambda app_id, _env: app_id == launcher.CHROME_DEV_FLATPAK_ID)
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda cmd, **_kw: spawned.append(list(cmd)))

    assert launcher.open_browser("http://127.0.0.1:18080/", {"PATH": "/usr/bin"}) is True
    assert spawned == [["flatpak", "run", "com.google.ChromeDev", "http://127.0.0.1:18080/"]]


def test_open_browser_prefers_native_chrome_dev_and_supports_override_and_fallback(monkeypatch) -> None:
    spawned: list[list[str]] = []

    def fake_which(cmd: str, path: str | None = None) -> str | None:
        if cmd in ("custom-browser", "google-chrome-unstable", "gio"):
            return f"/usr/bin/{cmd}"
        return None

    monkeypatch.setattr(launcher.shutil, "which", fake_which)
    monkeypatch.setattr(launcher, "_has_flatpak_app", lambda *_a: False)
    monkeypatch.setattr(launcher.subprocess, "Popen", lambda cmd, **_kw: spawned.append(list(cmd)))

    assert launcher.open_browser("http://127.0.0.1:18080/", {"PATH": "/usr/bin", "EG_BROWSER": "custom-browser --new-window"}) is True
    assert launcher.open_browser("http://127.0.0.1:18080/", {"PATH": "/usr/bin"}) is True

    monkeypatch.setattr(launcher.shutil, "which", lambda cmd, path=None: "/usr/bin/gio" if cmd == "gio" else None)
    assert launcher.open_browser("http://127.0.0.1:18080/", {"PATH": "/usr/bin"}) is True

    assert spawned == [
        ["custom-browser", "--new-window", "http://127.0.0.1:18080/"],
        ["google-chrome-unstable", "http://127.0.0.1:18080/"],
        ["gio", "open", "http://127.0.0.1:18080/"],
    ]


def test_studio_subcommand_launches_studio_main_window(monkeypatch) -> None:
    calls: list[dict[str, object]] = []

    def fake_launch_godot(**kwargs) -> int:
        calls.append(kwargs)
        return 0

    monkeypatch.setattr(launcher, "_launch_godot", fake_launch_godot)
    rc = launcher.main(["studio", "--no-build", "--keep-backend", "--addr", "127.0.0.1:19090"])
    assert rc == 0
    assert calls == [
        {
            "editor": False,
            "addr": "127.0.0.1:19090",
            "keep_backend": True,
            "no_build": True,
            "map_preset": None,
            "reset_save": False,
            "scene": "res://studio/main_window.tscn",
        }
    ]


def test_ensure_backend_reuses_healthy_backend_when_env_flag_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mp_dir = tmp_path / "services" / "multiplayer"
    mp_dir.mkdir(parents=True)
    go_file = mp_dir / "main.go"
    go_file.write_text("package main\n", encoding="utf-8")

    backend_bin = tmp_path / "bin" / "controlplane"
    backend_bin.parent.mkdir(parents=True)
    backend_bin.write_bytes(b"bin")
    old_time = time.time() - 100.0
    os.utime(backend_bin, (old_time, old_time))

    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    monkeypatch.setattr(launcher, "BACKEND_BIN", backend_bin)
    monkeypatch.setattr(launcher, "STATE_DIR", tmp_path / "state")
    monkeypatch.setattr(launcher, "LAUNCHER_LOG", tmp_path / "state" / "launcher.log")
    monkeypatch.setattr(
        launcher,
        "get_backend_health",
        lambda _addr, timeout=0.5: {"status": "ok", "workbench_enabled": True},
    )
    monkeypatch.setattr(
        launcher,
        "stop_pid_file",
        lambda *_a, **_kw: pytest.fail("stop_pid_file should not be called"),
    )
    monkeypatch.setattr(
        launcher.subprocess,
        "run",
        lambda *_a, **_kw: pytest.fail("subprocess.run should not be called"),
    )

    assert launcher.ensure_backend("127.0.0.1:18080", {"EG_REUSE_BACKEND": "1"}, rebuild=True) == (
        False,
        None,
    )


def test_dev_repo_mode_flag_and_ensure_backend_mismatch(monkeypatch, tmp_path):
    captured_envs = []

    def fake_ensure_backend(addr, env, rebuild=True):
        captured_envs.append(dict(env))
        return False, None

    state1 = tmp_path / "state1"
    monkeypatch.setattr(launcher, "STATE_DIR", state1)
    monkeypatch.setattr(launcher, "LOCK_FILE", state1 / "startup.lock")
    monkeypatch.setattr(launcher, "LAUNCHER_LOG", state1 / "launcher.log")
    monkeypatch.setattr(launcher, "notify", lambda *_a, **_kw: None)
    monkeypatch.setattr(launcher, "ensure_gdext_and_import", lambda *_a, **_kw: None)
    monkeypatch.setattr(launcher, "ensure_backend", fake_ensure_backend)
    monkeypatch.setattr(launcher, "open_browser", lambda *_a, **_kw: True)
    rc = launcher.main(["workbench", "--dev-repo-mode", "--no-build"])
    assert rc == 0
    assert captured_envs and captured_envs[0].get("EG_ENABLE_REPO_MODE") == "1"

    # When health reports repo_mode_enabled=False but EG_ENABLE_REPO_MODE=1, ensure_backend must restart
    monkeypatch.undo()
    backend_bin = tmp_path / "controlplane"
    backend_bin.write_bytes(b"bin")
    state_dir = tmp_path / "state"
    monkeypatch.setattr(launcher, "ROOT", tmp_path)
    monkeypatch.setattr(launcher, "BACKEND_BIN", backend_bin)
    monkeypatch.setattr(launcher, "STATE_DIR", state_dir)
    monkeypatch.setattr(launcher, "LAUNCHER_LOG", state_dir / "launcher.log")
    monkeypatch.setattr(launcher, "BACKEND_LOG", state_dir / "backend.log")
    monkeypatch.setattr(launcher, "BACKEND_PID", state_dir / "backend.pid")
    monkeypatch.setattr(launcher, "LOCK_FILE", state_dir / "startup.lock")
    monkeypatch.setattr(launcher, "notify", lambda *_a, **_kw: None)
    monkeypatch.setattr(
        launcher,
        "get_backend_health",
        lambda _addr, timeout=0.5: {"status": "ok", "workbench_enabled": True, "repo_mode_enabled": False},
    )
    stopped = []
    monkeypatch.setattr(launcher, "stop_pid_file", lambda p: stopped.append(p))
    health_calls = [0]

    def fake_is_healthy(*_a, **_kw):
        health_calls[0] += 1
        return health_calls[0] > 1

    monkeypatch.setattr(launcher, "is_backend_healthy", fake_is_healthy)

    class DummyProc:
        pid = 43210

        def poll(self):
            return None

    monkeypatch.setattr(launcher.subprocess, "Popen", lambda *_a, **_kw: DummyProc())

    started, pid = launcher.ensure_backend("127.0.0.1:18080", {"EG_ENABLE_REPO_MODE": "1"}, rebuild=False)
    assert started is True
    assert pid == 43210
    assert stopped


def test_launch_godot_start_editor_studio_no_nameerror_and_env(monkeypatch, tmp_path):
    state_dir = tmp_path / "state"
    monkeypatch.setattr(launcher, "STATE_DIR", state_dir)
    monkeypatch.setattr(launcher, "LOCK_FILE", state_dir / "startup.lock")
    monkeypatch.setattr(launcher, "LAUNCHER_LOG", state_dir / "launcher.log")
    monkeypatch.setattr(launcher, "FRONTEND_LOG", state_dir / "frontend.log")
    monkeypatch.setattr(launcher, "FRONTEND_PID", state_dir / "frontend.pid")
    monkeypatch.setattr(launcher, "notify", lambda *_a, **_kw: None)
    monkeypatch.setattr(launcher, "ensure_backend", lambda *_a, **_kw: (False, None))
    monkeypatch.setattr(launcher, "ensure_gdext_and_import", lambda *_a, **_kw: None)

    spawned = []

    class DummyProc:
        pid = 54321

        def wait(self):
            return 0

    def fake_popen(cmd, **kwargs):
        spawned.append((list(cmd), dict(kwargs.get("env") or {})))
        return DummyProc()

    monkeypatch.setattr(launcher.subprocess, "Popen", fake_popen)

    rc_start = launcher.main(["start", "--keep-backend", "--reset-save", "--map", "sunlit_grove", "--no-build"])
    assert rc_start == 0
    assert "org.godotengine.Godot" in spawned[-1][0]
    assert spawned[-1][1].get("EVERYONES_GAME_RESET_SAVE") == "1"
    assert spawned[-1][1].get("EVERYONES_GAME_MAP_PRESET") == "sunlit_grove"

    rc_editor = launcher.main(["editor", "--dev-repo-mode", "--no-build"])
    assert rc_editor == 0
    assert "--editor" in spawned[-1][0]
    assert spawned[-1][1].get("EG_ENABLE_REPO_MODE") == "1"

    rc_studio = launcher.main(["studio", "--no-build"])
    assert rc_studio == 0
    assert "res://studio/main_window.tscn" in spawned[-1][0]

    proj_dir = tmp_path / "my_proj"
    proj_dir.mkdir()
    rc_proj = launcher.main(["start", "--no-build", "--project-dir", str(proj_dir)])
    assert rc_proj == 0
    assert f"--filesystem={proj_dir.resolve()}" in spawned[-1][0]
    assert spawned[-1][1].get("EVERYONES_GAME_PROJECT_DIR") == str(proj_dir.resolve())
