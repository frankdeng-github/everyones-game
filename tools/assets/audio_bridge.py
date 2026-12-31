#!/usr/bin/env python3
"""Mirli (Soundbox) + procedural hybrid audio bridge for Everyone's Game."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import math
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import wave
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MIRLI_URL = (
    os.environ.get("EG_MIRLI_URL")
    or os.environ.get("MIRLI_URL")
    or "http://127.0.0.1:17494"
)
DEFAULT_MIRLI_MODEL = (
    os.environ.get("EG_MIRLI_MODEL")
    or "audiocpp-stable-audio-3-sfx"
)
_ASSET_ID_RE = re.compile(r"^[a-z0-9_]+$")

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sync_assets import atomic_write_bytes, load_manifest, save_manifest


DEFAULT_AUDIO_SPECS: list[dict[str, Any]] = [
    {
        "id": "block_break",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.45,
        "loop": False,
        "prompt": "crisp voxel stone and earth block breaking impact, clean transient, dry studio foley",
    },
    {
        "id": "block_place",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.30,
        "loop": False,
        "prompt": "solid wooden and stone block thud placement, tight dry foley",
    },
    {
        "id": "player_jump",
        "category": "sfx",
        "layer": "transient",
        "duration": 0.25,
        "loop": False,
        "prompt": "lightweight stylized game character jump whoosh with soft boot push",
    },
    {
        "id": "player_footstep",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.22,
        "loop": False,
        "prompt": "single soft grass and dirt footstep crunch, short dry foley",
    },
    {
        "id": "combat_hit",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.40,
        "loop": False,
        "prompt": "punchy melee sword impact hit on stone golem, crisp attack, short tail",
    },
    {
        "id": "ui_click",
        "category": "ui",
        "layer": "transient",
        "duration": 0.12,
        "loop": False,
        "prompt": "clean tactile wooden UI button click, minimal, crisp",
    },
    {
        "id": "interact_chime",
        "category": "ui",
        "layer": "hybrid",
        "duration": 0.55,
        "loop": False,
        "prompt": "warm gentle marimba chime for interacting with a friendly village NPC",
    },
    {
        "id": "ambient_grove",
        "category": "ambient",
        "layer": "ai",
        "duration": 6.0,
        "loop": True,
        "prompt": "peaceful sunlit forest grove breeze and distant gentle leaves rustling, seamless ambient bed",
    },
    {
        "id": "bgm_day_grove",
        "category": "bgm",
        "layer": "ai",
        "duration": 24.0,
        "loop": True,
        "prompt": "warm acoustic sunlit cedar marimba and soft plucked strings exploration theme, cozy voxel sandbox loop, calm",
    },
    {
        "id": "bgm_night_camp",
        "category": "bgm",
        "layer": "ai",
        "duration": 24.0,
        "loop": True,
        "prompt": "gentle nocturnal campfire ambient music, warm low wooden pad and sparse soft bell harmonics, peaceful loop",
    },
    {
        "id": "bgm_combat_tension",
        "category": "bgm",
        "layer": "ai",
        "duration": 18.0,
        "loop": True,
        "prompt": "compact rhythmic percussion and warm bowed cello tension loop for stylized voxel adventure combat",
    },
    # Material group: earth
    {
        "id": "earth_break",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.36,
        "loop": False,
        "prompt": "soft grassy turf and damp soil crumble break, natural earth foley",
    },
    {
        "id": "earth_place",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.24,
        "loop": False,
        "prompt": "compact dirt and grass sod placement thump, dry foley",
    },
    {
        "id": "earth_step",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.18,
        "loop": False,
        "prompt": "light boot step on soft meadow grass and soil",
    },
    # Material group: stone
    {
        "id": "stone_break",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.42,
        "loop": False,
        "prompt": "sharp rock fracture and mineral debris clatter, dry stone break foley",
    },
    {
        "id": "stone_place",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.26,
        "loop": False,
        "prompt": "heavy solid stone block clack placement, crisp masonry impact",
    },
    {
        "id": "stone_step",
        "category": "sfx",
        "layer": "transient",
        "duration": 0.16,
        "loop": False,
        "prompt": "crisp boot heel tap on hard stone slab",
    },
    # Material group: wood
    {
        "id": "wood_break",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.38,
        "loop": False,
        "prompt": "hollow cedar timber split and dry wood crack, warm woody foley",
    },
    {
        "id": "wood_place",
        "category": "sfx",
        "layer": "transient",
        "duration": 0.24,
        "loop": False,
        "prompt": "warm hollow wooden plank knock placement, crisp carpentry thud",
    },
    {
        "id": "wood_step",
        "category": "sfx",
        "layer": "transient",
        "duration": 0.16,
        "loop": False,
        "prompt": "hollow wooden floorboard footstep knock",
    },
    # Material group: sand
    {
        "id": "sand_break",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.34,
        "loop": False,
        "prompt": "dry fine sand digging and granular pour, soft beach foley",
    },
    {
        "id": "sand_place",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.22,
        "loop": False,
        "prompt": "soft dry sand block pat and grain settle",
    },
    {
        "id": "sand_step",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.18,
        "loop": False,
        "prompt": "soft dry beach sand footstep grain crunch",
    },
    # Material group: foliage
    {
        "id": "foliage_break",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.34,
        "loop": False,
        "prompt": "crisp leafy twig snap and foliage rustle",
    },
    {
        "id": "foliage_place",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.24,
        "loop": False,
        "prompt": "soft leafy hedge placement rustle",
    },
    {
        "id": "foliage_step",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.18,
        "loop": False,
        "prompt": "light step brushing through dry leaves and brush",
    },
    # Material group: water
    {
        "id": "water_splash",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.42,
        "loop": False,
        "prompt": "clear spring water splash and gentle bubbles",
    },
    {
        "id": "water_step",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.24,
        "loop": False,
        "prompt": "shallow stream wading footstep splash",
    },
    # Special functional blocks
    {
        "id": "beacon_chime",
        "category": "sfx",
        "layer": "transient",
        "duration": 0.65,
        "loop": False,
        "prompt": "warm sunlit amber camp beacon harmonic chime resonance",
    },
    {
        "id": "smelter_open",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.42,
        "loop": False,
        "prompt": "cast iron furnace latch clink with warm hearth ember puff",
    },
    # Weapons
    {
        "id": "sword_wood_hit",
        "category": "sfx",
        "layer": "transient",
        "duration": 0.28,
        "loop": False,
        "prompt": "brisk wooden practice sword whoosh and hollow timber whack",
    },
    {
        "id": "sword_stone_hit",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.34,
        "loop": False,
        "prompt": "heavy stone blade slash and crisp flint impact strike",
    },
    # Entities & Monsters
    {
        "id": "player_hurt",
        "category": "sfx",
        "layer": "transient",
        "duration": 0.24,
        "loop": False,
        "prompt": "short punchy body hit impact thud",
    },
    {
        "id": "slime_hurt",
        "category": "sfx",
        "layer": "transient",
        "duration": 0.30,
        "loop": False,
        "prompt": "squishy gelatinous slime bounce and bubble pop",
    },
    {
        "id": "slime_attack",
        "category": "sfx",
        "layer": "transient",
        "duration": 0.28,
        "loop": False,
        "prompt": "wet elastic slime spring lunge boing",
    },
    {
        "id": "goblin_hurt",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.28,
        "loop": False,
        "prompt": "short sharp goblin flinch impact and leather rattle",
    },
    {
        "id": "goblin_attack",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.26,
        "loop": False,
        "prompt": "fast feral dagger swipe and sharp snap",
    },
    {
        "id": "golem_hurt",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.45,
        "loop": False,
        "prompt": "deep resonant stone golem boulder impact and rock chip",
    },
    {
        "id": "golem_attack",
        "category": "sfx",
        "layer": "hybrid",
        "duration": 0.50,
        "loop": False,
        "prompt": "massive stone golem fist ground slam rumble",
    },
]


def _auth_headers() -> dict[str, str]:
    headers: dict[str, str] = {"Accept": "application/json"}
    token = os.environ.get("MIRLI_API_TOKEN") or os.environ.get("SOUNDBOX_API_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return headers


def _http_json(
    url: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    timeout: float = 30.0,
) -> Any:
    headers = _auth_headers()
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _http_bytes(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, headers=_auth_headers(), method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def check_mirli_health(mirli_url: str, timeout: float = 3.0) -> dict[str, Any]:
    base = mirli_url.rstrip("/")
    try:
        health = _http_json(f"{base}/api/health", timeout=timeout)
        return {"reachable": True, "url": base, "health": health}
    except Exception as exc:
        return {"reachable": False, "url": base, "error": str(exc)}


def _load_custom_audio_specs(target_root: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    audio_json = target_root / "data" / "audio.json"
    if audio_json.is_file():
        loaded = json.loads(audio_json.read_text(encoding="utf-8"))
        if isinstance(loaded, list):
            records.extend(item for item in loaded if isinstance(item, dict))
    audio_dir = target_root / "audio"
    if audio_dir.is_dir():
        for p in sorted(audio_dir.glob("*.json")):
            loaded = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                records.append(loaded)
            elif isinstance(loaded, list):
                records.extend(item for item in loaded if isinstance(item, dict))
    return records


def collect_audio_specs(target_root: Path) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {spec["id"]: dict(spec) for spec in DEFAULT_AUDIO_SPECS}
    for item in _load_custom_audio_specs(target_root):
        aid = str(item.get("id") or item.get("key") or item.get("name") or "").strip()
        if not aid or not _ASSET_ID_RE.fullmatch(aid):
            continue
        merged = dict(by_id.get(aid, {}))
        merged.update(item)
        merged["id"] = aid
        merged.setdefault("category", "sfx")
        merged.setdefault("layer", "hybrid")
        merged.setdefault("duration", 0.45)
        merged.setdefault("loop", False)
        merged.setdefault("prompt", f"game sound effect {aid.replace('_', ' ')}")
        by_id[aid] = merged
    return list(by_id.values())


def scan_audio(target_root: Path, mirli_url: str = DEFAULT_MIRLI_URL) -> dict[str, Any]:
    manifest = load_manifest(target_root)
    existing = {item["name"]: item for item in manifest.get("audio", []) if "name" in item}
    specs = collect_audio_specs(target_root)

    items: list[dict[str, Any]] = []
    missing: list[str] = []
    present: list[str] = []

    for spec in specs:
        aid = spec["id"]
        entry = existing.get(aid)
        rel_path = entry.get("path") if entry else None
        exists = bool(rel_path and (target_root / rel_path).is_file())
        if exists:
            present.append(aid)
        else:
            missing.append(aid)
        items.append({
            "id": aid,
            "category": spec["category"],
            "layer": spec["layer"],
            "loop": bool(spec["loop"]),
            "duration": float(spec["duration"]),
            "exists": exists,
            "path": rel_path,
            "source": entry.get("source") if entry else None,
        })

    return {
        "ok": True,
        "root": str(target_root),
        "mirli": check_mirli_health(mirli_url),
        "total": len(items),
        "present_count": len(present),
        "missing_count": len(missing),
        "missing": missing,
        "items": items,
    }


def _decode_wav_pcm16(wav_bytes: bytes) -> tuple[int, int, list[float]]:
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        channels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        sample_rate = wf.getframerate()
        nframes = wf.getnframes()
        raw = wf.readframes(nframes)

    if sampwidth == 2:
        total_samples = nframes * channels
        ints = struct.unpack(f"<{total_samples}h", raw)
        norm = [s / 32768.0 for s in ints]
    elif sampwidth == 3:
        total_samples = nframes * channels
        norm = []
        for i in range(0, total_samples * 3, 3):
            b0, b1, b2 = raw[i], raw[i + 1], raw[i + 2]
            val = b0 | (b1 << 8) | (b2 << 16)
            if val & 0x800000:
                val -= 0x1000000
            norm.append(val / 8388608.0)
    else:
        raise ValueError(f"Unsupported WAV sample width: {sampwidth * 8}-bit (expected 16-bit or 24-bit PCM)")

    if channels == 1:
        mono = norm
    else:
        mono = []
        for i in range(0, len(norm), channels):
            mono.append(sum(norm[i : i + channels]) / channels)
    return sample_rate, channels, mono


def _encode_wav_pcm16(samples: list[float], sample_rate: int = 44100) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        clamped = [max(-32767, min(32767, int(round(s * 32767.0)))) for s in samples]
        wf.writeframes(struct.pack(f"<{len(clamped)}h", *clamped))
    return buf.getvalue()


def inspect_wav_bytes(wav_bytes: bytes) -> dict[str, Any]:
    sample_rate, channels, mono = _decode_wav_pcm16(wav_bytes)
    n = len(mono)
    duration_sec = round(n / sample_rate, 4) if sample_rate > 0 else 0.0
    if n == 0:
        return {
            "sample_rate": sample_rate,
            "channels": channels,
            "duration_sec": 0.0,
            "peak_db": -120.0,
            "rms_db": -120.0,
            "leading_silence_ms": 0.0,
            "clipping": False,
            "silent": True,
        }

    peak = max(abs(s) for s in mono)
    rms = math.sqrt(sum(s * s for s in mono) / n)
    peak_db = round(20.0 * math.log10(max(peak, 1e-6)), 2)
    rms_db = round(20.0 * math.log10(max(rms, 1e-6)), 2)

    thresh = 10 ** (-42.0 / 20.0)
    first_active = n
    for idx, s in enumerate(mono):
        if abs(s) >= thresh:
            first_active = idx
            break
    leading_silence_ms = round((first_active / sample_rate) * 1000.0, 2)

    return {
        "sample_rate": sample_rate,
        "channels": channels,
        "duration_sec": duration_sec,
        "peak_db": peak_db,
        "rms_db": rms_db,
        "leading_silence_ms": leading_silence_ms,
        "clipping": peak >= 0.999,
        "silent": rms_db < -50.0,
    }


def _apply_timbre_variation(samples: list[float], sample_rate: int, rng: random.Random) -> list[float]:
    """Audibly re-voice a procedural take: pitch/rate shift, brightness filter and decay tilt."""
    n = len(samples)
    rate = rng.uniform(0.80, 1.25)
    if abs(rate - 1.0) < 0.06:
        rate = 1.0 + (0.08 if rate >= 1.0 else -0.08)
    shifted = [0.0] * n
    for i in range(n):
        src = i * rate
        j = int(src)
        if j + 1 >= n:
            break
        frac = src - j
        shifted[i] = samples[j] * (1.0 - frac) + samples[j + 1] * frac

    # One-pole low-pass; alpha near 1.0 keeps it bright, low alpha makes it duller/softer.
    alpha = rng.uniform(0.18, 1.0)
    decay_tilt = rng.uniform(0.0, 9.0)
    out = [0.0] * n
    lp = 0.0
    for i in range(n):
        lp += alpha * (shifted[i] - lp)
        t = i / sample_rate
        out[i] = lp * math.exp(-t * decay_tilt)
    return out


def synthesize_procedural_wav(
    asset_id: str,
    duration_sec: float = 0.35,
    sample_rate: int = 44100,
    variation: int = 0,
) -> bytes:
    """Pure-Python procedural SFX synthesizer with crisp <20ms transients.

    variation == 0 yields the canonical deterministic take for ``asset_id``; any other value
    reseeds the noise layers and re-voices pitch / brightness / decay so a regenerate click
    produces an audibly new variant.
    """
    seed = int.from_bytes(hashlib.sha256(asset_id.encode("utf-8")).digest()[:4], "little")
    variation = int(variation or 0)
    rng = random.Random(seed if variation == 0 else (seed ^ (variation * 2654435761)) & 0xFFFFFFFF)
    n = max(int(sample_rate * max(0.06, duration_sec)), 256)
    samples: list[float] = [0.0] * n

    if asset_id == "ui_click":
        for i in range(n):
            t = i / sample_rate
            env = math.exp(-t * 58.0)
            tone = math.sin(2.0 * math.pi * (1450.0 - 500.0 * min(t * 25.0, 1.0)) * t)
            click = (rng.random() * 2.0 - 1.0) * math.exp(-t * 260.0) * 0.45
            samples[i] = (tone * 0.75 + click) * env
    elif asset_id == "player_jump":
        for i in range(n):
            t = i / sample_rate
            u = t / max(duration_sec, 0.01)
            freq = 180.0 + 360.0 * (u ** 0.75)
            env = math.sin(math.pi * min(u, 1.0)) * math.exp(-t * 4.5)
            noise = (rng.random() * 2.0 - 1.0) * math.exp(-t * 22.0) * 0.25
            samples[i] = (math.sin(2.0 * math.pi * freq * t) * 0.75 + noise) * env
    elif asset_id == "block_break":
        for i in range(n):
            t = i / sample_rate
            crack = (rng.random() * 2.0 - 1.0) * math.exp(-t * 36.0) * 0.8
            thud = math.sin(2.0 * math.pi * (150.0 * math.exp(-t * 10.0) + 55.0) * t) * math.exp(-t * 14.0)
            samples[i] = (crack * 0.65 + thud * 0.7)
    elif asset_id == "block_place":
        for i in range(n):
            t = i / sample_rate
            thud = math.sin(2.0 * math.pi * (190.0 * math.exp(-t * 18.0) + 75.0) * t) * math.exp(-t * 18.0)
            tap = (rng.random() * 2.0 - 1.0) * math.exp(-t * 110.0) * 0.45
            samples[i] = thud * 0.8 + tap
    elif asset_id == "player_footstep":
        for i in range(n):
            t = i / sample_rate
            crunch = (rng.random() * 2.0 - 1.0) * math.exp(-t * 42.0) * 0.75
            heel = math.sin(2.0 * math.pi * 110.0 * t) * math.exp(-t * 28.0) * 0.5
            samples[i] = crunch + heel
    elif asset_id == "combat_hit":
        for i in range(n):
            t = i / sample_rate
            snap = (rng.random() * 2.0 - 1.0) * math.exp(-t * 45.0) * 0.7
            punch = math.sin(2.0 * math.pi * (220.0 * math.exp(-t * 12.0) + 60.0) * t) * math.exp(-t * 11.0)
            samples[i] = snap * 0.65 + punch * 0.85
    elif asset_id == "interact_chime":
        for i in range(n):
            t = i / sample_rate
            env = (1.0 - math.exp(-t * 180.0)) * math.exp(-t * 6.5)
            tone = (
                0.6 * math.sin(2.0 * math.pi * 659.25 * t)
                + 0.4 * math.sin(2.0 * math.pi * 987.77 * t)
            )
            samples[i] = tone * env
    elif asset_id == "ambient_grove":
        lp = 0.0
        for i in range(n):
            t = i / sample_rate
            white = rng.random() * 2.0 - 1.0
            lp = lp * 0.96 + white * 0.04
            breeze = lp * (0.65 + 0.35 * math.sin(2.0 * math.pi * 0.35 * t))
            samples[i] = breeze * 2.4
    elif asset_id.startswith("wood_"):
        # Hollow modal wood resonance (two coupled woody modes + crisp bark transient)
        is_break = asset_id.endswith("_break")
        is_step = asset_id.endswith("_step")
        f1, f2 = (310.0, 525.0) if not is_step else (260.0, 430.0)
        decay = 16.0 if is_break else (34.0 if is_step else 24.0)
        for i in range(n):
            t = i / sample_rate
            knock = (
                0.65 * math.sin(2.0 * math.pi * f1 * t) * math.exp(-t * decay)
                + 0.42 * math.sin(2.0 * math.pi * f2 * t) * math.exp(-t * (decay * 1.35))
            )
            bark = (rng.random() * 2.0 - 1.0) * math.exp(-t * 140.0) * 0.5
            crack2 = 0.0
            if is_break and t > 0.055:
                dt = t - 0.055
                crack2 = (
                    0.55 * math.sin(2.0 * math.pi * 390.0 * dt) * math.exp(-dt * 26.0)
                    + (rng.random() * 2.0 - 1.0) * math.exp(-dt * 95.0) * 0.55
                )
            samples[i] = knock + bark + crack2
    elif asset_id.startswith("stone_"):
        # Hard mineral clack: high-Q crystalline modes + sharp gravel bursts
        is_break = asset_id.endswith("_break")
        is_step = asset_id.endswith("_step")
        lp = 0.0
        for i in range(n):
            t = i / sample_rate
            white = rng.random() * 2.0 - 1.0
            lp = lp * 0.55 + white * 0.45
            hp = white - lp
            clack = (
                0.5 * math.sin(2.0 * math.pi * (820.0 if not is_step else 680.0) * t) * math.exp(-t * 52.0)
                + 0.45 * math.sin(2.0 * math.pi * 145.0 * t) * math.exp(-t * (22.0 if not is_step else 38.0))
            )
            burst = hp * math.exp(-t * (26.0 if is_break else 85.0)) * (0.85 if is_break else 0.55)
            chip = 0.0
            if is_break and t > 0.08:
                dt = t - 0.08
                chip = (hp * 0.6 + 0.35 * math.sin(2.0 * math.pi * 1120.0 * dt)) * math.exp(-dt * 38.0)
            samples[i] = clack + burst + chip
    elif asset_id.startswith("earth_"):
        # Soft damp soil + turf root thump
        is_break = asset_id.endswith("_break")
        is_step = asset_id.endswith("_step")
        lp = 0.0
        for i in range(n):
            t = i / sample_rate
            white = rng.random() * 2.0 - 1.0
            lp = lp * 0.78 + white * 0.22
            sod = lp * math.exp(-t * (18.0 if is_break else (36.0 if is_step else 26.0))) * 1.15
            thump = math.sin(2.0 * math.pi * (98.0 * math.exp(-t * 8.0) + 48.0) * t) * math.exp(-t * 24.0) * 0.65
            samples[i] = sod + thump
    elif asset_id.startswith("sand_"):
        # Fine high-frequency dry granular hiss
        is_break = asset_id.endswith("_break")
        prev = 0.0
        for i in range(n):
            t = i / sample_rate
            white = rng.random() * 2.0 - 1.0
            grain = white - 0.72 * prev
            prev = white
            env = (1.0 - math.exp(-t * 95.0)) * math.exp(-t * (14.0 if is_break else 26.0))
            pat = math.sin(2.0 * math.pi * 130.0 * t) * math.exp(-t * 42.0) * 0.22
            samples[i] = grain * env * 0.65 + pat
    elif asset_id.startswith("bgm_"):
        # Deterministic warm musical loop synthesizer (pentatonic cedar marimba / nocturnal pad / combat pulse)
        is_combat = "combat" in asset_id or "boss" in asset_id or "battle" in asset_id
        is_night = "night" in asset_id or "camp" in asset_id or "cave" in asset_id
        scale = [220.0, 261.63, 293.66, 329.63, 392.0, 440.0] if is_night else (
            [146.83, 174.61, 196.0, 220.0, 261.63, 293.66] if is_combat else [261.63, 293.66, 329.63, 392.0, 440.0, 523.25]
        )
        step_sec = 0.25 if is_combat else (1.5 if is_night else 0.5)
        n_steps = max(4, int(round(duration_sec / step_sec)))
        melody = [scale[rng.randrange(len(scale))] for _ in range(n_steps)]
        bass_root = scale[0] * 0.5
        for i in range(n):
            t = i / sample_rate
            step_idx = min(n_steps - 1, int(t / step_sec))
            lt = t - step_idx * step_sec
            note_hz = melody[step_idx]
            pad = 0.20 * math.sin(2.0 * math.pi * bass_root * t) + 0.12 * math.sin(2.0 * math.pi * bass_root * 1.5 * t)
            if is_combat:
                pluck = 0.34 * math.sin(2.0 * math.pi * note_hz * lt) * math.exp(-lt * 10.5)
                pulse = 0.28 * math.sin(2.0 * math.pi * (82.0 * math.exp(-lt * 18.0) + 46.0) * lt) * math.exp(-lt * 14.0) if (step_idx % 2 == 0) else 0.0
                samples[i] = pad * 0.7 + pluck + pulse
            elif is_night:
                bell = 0.26 * (math.sin(2.0 * math.pi * note_hz * lt) + 0.35 * math.sin(2.0 * math.pi * note_hz * 2.0 * lt)) * math.exp(-lt * 2.2)
                shimmer = 0.06 * math.sin(2.0 * math.pi * (note_hz * 1.5) * t) * (0.5 + 0.5 * math.sin(2.0 * math.pi * 0.25 * t))
                samples[i] = pad * 0.85 + bell + shimmer
            else:
                marimba = 0.32 * (math.sin(2.0 * math.pi * note_hz * lt) + 0.22 * math.sin(2.0 * math.pi * note_hz * 3.0 * lt) * math.exp(-lt * 14.0)) * math.exp(-lt * 5.2)
                samples[i] = pad * 0.75 + marimba
    elif asset_id.startswith("foliage_"):
        # Fluttering leaf rustle + snappy twig on break
        is_break = asset_id.endswith("_break")
        bp = 0.0
        for i in range(n):
            t = i / sample_rate
            white = rng.random() * 2.0 - 1.0
            bp = bp * 0.62 + white * 0.38
            flutter = 0.55 + 0.45 * math.sin(2.0 * math.pi * 28.0 * t)
            rustle = (white - bp * 0.5) * flutter * math.exp(-t * (15.0 if is_break else 24.0)) * 0.65
            twig = 0.0
            if is_break:
                twig = math.sin(2.0 * math.pi * 1350.0 * t) * math.exp(-t * 95.0) * 0.55
            samples[i] = rustle + twig
    elif asset_id.startswith("water_"):
        # Bubbly pitch-rising droplets + filtered splash
        is_step = asset_id.endswith("_step")
        lp = 0.0
        for i in range(n):
            t = i / sample_rate
            white = rng.random() * 2.0 - 1.0
            lp = lp * 0.84 + white * 0.16
            splash = lp * math.exp(-t * (16.0 if not is_step else 26.0)) * 1.1
            b1 = math.sin(2.0 * math.pi * (380.0 + 900.0 * t) * t) * math.exp(-t * 28.0) * 0.38
            b2 = 0.0
            if t > 0.06:
                dt = t - 0.06
                b2 = math.sin(2.0 * math.pi * (520.0 + 1200.0 * dt) * dt) * math.exp(-dt * 34.0) * 0.34
            samples[i] = splash + b1 + b2
    elif asset_id == "beacon_chime":
        for i in range(n):
            t = i / sample_rate
            env = (1.0 - math.exp(-t * 140.0)) * math.exp(-t * 4.2)
            chord = (
                0.45 * math.sin(2.0 * math.pi * 523.25 * t)
                + 0.35 * math.sin(2.0 * math.pi * 659.25 * t)
                + 0.28 * math.sin(2.0 * math.pi * 783.99 * t)
                + 0.18 * math.sin(2.0 * math.pi * 1046.5 * t) * math.exp(-t * 7.0)
            )
            samples[i] = chord * env
    elif asset_id == "smelter_open":
        lp = 0.0
        for i in range(n):
            t = i / sample_rate
            white = rng.random() * 2.0 - 1.0
            lp = lp * 0.90 + white * 0.10
            clink = (
                0.55 * math.sin(2.0 * math.pi * 940.0 * t) * math.exp(-t * 46.0)
                + 0.35 * math.sin(2.0 * math.pi * 1410.0 * t) * math.exp(-t * 65.0)
            )
            ember = lp * (1.0 - math.exp(-t * 35.0)) * math.exp(-t * 8.5) * 1.4
            samples[i] = clink + ember
    elif asset_id == "sword_wood_hit":
        for i in range(n):
            t = i / sample_rate
            whoosh = (rng.random() * 2.0 - 1.0) * math.sin(math.pi * min(t / 0.12, 1.0)) * 0.35
            whack = 0.0
            if t > 0.03:
                dt = t - 0.03
                whack = (
                    0.65 * math.sin(2.0 * math.pi * 340.0 * dt) * math.exp(-dt * 26.0)
                    + 0.4 * math.sin(2.0 * math.pi * 560.0 * dt) * math.exp(-dt * 38.0)
                )
            samples[i] = whoosh + whack
    elif asset_id == "sword_stone_hit":
        for i in range(n):
            t = i / sample_rate
            cleave = (rng.random() * 2.0 - 1.0) * math.exp(-t * 32.0) * 0.55
            strike = (
                0.6 * math.sin(2.0 * math.pi * (240.0 * math.exp(-t * 14.0) + 75.0) * t) * math.exp(-t * 14.0)
                + 0.4 * math.sin(2.0 * math.pi * 1080.0 * t) * math.exp(-t * 58.0)
            )
            samples[i] = cleave + strike
    elif asset_id == "player_hurt":
        for i in range(n):
            t = i / sample_rate
            thud = math.sin(2.0 * math.pi * (190.0 * math.exp(-t * 16.0) + 55.0) * t) * math.exp(-t * 16.0) * 0.85
            snap = (rng.random() * 2.0 - 1.0) * math.exp(-t * 75.0) * 0.45
            samples[i] = thud + snap
    elif asset_id.startswith("slime_"):
        is_atk = asset_id.endswith("_attack")
        for i in range(n):
            t = i / sample_rate
            fm = math.sin(2.0 * math.pi * 26.0 * t) * 85.0
            base = (240.0 + 320.0 * t) if is_atk else (420.0 - 210.0 * min(t * 4.0, 1.0))
            env = (1.0 - math.exp(-t * 90.0)) * math.exp(-t * 11.0)
            samples[i] = math.sin(2.0 * math.pi * (base + fm) * t) * env * 0.85
    elif asset_id.startswith("goblin_"):
        is_atk = asset_id.endswith("_attack")
        for i in range(n):
            t = i / sample_rate
            f = (520.0 - 260.0 * min(t * 5.0, 1.0)) if not is_atk else (340.0 + 220.0 * math.exp(-t * 18.0))
            rasp = math.tanh(2.2 * math.sin(2.0 * math.pi * f * t) * (0.7 + 0.3 * math.sin(2.0 * math.pi * 48.0 * t)))
            swipe = (rng.random() * 2.0 - 1.0) * math.exp(-t * 55.0) * (0.55 if is_atk else 0.25)
            samples[i] = rasp * math.exp(-t * 14.0) * 0.65 + swipe
    elif asset_id.startswith("golem_"):
        is_atk = asset_id.endswith("_attack")
        lp = 0.0
        for i in range(n):
            t = i / sample_rate
            white = rng.random() * 2.0 - 1.0
            lp = lp * 0.92 + white * 0.08
            sub = math.sin(2.0 * math.pi * ((95.0 if is_atk else 130.0) * math.exp(-t * 6.0) + 38.0) * t) * math.exp(-t * 7.5) * 0.9
            crag = (white - lp) * math.exp(-t * 42.0) * (0.45 if not is_atk else 0.65)
            samples[i] = sub + crag + lp * math.exp(-t * 6.0) * 0.8
    else:
        base_freq = 240.0 + (seed % 400)
        for i in range(n):
            t = i / sample_rate
            env = math.exp(-t * (8.0 / max(duration_sec, 0.1)))
            samples[i] = (
                0.65 * math.sin(2.0 * math.pi * base_freq * t)
                + 0.35 * (rng.random() * 2.0 - 1.0) * math.exp(-t * 40.0)
            ) * env

    if variation != 0:
        samples = _apply_timbre_variation(samples, sample_rate, random.Random(variation))

    return _encode_wav_pcm16(samples, sample_rate=sample_rate)


def generate_via_mirli(
    mirli_url: str,
    prompt: str,
    duration_s: float,
    model: str = DEFAULT_MIRLI_MODEL,
    timeout_s: float = 120.0,
) -> bytes:
    base = mirli_url.rstrip("/")
    payload = {
        "model": model,
        "prompt": prompt,
        "duration_s": max(0.5, float(duration_s)),
    }
    resp = _http_json(f"{base}/api/generate", method="POST", payload=payload, timeout=30.0)
    job_id = resp.get("job_id")
    if not job_id:
        raise RuntimeError(f"Mirli /api/generate did not return job_id: {resp}")

    deadline = time.monotonic() + timeout_s
    job_data: dict[str, Any] = {}
    while time.monotonic() < deadline:
        job_data = _http_json(f"{base}/api/jobs/{job_id}", timeout=15.0)
        status = job_data.get("status")
        if status == "done":
            break
        if status in ("error", "cancelled"):
            raise RuntimeError(f"Mirli job {job_id} failed: {job_data.get('error') or status}")
        time.sleep(0.35)
    else:
        raise TimeoutError(f"Mirli job {job_id} timed out after {timeout_s}s")

    sounds = (job_data.get("result") or {}).get("sounds") or []
    if not sounds:
        raise RuntimeError(f"Mirli job {job_id} returned no sounds: {job_data}")

    sound_id = str(sounds[0])
    sound_meta = _http_json(f"{base}/api/sounds/{sound_id}", timeout=15.0)
    file_rel = sound_meta.get("file") or f"/files/{sound_id}.wav"
    if not str(file_rel).startswith("/"):
        file_rel = f"/{file_rel}"
    return _http_bytes(f"{base}{file_rel}", timeout=30.0)


def postprocess_wav(
    wav_bytes: bytes,
    target_duration: float,
    loop: bool = False,
    transient_wav: bytes | None = None,
) -> bytes:
    sample_rate, _channels, mono = _decode_wav_pcm16(wav_bytes)
    if not mono:
        raise ValueError("Empty audio buffer")

    if not loop:
        thresh = 10 ** (-42.0 / 20.0)
        first_active = 0
        for idx, s in enumerate(mono):
            if abs(s) >= thresh:
                first_active = idx
                break
        pre_roll = int(sample_rate * 0.002)
        start_idx = max(0, first_active - pre_roll)
        mono = mono[start_idx:]

        max_samples = max(int(sample_rate * max(0.08, target_duration)), 256)
        if len(mono) > max_samples:
            mono = mono[:max_samples]

        if transient_wav is not None:
            t_sr, _tc, t_mono = _decode_wav_pcm16(transient_wav)
            if t_sr == sample_rate and t_mono:
                blend_len = min(len(mono), len(t_mono), int(sample_rate * 0.045))
                for i in range(blend_len):
                    fade = 1.0 - (i / max(blend_len, 1))
                    mono[i] = max(-1.0, min(1.0, mono[i] * 0.72 + t_mono[i] * (0.65 * fade)))

        fade_len = min(len(mono), int(sample_rate * 0.012))
        for i in range(fade_len):
            idx = len(mono) - fade_len + i
            mono[idx] *= 1.0 - (i / max(fade_len, 1))

        peak = max(abs(s) for s in mono)
        if peak > 1e-6:
            target_peak = 10 ** (-1.5 / 20.0)
            scale = target_peak / peak
            mono = [max(-0.99, min(0.99, s * scale)) for s in mono]
    else:
        max_samples = max(int(sample_rate * max(1.0, target_duration)), sample_rate)
        if len(mono) > max_samples:
            mono = mono[:max_samples]
        xfade = min(len(mono) // 4, int(sample_rate * 0.4))
        if xfade > 16:
            head = mono[:xfade]
            tail = mono[-xfade:]
            blended = [
                tail[i] * (1.0 - i / xfade) + head[i] * (i / xfade)
                for i in range(xfade)
            ]
            mono = blended + mono[xfade:-xfade]
        rms = math.sqrt(sum(s * s for s in mono) / len(mono))
        if rms > 1e-6:
            target_rms = 10 ** (-14.0 / 20.0)
            scale = target_rms / rms
            peak = max(abs(s) for s in mono) * scale
            max_peak = 10 ** (-3.0 / 20.0)
            if peak > max_peak:
                scale *= max_peak / peak
            mono = [max(-0.99, min(0.99, s * scale)) for s in mono]

    return _encode_wav_pcm16(mono, sample_rate=sample_rate)


def _encode_ogg_from_wav(wav_bytes: bytes) -> bytes | None:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return None
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        in_wav = tmp_dir / "in.wav"
        out_ogg = tmp_dir / "out.ogg"
        in_wav.write_bytes(wav_bytes)
        proc = subprocess.run(
            [
                ffmpeg_bin,
                "-y",
                "-loglevel",
                "error",
                "-i",
                str(in_wav),
                "-c:a",
                "libvorbis",
                "-q:a",
                "5",
                str(out_ogg),
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if proc.returncode != 0 or not out_ogg.is_file():
            return None
        return out_ogg.read_bytes()


def _save_audio_manifest_entry(
    target_root: Path,
    name: str,
    rel_path: str,
    fmt: str,
    category: str,
    loop: bool,
    source: str,
    qa: dict[str, Any],
    model: str | None = None,
    prompt: str | None = None,
) -> None:
    manifest = load_manifest(target_root)
    by_name = {item["name"]: item for item in manifest.get("audio", []) if "name" in item}
    entry: dict[str, Any] = {
        "name": name,
        "path": rel_path,
        "format": fmt,
        "category": category,
        "loop": loop,
        "source": source,
        "duration_sec": qa["duration_sec"],
        "peak_db": qa["peak_db"],
        "rms_db": qa["rms_db"],
    }
    if model:
        entry["model"] = model
    if prompt:
        entry["prompt"] = prompt
    by_name[name] = entry
    manifest["audio"] = list(by_name.values())
    save_manifest(target_root, manifest)


def generate_audio_asset(
    target_root: Path,
    asset_id: str,
    *,
    mirli_url: str = DEFAULT_MIRLI_URL,
    prompt: str | None = None,
    category: str | None = None,
    duration: float | None = None,
    loop: bool | None = None,
    provider: str = "auto",
    fallback_procedural: bool = False,
    model: str = DEFAULT_MIRLI_MODEL,
    out_format: str = "ogg",
    variation: int = 0,
) -> dict[str, Any]:
    if not _ASSET_ID_RE.fullmatch(asset_id):
        raise ValueError(f"Invalid asset_id {asset_id!r}; expected [a-z0-9_]+")

    specs = {s["id"]: s for s in collect_audio_specs(target_root)}
    spec = specs.get(asset_id, {})
    eff_category = category or str(spec.get("category") or "sfx")
    eff_duration = float(duration if duration is not None else spec.get("duration", 0.40))
    eff_loop = bool(loop if loop is not None else spec.get("loop", False))
    eff_prompt = prompt or str(spec.get("prompt") or f"game sound effect {asset_id.replace('_', ' ')}")
    layer = str(spec.get("layer") or "hybrid")

    chosen = provider
    if provider == "auto":
        if layer == "transient":
            chosen = "procedural"
        elif layer == "ai":
            chosen = "mirli"
        else:
            chosen = "hybrid"

    processed_wav: bytes
    source_label: str
    used_model: str | None = None

    if chosen == "procedural":
        raw_wav = synthesize_procedural_wav(asset_id, duration_sec=eff_duration, variation=variation)
        processed_wav = postprocess_wav(raw_wav, eff_duration, loop=eff_loop)
        source_label = "procedural_sfx"
    else:
        try:
            raw_wav = generate_via_mirli(mirli_url, eff_prompt, max(eff_duration, 1.0), model=model)
            qa_raw = inspect_wav_bytes(raw_wav)
            if qa_raw["silent"] or qa_raw["clipping"]:
                raw_wav = generate_via_mirli(mirli_url, eff_prompt, max(eff_duration, 1.0), model=model)
            used_model = model
            if chosen == "hybrid" and not eff_loop:
                transient = synthesize_procedural_wav(
                    asset_id, duration_sec=min(eff_duration, 0.25), variation=variation
                )
                processed_wav = postprocess_wav(raw_wav, eff_duration, loop=False, transient_wav=transient)
                source_label = "hybrid_mirli_procedural"
            else:
                processed_wav = postprocess_wav(raw_wav, eff_duration, loop=eff_loop, transient_wav=None)
                source_label = "mirli_stable_audio_3"
        except Exception:
            if not fallback_procedural:
                raise
            raw_wav = synthesize_procedural_wav(asset_id, duration_sec=eff_duration, variation=variation)
            processed_wav = postprocess_wav(raw_wav, eff_duration, loop=eff_loop)
            source_label = "procedural_sfx"

    qa = inspect_wav_bytes(processed_wav)
    final_fmt = out_format.lower()
    final_bytes = processed_wav
    if final_fmt == "ogg":
        ogg_bytes = _encode_ogg_from_wav(processed_wav)
        if ogg_bytes is not None:
            final_bytes = ogg_bytes
        else:
            final_fmt = "wav"
    else:
        final_fmt = "wav"

    rel_path = f"assets/audio/{asset_id}.{final_fmt}"
    atomic_write_bytes(target_root / rel_path, final_bytes)
    _save_audio_manifest_entry(
        target_root,
        asset_id,
        rel_path,
        final_fmt,
        eff_category,
        eff_loop,
        source_label,
        qa,
        model=used_model,
        prompt=eff_prompt if used_model else None,
    )

    return {
        "ok": True,
        "asset_id": asset_id,
        "path": rel_path,
        "format": final_fmt,
        "source": source_label,
        "model": used_model,
        "variation": variation,
        "qa": qa,
    }


def generate_starter_pack(
    target_root: Path,
    *,
    mirli_url: str = DEFAULT_MIRLI_URL,
    provider: str = "auto",
    fallback_procedural: bool = False,
    model: str = DEFAULT_MIRLI_MODEL,
    out_format: str = "ogg",
) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    for spec in collect_audio_specs(target_root):
        res = generate_audio_asset(
            target_root,
            spec["id"],
            mirli_url=mirli_url,
            provider=provider,
            fallback_procedural=fallback_procedural,
            model=model,
            out_format=out_format,
        )
        results.append(res)
    return {
        "ok": True,
        "count": len(results),
        "generated": results,
    }


def inspect_audio(target_root: Path, asset_id: str | None = None, file_path: Path | None = None) -> dict[str, Any]:
    if file_path is not None:
        if not file_path.is_file():
            raise FileNotFoundError(f"Audio file not found: {file_path}")
        if file_path.suffix.lower() == ".wav":
            qa = inspect_wav_bytes(file_path.read_bytes())
        else:
            qa = {"bytes": file_path.stat().st_size, "format": file_path.suffix.lstrip(".")}
        return {"ok": True, "file": str(file_path), "qa": qa}

    manifest = load_manifest(target_root)
    entries = manifest.get("audio", [])
    if asset_id:
        entries = [e for e in entries if e.get("name") == asset_id]
    inspected: list[dict[str, Any]] = []
    for entry in entries:
        rel = entry.get("path", "")
        p = target_root / rel
        item = dict(entry)
        item["exists"] = p.is_file()
        item["bytes"] = p.stat().st_size if p.is_file() else 0
        inspected.append(item)
    return {"ok": True, "count": len(inspected), "items": inspected}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mirli + procedural audio bridge for Everyone's Game.")
    sub = parser.add_subparsers(dest="command", required=True)

    for name in ("status", "scan"):
        p = sub.add_parser(name)
        p.add_argument("--root", type=Path, default=ROOT)
        p.add_argument("--project", type=Path, default=None)
        p.add_argument("--mirli-url", default=DEFAULT_MIRLI_URL)

    p_gen = sub.add_parser("generate")
    p_gen.add_argument("--root", type=Path, default=ROOT)
    p_gen.add_argument("--project", type=Path, default=None)
    p_gen.add_argument("--mirli-url", default=DEFAULT_MIRLI_URL)
    p_gen.add_argument("--asset-id", required=True)
    p_gen.add_argument("--prompt", default=None)
    p_gen.add_argument("--category", default=None, choices=["sfx", "ui", "ambient", "bgm"])
    p_gen.add_argument("--duration", type=float, default=None)
    p_gen.add_argument("--loop", action="store_true", default=None)
    p_gen.add_argument("--provider", default="auto", choices=["auto", "mirli", "hybrid", "procedural"])
    p_gen.add_argument("--fallback-procedural", action="store_true")
    p_gen.add_argument("--model", default=DEFAULT_MIRLI_MODEL)
    p_gen.add_argument("--format", dest="out_format", default="ogg", choices=["ogg", "wav"])
    p_gen.add_argument("--variation", type=int, default=0, help="0 = canonical procedural take; other values = new variant")

    p_pack = sub.add_parser("generate-starter")
    p_pack.add_argument("--root", type=Path, default=ROOT)
    p_pack.add_argument("--project", type=Path, default=None)
    p_pack.add_argument("--mirli-url", default=DEFAULT_MIRLI_URL)
    p_pack.add_argument("--provider", default="auto", choices=["auto", "mirli", "hybrid", "procedural"])
    p_pack.add_argument("--fallback-procedural", action="store_true")
    p_pack.add_argument("--model", default=DEFAULT_MIRLI_MODEL)
    p_pack.add_argument("--format", dest="out_format", default="ogg", choices=["ogg", "wav"])

    p_ins = sub.add_parser("inspect")
    p_ins.add_argument("--root", type=Path, default=ROOT)
    p_ins.add_argument("--project", type=Path, default=None)
    p_ins.add_argument("--asset-id", default=None)
    p_ins.add_argument("--file", type=Path, default=None)

    args = parser.parse_args(argv)
    target_root = args.project.resolve() if args.project is not None else args.root.resolve()
    try:
        if args.command == "status":
            result = {
                "ok": True,
                "mirli": check_mirli_health(args.mirli_url),
                "default_model": DEFAULT_MIRLI_MODEL,
                "ffmpeg": shutil.which("ffmpeg") is not None,
            }
        elif args.command == "scan":
            result = scan_audio(target_root, args.mirli_url)
        elif args.command == "generate":
            result = generate_audio_asset(
                target_root,
                args.asset_id,
                mirli_url=args.mirli_url,
                prompt=args.prompt,
                category=args.category,
                duration=args.duration,
                loop=args.loop,
                provider=args.provider,
                fallback_procedural=args.fallback_procedural,
                model=args.model,
                out_format=args.out_format,
                variation=args.variation,
            )
        elif args.command == "generate-starter":
            result = generate_starter_pack(
                target_root,
                mirli_url=args.mirli_url,
                provider=args.provider,
                fallback_procedural=args.fallback_procedural,
                model=args.model,
                out_format=args.out_format,
            )
        else:
            result = inspect_audio(target_root, asset_id=args.asset_id, file_path=args.file)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        return 1

    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
