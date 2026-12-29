#!/usr/bin/env python3
"""Idempotent installer for the Everyone's Game MCP server configuration."""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import tempfile
import tomllib
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
SERVER_SCRIPT = REPO_ROOT / "tools" / "mcp" / "everyones_game_mcp.py"
GAMREF_MCP_URL = "https://gamref.com/api/mcp"


def build_server_entry() -> dict[str, Any]:
    return {
        "command": "python3",
        "args": [str(SERVER_SCRIPT)],
        "cwd": str(REPO_ROOT),
    }


def build_gamref_server_entry() -> dict[str, Any]:
    return {
        "serverUrl": GAMREF_MCP_URL,
    }


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix=f".{path.name}.",
            dir=str(path.parent),
            delete=False,
        ) as f:
            tmp_path = Path(f.name)
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def upsert_json_mcp_config(config_path: Path, dry_run: bool = False) -> dict[str, Any]:
    existing: dict[str, Any] = {}
    if config_path.exists():
        loaded = json.loads(config_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            existing = loaded
    servers = existing.get("mcpServers")
    if not isinstance(servers, dict):
        servers = {}
        existing["mcpServers"] = servers
    servers["everyones-game"] = build_server_entry()
    servers["gamref"] = build_gamref_server_entry()
    rendered = json.dumps(existing, indent=2, ensure_ascii=False) + "\n"

    if not dry_run:
        config_path.parent.mkdir(parents=True, exist_ok=True)
        if config_path.exists():
            shutil.copy2(config_path, config_path.with_suffix(config_path.suffix + ".bak"))
        _atomic_write_text(config_path, rendered)

    return {
        "target": str(config_path),
        "dry_run": dry_run,
        "server": "everyones-game",
        "servers": ["everyones-game", "gamref"],
    }


def upsert_codex_toml_config(config_path: Path, dry_run: bool = False) -> dict[str, Any]:
    section_names = ("mcp_servers.everyones-game", "mcp_servers.gamref")
    block = (
        f'[mcp_servers.everyones-game]\n'
        f'command = "python3"\n'
        f'args = ["{SERVER_SCRIPT}"]\n'
        f'cwd = "{REPO_ROOT}"\n\n'
        f'[mcp_servers.gamref]\n'
        f'url = "{GAMREF_MCP_URL}"\n'
    )
    content = config_path.read_text(encoding="utf-8") if config_path.exists() else ""
    lines = content.splitlines()
    out_lines: list[str] = []
    skip = False
    for line in lines:
        stripped = line.strip()
        m = re.match(r"^\[([^\]]+)\]\s*(?:#.*)?$", stripped)
        if m:
            hdr = m.group(1).strip()
            skip = any(hdr == s or hdr.startswith(f"{s}.") for s in section_names)
        if not skip:
            out_lines.append(line)

    new_content = "\n".join(out_lines).rstrip()
    if new_content:
        new_content += "\n\n"
    new_content += block
    tomllib.loads(new_content)

    if not dry_run:
        config_path.parent.mkdir(parents=True, exist_ok=True)
        if config_path.exists():
            shutil.copy2(config_path, config_path.with_suffix(config_path.suffix + ".bak"))
        _atomic_write_text(config_path, new_content)

    return {
        "target": str(config_path),
        "dry_run": dry_run,
        "server": "everyones-game",
        "servers": ["everyones-game", "gamref"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Install Everyone's Game MCP config.")
    parser.add_argument("--dry-run", action="store_true", help="Print planned changes without writing files.")
    parser.add_argument(
        "--antigravity-config",
        type=Path,
        default=Path.home() / ".gemini" / "config" / "mcp_config.json",
        help="Path to Antigravity global mcp_config.json (~/.gemini/config/mcp_config.json)",
    )
    parser.add_argument(
        "--codex-config",
        type=Path,
        default=Path.home() / ".codex" / "config.toml",
        help="Path to Codex config.toml",
    )
    args = parser.parse_args(argv)

    results = [
        upsert_json_mcp_config(args.antigravity_config, dry_run=args.dry_run),
        upsert_codex_toml_config(args.codex_config, dry_run=args.dry_run),
    ]
    print(json.dumps({"ok": True, "results": results}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
