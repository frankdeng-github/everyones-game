"""Deterministic regression tests for tools/assets/audio_bridge.py."""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "assets"))

import audio_bridge


def test_scan_reports_missing_and_present_audio(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "assets" / "audio").mkdir(parents=True)
    wav_bytes = audio_bridge.synthesize_procedural_wav("ui_click", duration_sec=0.12)
    (repo / "assets" / "audio" / "ui_click.wav").write_bytes(wav_bytes)
    (repo / "assets" / "manifest.json").write_text(
        json.dumps({
            "textures": [],
            "sprites": [],
            "audio": [{"name": "ui_click", "path": "assets/audio/ui_click.wav", "format": "wav", "source": "procedural_sfx"}],
        }),
        encoding="utf-8",
    )

    scan = audio_bridge.scan_audio(repo, mirli_url="http://127.0.0.1:1")
    assert scan["ok"] is True
    assert scan["present_count"] == 1
    assert scan["missing_count"] == len(audio_bridge.DEFAULT_AUDIO_SPECS) - 1
    assert "ui_click" not in scan["missing"]
    assert "block_break" in scan["missing"]


def test_generate_procedural_updates_manifest_and_passes_qa(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "assets").mkdir(parents=True)

    res = audio_bridge.generate_audio_asset(
        repo,
        "ui_click",
        provider="procedural",
        out_format="wav",
    )
    assert res["ok"] is True
    assert res["source"] == "procedural_sfx"
    assert res["qa"]["silent"] is False
    assert res["qa"]["clipping"] is False
    assert (repo / res["path"]).is_file()

    manifest = json.loads((repo / "assets" / "manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["audio"]) == 1
    assert manifest["audio"][0]["name"] == "ui_click"


def test_procedural_variation_regenerates_audibly_new_take(tmp_path: Path) -> None:
    canonical_a = audio_bridge.synthesize_procedural_wav("player_jump", duration_sec=0.25)
    canonical_b = audio_bridge.synthesize_procedural_wav("player_jump", duration_sec=0.25, variation=0)
    assert canonical_a == canonical_b, "variation=0 must stay the deterministic canonical take"

    var_1 = audio_bridge.synthesize_procedural_wav("player_jump", duration_sec=0.25, variation=101)
    var_2 = audio_bridge.synthesize_procedural_wav("player_jump", duration_sec=0.25, variation=202)
    assert len({canonical_a, var_1, var_2}) == 3
    assert var_1 == audio_bridge.synthesize_procedural_wav("player_jump", duration_sec=0.25, variation=101)

    repo = tmp_path / "repo"
    (repo / "assets").mkdir(parents=True)
    first = audio_bridge.generate_audio_asset(repo, "player_jump", provider="procedural", out_format="wav", variation=7)
    bytes_first = (repo / first["path"]).read_bytes()
    second = audio_bridge.generate_audio_asset(repo, "player_jump", provider="procedural", out_format="wav", variation=8)
    bytes_second = (repo / second["path"]).read_bytes()
    assert first["variation"] == 7 and second["variation"] == 8
    assert bytes_first != bytes_second
    for res in (first, second):
        assert res["qa"]["silent"] is False
        assert res["qa"]["clipping"] is False

    # Fallback from hybrid/auto to procedural must preserve -1.5 dB peak normalization
    fb_res = audio_bridge.generate_audio_asset(
        repo,
        "player_jump",
        mirli_url="http://127.0.0.1:1",
        provider="auto",
        fallback_procedural=True,
        out_format="wav",
        variation=303,
    )
    assert fb_res["source"] == "procedural_sfx"
    assert abs(fb_res["qa"]["peak_db"] - (-1.5)) < 0.25


def test_generate_mirli_and_hybrid_via_mock_http_server(tmp_path: Path) -> None:
    raw_wav = audio_bridge.synthesize_procedural_wav("block_break", duration_sec=0.45)
    # Prepend 40ms of silence to verify leading-silence trimming in postprocess_wav
    sr, _ch, mono = audio_bridge._decode_wav_pcm16(raw_wav)
    padded_wav = audio_bridge._encode_wav_pcm16([0.0] * int(sr * 0.04) + mono, sample_rate=sr)

    class MockMirliHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            if self.path == "/api/health":
                body = json.dumps({"status": "ok", "version": "0.11.0"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/api/jobs/job_1":
                body = json.dumps({"id": "job_1", "status": "done", "result": {"sounds": ["snd_1"]}}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/api/sounds/snd_1":
                body = json.dumps({"id": "snd_1", "file": "/files/snd_1.wav"}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
            elif self.path == "/files/snd_1.wav":
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.end_headers()
                self.wfile.write(padded_wav)
            else:
                self.send_response(404)
                self.end_headers()

        def do_POST(self) -> None:
            if self.path == "/api/generate":
                length = int(self.headers.get("Content-Length", "0"))
                _ = self.rfile.read(length)
                body = json.dumps({"job_id": "job_1"}).encode("utf-8")
                self.send_response(202)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_response(404)
                self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), MockMirliHandler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base_url = f"http://127.0.0.1:{port}"
        repo = tmp_path / "repo"
        (repo / "assets").mkdir(parents=True)

        res_hybrid = audio_bridge.generate_audio_asset(
            repo,
            "block_break",
            mirli_url=base_url,
            provider="hybrid",
            out_format="wav",
        )
        assert res_hybrid["ok"] is True
        assert res_hybrid["source"] == "hybrid_mirli_procedural"
        assert res_hybrid["qa"]["leading_silence_ms"] <= 5.0
        assert res_hybrid["qa"]["silent"] is False

        res_mirli = audio_bridge.generate_audio_asset(
            repo,
            "ambient_grove",
            mirli_url=base_url,
            provider="mirli",
            out_format="wav",
        )
        assert res_mirli["ok"] is True
        assert res_mirli["source"] == "mirli_stable_audio_3"
    finally:
        server.shutdown()
        server.server_close()


def test_audio_qa_detects_silence_and_clipping() -> None:
    silent_wav = audio_bridge._encode_wav_pcm16([0.0] * 4410, sample_rate=44100)
    qa_silent = audio_bridge.inspect_wav_bytes(silent_wav)
    assert qa_silent["silent"] is True
    assert qa_silent["clipping"] is False

    clipped_wav = audio_bridge._encode_wav_pcm16([1.0] * 4410, sample_rate=44100)
    qa_clip = audio_bridge.inspect_wav_bytes(clipped_wav)
    assert qa_clip["clipping"] is True
    assert qa_clip["silent"] is False


def test_project_sandbox_does_not_touch_repo_assets(tmp_path: Path) -> None:
    proj = tmp_path / "sandbox_proj"
    (proj / "assets").mkdir(parents=True)

    res = audio_bridge.generate_audio_asset(
        proj,
        "custom_ping",
        provider="procedural",
        duration=0.15,
        out_format="wav",
    )
    assert res["ok"] is True
    assert (proj / "assets" / "audio" / "custom_ping.wav").is_file()
    assert not (ROOT / "assets" / "audio" / "custom_ping.wav").exists()


def test_invalid_asset_id_rejected(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="Invalid asset_id"):
        audio_bridge.generate_audio_asset(tmp_path, "../escape", provider="procedural")
