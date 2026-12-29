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
                        "id": "coal",
                        "assetId": "coal",
                        "candidates": [{"version": 1, "status": "approved", "approved": True}],
                    },
                    {
                        "id": "wood_sword",
                        "assetId": "wood_sword",
                        "candidates": [{"version": 2, "status": "pending", "approved": False}],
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
                state.enqueued_payloads.append(payload)
                body = json.dumps({"ok": True, "jobId": "job-99"}).encode("utf-8")
                self.send_response(200)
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
    assert sent["reuseChatByGroup"] is True
    assert sent["lockReferenceStyle"] is True
    groups = {t["id"]: t["group"] for t in sent["tasks"]}
    assert groups["coal"] == "eg_items"
    assert groups["dirt"] == "eg_blocks"
    bridge_state = json.loads((repo / "outputs" / "art-raw" / "bridge-state.json").read_text(encoding="utf-8"))
    assert "job-99" in bridge_state["jobs"]


def test_sync_downloads_postprocesses_and_updates_manifest(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = _copy_repo_skeleton(tmp_path)
    monkeypatch.setenv("PIXELFIXER_BIN", "/nonexistent/pixelfixer")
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
        assert state.enqueued_payloads[0]["tasks"][0]["prompt"] == "custom voxel hero turnaround"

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
