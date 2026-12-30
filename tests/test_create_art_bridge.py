"""Unit tests for tools/assets/create_art_bridge.py and sync_assets.py icons/source support."""

from __future__ import annotations

import base64
import io
import json
import shutil
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "assets"))

import create_art_bridge  # noqa: E402
import sync_assets  # noqa: E402


def _make_png_bytes(size: tuple[int, int] = (32, 32), bg: tuple[int, int, int, int] = (255, 255, 255, 255), fg: tuple[int, int, int, int] = (40, 120, 200, 255)) -> bytes:
    img = Image.new("RGBA", size, bg)
    cx, cy = size[0] // 2, size[1] // 2
    for dx in range(-4, 5):
        for dy in range(-4, 5):
            if 0 <= cx + dx < size[0] and 0 <= cy + dy < size[1]:
                img.putpixel((cx + dx, cy + dy), fg)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _copy_repo_skeleton(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    shutil.copytree(ROOT / "data", repo / "data")
    shutil.copytree(ROOT / "assets", repo / "assets")
    return repo


class _MockCreateArtState:
    def __init__(self) -> None:
        self.enqueued_payloads: list[dict[str, Any]] = []
        self.generate_payloads: list[dict[str, Any]] = []
        self.candidate_png = _make_png_bytes((32, 32))
        self.jobs: list[dict[str, Any]] = [
            {
                "id": "job-1",
                "tasks": [
                    {
                        "id": "task-aaa11111",
                        "source": {"kind": "generic", "externalKey": "coal", "filenameStem": "coal"},
                        "status": "completed",
                        "selectedVersion": 1,
                        "approvedAt": "2026-12-29T12:00:00.000Z",
                        "candidates": [{"version": 1, "mimeType": "image/png"}],
                    },
                    {
                        "id": "task-bbb22222",
                        "source": {"kind": "generic", "externalKey": "wood_sword", "filenameStem": "wood_sword"},
                        "status": "awaiting_review",
                        "selectedVersion": 2,
                        "approvedAt": None,
                        "candidates": [{"version": 2, "mimeType": "image/png"}],
                    },
                    {
                        "id": "task-studio99",
                        "source": {"kind": "studio-asset", "assetId": "coal", "assetKey": "coal"},
                        "status": "completed",
                        "selectedVersion": 1,
                        "approvedAt": "2026-12-29T12:00:00.000Z",
                        "candidates": [{"version": 1, "mimeType": "image/png"}],
                    },
                ],
            }
        ]


def _start_mock_server(state: _MockCreateArtState) -> tuple[ThreadingHTTPServer, str]:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/api/jobs":
                body = json.dumps({"jobs": state.jobs}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path.startswith("/api/candidates/"):
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.end_headers()
                self.wfile.write(state.candidate_png)
                return
            self.send_response(404)
            self.end_headers()

        def do_POST(self) -> None:  # noqa: N802
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length)
            payload = json.loads(raw.decode("utf-8"))
            if self.path == "/api/jobs/from-generic":
                items = payload.get("items")
                if payload.get("format") != "items" or not isinstance(items, list) or not any(
                    isinstance(i, dict) and str(i.get("prompt") or "").strip() for i in items
                ):
                    body = json.dumps({"error": "未解析到任何有效提示词，请检查导入内容"}).encode("utf-8")
                    self.send_response(400)
                    self.send_header("Content-Type", "application/json")
                    self.end_headers()
                    self.wfile.write(body)
                    return
                state.enqueued_payloads.append(payload)
                body = json.dumps({"job": {"id": "job-99", "tasks": []}}).encode("utf-8")
                self.send_response(201)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path.endswith(":generateContent"):
                state.generate_payloads.append(payload)
                b64 = base64.b64encode(state.candidate_png).decode("ascii")
                body = json.dumps(
                    {
                        "candidates": [
                            {"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": b64}}]}}
                        ]
                    }
                ).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
                return
            self.send_response(404)
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    return server, f"http://{host}:{port}"


def test_scan_classifies_missing_placeholder_and_ready(tmp_path: Path) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    res = create_art_bridge.scan_assets(repo)
    assert res["ok"] is True
    by_id = {item["id"]: item for item in res["items"]}
    for missing_id in ("coal", "wood_sword", "stone_sword", "slime_gel", "goblin_fang"):
        assert by_id[missing_id]["status"] == "missing"
    assert by_id["dirt"]["status"] == "placeholder"
    assert res["summary"]["missing"] >= 5


def test_enqueue_groups_and_records_bridge_state(tmp_path: Path) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    state = _MockCreateArtState()
    server, url = _start_mock_server(state)
    try:
        res = create_art_bridge.enqueue_assets(repo, url, asset_ids=["coal", "dirt"], include_placeholders=False)
    finally:
        server.shutdown()

    assert res["ok"] is True
    assert res["job_id"] == "job-99"
    assert res["enqueued"] == 2
    sent = state.enqueued_payloads[0]
    assert sent["format"] == "items"
    assert sent["reuseChatByGroup"] is True
    assert sent["lockReferenceStyle"] is False
    items_by_key = {t["key"]: t for t in sent["items"]}
    assert items_by_key["coal"]["groupKey"] == "eg_items"
    assert items_by_key["coal"]["filenameStem"] == "coal"
    assert items_by_key["dirt"]["groupKey"] == "eg_blocks"
    assert items_by_key["dirt"]["filenameStem"] == "dirt"
    assert items_by_key["dirt"]["title"] == "Dirt (dirt)"
    assert items_by_key["coal"]["prompt"]
    bridge_state = json.loads((repo / "outputs" / "art-raw" / "bridge-state.json").read_text(encoding="utf-8"))
    assert "job-99" in bridge_state["jobs"]


def test_sync_downloads_postprocesses_and_updates_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    monkeypatch.setenv("PIXELFIXER_BIN", "/nonexistent/pixelfixer")
    stone_png = repo / "assets" / "textures" / "blocks" / "stone.png"
    stone_png.unlink(missing_ok=True)
    state = _MockCreateArtState()
    server, url = _start_mock_server(state)
    try:
        res_approved = create_art_bridge.sync_from_create_art(repo, url, job_id="job-1", allow_unapproved=False)
        assert res_approved["synced"] == ["coal"]
        assert "wood_sword" in res_approved["skipped"]

        res_all = create_art_bridge.sync_from_create_art(repo, url, job_id="job-1", allow_unapproved=True)
        assert set(res_all["synced"]) == {"coal", "wood_sword"}
    finally:
        server.shutdown()

    coal_path = repo / "assets" / "icons" / "items" / "coal.png"
    assert coal_path.is_file()
    with Image.open(coal_path) as img:
        assert img.size == (16, 16)
        assert img.getpixel((0, 0))[3] == 0  # edge flood-fill made background transparent

    manifest = json.loads((repo / "assets" / "manifest.json").read_text(encoding="utf-8"))
    icons_by_name = {i["name"]: i for i in manifest["icons"]}
    assert icons_by_name["coal"]["source"] == "create_art"


def test_generate_single_posts_to_gemini_and_updates_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    monkeypatch.setenv("PIXELFIXER_BIN", "/nonexistent/pixelfixer")
    stone_png = repo / "assets" / "textures" / "blocks" / "stone.png"
    stone_png.unlink(missing_ok=True)
    state = _MockCreateArtState()
    server, url = _start_mock_server(state)
    try:
        res = create_art_bridge.generate_single(repo, url, asset_id="goblin_fang")
    finally:
        server.shutdown()

    assert res["ok"] is True
    assert res["target_path"] == "assets/icons/items/goblin_fang.png"
    assert (repo / "assets" / "icons" / "items" / "goblin_fang.png").is_file()


def test_sync_assets_preserves_icons_and_source(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "assets").mkdir(parents=True)
    (repo / "assets" / "manifest.json").write_text(
        json.dumps(
            {
                "textures": [{"name": "dirt", "path": "assets/textures/blocks/dirt.png", "size": [16, 16], "source": "starter"}],
                "sprites": [],
                "icons": [{"name": "coal", "path": "assets/icons/coal.png", "size": [16, 16], "source": "create_art"}],
            }
        ),
        encoding="utf-8",
    )
    src = tmp_path / "incoming"
    (src / "icons").mkdir(parents=True)
    Image.new("RGBA", (16, 16), (10, 20, 30, 255)).save(src / "dirt.png")
    Image.new("RGBA", (16, 16), (50, 60, 70, 255)).save(src / "icons" / "coal.png")

    manifest = sync_assets.sync_assets(src, repo, use_pixelfixer=False)
    assert manifest["textures"][0]["source"] == "starter"
    assert manifest["icons"][0]["source"] == "create_art"


def test_scan_assets_includes_key_prompt_and_gaps(tmp_path: Path) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    res = create_art_bridge.scan_assets(repo)
    assert res["ok"] is True
    assert res["gaps"] == res["items"]
    assert len(res["items"]) > 0
    for item in res["items"]:
        assert item["key"] == item["id"]
        assert isinstance(item["prompt"], str) and len(item["prompt"]) > 0
        if item["section"] == "icons":
            assert item["target_path"].startswith("assets/icons/items/")


def test_sync_rejects_invalid_candidate_version(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    monkeypatch.setenv("PIXELFIXER_BIN", "/nonexistent/pixelfixer")
    stone_png = repo / "assets" / "textures" / "blocks" / "stone.png"
    stone_png.unlink(missing_ok=True)
    state = _MockCreateArtState()
    state.jobs[0]["tasks"][0]["candidates"] = [{"version": "../evil", "approved": True}]
    server, url = _start_mock_server(state)
    try:
        with pytest.raises(ValueError, match="Invalid candidate version"):
            create_art_bridge.sync_from_create_art(repo, url, job_id="job-1")
    finally:
        server.shutdown()


def test_entity_concept_scan_enqueue_override_and_highres_postprocess(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    monkeypatch.setenv("PIXELFIXER_BIN", "/nonexistent/pixelfixer")
    stone_png = repo / "assets" / "textures" / "blocks" / "stone.png"
    stone_png.unlink(missing_ok=True)

    scan = create_art_bridge.scan_assets(repo)
    by_id = {item["id"]: item for item in scan["items"]}
    assert "concept_hero" in by_id
    assert by_id["concept_hero"]["kind"] == "entity_concept"
    assert by_id["concept_hero"]["target_path"] == "assets/concepts/entities/hero.png"

    state = _MockCreateArtState()
    state.candidate_png = _make_png_bytes((512, 512))
    server, url = _start_mock_server(state)
    try:
        enq = create_art_bridge.enqueue_assets(
            repo,
            url,
            asset_ids=["concept_hero"],
            prompt_overrides={"concept_hero": "custom voxel hero turnaround"},
        )
        assert enq["ok"] is True
        assert enq["job_id"] == "job-99"
        assert state.enqueued_payloads[0]["format"] == "items"
        assert state.enqueued_payloads[0]["items"][0]["key"] == "concept_hero"
        assert state.enqueued_payloads[0]["items"][0]["prompt"] == "custom voxel hero turnaround"

        gen = create_art_bridge.generate_single(repo, url, asset_id="concept_hero")
        assert gen["ok"] is True
    finally:
        server.shutdown()

    concept_file = repo / "assets" / "concepts" / "entities" / "hero.png"
    assert concept_file.is_file()
    with Image.open(concept_file) as img:
        assert img.size == (512, 512)


def test_project_flag_sandboxes_scan_and_generate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    proj = tmp_path / "my_project"
    (proj / "blocks").mkdir(parents=True)
    (proj / "entities").mkdir(parents=True)
    (proj / "blocks" / "moss_stone.json").write_text(
        json.dumps({"key": "moss_stone", "name": "Moss Stone", "textures": {"top": "moss_stone_top"}}),
        encoding="utf-8",
    )
    (proj / "entities" / "slime.json").write_text(
        json.dumps({"key": "slime", "name": "Slime", "sprite": "slime_icon"}),
        encoding="utf-8",
    )

    monkeypatch.setenv("PIXELFIXER_BIN", "/nonexistent/pixelfixer")
    rc = create_art_bridge.main(["scan", "--root", str(repo), "--project", str(proj)])
    assert rc == 0
    scan_out = json.loads(capsys.readouterr().out)
    ids = {item["id"] for item in scan_out["items"]}
    assert "moss_stone_top" in ids
    assert "slime_icon" in ids
    assert "coal" not in ids  # repo data/ was not scanned

    state = _MockCreateArtState()
    server, url = _start_mock_server(state)
    try:
        rc_gen = create_art_bridge.main(
            ["generate", "--root", str(repo), "--project", str(proj), "--create-art-url", url, "--asset-id", "moss_stone_top"]
        )
        assert rc_gen == 0
    finally:
        server.shutdown()

    assert (proj / "assets" / "textures" / "blocks" / "moss_stone_top.png").is_file()
    assert (proj / "assets" / "manifest.json").is_file()
    assert not (repo / "assets" / "textures" / "blocks" / "moss_stone_top.png").exists()


def test_http_json_surfaces_create_art_error_message() -> None:
    state = _MockCreateArtState()
    server, url = _start_mock_server(state)
    try:
        with pytest.raises(RuntimeError, match="未解析到任何有效提示词"):
            create_art_bridge._http_json(f"{url}/api/jobs/from-generic", method="POST", payload={"tasks": []})
    finally:
        server.shutdown()


def test_sync_skips_studio_tasks_and_keeps_newest_job_candidate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    monkeypatch.setenv("PIXELFIXER_BIN", "/nonexistent/pixelfixer")
    stone_png = repo / "assets" / "textures" / "blocks" / "stone.png"
    stone_png.unlink(missing_ok=True)
    state = _MockCreateArtState()
    # Newer job-2 has coal completed; older job-1 also has coal completed (must not overwrite)
    state.jobs.insert(
        0,
        {
            "id": "job-2",
            "tasks": [
                {
                    "id": "task-new11111",
                    "source": {"kind": "generic", "externalKey": "coal", "filenameStem": "coal"},
                    "status": "completed",
                    "selectedVersion": 2,
                    "approvedAt": "2026-12-29T12:05:00.000Z",
                    "candidates": [{"version": 1}, {"version": 2}],
                }
            ],
        },
    )
    server, url = _start_mock_server(state)
    try:
        res = create_art_bridge.sync_from_create_art(repo, url, allow_unapproved=False)
    finally:
        server.shutdown()

    assert res["synced"] == ["coal"]
    assert (repo / "outputs" / "art-raw" / "coal_v2.png").is_file()
    assert not (repo / "outputs" / "art-raw" / "coal_v1.png").exists()


def test_summarize_gateway_error_strips_playwright_banner() -> None:
    raw = (
        "browserType.launchPersistentContext: Target page, context or browser has been closed\n"
        "Browser logs:\n\n"
        "╔══════════════════════════════════════════════════════╗\n"
        "║ Looks like you launched a headed browser without X   ║\n"
        "╚══════════════════════════════════════════════════════╝\n"
        "Call log:\n"
        "  - <launching> /usr/bin/google-chrome --disable-field-trial-config --very-long-flag\n"
        "  - [pid=123][err] Authorization required, but no authorization protocol specified\n"
        "  - [pid=123][err] [123:123:1229/202204:ERROR:ozone_platform_x11.cc:259] Missing X server or $DISPLAY\n"
    )
    summary = create_art_bridge._summarize_gateway_error(raw)
    assert "╔" not in summary
    assert "--disable-field-trial-config" not in summary
    assert "Target page, context or browser has been closed" in summary
    assert "Missing X server or $DISPLAY" in summary or "Authorization required" in summary


def test_generate_single_uses_long_timeout_and_utf8_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    seen_timeouts: list[float] = []

    def fake_http_json(url: str, method: str = "GET", payload: dict[str, Any] | None = None, timeout: float = 30.0) -> Any:
        seen_timeouts.append(timeout)
        raise RuntimeError("网关需要登录")

    monkeypatch.setattr(create_art_bridge, "_http_json", fake_http_json)
    rc = create_art_bridge.main(["generate", "--root", str(repo), "--asset-id", "goblin_fang"])
    assert rc == 1
    out = capsys.readouterr().out
    assert "网关需要登录" in out
    assert "\\u7f51\\u5173" not in out
    assert any(t >= 120.0 for t in seen_timeouts)


def test_import_block_texture_converts_webp_and_png_to_16x16(tmp_path: Path) -> None:
    from PIL import Image

    repo = _copy_repo_skeleton(tmp_path)
    webp_path = tmp_path / "grass_top.webp"
    Image.new("RGBA", (64, 64), (72, 168, 56, 255)).save(webp_path, format="WEBP")

    res = create_art_bridge.import_block_texture(repo, "grass_top", webp_path)
    assert res["ok"] is True
    assert res["size"] == [16, 16]
    out_png = repo / "assets" / "textures" / "blocks" / "grass_top.png"
    assert out_png.is_file()
    with Image.open(out_png) as img:
        assert img.size == (16, 16)
    manifest = json.loads((repo / "assets" / "manifest.json").read_text(encoding="utf-8"))
    tex_entries = {e["name"]: e for e in manifest.get("textures", [])}
    assert tex_entries["grass_top"]["source"] == "manual"

    with pytest.raises(ValueError):
        create_art_bridge.import_block_texture(repo, "air", webp_path)
    with pytest.raises(ValueError):
        create_art_bridge.import_block_texture(repo, "../bad", webp_path)


def test_block_texture_enqueue_uses_owning_name_material_prompt_and_no_refs(tmp_path: Path) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    create_art_bridge._save_manifest_entry(
        repo, "textures", "grass_top", "assets/textures/blocks/grass_top.png", [16, 16], source="create_art"
    )
    (repo / "assets" / "textures" / "blocks" / "grass_top.png").write_bytes(_make_png_bytes((16, 16)))

    state = _MockCreateArtState()
    server, url = _start_mock_server(state)
    try:
        res = create_art_bridge.enqueue_assets(repo, url, asset_ids=["grass_side", "dirt"], include_placeholders=True)
    finally:
        server.shutdown()

    assert res["ok"] is True
    sent = state.enqueued_payloads[0]
    assert sent["reuseChatByGroup"] is False
    assert sent["lockReferenceStyle"] is False
    by_key = {it["key"]: it for it in sent["items"]}
    assert by_key["dirt"]["title"] == "Dirt (dirt)"
    assert "Grass Block" not in by_key["dirt"]["prompt"]
    assert "brown" in by_key["dirt"]["prompt"].lower()
    assert "no green grass" in by_key["dirt"]["prompt"].lower()
    assert by_key["grass_side"]["title"] == "Grass Block - Side (grass_side)"
    assert "brown soil" in by_key["grass_side"]["prompt"].lower()
    assert "not full green" in by_key["grass_side"]["prompt"].lower()
    assert "referenceFiles" not in by_key["dirt"]
    assert "referenceFiles" not in by_key["grass_side"]


def test_generate_single_routed_procedural_and_dry_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    monkeypatch.setenv("PIXELFIXER_BIN", "/nonexistent/pixelfixer")
    for k in ("EG_CREATE_ART_URL", "CREATE_ART_URL", "GEMINI_API_KEY", "OPENAI_API_KEY", "EG_CODEX_BIN", "EG_AGY_BIN"):
        monkeypatch.delenv(k, raising=False)
    stone_png = repo / "assets" / "textures" / "blocks" / "stone.png"
    stone_png.unlink(missing_ok=True)

    # With an API key configured, dry-run on auto route returns exit_code=2 without writing target file
    monkeypatch.setenv("OPENAI_API_KEY", "sk-" + "0" * 16)
    dry = create_art_bridge.generate_single(
        repo,
        "http://127.0.0.1:1",
        asset_id="stone",
        route="auto",
        execute=False,
    )
    assert dry["dry_run"] is True
    assert dry["exit_code"] == 2
    assert not (repo / "assets" / "textures" / "blocks" / "stone.png").exists()

    # With no API keys and empty PATH, auto route falls through to procedural (exit_code=0)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("PATH", "")
    auto_proc = create_art_bridge.generate_single(
        repo,
        "http://127.0.0.1:1",
        asset_id="stone",
        route="auto",
        execute=False,
    )
    assert auto_proc["ok"] is True
    assert auto_proc["route"] == "procedural"
    assert auto_proc["exit_code"] == 0
    stone_png.unlink(missing_ok=True)

    # CLI doctor subcommand returns 0 and lists routes
    rc_doc = create_art_bridge.main(["doctor", "--root", str(repo), "--create-art-url", "http://127.0.0.1:1"])
    assert rc_doc == 0
    doc_out = json.loads(capsys.readouterr().out)
    assert doc_out["ok"] is True
    assert "routes" in doc_out

    # Procedural route executes offline, writes 16x16 PNG, updates manifest source="procedural"
    proc_res = create_art_bridge.generate_single(
        repo,
        "http://127.0.0.1:1",
        asset_id="stone",
        route="procedural",
        execute=True,
    )
    assert proc_res["ok"] is True
    assert proc_res["route"] == "procedural"
    assert proc_res["exit_code"] == 0
    stone_png = repo / "assets" / "textures" / "blocks" / "stone.png"
    assert stone_png.is_file()
    manifest = json.loads((repo / "assets" / "manifest.json").read_text(encoding="utf-8"))
    stone_entry = next(item for item in manifest["textures"] if item["name"] == "stone")
    assert stone_entry["source"] == "procedural"


def test_http_json_retries_transient_429_and_503_but_fails_fast_on_400(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(create_art_bridge.time, "sleep", lambda _s: None)
    calls = {"n": 0}
    state = _MockCreateArtState()

    class FlakyHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

        def do_POST(self) -> None:  # noqa: N802
            calls["n"] += 1
            if calls["n"] == 1:
                self.send_response(429)
                self.send_header("Retry-After", "0")
                self.end_headers()
                self.wfile.write(b'{"error":"rate_limited"}')
                return
            if calls["n"] == 2:
                self.send_response(503)
                self.end_headers()
                self.wfile.write(b'{"error":"unavailable"}')
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok":true}')

        def do_GET(self) -> None:  # noqa: N802
            calls["n"] += 1
            self.send_response(400)
            self.end_headers()
            self.wfile.write(b'{"error":"bad_request"}')

    server = ThreadingHTTPServer(("127.0.0.1", 0), FlakyHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address
    url = f"http://{host}:{port}"
    try:
        res = create_art_bridge._http_json(f"{url}/v1beta/models/test:generateContent", method="POST", payload={})
        assert res == {"ok": True}
        assert calls["n"] == 3

        calls["n"] = 0
        with pytest.raises(RuntimeError, match="HTTP 400"):
            create_art_bridge._http_json(f"{url}/bad", method="GET")
        assert calls["n"] == 1
    finally:
        server.shutdown()
        _ = state


def test_generate_single_rejects_truncated_or_safety_finish_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    monkeypatch.setattr(create_art_bridge.time, "sleep", lambda _s: None)

    for reason in ("MAX_TOKENS", "SAFETY"):
        def fake_http_json(_url: str, method: str = "GET", payload: dict[str, Any] | None = None, timeout: float = 30.0) -> Any:
            return {
                "candidates": [
                    {
                        "finishReason": reason,
                        "content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": ""}}]},
                    }
                ]
            }

        monkeypatch.setattr(create_art_bridge, "_http_json", fake_http_json)
        with pytest.raises(RuntimeError, match=f"finish_reason={reason}"):
            create_art_bridge.generate_single(repo, "http://127.0.0.1:43215", asset_id="coal", route="create_art")


def test_generate_single_records_token_usage_in_return_and_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    monkeypatch.setenv("PIXELFIXER_BIN", "/nonexistent/pixelfixer")
    b64 = base64.b64encode(_make_png_bytes((32, 32))).decode("ascii")

    def fake_http_json(_url: str, method: str = "GET", payload: dict[str, Any] | None = None, timeout: float = 30.0) -> Any:
        return {
            "candidates": [
                {
                    "finishReason": "STOP",
                    "content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": b64}}]},
                }
            ],
            "usageMetadata": {
                "promptTokenCount": 120,
                "candidatesTokenCount": 45,
                "totalTokenCount": 165,
            },
        }

    monkeypatch.setattr(create_art_bridge, "_http_json", fake_http_json)
    res = create_art_bridge.generate_single(repo, "http://127.0.0.1:43215", asset_id="coal", route="create_art")
    assert res["ok"] is True
    assert res["finish_reason"] == "STOP"
    assert res["usage"] == {"prompt_tokens": 120, "completion_tokens": 45, "total_tokens": 165}

    ledger_lines = (repo / ".forge" / "ledger.jsonl").read_text(encoding="utf-8").strip().splitlines()
    last_entry = json.loads(ledger_lines[-1])
    assert last_entry["usage"] == {"prompt_tokens": 120, "completion_tokens": 45, "total_tokens": 165}
    assert last_entry["finish_reason"] == "STOP"


def test_project_extends_base_pack_merges_and_isolates_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    proj = tmp_path / "overlay_project"
    (proj / "blocks").mkdir(parents=True)
    (proj / "project.json").write_text(
        json.dumps({"schema_version": 3, "id": "overlay_demo", "name": "Overlay Demo", "extends_base_pack": True}),
        encoding="utf-8",
    )
    (proj / "blocks" / "smelter.json").write_text(
        json.dumps({"key": "overlay_demo:smelter", "name": "Smelter", "textures": {"top": "smelter_top"}}),
        encoding="utf-8",
    )

    monkeypatch.setenv("PIXELFIXER_BIN", "/nonexistent/pixelfixer")

    rc = create_art_bridge.main(["scan", "--root", str(repo), "--project", str(proj)])
    assert rc == 0
    scan_out = json.loads(capsys.readouterr().out)
    by_id = {item["id"]: item for item in scan_out["items"]}
    assert "smelter_top" in by_id
    assert "concept_hero" in by_id
    assert "dirt" in by_id
    assert by_id["dirt"]["scope"] == "base"
    assert by_id["smelter_top"]["scope"] == "missing"

    repo_concept = repo / "assets" / "concepts" / "entities" / "hero.png"
    repo_concept_before = repo_concept.read_bytes() if repo_concept.is_file() else None

    state = _MockCreateArtState()
    state.jobs.append({
        "id": "job-concept",
        "tasks": [
            {
                "id": "task-concept-hero",
                "source": {"kind": "generic", "externalKey": "concept_hero", "filenameStem": "concept_hero"},
                "status": "completed",
                "selectedVersion": 1,
                "approvedAt": "2026-12-30T12:00:00.000Z",
                "candidates": [{"version": 1, "mimeType": "image/png"}],
            }
        ],
    })
    server, url = _start_mock_server(state)
    try:
        rc_enq = create_art_bridge.main([
            "enqueue",
            "--root",
            str(repo),
            "--project",
            str(proj),
            "--create-art-url",
            url,
            "--asset-ids",
            "concept_hero",
            "--prompt",
            "custom project hero prompt",
        ])
        assert rc_enq == 0
        enq_out = json.loads(capsys.readouterr().out)
        assert enq_out["ok"] is True
        assert enq_out["assets"] == ["concept_hero"]
        assert (proj / "outputs" / "art-raw" / "bridge-state.json").is_file()
        assert not (repo / "outputs" / "art-raw" / "bridge-state.json").exists()

        rc_sync = create_art_bridge.main([
            "sync",
            "--root",
            str(repo),
            "--project",
            str(proj),
            "--create-art-url",
            url,
            "--allow-unapproved",
        ])
        assert rc_sync == 0
        sync_out = json.loads(capsys.readouterr().out)
        assert "concept_hero" in sync_out["synced"]
    finally:
        server.shutdown()

    assert (proj / "assets" / "concepts" / "entities" / "hero.png").is_file()
    if repo_concept_before is None:
        assert not repo_concept.exists()
    else:
        assert repo_concept.read_bytes() == repo_concept_before

    rc_rescan = create_art_bridge.main(["scan", "--root", str(repo), "--project", str(proj)])
    assert rc_rescan == 0
    rescan_by_id = {item["id"]: item for item in json.loads(capsys.readouterr().out)["items"]}
    assert rescan_by_id["concept_hero"]["scope"] == "project"
    assert rescan_by_id["concept_hero"]["status"] == "ready"

    raw_png = tmp_path / "dirt_upload.png"
    raw_png.write_bytes(_make_png_bytes((32, 32)))
    rc_imp = create_art_bridge.main([
        "import-texture",
        "--root",
        str(repo),
        "--project",
        str(proj),
        "--name",
        "dirt",
        "--input",
        str(raw_png),
    ])
    assert rc_imp == 0
    assert (proj / "assets" / "textures" / "blocks" / "dirt.png").is_file()
    assert not (repo / "outputs" / "art-raw" / "dirt_import.png").exists()
