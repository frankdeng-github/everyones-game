#!/usr/bin/env python3
"""
Everyone's Game — Workbench Launcher (Go Control Plane + Rust GDExtension + Godot Frontend).

Usage:
  python3 scripts/launcher.py start [--backend-only] [--keep-backend] [--no-build] [--notify] [--addr 127.0.0.1:18080]
  python3 scripts/launcher.py editor [--no-build] [--addr 127.0.0.1:18080]
  python3 scripts/launcher.py stop [--quiet]
  python3 scripts/launcher.py status [--json] [--notify] [--addr 127.0.0.1:18080]
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
STATE_DIR = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")) / "everyones-game"
CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "everyones-game"
BACKEND_BIN = CACHE_DIR / "bin" / "controlplane"
BACKEND_PID = STATE_DIR / "backend.pid"
FRONTEND_PID = STATE_DIR / "frontend.pid"
LOCK_FILE = STATE_DIR / "startup.lock"
BACKEND_LOG = STATE_DIR / "backend.log"
FRONTEND_LOG = STATE_DIR / "frontend.log"
LAUNCHER_LOG = STATE_DIR / "launcher.log"
ICON_PATH = ROOT / "assets" / "icons" / "everyones-game.png"
DEFAULT_ADDR = os.environ.get("EG_MP_ADDR", "127.0.0.1:18080")


def _log(msg: str) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with LAUNCHER_LOG.open("a", encoding="utf-8") as f:
        f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}\n")


def build_runtime_env(
    base_env: Mapping[str, str] | None = None,
    home: Path | None = None,
) -> dict[str, str]:
    """Ensure ~/.local/bin and ~/.cargo/bin are prepended to PATH without duplicates."""
    env = dict(os.environ if base_env is None else base_env)
    user_home = Path.home() if home is None else home
    extra_dirs = [str(user_home / ".local" / "bin"), str(user_home / ".cargo" / "bin")]
    current_parts = [p for p in env.get("PATH", "").split(os.pathsep) if p]
    merged: list[str] = []
    for p in extra_dirs + current_parts:
        if p not in merged:
            merged.append(p)
    env["PATH"] = os.pathsep.join(merged)
    return env


def needs_rebuild(
    artifact: Path,
    source_paths: Sequence[Path],
    suffixes: Sequence[str],
    exact_names: Sequence[str] = (),
) -> bool:
    """Return True if artifact is missing or any matching source file is newer than artifact."""
    if not artifact.is_file():
        return True
    artifact_mtime = artifact.stat().st_mtime
    for src in source_paths:
        if not src.exists():
            continue
        if src.is_file():
            if src.stat().st_mtime > artifact_mtime:
                return True
            continue
        for item in src.rglob("*"):
            if not item.is_file():
                continue
            if item.name in exact_names or item.suffix in suffixes:
                if item.stat().st_mtime > artifact_mtime:
                    return True
    return False


def is_backend_healthy(addr: str, timeout: float = 0.5) -> bool:
    """Check Go multiplayer control plane /healthz endpoint."""
    url = f"http://{addr}/healthz"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as resp:
            return resp.status == 200
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def notify(title: str, body: str, urgency: str = "normal") -> None:
    """Best-effort desktop notification via notify-send."""
    if shutil.which("notify-send") is None:
        return
    cmd = ["notify-send", "-u", urgency, "-a", "Everyone's Game"]
    if ICON_PATH.is_file():
        cmd.extend(["-i", str(ICON_PATH)])
    cmd.extend([title, body])
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=3)
    except Exception:
        pass


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def stop_pid_file(pid_file: Path, wait_seconds: float = 5.0) -> bool:
    """Stop process recorded in pid_file cleanly (SIGTERM -> wait -> SIGKILL)."""
    if not pid_file.is_file():
        return False
    raw = pid_file.read_text(encoding="utf-8").strip()
    pid_file.unlink(missing_ok=True)
    if not raw:
        return False
    try:
        pid = int(raw)
    except ValueError:
        return False

    if not _pid_alive(pid):
        return False

    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(pid, sig)
        except ProcessLookupError:
            return True
        except PermissionError:
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                return True
        if sig == signal.SIGTERM:
            deadline = time.monotonic() + wait_seconds
            while time.monotonic() < deadline:
                if not _pid_alive(pid):
                    return True
                time.sleep(0.1)
    return not _pid_alive(pid)


def ensure_backend(addr: str, env: dict[str, str], rebuild: bool = True) -> tuple[bool, int | None]:
    """Ensure Go control plane is running on addr; returns (started_by_us, pid)."""
    if is_backend_healthy(addr):
        _log(f"Reusing healthy backend at {addr}")
        return False, None

    mp_dir = ROOT / "services" / "multiplayer"
    if rebuild and needs_rebuild(BACKEND_BIN, [mp_dir], (".go",), ("go.mod", "go.sum")):
        _log(f"Building Go controlplane -> {BACKEND_BIN}")
        BACKEND_BIN.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            ["go", "build", "-o", str(BACKEND_BIN), "./cmd/controlplane"],
            cwd=str(mp_dir),
            env=env,
            check=True,
        )

    STATE_DIR.mkdir(parents=True, exist_ok=True)
    run_env = dict(env)
    run_env["EG_MP_ADDR"] = addr
    log_f = BACKEND_LOG.open("a", encoding="utf-8")
    proc = subprocess.Popen(
        [str(BACKEND_BIN)],
        cwd=str(mp_dir),
        env=run_env,
        stdout=log_f,
        stderr=subprocess.STDOUT,
        start_new_session=True,
    )
    BACKEND_PID.write_text(f"{proc.pid}\n", encoding="utf-8")

    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        if is_backend_healthy(addr, timeout=0.3):
            _log(f"Backend started pid={proc.pid} addr={addr}")
            return True, proc.pid
        if proc.poll() is not None:
            break
        time.sleep(0.1)

    stop_pid_file(BACKEND_PID, wait_seconds=2.0)
    notify("Everyone's Game 启动失败", f"后端未能启动，请查看日志：{BACKEND_LOG}", urgency="critical")
    raise RuntimeError(f"Backend failed health check on {addr}; see {BACKEND_LOG}")


def ensure_gdext_and_import(env: dict[str, str], rebuild: bool = True) -> None:
    """Build voxel-gdext if needed and ensure Godot extension_list.cfg is imported."""
    gdext_so = ROOT / "rust" / "target" / "debug" / "libvoxel_gdext.so"
    rust_sources = [ROOT / "rust" / "crates", ROOT / "rust" / "Cargo.toml", ROOT / "rust" / "Cargo.lock"]
    if rebuild and needs_rebuild(gdext_so, rust_sources, (".rs",), ("Cargo.toml", "Cargo.lock")):
        _log("Building Rust voxel-gdext...")
        notify("Everyone's Game", "正在编译 Rust 核心引擎...")
        subprocess.run(
            ["cargo", "build", "--manifest-path", str(ROOT / "rust" / "Cargo.toml"), "-p", "voxel-gdext"],
            cwd=str(ROOT),
            env=env,
            check=True,
        )

    ext_cfg = ROOT / "godot" / ".godot" / "extension_list.cfg"
    if not ext_cfg.is_file():
        _log("Importing Godot project metadata...")
        subprocess.run(
            [
                "flatpak",
                "run",
                f"--filesystem={ROOT}",
                "org.godotengine.Godot",
                "--headless",
                "--path",
                str(ROOT / "godot"),
                "--import",
                "--quit",
            ],
            cwd=str(ROOT),
            env=env,
            check=True,
        )


def _launch_godot(editor: bool, addr: str, keep_backend: bool, no_build: bool) -> int:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    lock_fh = LOCK_FILE.open("w", encoding="utf-8")
    try:
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        notify("Everyone's Game", "工作台正在启动中，请稍候...")
        return 0

    env = build_runtime_env()
    started_backend = False
    try:
        started_backend, _ = ensure_backend(addr, env, rebuild=not no_build)
        ensure_gdext_and_import(env, rebuild=not no_build)

        mode_label = "Godot 编辑器" if editor else "工作台"
        notify("Everyone's Game 工作台已就绪", f"后端 http://{addr} 运行中，正在打开{mode_label}...")

        cmd = [
            "flatpak",
            "run",
            f"--filesystem={ROOT}",
            "org.godotengine.Godot",
        ]
        if editor:
            cmd.append("--editor")
        cmd.extend(["--path", str(ROOT / "godot")])

        log_f = FRONTEND_LOG.open("a", encoding="utf-8")
        proc = subprocess.Popen(
            cmd,
            cwd=str(ROOT),
            env=env,
            stdout=log_f,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        FRONTEND_PID.write_text(f"{proc.pid}\n", encoding="utf-8")
        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
        lock_fh.close()

        rc = proc.wait()
        return rc
    finally:
        FRONTEND_PID.unlink(missing_ok=True)
        if started_backend and not keep_backend:
            stop_pid_file(BACKEND_PID)
        try:
            lock_fh.close()
        except Exception:
            pass


def cmd_start(args: argparse.Namespace) -> int:
    env = build_runtime_env()
    if args.backend_only:
        started, pid = ensure_backend(args.addr, env, rebuild=not args.no_build)
        msg = f"后端运行中：http://{args.addr}" + (f" (PID {pid})" if started and pid else "（复用现有实例）")
        print(msg)
        if args.notify:
            notify("Everyone's Game 后端已就绪", msg)
        return 0
    return _launch_godot(editor=False, addr=args.addr, keep_backend=args.keep_backend, no_build=args.no_build)


def cmd_editor(args: argparse.Namespace) -> int:
    return _launch_godot(editor=True, addr=args.addr, keep_backend=False, no_build=args.no_build)


def cmd_stop(args: argparse.Namespace) -> int:
    fe_stopped = stop_pid_file(FRONTEND_PID)
    be_stopped = stop_pid_file(BACKEND_PID)
    msg = f"已停止前端={fe_stopped}，已停止后端={be_stopped}"
    print(msg)
    if not args.quiet:
        notify("Everyone's Game", "后端与前端已关闭")
    return 0


def cmd_status(args: argparse.Namespace) -> int:
    healthy = is_backend_healthy(args.addr)
    gdext_ready = (ROOT / "rust" / "target" / "debug" / "libvoxel_gdext.so").is_file()
    info = {
        "addr": args.addr,
        "backend_healthy": healthy,
        "backend_pid": BACKEND_PID.read_text(encoding="utf-8").strip() if BACKEND_PID.is_file() else None,
        "frontend_pid": FRONTEND_PID.read_text(encoding="utf-8").strip() if FRONTEND_PID.is_file() else None,
        "gdext_ready": gdext_ready,
        "logs_dir": str(STATE_DIR),
    }
    if args.json:
        print(json.dumps(info, ensure_ascii=False, indent=2))
    else:
        be_txt = "运行中" if healthy else "未运行"
        gd_txt = "就绪" if gdext_ready else "未编译"
        summary = f"后端 ({args.addr}): {be_txt} | 核心引擎: {gd_txt}"
        print(summary)
        if args.notify:
            notify("Everyone's Game 状态", summary)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Everyone's Game Workbench Launcher")
    sub = parser.add_subparsers(dest="command")

    p_start = sub.add_parser("start", help="Start backend + Godot frontend")
    p_start.add_argument("--backend-only", action="store_true", help="Only start Go multiplayer backend")
    p_start.add_argument("--keep-backend", action="store_true", help="Keep backend running after Godot exits")
    p_start.add_argument("--no-build", action="store_true", help="Skip Go/Rust incremental rebuild checks")
    p_start.add_argument("--notify", action="store_true", help="Send desktop notification")
    p_start.add_argument("--addr", default=DEFAULT_ADDR, help="Backend listen address")

    p_editor = sub.add_parser("editor", help="Start backend + Godot Editor")
    p_editor.add_argument("--no-build", action="store_true", help="Skip Go/Rust incremental rebuild checks")
    p_editor.add_argument("--addr", default=DEFAULT_ADDR, help="Backend listen address")

    p_stop = sub.add_parser("stop", help="Stop running frontend and backend")
    p_stop.add_argument("--quiet", action="store_true", help="Suppress desktop notification")

    p_status = sub.add_parser("status", help="Show backend and engine status")
    p_status.add_argument("--json", action="store_true", help="Output JSON")
    p_status.add_argument("--notify", action="store_true", help="Send desktop notification")
    p_status.add_argument("--addr", default=DEFAULT_ADDR, help="Backend listen address")

    args = parser.parse_args(argv)
    cmd = args.command or "start"
    if cmd == "start":
        if not hasattr(args, "backend_only"):
            args.backend_only = False
            args.keep_backend = False
            args.no_build = False
            args.notify = False
            args.addr = DEFAULT_ADDR
        return cmd_start(args)
    if cmd == "editor":
        return cmd_editor(args)
    if cmd == "stop":
        return cmd_stop(args)
    if cmd == "status":
        return cmd_status(args)
    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
