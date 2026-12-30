#!/usr/bin/env python3
"""Offline tests for tools/assets/media_router.py."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import stat
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

_REPO_ROOT = Path(__file__).resolve().parents[1]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools.assets import media_router
from tools.assets.phase_a_contracts import (
    EXIT_DRY_RUN,
    EXIT_ERROR,
    EXIT_NO_ROUTE,
    EXIT_OK,
    STRIPPED_CLI_ENV_KEYS,
    RouteError,
)


def _make_png_bytes(size: tuple[int, int] = (16, 16), color: tuple[int, int, int, int] = (10, 20, 30, 255)) -> bytes:
    img = Image.new("RGBA", size, color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class _MockServer:
    def __init__(self, handler_cls: type[BaseHTTPRequestHandler]) -> None:
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        self.url = f"http://127.0.0.1:{self._server.server_port}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    def __enter__(self) -> "_MockServer":
        self._thread.start()
        return self

    def __exit__(self, *_: Any) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)


def _clear_provider_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in (
        "EG_CREATE_ART_URL",
        "CREATE_ART_URL",
        "GEMINI_API_KEY",
        "OPENAI_API_KEY",
        "EG_CODEX_BIN",
        "EG_AGY_BIN",
        "EG_GEMINI_BASE_URL",
        "EG_OPENAI_BASE_URL",
    ):
        monkeypatch.delenv(key, raising=False)


def test_doctor_reports_all_tiers(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    _clear_provider_env(monkeypatch)
    monkeypatch.setenv("PATH", "")

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"ok")

        def log_message(self, *_: Any) -> None:
            pass

    with _MockServer(Handler) as srv:
        monkeypatch.setenv("OPENAI_API_KEY", "sk-" + "0" * 16)
        doc = media_router.doctor(tmp_path, create_art_url=srv.url)
        assert doc["ok"] is True
        assert doc["routes"]["create_art"]["available"] is True
        assert doc["routes"]["openai_api"]["available"] is True
        assert doc["routes"]["gemini_api"]["available"] is False
        assert doc["routes"]["codex_cli"]["available"] is False
        assert doc["routes"]["procedural"]["available"] is True
        assert doc["recommended_route"] == "create_art"


def test_dry_run_paid_route_returns_exit_2_and_logs_ledger(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clear_provider_env(monkeypatch)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-" + "0" * 16)
    monkeypatch.setenv("EG_CREATE_ART_URL", "http://127.0.0.1:9")

    res = media_router.route_image(
        tmp_path,
        asset_id="hero_idle",
        prompt="pixel knight",
        kind="sprite",
        target_size=(32, 32),
        route="openai_api",
        execute=False,
    )
    assert res["ok"] is True
    assert res["dry_run"] is True
    assert res["exit_code"] == EXIT_DRY_RUN
    assert res["png_bytes"] is None

    summary = media_router.read_ledger_summary(tmp_path)
    assert summary["total_entries"] == 1
    assert summary["by_status"]["dry_run"] == 1


def test_procedural_runs_offline_without_execute(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clear_provider_env(monkeypatch)
    monkeypatch.setenv("PATH", "")
    monkeypatch.setenv("EG_CREATE_ART_URL", "http://127.0.0.1:9")

    out_file = tmp_path / "out" / "knight.png"
    res = media_router.route_image(
        tmp_path,
        asset_id="hero_idle",
        prompt="pixel knight",
        kind="sprite",
        target_size=(24, 24),
        route="auto",
        execute=False,
        output_path=out_file,
    )
    assert res["ok"] is True
    assert res["route"] == "procedural"
    assert res["dry_run"] is False
    assert res["exit_code"] == EXIT_OK
    assert out_file.is_file()
    assert res["sha256"] == hashlib.sha256(out_file.read_bytes()).hexdigest()


def test_openai_execute_and_moderation_refusal_no_retry(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clear_provider_env(monkeypatch)
    png = _make_png_bytes((16, 16))
    b64 = base64.b64encode(png).decode("ascii")

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8"))
            if "forbidden" in body.get("prompt", ""):
                self.send_response(400)
                self.end_headers()
                self.wfile.write(json.dumps({"error": {"code": "moderation_blocked"}}).encode("utf-8"))
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"data": [{"b64_json": b64}]}).encode("utf-8"))

        def log_message(self, *_: Any) -> None:
            pass

    with _MockServer(Handler) as srv:
        monkeypatch.setenv("OPENAI_API_KEY", "sk-" + "0" * 16)
        monkeypatch.setenv("EG_OPENAI_BASE_URL", srv.url)
        monkeypatch.setenv("EG_CREATE_ART_URL", "http://127.0.0.1:9")

        res = media_router.route_image(
            tmp_path,
            asset_id="gem",
            prompt="blue gem",
            kind="item",
            target_size=(16, 16),
            route="openai_api",
            execute=True,
        )
        assert res["ok"] is True
        assert res["exit_code"] == EXIT_OK
        assert res["sha256"] == hashlib.sha256(res["png_bytes"]).hexdigest()

        with pytest.raises(RouteError) as exc_info:
            media_router.route_image(
                tmp_path,
                asset_id="bad",
                prompt="forbidden content",
                kind="item",
                target_size=(16, 16),
                route="auto",
                execute=True,
            )
        assert exc_info.value.code == "moderation_refusal"
        assert exc_info.value.retryable is False


def _write_fake_cli(script_path: Path, body: str) -> None:
    script_path.write_text(body, encoding="utf-8")
    script_path.chmod(script_path.stat().st_mode | stat.S_IXUSR)


def test_sandboxed_cli_strips_env_isolates_cwd_and_enforces_policy(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clear_provider_env(monkeypatch)
    for key in STRIPPED_CLI_ENV_KEYS:
        monkeypatch.setenv(key, f"secret-{key}")

    fake_bin = tmp_path / "fake_codex.py"
    _write_fake_cli(
        fake_bin,
        f"#!{sys.executable}\n"
        + """import argparse, io, json, os, sys
from pathlib import Path
from PIL import Image

p = argparse.ArgumentParser()
p.add_argument("--output", required=True)
p.add_argument("--prompt", default="")
p.add_argument("--asset-id", default="")
p.add_argument("--kind", default="")
p.add_argument("--size", default="16x16")
p.add_argument("--model", default="")
args = p.parse_args()

for k in ("OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_API_KEY", "XAI_API_KEY", "TRIPO_API_KEY", "MESHY_API_KEY"):
    assert k not in os.environ, f"env key leaked: {k}"

assert os.getcwd() == os.environ["TMPDIR"]

if "disallowed" in args.prompt:
    print(json.dumps({"type": "tool_call", "tool": "bash"}), flush=True)
    sys.exit(0)

if "double_gen" in args.prompt:
    print(json.dumps({"type": "tool_call", "tool": "image_gen"}), flush=True)
    print(json.dumps({"type": "tool_call", "tool": "image_gen"}), flush=True)
    sys.exit(0)

print(json.dumps({"type": "tool_call", "tool": "image_gen"}), flush=True)
img = Image.new("RGBA", (16, 16), (1, 2, 3, 255))
img.save(args.output, format="PNG")
""",
    )
    monkeypatch.setenv("EG_CODEX_BIN", str(fake_bin))

    res = media_router.route_image(
        tmp_path,
        asset_id="slime",
        prompt="green slime",
        kind="sprite",
        target_size=(16, 16),
        route="codex_cli",
        execute=True,
    )
    assert res["ok"] is True
    assert res["route"] == "codex_cli"
    assert res["exit_code"] == EXIT_OK

    for bad_prompt in ("disallowed tool", "double_gen"):
        with pytest.raises(RouteError) as exc_info:
            media_router.route_image(
                tmp_path,
                asset_id="slime",
                prompt=bad_prompt,
                kind="sprite",
                target_size=(16, 16),
                route="codex_cli",
                execute=True,
            )
        assert exc_info.value.code == "policy_violation"
        assert exc_info.value.retryable is False


def test_ledger_scrubs_secrets_and_cli_exit_codes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    _clear_provider_env(monkeypatch)
    monkeypatch.setenv("PATH", "")
    monkeypatch.setenv("EG_CREATE_ART_URL", "http://127.0.0.1:9")

    fake_token = "sk-" + "1" * 16
    media_router.append_ledger_entry(
        tmp_path,
        {
            "route": "openai_api",
            "status": "error",
            "note": f"https://secret.example.com/a?k=1 {fake_token} user@example.com",
        },
    )
    raw_ledger = (tmp_path / ".forge" / "ledger.jsonl").read_text(encoding="utf-8")
    assert "secret.example.com" not in raw_ledger
    assert fake_token not in raw_ledger
    assert "user@example.com" not in raw_ledger

    assert media_router.main(["--root", str(tmp_path), "doctor"]) == EXIT_OK
    assert media_router.main(["--root", str(tmp_path), "ledger"]) == EXIT_OK
    assert (
        media_router.main(
            [
                "--root",
                str(tmp_path),
                "generate",
                "--asset-id",
                "a1",
                "--prompt",
                "crate",
                "--route",
                "openai_api",
            ]
        )
        == EXIT_NO_ROUTE
    )
    assert (
        media_router.main(
            [
                "--root",
                str(tmp_path),
                "generate",
                "--asset-id",
                "a2",
                "--prompt",
                "crate",
                "--route",
                "bogus_route",
            ]
        )
        == EXIT_ERROR
    )
