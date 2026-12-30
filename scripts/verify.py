#!/usr/bin/env python3
"""Worktree-safe, $TMPDIR-isolated repository verification runner (stdlib-only)."""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def make_env() -> dict[str, str]:
    env = os.environ.copy()
    for var in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        env.pop(var, None)
    tmp_base = env.get("TMPDIR") or tempfile.gettempdir()
    Path(tmp_base).mkdir(parents=True, exist_ok=True)
    env["TMPDIR"] = tmp_base
    env["GOTMPDIR"] = tmp_base
    env["GOCACHE"] = str(Path(tmp_base) / "go-build")
    env["GOPATH"] = str(Path(tmp_base) / "gopath")
    return env


def run_steps(steps: list[tuple[str, list[str], Path | None]], env: dict[str, str]) -> int:
    results: list[tuple[str, int, float]] = []
    t_total = time.monotonic()
    for name, cmd, cwd in steps:
        print(f"\n=== [{name}] {' '.join(cmd)} ===", flush=True)
        t0 = time.monotonic()
        proc = subprocess.run(cmd, cwd=str(cwd or ROOT), env=env, check=False)
        dur = round(time.monotonic() - t0, 2)
        results.append((name, proc.returncode, dur))
        if proc.returncode != 0:
            break

    print("\n--- Verification Summary ---")
    for name, rc, dur in results:
        print(f"  {name:<16} {'PASS' if rc == 0 else 'FAIL'}  ({dur}s)")
    print(f"  total            {round(time.monotonic() - t_total, 2)}s")
    return 0 if all(rc == 0 for _, rc, _ in results) else 1


def _resolve_main_root() -> Path:
    res = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "--git-common-dir"],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode == 0 and res.stdout.strip():
        common = Path(res.stdout.strip())
        if not common.is_absolute():
            common = (ROOT / common).resolve()
        if common.name == ".git":
            return common.parent
    return ROOT


def _resolve_pytest_cmd(env: dict[str, str]) -> list[str] | None:
    main_root = _resolve_main_root()
    for base in (main_root, ROOT):
        py = base / ".venv" / "bin" / "python"
        if py.is_file():
            chk = subprocess.run(
                [str(py), "-c", "import pytest, PIL, numpy"],
                env=env,
                capture_output=True,
                check=False,
            )
            if chk.returncode == 0:
                return [str(py), "-m", "pytest", "-q", "tests/"]

    chk = subprocess.run(
        [sys.executable, "-c", "import pytest, PIL, numpy"],
        env=env,
        capture_output=True,
        check=False,
    )
    if chk.returncode == 0:
        return [sys.executable, "-m", "pytest", "-q", "tests/"]

    if shutil.which("uv"):
        off_chk = subprocess.run(
            ["uv", "run", "--offline", "--with", "pytest", "--with", "pillow", "--with", "numpy", "python", "-c", "import pytest, PIL, numpy"],
            cwd=str(ROOT),
            env=env,
            capture_output=True,
            check=False,
        )
        if off_chk.returncode == 0:
            return ["uv", "run", "--offline", "--with", "pytest", "--with", "pillow", "--with", "numpy", "python", "-m", "pytest", "-q", "tests/"]
        return ["uv", "run", "--with", "pytest", "--with", "pillow", "--with", "numpy", "python", "-m", "pytest", "-q", "tests/"]

    return None


def _cargo_offline_args(env: dict[str, str]) -> list[str]:
    chk = subprocess.run(
        ["cargo", "metadata", "--offline", "--manifest-path", "rust/Cargo.toml", "--format-version", "1"],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        check=False,
    )
    return ["--offline"] if chk.returncode == 0 else []


def run_fast(env: dict[str, str]) -> int:
    steps: list[tuple[str, list[str], Path | None]] = [
        ("arch_guard", [sys.executable, "scripts/arch_guard.py"], None),
    ]
    if (ROOT / "scripts" / "sync_skills.py").is_file():
        steps.append(("skills_sync", [sys.executable, "scripts/sync_skills.py", "--check"], None))

    if (ROOT / "tests").is_dir() and any((ROOT / "tests").rglob("test_*.py")):
        pt = _resolve_pytest_cmd(env)
        if not pt:
            print("ERROR: tests/ exists but no working Python with pytest+pillow+numpy found", file=sys.stderr)
            return 1
        steps.append(("pytest", pt, None))

    if (ROOT / "rust" / "Cargo.toml").is_file():
        if shutil.which("cargo"):
            offline = _cargo_offline_args(env)
            steps.append((
                "cargo_test_schema",
                ["cargo", "test", *offline, "--manifest-path", "rust/Cargo.toml", "-p", "voxel-schema"],
                None,
            ))
            steps.append((
                "cargo_check_ws",
                ["cargo", "check", *offline, "--manifest-path", "rust/Cargo.toml", "--workspace"],
                None,
            ))
            if (ROOT / "sample_project" / "project.json").is_file():
                steps.append((
                    "schema_validate",
                    [
                        "cargo", "run", *offline, "--manifest-path", "rust/Cargo.toml",
                        "-p", "voxel-schema", "--bin", "voxel-schema-cli", "--",
                        "validate", "--project", "sample_project", "--base-pack", "data",
                    ],
                    None,
                ))
        else:
            print(
                "[cargo] skipped (cargo not installed in this environment; "
                "full Rust/Godot gate runs locally via ./scripts/verify.sh --full and in GitHub Actions)",
                flush=True,
            )

    go_dir = ROOT / "services" / "multiplayer"
    if (go_dir / "go.mod").is_file():
        if shutil.which("go"):
            steps.append(("go_vet", ["go", "vet", "./..."], go_dir))
            steps.append(("go_test", ["go", "test", "-count=1", "./..."], go_dir))
        else:
            print(
                "[go] skipped (go not installed in this environment; runs locally via ./scripts/verify.sh --full and in GitHub Actions)",
                flush=True,
            )

    return run_steps(steps, env)


def main() -> int:
    ap = argparse.ArgumentParser(description="Repository verification runner")
    ap.add_argument("--fast", action="store_true", help="Run fast checks")
    ap.parse_args()

    env = make_env()
    if run_fast(env) != 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
