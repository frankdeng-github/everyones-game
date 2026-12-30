#!/usr/bin/env python3
"""CreateArt Gemini bridge for Everyone's Game: scan, enqueue, sync, and generate."""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections import deque
from pathlib import Path
from typing import Any

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CREATE_ART_URL = (
    os.environ.get("EG_CREATE_ART_URL")
    or os.environ.get("CREATE_ART_URL")
    or "http://127.0.0.1:43215"
)
DEFAULT_MODEL = "gemini-3.1-flash-image-preview"
_VERSION_RE = re.compile(r"^[A-Za-z0-9_-]+$")
_ASSET_NAME_RE = re.compile(r"^[a-z0-9_]+$")
_HTTP_MAX_RETRIES = 3
_HTTP_BACKOFF_BASE_S = 0.5
_HTTP_MAX_RETRY_AFTER_S = 10.0
_TRANSIENT_HTTP_STATUSES = frozenset({429, 500, 502, 503, 504})
_ABORTED_FINISH_REASONS = frozenset({
    "MAX_TOKENS",
    "LENGTH",
    "SAFETY",
    "RECITATION",
    "BLOCKLIST",
    "PROHIBITED_CONTENT",
    "SPII",
    "MALFORMED_FUNCTION_CALL",
})

sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from sync_assets import atomic_write_bytes, find_pixelfixer, load_manifest, save_manifest  # noqa: E402
import prompt_compiler
import media_router  # noqa: E402
import pixel_refine  # noqa: E402
from phase_a_contracts import EXIT_ERROR, EXIT_OK  # noqa: E402


def _summarize_gateway_error(detail: str) -> str:
    """Strip Playwright box-drawing banners and Chrome CLI flag spam from gateway errors."""
    text = detail.strip()
    if not text:
        return ""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    cleaned: list[str] = []
    err_hints: list[str] = []
    in_call_log = False
    for ln in lines:
        if ln.startswith(("╔", "║", "╚", "═")):
            continue
        if ln.startswith("Browser logs:"):
            continue
        if ln.startswith("Call log:"):
            in_call_log = True
            continue
        if in_call_log:
            if "[err]" in ln and ("Missing X server" in ln or "Authorization required" in ln or "Failed" in ln or "ERROR:" in ln):
                # Strip noisy timestamp/pid prefix if present
                msg = re.sub(r"^-\s*\[pid=\d+\]\[err\]\s*", "", ln)
                msg = re.sub(r"^\[\d+:\d+:[^\]]+\]\s*", "", msg)
                if msg and msg not in err_hints:
                    err_hints.append(msg)
            continue
        cleaned.append(ln)
    summary = " ".join(cleaned).strip()
    if err_hints:
        hint = "; ".join(err_hints[:2])
        summary = f"{summary} ({hint})" if summary else hint
    if len(summary) > 400:
        summary = summary[:397] + "..."
    return summary or text[:400]


def _http_json(url: str, method: str = "GET", payload: dict[str, Any] | None = None, timeout: float = 30.0) -> Any:
    data = None
    headers = {"Accept": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"

    for attempt in range(_HTTP_MAX_RETRIES):
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace").strip()
            detail = raw
            if raw:
                try:
                    parsed = json.loads(raw)
                    err_val = parsed.get("error") if isinstance(parsed, dict) else None
                    if isinstance(err_val, dict):
                        detail = str(err_val.get("message") or raw)
                    elif isinstance(err_val, str) and err_val.strip():
                        detail = err_val.strip()
                except json.JSONDecodeError:
                    pass
            detail = _summarize_gateway_error(detail)
            msg = f"HTTP {exc.code} {exc.reason}: {detail}" if detail else f"HTTP {exc.code} {exc.reason}"
            if exc.code in _TRANSIENT_HTTP_STATUSES and attempt + 1 < _HTTP_MAX_RETRIES:
                retry_after_hdr = exc.headers.get("Retry-After") if exc.headers else None
                delay = _HTTP_BACKOFF_BASE_S * (2 ** attempt)
                if retry_after_hdr:
                    try:
                        delay = min(float(retry_after_hdr), _HTTP_MAX_RETRY_AFTER_S)
                    except ValueError:
                        pass
                time.sleep(delay)
                continue
            raise RuntimeError(msg) from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            if attempt + 1 < _HTTP_MAX_RETRIES:
                time.sleep(_HTTP_BACKOFF_BASE_S * (2 ** attempt))
                continue
            raise RuntimeError(f"HTTP request failed: {exc}") from exc


def _http_bytes(url: str, timeout: float = 30.0) -> bytes:
    req = urllib.request.Request(url, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def _save_manifest_entry(root: Path, section: str, name: str, rel_path: str, size: list[int], source: str = "create_art") -> None:
    manifest = load_manifest(root)
    by_name = {item["name"]: item for item in manifest.get(section, [])}
    by_name[name] = {
        "name": name,
        "path": rel_path,
        "size": size,
        "source": source,
    }
    manifest[section] = list(by_name.values())
    save_manifest(root, manifest)


def _short_key(raw: Any) -> str:
    s = str(raw or "").strip()
    if ":" in s:
        return s.rsplit(":", 1)[-1].strip()
    return s


def _project_extends_base_pack(root: Path) -> bool:
    proj_json = root / "project.json"
    if not proj_json.is_file():
        return False
    try:
        doc = json.loads(proj_json.read_text(encoding="utf-8"))
        return isinstance(doc, dict) and bool(doc.get("extends_base_pack"))
    except Exception:
        return False


def _effective_base_root(root: Path, base_root: Path | None) -> Path | None:
    if base_root is None:
        return None
    try:
        if base_root.resolve() == root.resolve():
            return None
    except OSError:
        if base_root == root:
            return None
    if not _project_extends_base_pack(root):
        return None
    return base_root


def _load_project_records(root: Path, kind: str) -> list[dict[str, Any]]:
    """Load block/entity/item records from <root>/<kind>.json, <root>/<kind>/*.json, or <root>/data/<kind>.json."""
    records: list[dict[str, Any]] = []
    flat_path = root / f"{kind}.json"
    if flat_path.is_file():
        data = json.loads(flat_path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            records.extend(item for item in data if isinstance(item, dict))
        elif isinstance(data, dict):
            records.append(data)
    dir_path = root / kind
    if dir_path.is_dir():
        for p in sorted(dir_path.glob("*.json")):
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, list):
                records.extend(item for item in data if isinstance(item, dict))
            elif isinstance(data, dict):
                records.append(data)
    if records:
        return records
    file_path = root / "data" / f"{kind}.json"
    if file_path.is_file():
        data = json.loads(file_path.read_text(encoding="utf-8"))
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []
    return []


def _merge_records_by_key(base: list[dict[str, Any]], overlay: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    idx_by_key: dict[str, int] = {}
    for rec in base:
        if not isinstance(rec, dict):
            continue
        k = _short_key(rec.get("key"))
        if k:
            idx_by_key[k] = len(out)
        out.append(dict(rec))
    for rec in overlay:
        if not isinstance(rec, dict):
            continue
        k = _short_key(rec.get("key"))
        if not k:
            continue
        if k in idx_by_key:
            merged = dict(out[idx_by_key[k]])
            merged.update(rec)
            out[idx_by_key[k]] = merged
        else:
            idx_by_key[k] = len(out)
            out.append(dict(rec))
    return out


def _collect_expected_assets(root: Path, base_root: Path | None = None) -> list[dict[str, Any]]:
    data_dir = root / "data"
    is_repo_layout = (data_dir / "blocks.json").is_file() and not (root / "project.json").is_file()
    if is_repo_layout:
        blocks = json.loads((data_dir / "blocks.json").read_text(encoding="utf-8"))
        entities = json.loads((data_dir / "entities.json").read_text(encoding="utf-8"))
        items = json.loads((data_dir / "items.json").read_text(encoding="utf-8"))
    else:
        blocks = _load_project_records(root, "blocks")
        entities = _load_project_records(root, "entities")
        items = _load_project_records(root, "items")
        eff_base = _effective_base_root(root, base_root)
        if eff_base is not None:
            base_data = eff_base / "data"
            if (base_data / "blocks.json").is_file():
                base_blocks = json.loads((base_data / "blocks.json").read_text(encoding="utf-8"))
                blocks = _merge_records_by_key(base_blocks, blocks)
            if (base_data / "entities.json").is_file():
                base_entities = json.loads((base_data / "entities.json").read_text(encoding="utf-8"))
                entities = _merge_records_by_key(base_entities, entities)
            if (base_data / "items.json").is_file():
                base_items = json.loads((base_data / "items.json").read_text(encoding="utf-8"))
                items = _merge_records_by_key(base_items, items)

    block_by_key: dict[str, dict[str, Any]] = {}
    for b in blocks:
        raw_k = str(b.get("key") or "")
        short_k = _short_key(raw_k)
        if raw_k and short_k != "air":
            block_by_key[raw_k] = b
            if short_k:
                block_by_key[short_k] = b

    expected: dict[str, dict[str, Any]] = {}

    for block in blocks:
        if block.get("key") == "air":
            continue
        textures = block.get("textures") or {}
        for face, tex_name in textures.items():
            if not tex_name or tex_name == "air":
                continue
            if tex_name not in expected:
                owner = block_by_key.get(tex_name)
                if owner is not None:
                    owner_name = owner.get("name", tex_name)
                    face_hint = ""
                else:
                    owner_name = block.get("name", tex_name)
                    face_hint = face if face in ("top", "side", "bottom") else ""
                expected[tex_name] = {
                    "id": tex_name,
                    "name": owner_name,
                    "face": face_hint,
                    "kind": "block_texture",
                    "section": "textures",
                    "group": "eg_blocks",
                    "target_path": f"assets/textures/blocks/{tex_name}.png",
                    "target_size": [16, 16],
                }

    for ent in entities:
        spr = ent.get("sprite")
        if spr and spr not in expected:
            expected[spr] = {
                "id": spr,
                "name": ent.get("name", spr),
                "entity_key": str(ent.get("key") or ""),
                "kind": "entity_sprite",
                "section": "sprites",
                "group": "eg_sprites",
                "target_path": f"assets/sprites/{spr}.png",
                "target_size": [16, 24],
            }
        model_slug = str(ent.get("model") or spr or ent.get("key") or "").strip()
        if model_slug:
            cid = f"concept_{model_slug}"
            if cid not in expected:
                expected[cid] = {
                    "id": cid,
                    "name": ent.get("name", model_slug),
                    "entity_key": str(ent.get("key") or ""),
                    "kind": "entity_concept",
                    "section": "concepts",
                    "group": "eg_entity_concepts",
                    "target_path": f"assets/concepts/entities/{model_slug}.png",
                    "target_size": [512, 512],
                    "custom_prompt": (ent.get("art_prompt") or "").strip(),
                }

    for item in items:
        if item.get("place_block") is not None:
            continue
        key = item.get("key")
        if not key:
            continue
        if key not in expected:
            expected[key] = {
                "id": key,
                "name": item.get("name", key),
                "kind": "item_icon",
                "section": "icons",
                "group": "eg_items",
                "target_path": f"assets/icons/items/{key}.png",
                "target_size": [16, 16],
            }

    return list(expected.values())


def _lookup_manifest_entry(by_section: dict[str, dict[str, dict[str, Any]]], section: str, asset_id: str) -> dict[str, Any] | None:
    sec_map = by_section.get(section, {})
    entry = sec_map.get(asset_id)
    if entry is not None:
        return entry
    if section == "concepts" and asset_id.startswith("concept_"):
        return sec_map.get(asset_id[len("concept_"):])
    return None


def scan_assets(root: Path, create_art_url: str | None = None, base_root: Path | None = None) -> dict[str, Any]:
    eff_base = _effective_base_root(root, base_root)
    manifest = load_manifest(root)
    by_section = {
        sec: {entry["name"]: entry for entry in manifest.get(sec, []) if "name" in entry}
        for sec in ("textures", "sprites", "icons", "concepts")
    }
    base_by_section: dict[str, dict[str, dict[str, Any]]] | None = None
    if eff_base is not None:
        base_manifest = load_manifest(eff_base)
        base_by_section = {
            sec: {entry["name"]: entry for entry in base_manifest.get(sec, []) if "name" in entry}
            for sec in ("textures", "sprites", "icons", "concepts")
        }

    items: list[dict[str, Any]] = []
    counts = {"missing": 0, "placeholder": 0, "ready": 0}

    for asset in _collect_expected_assets(root, base_root=base_root):
        proj_entry = _lookup_manifest_entry(by_section, asset["section"], asset["id"])
        proj_file_exists = (root / asset["target_path"]).is_file()
        scope = "missing"
        if proj_entry is not None and proj_file_exists:
            scope = "project" if eff_base is not None else "base"
            source = proj_entry.get("source")
            status = "ready" if source in ("create_art", "manual") else "placeholder"
        elif base_by_section is not None and eff_base is not None:
            base_entry = _lookup_manifest_entry(base_by_section, asset["section"], asset["id"])
            base_file_exists = (eff_base / asset["target_path"]).is_file()
            if base_entry is not None and base_file_exists:
                scope = "base"
                source = base_entry.get("source")
                status = "ready" if source in ("create_art", "manual") else "placeholder"
            else:
                status = "missing"
                source = None
        else:
            status = "missing"
            source = None
        counts[status] += 1
        compiled = compile_item_prompt(asset, root=root, base_root=eff_base)
        items.append({
            **asset,
            "key": asset["id"],
            "prompt": compiled["prompt"],
            "aspect_ratio": compiled.get("aspect_ratio", "1:1"),
            "view_mode": compiled.get("view_mode", "single_3d"),
            "prompt_warnings": compiled.get("warnings", []),
            "status": status,
            "scope": scope,
            "source": source,
        })

    jobs: list[Any] = []
    if create_art_url:
        try:
            resp = _http_json(f"{create_art_url.rstrip('/')}/api/jobs", timeout=5.0)
            if isinstance(resp, dict) and isinstance(resp.get("jobs"), list):
                jobs = resp["jobs"]
            elif isinstance(resp, list):
                jobs = resp
        except Exception:
            jobs = []

    return {
        "ok": True,
        "summary": {
            "missing": counts["missing"],
            "placeholder": counts["placeholder"],
            "ready": counts["ready"],
            "total": len(items),
        },
        "items": items,
        "gaps": items,
        "jobs": jobs,
    }


_BLOCK_TEXTURE_VISUALS: dict[str, str] = {
    "grass_top": "lush sunlit green meadow grass top-down tile, varied emerald and warm olive blades, subtle soil flecks, no dirt band",
    "grass_side": "side cross-section of a grass block: bottom 75% rich warm brown soil dirt with small pebbles and roots, top 25% overhanging bright green grass tufts along the upper edge ONLY, NOT full green",
    "dirt": "rich warm brown earthy soil and loam tile with scattered dark soil clods and tiny grey pebbles, NO green grass, NO leaves",
    "stone": "cool grey rough natural stone tile with subtle cracks and mineral grain",
    "cobblestone": "interlocking weathered grey stone cobbles with dark mortar crevices",
    "oak_log_top": "top cut cross-section of an oak tree log showing concentric warm tan wood growth rings surrounded by a dark brown bark rim",
    "oak_log_side": "vertical dark brown rough oak tree bark texture with vertical grooves and wood grain",
    "oak_leaves": "dense cluster of vibrant green oak foliage leaves with shadowy depth gaps",
    "sand": "warm golden-beige fine sand tile with gentle wind ripple shading",
    "water": "clear sparkling azure water surface tile with gentle pixel wave highlights",
    "planks": "warm honey-brown horizontal wooden planks with dark seams and subtle nail dots",
    "coal_ore": "grey natural stone block embedded with dark matte black coal chunks",
    "camp_beacon_top": "top view of a warm glowing amber crystal lantern framed by dark cedar wood and brass corners",
    "camp_beacon_side": "side view of a glowing amber camp beacon block with dark cedar wood frame rails and radiant golden core",
}


def compile_item_prompt(
    item: dict[str, Any],
    root: Path | None = None,
    view_mode: str | None = None,
    base_root: Path | None = None,
) -> dict[str, Any]:
    kind = item["kind"]
    target_root = root if root is not None else ROOT
    visual_hint = _BLOCK_TEXTURE_VISUALS.get(item["id"]) if kind == "block_texture" else None
    spec_override: dict[str, Any] | None = None
    if kind == "entity_concept" and view_mode is None:
        custom = (item.get("custom_prompt") or "").strip()
        if custom:
            spec_override = {"manual_override": True, "custom_prompt": custom}
    return prompt_compiler.compile_prompt(
        target_root,
        item["id"],
        kind=kind,
        view_mode=view_mode,
        spec_override=spec_override,
        item_meta=item,
        visual_hint=visual_hint,
        repo_root=base_root or ROOT,
    )


def build_prompt(
    item: dict[str, Any],
    root: Path | None = None,
    view_mode: str | None = None,
    base_root: Path | None = None,
) -> str:
    return compile_item_prompt(item, root=root, view_mode=view_mode, base_root=base_root)["prompt"]


def _reference_files(
    root: Path,
    section: str | None = None,
    exclude_id: str | None = None,
    base_root: Path | None = None,
) -> list[str]:
    eff_base = _effective_base_root(root, base_root)
    roots = [root] + ([eff_base] if eff_base is not None else [])
    sections = (section,) if section else ("textures", "sprites", "icons")
    refs: list[str] = []
    seen_paths: set[str] = set()
    for cur_root in roots:
        manifest = load_manifest(cur_root)
        for sec in sections:
            for entry in manifest.get(sec, []):
                if exclude_id and entry.get("name") == exclude_id:
                    continue
                if entry.get("source") == "create_art":
                    p = cur_root / entry["path"]
                    sp = str(p)
                    if p.is_file() and sp not in seen_paths:
                        seen_paths.add(sp)
                        refs.append(sp)
                        if len(refs) >= 2:
                            return refs
    return refs


def _state_path(root: Path) -> Path:
    return root / "outputs" / "art-raw" / "bridge-state.json"


def _load_state(root: Path) -> dict[str, Any]:
    p = _state_path(root)
    if p.is_file():
        return json.loads(p.read_text(encoding="utf-8"))
    return {"jobs": {}}


def _save_state(root: Path, state: dict[str, Any]) -> None:
    atomic_write_bytes(_state_path(root), (json.dumps(state, indent=2) + "\n").encode("utf-8"))


def enqueue_assets(
    root: Path,
    create_art_url: str,
    asset_ids: list[str] | None = None,
    include_placeholders: bool = False,
    job_name: str = "everyones-game-missing-art",
    prompt_overrides: dict[str, str] | None = None,
    view_mode: str | None = None,
    base_root: Path | None = None,
) -> dict[str, Any]:
    eff_base = _effective_base_root(root, base_root)
    scan = scan_assets(root, base_root=base_root)
    selected: list[dict[str, Any]] = []
    id_filter = set(asset_ids) if asset_ids else None

    for item in scan["items"]:
        if id_filter is not None:
            if item["id"] in id_filter:
                selected.append(item)
        elif item["status"] == "missing" or (include_placeholders and item["status"] == "placeholder"):
            selected.append(item)

    if not selected:
        raise ValueError("No matching assets selected to enqueue")

    output_dir = root / "outputs" / "art-raw"
    output_dir.mkdir(parents=True, exist_ok=True)

    overrides = prompt_overrides or {}
    items: list[dict[str, Any]] = []
    for item in selected:
        tw, th = int(item["target_size"][0]), int(item["target_size"][1])
        compiled = compile_item_prompt(item, root=root, view_mode=view_mode, base_root=eff_base)
        aspect_ratio = compiled.get("aspect_ratio") or ("1:1" if tw == th else ("2:3" if (tw, th) == (16, 24) else None))
        face = (item.get("face") or "").strip()
        if item["kind"] == "block_texture" and face in ("top", "side", "bottom"):
            title = f"{item['name']} - {face.capitalize()} ({item['id']})"
        elif item.get("name") and item["name"] != item["id"]:
            title = f"{item['name']} ({item['id']})"
        else:
            title = item["id"]
        entry: dict[str, Any] = {
            "key": item["id"],
            "title": title,
            "prompt": overrides.get(item["id"]) or compiled["prompt"],
            "groupKey": item["group"],
            "filenameStem": item["id"],
            "recommendedSize": f"{tw}x{th}",
        }
        if aspect_ratio:
            entry["aspectRatio"] = aspect_ratio
        if item["kind"] in ("entity_sprite", "item_icon"):
            refs = _reference_files(root, section=item["section"], exclude_id=item["id"], base_root=base_root)
            if refs:
                entry["referenceFiles"] = refs
        items.append(entry)

    has_refs = any("referenceFiles" in it for it in items)
    all_blocks = all(it["kind"] == "block_texture" for it in selected)
    payload = {
        "name": job_name,
        "outputDir": str(output_dir),
        "format": "items",
        "reuseChatByGroup": not all_blocks,
        "lockReferenceStyle": has_refs,
        "items": items,
    }

    resp = _http_json(f"{create_art_url.rstrip('/')}/api/jobs/from-generic", method="POST", payload=payload)
    job_obj = resp.get("job") if isinstance(resp, dict) and isinstance(resp.get("job"), dict) else {}
    job_id = (
        job_obj.get("id")
        or (resp.get("jobId") if isinstance(resp, dict) else None)
        or (resp.get("id") if isinstance(resp, dict) else None)
        or (resp.get("job_id") if isinstance(resp, dict) else None)
    )

    state = _load_state(root)
    if job_id:
        state["jobs"][str(job_id)] = {
            "job_id": str(job_id),
            "job_name": job_name,
            "create_art_url": create_art_url,
            "assets": {item["id"]: item for item in selected},
        }
        _save_state(root, state)

    return {
        "ok": True,
        "job_id": job_id,
        "job_name": job_name,
        "enqueued": len(items),
        "create_art_url": create_art_url,
        "assets": [item["id"] for item in selected],
    }


def _edge_flood_fill_transparent(img: Image.Image, tolerance: int = 24) -> Image.Image:
    rgba = img.convert("RGBA")
    w, h = rgba.size
    if w == 0 or h == 0:
        return rgba
    px = rgba.load()
    bg = px[0, 0]
    visited = set()
    q: deque[tuple[int, int]] = deque()

    for x in range(w):
        q.append((x, 0))
        q.append((x, h - 1))
    for y in range(h):
        q.append((0, y))
        q.append((w - 1, y))

    def _close(c: tuple[int, int, int, int]) -> bool:
        return (
            abs(c[0] - bg[0]) <= tolerance
            and abs(c[1] - bg[1]) <= tolerance
            and abs(c[2] - bg[2]) <= tolerance
        )

    while q:
        x, y = q.popleft()
        if (x, y) in visited or not (0 <= x < w and 0 <= y < h):
            continue
        visited.add((x, y))
        c = px[x, y]
        if c[3] == 0 or _close(c):
            px[x, y] = (0, 0, 0, 0)
            q.append((x + 1, y))
            q.append((x - 1, y))
            q.append((x, y + 1))
            q.append((x, y - 1))
    return rgba


def postprocess_image(
    raw_bytes: bytes,
    raw_out: Path,
    target_path: Path,
    kind: str,
    target_size: list[int],
    root: Path,
    pixelfixer_root: Path | None = None,
) -> None:
    atomic_write_bytes(raw_out, raw_bytes)

    if kind == "entity_concept":
        with Image.open(raw_out) as img:
            processed = img.convert("RGBA")
            tw, th = int(target_size[0]), int(target_size[1])
            if processed.width > tw or processed.height > th:
                processed.thumbnail((tw, th), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            processed.save(buf, format="PNG")
            atomic_write_bytes(target_path, buf.getvalue())
        return

    pixelfixer = find_pixelfixer(pixelfixer_root or root)
    working_path = raw_out
    fixed_tmp: Path | None = None
    if pixelfixer is not None:
        fixed_tmp = raw_out.with_name(f"{raw_out.stem}_fixed.png")
        res = subprocess.run(
            [str(pixelfixer), "process", str(raw_out), str(fixed_tmp), "fast"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if res.returncode == 0 and fixed_tmp.is_file():
            working_path = fixed_tmp

    try:
        working_bytes = fixed_tmp.read_bytes() if (fixed_tmp is not None and fixed_tmp.is_file()) else raw_bytes
        refined_bytes, _qa = pixel_refine.refine_pixel_asset(working_bytes, target_size, kind)
        atomic_write_bytes(target_path, refined_bytes)
    finally:
        if fixed_tmp is not None and fixed_tmp.exists():
            fixed_tmp.unlink(missing_ok=True)


def _resolve_task_asset_id(task: dict[str, Any], tid: str) -> str:
    source = task.get("source")
    if isinstance(source, dict):
        ext_key = source.get("externalKey")
        if isinstance(ext_key, str) and ext_key.strip():
            return ext_key.strip()
        stem = source.get("filenameStem")
        if isinstance(stem, str) and stem.strip():
            return stem.strip()
    asset_id = task.get("assetId")
    if isinstance(asset_id, str) and asset_id.strip():
        return asset_id.strip()
    return tid


def _pick_sync_candidate(task: dict[str, Any], allow_unapproved: bool) -> dict[str, Any] | None:
    candidates = task.get("candidates") or []
    if not candidates:
        return None
    selected_ver = task.get("selectedVersion")
    if task.get("status") == "completed" or bool(task.get("approvedAt")):
        if selected_ver is not None:
            for cand in candidates:
                if cand.get("version") == selected_ver:
                    return cand
        return candidates[-1]
    for cand in candidates:
        if cand.get("approved") is True or cand.get("status") == "approved":
            return cand
    if allow_unapproved:
        if selected_ver is not None:
            for cand in candidates:
                if cand.get("version") == selected_ver:
                    return cand
        return candidates[-1]
    return None


def sync_from_create_art(
    root: Path,
    create_art_url: str,
    job_id: str | None = None,
    allow_unapproved: bool = False,
    base_root: Path | None = None,
) -> dict[str, Any]:
    base_url = create_art_url.rstrip("/")
    resp = _http_json(f"{base_url}/api/jobs")
    jobs = resp.get("jobs", []) if isinstance(resp, dict) else resp
    if job_id is not None:
        jobs = [j for j in jobs if str(j.get("id") or j.get("jobId")) == str(job_id)]

    state = _load_state(root)
    scan_by_id = {item["id"]: item for item in scan_assets(root, base_root=base_root)["items"]}

    synced: list[str] = []
    seen_synced: set[str] = set()
    skipped: list[str] = []

    for job in jobs:
        jid = str(job.get("id") or job.get("jobId"))
        job_state_assets = state.get("jobs", {}).get(jid, {}).get("assets", {})
        for task in job.get("tasks", []):
            source = task.get("source")
            if isinstance(source, dict) and source.get("kind") and source.get("kind") != "generic":
                continue

            tid = str(task.get("id") or task.get("taskId"))
            asset_id = _resolve_task_asset_id(task, tid)
            if asset_id in seen_synced:
                continue

            meta = job_state_assets.get(asset_id) or scan_by_id.get(asset_id)
            if not meta:
                skipped.append(asset_id)
                continue

            chosen = _pick_sync_candidate(task, allow_unapproved)
            if chosen is None:
                skipped.append(asset_id)
                continue

            version = str(chosen.get("version", 1))
            if not _VERSION_RE.fullmatch(version):
                raise ValueError(f"Invalid candidate version: {version!r}")
            raw_bytes = _http_bytes(f"{base_url}/api/candidates/{jid}/{tid}/{version}")
            raw_out = root / "outputs" / "art-raw" / f"{asset_id}_v{version}.png"
            target_path = root / meta["target_path"]
            postprocess_image(raw_bytes, raw_out, target_path, meta["kind"], meta["target_size"], root, pixelfixer_root=base_root)
            _save_manifest_entry(root, meta["section"], asset_id, meta["target_path"], meta["target_size"], source="create_art")
            synced.append(asset_id)
            seen_synced.add(asset_id)

    skipped = [x for x in skipped if x not in seen_synced]
    return {"ok": True, "synced": synced, "skipped": skipped}


def _save_generated_asset(
    root: Path,
    asset_id: str,
    meta: dict[str, Any],
    raw_bytes: bytes,
    *,
    source: str,
    pixelfixer_root: Path | None = None,
) -> None:
    raw_out = root / "outputs" / "art-raw" / f"{asset_id}_gen.png"
    target_path = root / meta["target_path"]
    postprocess_image(raw_bytes, raw_out, target_path, meta["kind"], meta["target_size"], root, pixelfixer_root=pixelfixer_root)
    _save_manifest_entry(root, meta["section"], asset_id, meta["target_path"], meta["target_size"], source=source)


def _generate_via_route(
    root: Path,
    create_art_url: str,
    asset_id: str,
    meta: dict[str, Any],
    used_prompt: str,
    model: str,
    route: str,
    execute: bool,
    reference_images: list[Path] | None,
) -> dict[str, Any]:
    routed = media_router.route_image(
        root,
        asset_id=asset_id,
        prompt=used_prompt,
        kind=meta["kind"],
        target_size=meta["target_size"],
        route=route,
        execute=execute,
        create_art_url=create_art_url,
        model=model,
        reference_images=reference_images,
    )
    exit_code = int(routed.get("exit_code", EXIT_ERROR))
    if routed.get("dry_run") or not routed.get("ok") or not routed.get("png_bytes"):
        return {
            "ok": bool(routed.get("ok", False)),
            "asset_id": asset_id,
            "route": str(routed.get("route") or route),
            "dry_run": bool(routed.get("dry_run", False)),
            "exit_code": exit_code,
            "ledger_entry": routed.get("ledger_entry"),
            "error": routed.get("error"),
            "error_code": routed.get("error_code"),
        }
    chosen_route = str(routed.get("route") or route)
    _save_generated_asset(root, asset_id, meta, routed["png_bytes"], source=chosen_route)
    return {
        "ok": True,
        "asset_id": asset_id,
        "target_path": meta["target_path"],
        "size": meta["target_size"],
        "route": chosen_route,
        "dry_run": False,
        "qa": {"qa_status": "pass", "target_size": meta["target_size"]},
        "ledger_entry": routed.get("ledger_entry"),
        "exit_code": exit_code,
    }


def _request_generate_content(url: str, payload: dict[str, Any]) -> dict[str, Any]:
    for attempt in range(_HTTP_MAX_RETRIES):
        try:
            return _http_json(url, method="POST", payload=payload, timeout=150.0)
        except RuntimeError as exc:
            err_str = str(exc)
            is_transient = any(f"HTTP {code} " in err_str for code in _TRANSIENT_HTTP_STATUSES) or "timed out" in err_str.lower()
            if is_transient and attempt + 1 < _HTTP_MAX_RETRIES:
                time.sleep(_HTTP_BACKOFF_BASE_S * (2 ** attempt))
                continue
            raise
    return {}


def _extract_inline_image_and_reason(resp: dict[str, Any]) -> tuple[bytes, str | None]:
    prompt_feedback = resp.get("promptFeedback") or resp.get("prompt_feedback") or {}
    if isinstance(prompt_feedback, dict) and prompt_feedback.get("blockReason"):
        raise RuntimeError(f"generateContent blocked: blockReason={prompt_feedback['blockReason']}")

    finish_reason: str | None = None
    b64_data = None
    for cand in resp.get("candidates", []):
        if not isinstance(cand, dict):
            continue
        raw_reason = cand.get("finishReason") or cand.get("finish_reason") or cand.get("stop_reason")
        if raw_reason:
            finish_reason = str(raw_reason).strip().upper()
            if finish_reason in _ABORTED_FINISH_REASONS:
                raise RuntimeError(f"generateContent aborted: finish_reason={finish_reason}")
        for part in (cand.get("content") or {}).get("parts", []):
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                b64_data = inline["data"]
                break
        if b64_data:
            break

    if not b64_data:
        raise RuntimeError("No inline image data returned from generateContent")
    return base64.b64decode(b64_data), finish_reason


def _extract_token_usage(resp: dict[str, Any]) -> dict[str, int]:
    usage_raw = resp.get("usageMetadata") or resp.get("usage") or {}
    if not isinstance(usage_raw, dict):
        usage_raw = {}
    token_usage = {
        "prompt_tokens": int(usage_raw.get("promptTokenCount") or usage_raw.get("prompt_tokens") or usage_raw.get("input_tokens") or 0),
        "completion_tokens": int(usage_raw.get("candidatesTokenCount") or usage_raw.get("completion_tokens") or usage_raw.get("output_tokens") or 0),
        "total_tokens": int(usage_raw.get("totalTokenCount") or usage_raw.get("total_tokens") or 0),
    }
    if token_usage["total_tokens"] == 0 and (token_usage["prompt_tokens"] or token_usage["completion_tokens"]):
        token_usage["total_tokens"] = token_usage["prompt_tokens"] + token_usage["completion_tokens"]
    return token_usage


def generate_single(
    root: Path,
    create_art_url: str,
    asset_id: str,
    prompt: str | None = None,
    model: str = DEFAULT_MODEL,
    *,
    route: str = "create_art",
    execute: bool = True,
    palette_hex: list[str] | None = None,
    max_colors: int | None = None,
    reference_images: list[Path] | None = None,
    view_mode: str | None = None,
    base_root: Path | None = None,
) -> dict[str, Any]:
    eff_base = _effective_base_root(root, base_root)
    scan_by_id = {item["id"]: item for item in scan_assets(root, base_root=base_root)["items"]}
    meta = scan_by_id.get(asset_id)
    if meta is None:
        raise ValueError(f"Unknown asset_id: {asset_id}")

    used_prompt = prompt or build_prompt(meta, root=root, view_mode=view_mode, base_root=eff_base)

    if route != "create_art":
        return _generate_via_route(
            root, create_art_url, asset_id, meta, used_prompt, model, route, execute, reference_images
        )

    url = f"{create_art_url.rstrip('/')}/v1beta/models/{model}:generateContent"
    payload = {"contents": [{"parts": [{"text": used_prompt}]}]}
    resp = _request_generate_content(url, payload)
    raw_bytes, finish_reason = _extract_inline_image_and_reason(resp)
    token_usage = _extract_token_usage(resp)
    _save_generated_asset(root, asset_id, meta, raw_bytes, source="create_art", pixelfixer_root=base_root)
    media_router.append_ledger_entry(
        root,
        {
            "asset_id": asset_id,
            "route": "create_art",
            "model": model,
            "dry_run": False,
            "status": "ok",
            "exit_code": EXIT_OK,
            "output_path": meta["target_path"],
            "qa_status": "pass",
            "finish_reason": finish_reason,
            "usage": token_usage,
        },
    )

    return {
        "ok": True,
        "asset_id": asset_id,
        "target_path": meta["target_path"],
        "size": meta["target_size"],
        "route": "create_art",
        "qa": {"qa_status": "pass", "target_size": meta["target_size"]},
        "finish_reason": finish_reason,
        "usage": token_usage,
        "exit_code": EXIT_OK,
    }


def import_block_texture(
    root: Path,
    name: str,
    input_path: Path,
    base_root: Path | None = None,
) -> dict[str, Any]:
    """Import a local PNG/WebP/JPG image, pixelize to 16x16 PNG, and update manifest.json."""
    clean_name = name.strip()
    if not _ASSET_NAME_RE.fullmatch(clean_name) or clean_name == "air":
        raise ValueError(f"Invalid block texture name: {name!r}")
    if not input_path.is_file():
        raise FileNotFoundError(f"Input image not found: {input_path}")
    raw_bytes = input_path.read_bytes()
    with Image.open(io.BytesIO(raw_bytes)) as img:
        img.verify()

    suffix = input_path.suffix.lower() if input_path.suffix else ".png"
    raw_out = root / "outputs" / "art-raw" / f"{clean_name}_import{suffix}"
    rel_path = f"assets/textures/blocks/{clean_name}.png"
    target_path = root / rel_path
    postprocess_image(raw_bytes, raw_out, target_path, "block_texture", [16, 16], root, pixelfixer_root=base_root)
    _save_manifest_entry(root, "textures", clean_name, rel_path, [16, 16], source="manual")
    return {
        "ok": True,
        "name": clean_name,
        "path": rel_path,
        "size": [16, 16],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CreateArt Gemini bridge for Everyone's Game.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan")
    p_scan.add_argument("--root", type=Path, default=ROOT)
    p_scan.add_argument("--project", type=Path, default=None)
    p_scan.add_argument("--create-art-url", default=DEFAULT_CREATE_ART_URL)

    p_enq = sub.add_parser("enqueue")
    p_enq.add_argument("--root", type=Path, default=ROOT)
    p_enq.add_argument("--project", type=Path, default=None)
    p_enq.add_argument("--create-art-url", default=DEFAULT_CREATE_ART_URL)
    p_enq.add_argument("--asset-ids", default="")
    p_enq.add_argument("--include-placeholders", action="store_true")
    p_enq.add_argument("--job-name", default="everyones-game-missing-art")
    p_enq.add_argument("--prompt", default=None)
    p_enq.add_argument("--prompts-json", default=None)
    p_enq.add_argument("--view-mode", default=None)

    p_sync = sub.add_parser("sync")
    p_sync.add_argument("--root", type=Path, default=ROOT)
    p_sync.add_argument("--project", type=Path, default=None)
    p_sync.add_argument("--create-art-url", default=DEFAULT_CREATE_ART_URL)
    p_sync.add_argument("--job-id", default=None)
    p_sync.add_argument("--allow-unapproved", action="store_true")

    p_gen = sub.add_parser("generate")
    p_gen.add_argument("--root", type=Path, default=ROOT)
    p_gen.add_argument("--project", type=Path, default=None)
    p_gen.add_argument("--create-art-url", default=DEFAULT_CREATE_ART_URL)
    p_gen.add_argument("--asset-id", required=True)
    p_gen.add_argument("--prompt", default=None)
    p_gen.add_argument("--model", default=DEFAULT_MODEL)
    p_gen.add_argument("--route", default="create_art")
    p_gen.add_argument("--dry-run", action="store_true")
    p_gen.add_argument("--execute", action="store_true")
    p_gen.add_argument("--max-colors", type=int, default=None)
    p_gen.add_argument("--view-mode", default=None)

    p_doc = sub.add_parser("doctor")
    p_doc.add_argument("--root", type=Path, default=ROOT)
    p_doc.add_argument("--project", type=Path, default=None)
    p_doc.add_argument("--create-art-url", default=DEFAULT_CREATE_ART_URL)

    p_imp = sub.add_parser("import-texture")
    p_imp.add_argument("--root", type=Path, default=ROOT)
    p_imp.add_argument("--project", type=Path, default=None)
    p_imp.add_argument("--name", required=True)
    p_imp.add_argument("--input", type=Path, required=True)

    args = parser.parse_args(argv)
    target_root = args.project.resolve() if args.project is not None else args.root
    base_root = args.root.resolve() if args.project is not None else None
    try:
        if args.command == "scan":
            result = scan_assets(target_root, args.create_art_url, base_root=base_root)
        elif args.command == "enqueue":
            ids = [x.strip() for x in args.asset_ids.split(",") if x.strip()] or None
            overrides: dict[str, str] = {}
            if args.prompts_json:
                parsed_p = json.loads(args.prompts_json)
                if isinstance(parsed_p, dict):
                    overrides.update({str(k): str(v) for k, v in parsed_p.items() if v})
            if args.prompt and ids and len(ids) == 1:
                overrides[ids[0]] = args.prompt
            result = enqueue_assets(
                target_root,
                args.create_art_url,
                ids,
                args.include_placeholders,
                args.job_name,
                overrides,
                view_mode=args.view_mode,
                base_root=base_root,
            )
        elif args.command == "sync":
            result = sync_from_create_art(target_root, args.create_art_url, args.job_id, args.allow_unapproved, base_root=base_root)
        elif args.command == "import-texture":
            result = import_block_texture(target_root, args.name, args.input, base_root=base_root)
        elif args.command == "doctor":
            result = media_router.doctor(target_root, create_art_url=args.create_art_url)
        else:
            execute_flag = False if args.dry_run else True
            result = generate_single(
                target_root,
                args.create_art_url,
                args.asset_id,
                args.prompt,
                args.model,
                route=args.route,
                execute=execute_flag,
                max_colors=args.max_colors,
                view_mode=args.view_mode,
                base_root=base_root,
            )
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1

    exit_code = int(result.get("exit_code", EXIT_OK if result.get("ok", True) else EXIT_ERROR))
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return exit_code


if __name__ == "__main__":
    sys.exit(main())
