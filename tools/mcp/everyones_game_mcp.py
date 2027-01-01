#!/usr/bin/env python3
"""Stdlib-only JSON-RPC 2.0 stdio MCP Server for Everyone's Game.

Supports both Content-Length framed (LSP/MCP) and newline-delimited JSON-RPC
messages on stdin/stdout, and exposes 22 tools across Content, Art/CreateArt,
and Godot Editor/Headless bridges.
"""

from __future__ import annotations

import argparse
import base64
from datetime import datetime, timezone
import json
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import uuid
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.assets.wave1_workspace_contracts import ENGINE_ONLY_MCP_TOOLS
DATA_DIR = REPO_ROOT / "data"
CREATE_ART_BRIDGE = REPO_ROOT / "tools" / "assets" / "create_art_bridge.py"
MEDIA_ROUTER = REPO_ROOT / "tools" / "assets" / "media_router.py"
GODOT_BRIDGE_HOST = "127.0.0.1"
GODOT_BRIDGE_PORT = 18085
PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "everyones-game", "version": "0.1.0"}

PROJECT_ROOT: Path | None = (
    Path(os.environ["EG_PROJECT_ROOT"]).resolve()
    if os.environ.get("EG_PROJECT_ROOT")
    else None
)
BASE_PACK: Path = (
    Path(os.environ["EG_BASE_PACK"]).resolve()
    if os.environ.get("EG_BASE_PACK")
    else DATA_DIR
)


def configure_project(project_root: str | Path | None, base_pack: str | Path | None = None) -> None:
    global PROJECT_ROOT, BASE_PACK
    PROJECT_ROOT = Path(project_root).resolve() if project_root is not None else None
    BASE_PACK = Path(base_pack).resolve() if base_pack is not None else DATA_DIR


def _active_data_dir() -> Path:
    return PROJECT_ROOT if PROJECT_ROOT is not None else DATA_DIR


def _resolve_in_project(project_root: Path, rel_path: str) -> Path:
    if not rel_path or not isinstance(rel_path, str):
        raise ValueError("Path must be a non-empty string")
    rel = Path(rel_path)
    if rel.is_absolute():
        raise ValueError(f"Absolute paths are not allowed: {rel_path}")
    if ".." in rel.parts:
        raise ValueError(f"Path traversal ('..') is not allowed: {rel_path}")
    root_resolved = project_root.resolve()
    candidate = (root_resolved / rel).resolve()
    if not candidate.is_relative_to(root_resolved):
        raise ValueError(f"Path escapes project root: {rel_path}")
    return candidate


def _write_text_file(path: Path, data: str) -> None:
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
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def _read_json_file(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def _write_json_file(path: Path, payload: Any) -> None:
    data = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    _write_text_file(path, data)


def _rel_path(path: Path) -> str:
    try:
        return str(path.relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


_DRIFT_THRESHOLD_RATIO = 0.30
_DRIFT_WATCHED_FIELDS: dict[str, tuple[str, ...]] = {
    "entities": ("max_hp", "move_speed", "attack_damage", "attack_range", "attack_cooldown", "aggro_range"),
    "items": ("attack_damage", "attack_speed", "mining_speed", "max_durability", "heal_amount", "food_hunger", "food_saturation"),
    "blocks": ("hardness", "light_emission", "min_harvest_tier"),
    "biomes": ("base_height", "height_amplitude", "weight", "tree_density", "structure_chance"),
}


def _is_finite_number(val: Any) -> bool:
    return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))


def _check_num(
    errs: list[str],
    entry: dict[str, Any],
    field: str,
    lo: float,
    hi: float,
    *,
    strict_lo: bool = False,
    integer: bool = False,
) -> None:
    if field not in entry or entry[field] is None:
        return
    val = entry[field]
    if not _is_finite_number(val):
        errs.append(f"{field} ({val!r}) must be a finite number")
        return
    if integer and isinstance(val, float) and not val.is_integer():
        errs.append(f"{field} ({val}) must be an integer")
        return
    fv = float(val)
    if (fv <= lo if strict_lo else fv < lo) or fv > hi:
        bracket = "(" if strict_lo else "["
        errs.append(f"{field} ({val}) out of range {bracket}{lo}, {hi}]")


def _validate_catalog_entry(kind: str, entry: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    if kind == "entities":
        _check_num(errs, entry, "max_hp", 0.0, 10_000.0, strict_lo=True)
        _check_num(errs, entry, "move_speed", 0.0, 30.0)
        _check_num(errs, entry, "width", 0.0, 16.0, strict_lo=True)
        _check_num(errs, entry, "height", 0.0, 32.0, strict_lo=True)
        _check_num(errs, entry, "attack_damage", 0.0, 1000.0)
        _check_num(errs, entry, "attack_range", 0.0, 64.0)
        _check_num(errs, entry, "attack_cooldown", 0.05, 60.0)
        _check_num(errs, entry, "aggro_range", 0.0, 128.0)
        drops = entry.get("drops")
        if drops is not None:
            if not isinstance(drops, list):
                errs.append("drops must be a list")
            else:
                for idx, drop in enumerate(drops):
                    if not isinstance(drop, dict):
                        errs.append(f"drops[{idx}] must be an object")
                        continue
                    _check_num(errs, drop, "chance", 0.0, 1.0)
                    min_c = drop.get("min_count", 1)
                    max_c = drop.get("max_count", 1)
                    if not _is_finite_number(min_c) or not _is_finite_number(max_c):
                        errs.append(f"drops[{idx}] min_count/max_count must be numbers")
                    else:
                        if int(max_c) < 1:
                            errs.append(f"drops[{idx}].max_count ({max_c}) must be >= 1")
                        if int(min_c) < 0 or int(min_c) > int(max_c):
                            errs.append(f"drops[{idx}].min_count ({min_c}) > max_count ({max_c})")
        rules = entry.get("spawn_rules")
        if isinstance(rules, dict):
            min_g = rules.get("min_group", 1)
            max_g = rules.get("max_group", 1)
            max_n = rules.get("max_nearby", 4)
            if not _is_finite_number(min_g) or int(min_g) < 1:
                errs.append(f"spawn_rules.min_group ({min_g}) must be >= 1")
            elif not _is_finite_number(max_g) or int(min_g) > int(max_g):
                errs.append(f"spawn_rules.min_group ({min_g}) > max_group ({max_g})")
            if not _is_finite_number(max_n) or int(max_n) < 0 or int(max_n) > 64:
                errs.append(f"spawn_rules.max_nearby ({max_n}) out of range [0, 64]")
    elif kind == "items":
        _check_num(errs, entry, "max_stack", 1.0, 999.0, integer=True)
        _check_num(errs, entry, "attack_damage", 0.0, 1000.0)
        _check_num(errs, entry, "attack_speed", 0.0, 20.0, strict_lo=True)
        _check_num(errs, entry, "heal_amount", 0.0, 1000.0)
        _check_num(errs, entry, "mining_speed", 0.0, 100.0, strict_lo=True)
        _check_num(errs, entry, "harvest_tier", 0.0, 10.0, integer=True)
        _check_num(errs, entry, "food_hunger", 0.0, 100.0, integer=True)
        _check_num(errs, entry, "food_saturation", 0.0, 100.0)
    elif kind == "blocks":
        _check_num(errs, entry, "hardness", 0.0, 100.0)
        _check_num(errs, entry, "light_emission", 0.0, 15.0, integer=True)
        _check_num(errs, entry, "slipperiness", 0.0, 1.0, strict_lo=True)
        _check_num(errs, entry, "min_harvest_tier", 0.0, 10.0, integer=True)
        comps = entry.get("components")
        if isinstance(comps, list):
            for idx, comp in enumerate(comps):
                if not isinstance(comp, dict):
                    continue
                ctype = comp.get("type")
                if ctype == "solid":
                    _check_num(errs, comp, "hardness", 0.0, 100.0)
                    _check_num(errs, comp, "blast_resistance", 0.0, 10_000.0)
                elif ctype == "light_emitter":
                    _check_num(errs, comp, "level", 0.0, 15.0, integer=True)
                elif ctype == "loot_drop":
                    _check_num(errs, comp, "count", 1.0, 999.0, integer=True)
                elif ctype == "container":
                    _check_num(errs, comp, "slots", 1.0, 256.0, integer=True)
                elif ctype == "tickable":
                    _check_num(errs, comp, "interval_ticks", 1.0, 1_000_000.0, integer=True)
    elif kind == "biomes":
        _check_num(errs, entry, "height_amplitude", 0.0, 128.0, integer=True)
        _check_num(errs, entry, "weight", 0.0, 100.0, strict_lo=True)
        _check_num(errs, entry, "tree_density", 0.0, 10.0)
        _check_num(errs, entry, "structure_chance", 0.0, 1.0)
    elif kind == "recipes":
        inputs = entry.get("inputs")
        if inputs is not None:
            if not isinstance(inputs, list) or len(inputs) == 0:
                errs.append("inputs must be a non-empty list")
            else:
                for idx, ing in enumerate(inputs):
                    if not isinstance(ing, dict):
                        errs.append(f"inputs[{idx}] must be an object")
                        continue
                    c = ing.get("count")
                    if not _is_finite_number(c) or int(c) < 1:
                        errs.append(f"inputs[{idx}].count ({c}) must be >= 1")
        out = entry.get("output")
        if out is not None:
            if not isinstance(out, dict):
                errs.append("output must be an object")
            else:
                c = out.get("count")
                if not _is_finite_number(c) or int(c) < 1:
                    errs.append(f"output.count ({c}) must be >= 1")
    return errs


def _detect_recipe_arbitrage(recipes: list[dict[str, Any]]) -> str | None:
    edges: list[tuple[str, str, float, str]] = []
    nodes: set[str] = set()
    for r in recipes:
        if not isinstance(r, dict):
            continue
        inputs = r.get("inputs")
        out = r.get("output")
        if not isinstance(inputs, list) or len(inputs) != 1 or not isinstance(out, dict):
            continue
        ing = inputs[0]
        if not isinstance(ing, dict):
            continue
        src = str(ing.get("item") or "").strip()
        dst = str(out.get("item") or "").strip()
        in_c = ing.get("count")
        out_c = out.get("count")
        if not src or not dst or src.startswith("#"):
            continue
        if not _is_finite_number(in_c) or not _is_finite_number(out_c) or float(in_c) <= 0 or float(out_c) <= 0:
            continue
        nodes.add(src)
        nodes.add(dst)
        edges.append((src, dst, math.log(float(out_c) / float(in_c)), str(r.get("key") or "unknown")))
    if not edges:
        return None
    best = {node: 0.0 for node in nodes}
    n = len(nodes)
    eps = 1e-6
    for i in range(n):
        updated = False
        for src, dst, gain, rkey in edges:
            cand = best[src] + gain
            if cand > best[dst] + eps:
                if i + 1 == n:
                    return f"Recipe arbitrage cycle detected involving '{rkey}' ({src} -> {dst})"
                best[dst] = cand
                updated = True
        if not updated:
            break
    return None


def _compute_numeric_drift(
    kind: str,
    before: dict[str, Any] | None,
    after: dict[str, Any],
    threshold: float = _DRIFT_THRESHOLD_RATIO,
) -> list[dict[str, Any]]:
    if not isinstance(before, dict):
        return []
    watched = _DRIFT_WATCHED_FIELDS.get(kind, ())
    warnings: list[dict[str, Any]] = []
    for field in watched:
        if field not in before or field not in after:
            continue
        old_v, new_v = before[field], after[field]
        if not (_is_finite_number(old_v) and _is_finite_number(new_v)):
            continue
        old_f, new_f = float(old_v), float(new_v)
        if old_f == new_f:
            continue
        if old_f == 0.0:
            warnings.append({"field": field, "before": old_f, "after": new_f, "delta_pct": None})
        else:
            ratio = abs(new_f - old_f) / abs(old_f)
            if ratio > threshold:
                warnings.append({
                    "field": field,
                    "before": old_f,
                    "after": new_f,
                    "delta_pct": round(((new_f - old_f) / abs(old_f)) * 100.0, 1),
                })
    return warnings


def _find_base_entry(kind: str, key: str) -> dict[str, Any] | None:
    base_file = BASE_PACK / f"{kind}.json"
    if not base_file.is_file():
        return None
    loaded = _read_json_file(base_file, [])
    if isinstance(loaded, list):
        for item in loaded:
            if isinstance(item, dict) and item.get("key") == key:
                return item
    return None


def _upsert_catalog_entry(filename: str, entry: dict[str, Any], key_field: str = "key") -> dict[str, Any]:
    item_entry = dict(entry)
    kind = filename[:-5] if filename.endswith(".json") else filename
    if PROJECT_ROOT is not None:
        subdir = kind
        if not item_entry.get("key") and item_entry.get("id") is not None:
            item_entry["key"] = str(item_entry.pop("id")).strip()
        else:
            item_entry.pop("id", None)
        entry_key = str(item_entry.get(key_field) or "").strip()
        if not entry_key:
            raise ValueError(f"Missing required field '{key_field}'")
        if not re.fullmatch(r"[a-z0-9_]+", entry_key):
            raise ValueError(f"Invalid key {entry_key!r}: must match [a-z0-9_]+")
        item_entry[key_field] = entry_key
        target = _resolve_in_project(PROJECT_ROOT, f"{subdir}/{entry_key}.json")
        action = "updated" if target.exists() else "inserted"
        existing = _read_json_file(target, None) if target.exists() else None
        merged = {**existing, **item_entry} if isinstance(existing, dict) else item_entry
        errors = _validate_catalog_entry(kind, merged)
        if errors:
            return {"ok": False, "errors": errors, "error": "; ".join(errors)}
        if kind == "recipes":
            cand_recipes = [
                r for r in _load_project_catalog_kind("recipes")
                if not (isinstance(r, dict) and r.get("key") == entry_key)
            ]
            cand_recipes.append(merged)
            arb_err = _detect_recipe_arbitrage(cand_recipes)
            if arb_err:
                return {"ok": False, "error": arb_err}
        baseline = existing if isinstance(existing, dict) else _find_base_entry(kind, entry_key)
        drift_warnings = _compute_numeric_drift(kind, baseline, merged)
        auto_snap_id: str | None = None
        if drift_warnings and baseline is not None:
            snap_res = _tool_project_create_snapshot({"label": f"auto-before-{kind}-{entry_key}-drift"})
            if snap_res.get("ok"):
                auto_snap_id = snap_res["snapshot"]["id"]
        _write_json_file(target, merged)
        res: dict[str, Any] = {"ok": True, "action": action, "file": _rel_path(target), "id": entry_key}
        if drift_warnings:
            res["drift_warnings"] = drift_warnings
        if auto_snap_id:
            res["auto_snapshot"] = auto_snap_id
        return res

    path = _active_data_dir() / filename
    data = _read_json_file(path, [])

    if filename == "blocks.json":
        if not item_entry.get("key") and isinstance(item_entry.get("id"), str) and item_entry["id"].strip():
            item_entry["key"] = item_entry.pop("id").strip()
        match_key = "key" if item_entry.get("key") else "id"
        match_val = item_entry.get(match_key)
        if match_val is None or match_val == "":
            raise ValueError("Missing required field 'key' or 'id'")
        if isinstance(data, list):
            for idx, item in enumerate(data):
                if isinstance(item, dict) and item.get(match_key) == match_val:
                    merged = {**item, **item_entry}
                    errors = _validate_catalog_entry("blocks", merged)
                    if errors:
                        return {"ok": False, "errors": errors, "error": "; ".join(errors)}
                    drift_warnings = _compute_numeric_drift("blocks", item, merged)
                    data[idx] = merged
                    _write_json_file(path, data)
                    res = {"ok": True, "action": "updated", "file": _rel_path(path), "id": match_val}
                    if drift_warnings:
                        res["drift_warnings"] = drift_warnings
                    return res
            errors = _validate_catalog_entry("blocks", item_entry)
            if errors:
                return {"ok": False, "errors": errors, "error": "; ".join(errors)}
            if "id" not in item_entry or not isinstance(item_entry.get("id"), int):
                max_id = max((int(it["id"]) for it in data if isinstance(it, dict) and isinstance(it.get("id"), int)), default=0)
                item_entry["id"] = max_id + 1
            data.append(item_entry)
            _write_json_file(path, data)
            return {"ok": True, "action": "inserted", "file": _rel_path(path), "id": match_val}

    if key_field == "key":
        if not item_entry.get("key") and item_entry.get("id"):
            item_entry["key"] = item_entry.pop("id")
        else:
            item_entry.pop("id", None)

    entry_id = item_entry.get(key_field)
    if not entry_id:
        raise ValueError(f"Missing required field '{key_field}'")

    if isinstance(data, list):
        for idx, item in enumerate(data):
            if isinstance(item, dict) and item.get(key_field) == entry_id:
                merged = {**item, **item_entry}
                errors = _validate_catalog_entry(kind, merged)
                if errors:
                    return {"ok": False, "errors": errors, "error": "; ".join(errors)}
                if kind == "recipes":
                    cand = list(data)
                    cand[idx] = merged
                    arb_err = _detect_recipe_arbitrage(cand)
                    if arb_err:
                        return {"ok": False, "error": arb_err}
                drift_warnings = _compute_numeric_drift(kind, item, merged)
                data[idx] = merged
                _write_json_file(path, data)
                res = {"ok": True, "action": "updated", "file": _rel_path(path), "id": entry_id}
                if drift_warnings:
                    res["drift_warnings"] = drift_warnings
                return res
        errors = _validate_catalog_entry(kind, item_entry)
        if errors:
            return {"ok": False, "errors": errors, "error": "; ".join(errors)}
        if kind == "recipes":
            arb_err = _detect_recipe_arbitrage([*data, item_entry])
            if arb_err:
                return {"ok": False, "error": arb_err}
        data.append(item_entry)
        _write_json_file(path, data)
        return {"ok": True, "action": "inserted", "file": _rel_path(path), "id": entry_id}

    if isinstance(data, dict):
        action = "updated" if entry_id in data else "inserted"
        existing = data.get(entry_id, {})
        merged = {**existing, **item_entry} if isinstance(existing, dict) else item_entry
        errors = _validate_catalog_entry(kind, merged)
        if errors:
            return {"ok": False, "errors": errors, "error": "; ".join(errors)}
        drift_warnings = _compute_numeric_drift(kind, existing if isinstance(existing, dict) else None, merged)
        data[entry_id] = merged
        _write_json_file(path, data)
        res = {"ok": True, "action": action, "file": _rel_path(path), "id": entry_id}
        if drift_warnings:
            res["drift_warnings"] = drift_warnings
        return res

    raise ValueError(f"Unsupported JSON container in {filename}")


def _load_project_catalog_kind(kind: str) -> list[Any]:
    assert PROJECT_ROOT is not None
    project_meta = _read_json_file(PROJECT_ROOT / "project.json", {})
    extends_base = (
        project_meta.get("extends_base_pack", True) is not False
        if isinstance(project_meta, dict)
        else True
    )
    entries: list[Any] = []

    def _collect_from_root(root: Path) -> None:
        arr_file = root / f"{kind}.json"
        if arr_file.exists():
            loaded = _read_json_file(arr_file, [])
            if isinstance(loaded, list):
                entries.extend(loaded)
            elif isinstance(loaded, dict):
                entries.append(loaded)
        sub_dir = root / kind
        if sub_dir.is_dir():
            for p in sorted(sub_dir.glob("*.json"), key=lambda x: x.name):
                loaded = _read_json_file(p, None)
                if isinstance(loaded, list):
                    entries.extend(loaded)
                elif isinstance(loaded, dict):
                    entries.append(loaded)

    if extends_base:
        _collect_from_root(BASE_PACK)
    _collect_from_root(PROJECT_ROOT)

    deduped: dict[Any, Any] = {}
    unkeyed: list[Any] = []
    for item in entries:
        if isinstance(item, dict):
            dedup_key = item.get("key") or item.get("id")
            if dedup_key is not None and dedup_key != "":
                deduped[dedup_key] = item
                continue
        unkeyed.append(item)
    return [*deduped.values(), *unkeyed]


def _tool_eg_get_catalog(args: dict[str, Any]) -> dict[str, Any]:
    kind = args.get("kind", "all")
    if PROJECT_ROOT is not None:
        kinds = ("blocks", "items", "recipes", "entities", "biomes", "maps", "structures")
        if kind == "all":
            return {"ok": True, "catalog": {k: _load_project_catalog_kind(k) for k in kinds}}
        if kind in kinds:
            return {"ok": True, "kind": kind, "data": _load_project_catalog_kind(kind)}
        return {"ok": False, "error": f"Unknown catalog kind: {kind}"}

    data_dir = _active_data_dir()
    files = {
        "blocks": data_dir / "blocks.json",
        "items": data_dir / "items.json",
        "recipes": data_dir / "recipes.json",
        "entities": data_dir / "entities.json",
        "biomes": data_dir / "biomes.json",
    }
    if kind == "all":
        return {"ok": True, "catalog": {k: _read_json_file(p, []) for k, p in files.items()}}
    if kind in files:
        return {"ok": True, "kind": kind, "data": _read_json_file(files[kind], [])}
    return {"ok": False, "error": f"Unknown catalog kind: {kind}"}


def _tool_eg_upsert_named_file(subdir: str, args: dict[str, Any]) -> dict[str, Any]:
    entry_id = str(args.get("key") or args.get("id") or "").strip()
    if not entry_id:
        return {"ok": False, "error": "Missing required 'key' or 'id'"}
    if not re.fullmatch(r"[a-z0-9_]+", entry_id):
        return {"ok": False, "error": f"Invalid key {entry_id!r}: must match [a-z0-9_]+"}
    base_dir = (_active_data_dir() / subdir).resolve()
    target = (base_dir / f"{entry_id}.json").resolve()
    if target.parent != base_dir:
        return {"ok": False, "error": f"Invalid target path for key {entry_id!r}"}
    raw_payload = args.get("data", args)
    payload = dict(raw_payload) if isinstance(raw_payload, dict) else {"value": raw_payload}
    payload["key"] = entry_id
    payload.pop("id", None)
    action = "updated" if target.exists() else "inserted"
    _write_json_file(target, payload)
    return {"ok": True, "action": action, "file": _rel_path(target), "id": entry_id}


def _tool_eg_run_verify(args: dict[str, Any]) -> dict[str, Any]:
    full = bool(args.get("full", False))
    cmd = ["./scripts/verify.sh", "--full"] if full else [sys.executable, "scripts/verify.py", "--fast"]
    proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=300)
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "stdout": proc.stdout[-4000:],
        "stderr": proc.stderr[-2000:],
    }


def _run_create_art_bridge(subcommand: str, extra_args: list[str] | None = None) -> dict[str, Any]:
    if not CREATE_ART_BRIDGE.exists():
        return {"ok": False, "error": f"Missing {CREATE_ART_BRIDGE.relative_to(REPO_ROOT)}"}
    cmd = [sys.executable, str(CREATE_ART_BRIDGE), subcommand, *(extra_args or [])]
    if PROJECT_ROOT is not None:
        cmd.extend(["--project", str(PROJECT_ROOT)])
    proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=180)
    out = proc.stdout.strip()
    parsed: Any = None
    if out:
        try:
            parsed = json.loads(out)
        except json.JSONDecodeError:
            parsed = out
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "result": parsed,
        "stderr": proc.stderr.strip(),
    }


def _godot_tcp_request(op: str, args: dict[str, Any] | None = None) -> dict[str, Any] | None:
    req_obj: dict[str, Any] = {"op": op, "args": args or {}}
    token = os.environ.get("EG_GODOT_BRIDGE_TOKEN")
    if token:
        req_obj["token"] = token
    payload = json.dumps(req_obj) + "\n"
    try:
        with socket.create_connection((GODOT_BRIDGE_HOST, GODOT_BRIDGE_PORT), timeout=2.5) as sock:
            sock.sendall(payload.encode("utf-8"))
            buf = b""
            while b"\n" not in buf:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                buf += chunk
            line = buf.decode("utf-8", errors="replace").strip()
            if not line:
                return {"ok": False, "error": "empty_response_from_godot_bridge"}
            return json.loads(line)
    except (OSError, json.JSONDecodeError):
        return None


def _godot_headless_op(op: str, args: dict[str, Any] | None = None) -> dict[str, Any]:
    flatpak = shutil.which("flatpak")
    if not flatpak:
        return {"ok": False, "error": "godot_bridge_unreachable_and_flatpak_missing"}
    req_args = dict(args or {})
    scene_path = str(req_args.pop("scene_path", "res://scenes/OurWorld.tscn") or "res://scenes/OurWorld.tscn")
    req_payload = json.dumps({"op": op, "scene_path": scene_path, "args": req_args}, ensure_ascii=False)
    cmd = [
        flatpak,
        "run",
        f"--filesystem={REPO_ROOT}",
        f"--env=EG_MCP_HEADLESS_REQ={req_payload}",
        "org.godotengine.Godot",
        "--headless",
        "--path",
        str(REPO_ROOT / "godot"),
        "--script",
        "res://addons/eg_mcp_bridge/headless_ops.gd",
    ]
    proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=60)
    for line in reversed(proc.stdout.splitlines()):
        line = line.strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                return json.loads(line)
            except json.JSONDecodeError:
                pass
    return {
        "ok": False,
        "error": f"headless_{op}_failed",
        "returncode": proc.returncode,
        "stderr": proc.stderr[-1000:],
    }


def _godot_headless_reimport() -> dict[str, Any]:
    flatpak = shutil.which("flatpak")
    if not flatpak:
        return {"ok": False, "error": "godot_bridge_unreachable_and_flatpak_missing"}
    cmd = [
        flatpak,
        "run",
        f"--filesystem={REPO_ROOT}",
        "org.godotengine.Godot",
        "--headless",
        "--path",
        str(REPO_ROOT / "godot"),
        "--import",
        "--quit",
    ]
    proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=90)
    return {
        "ok": proc.returncode == 0,
        "mode": "headless",
        "status": "reimported_headless" if proc.returncode == 0 else "reimport_failed",
        "returncode": proc.returncode,
        "stderr": proc.stderr[-1000:] if proc.returncode != 0 else "",
    }


def _require_project_root() -> Path:
    if PROJECT_ROOT is None:
        raise ValueError("Project mode is not enabled; pass --project <path> or set EG_PROJECT_ROOT")
    return PROJECT_ROOT


def _voxel_schema_cli_cmd(subargs: list[str]) -> list[str] | None:
    prebuilt = REPO_ROOT / "rust" / "target" / "debug" / "voxel-schema-cli"
    if prebuilt.exists():
        return [str(prebuilt), *subargs]
    if shutil.which("cargo"):
        return [
            "cargo",
            "run",
            "-q",
            "--manifest-path",
            str(REPO_ROOT / "rust" / "Cargo.toml"),
            "-p",
            "voxel-schema",
            "--bin",
            "voxel-schema-cli",
            "--",
            *subargs,
        ]
    return None


def _tool_project_get_manifest() -> dict[str, Any]:
    root = _require_project_root()
    path = _resolve_in_project(root, "project.json")
    if not path.exists():
        return {"ok": False, "error": "Missing project.json"}
    return {"ok": True, "manifest": json.loads(path.read_text(encoding="utf-8"))}


def _tool_project_get_schemas() -> dict[str, Any]:
    cmd = _voxel_schema_cli_cmd(["export-schemas"])
    if cmd is None:
        return {"ok": False, "error": "voxel-schema-cli and cargo are not available in this environment"}
    proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        return {"ok": False, "returncode": proc.returncode, "stderr": proc.stderr.strip()}
    return {"ok": True, "schemas": json.loads(proc.stdout)}


def _python_fallback_validate_project(root: Path) -> dict[str, Any]:
    manifest_path = _resolve_in_project(root, "project.json")
    if not manifest_path.is_file():
        return {"ok": False, "validator": "python_fallback", "error": "Missing project.json", "stdout": "", "stderr": ""}
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return {"ok": False, "validator": "python_fallback", "error": f"Invalid project.json: {exc}", "stdout": "", "stderr": ""}
    if not isinstance(manifest, dict) or not str(manifest.get("id", "")).strip() or not str(manifest.get("name", "")).strip():
        return {"ok": False, "validator": "python_fallback", "error": "project.json must be an object with non-empty 'id' and 'name'", "stdout": "", "stderr": ""}

    proj_id = str(manifest["id"]).strip()
    counts: dict[str, int] = {}
    for subdir in ("blocks", "items", "containers", "graphs", "recipes", "entities", "biomes", "structures", "maps"):
        d = root / subdir
        if not d.is_dir():
            counts[subdir] = 0
            continue
        files = sorted(p for p in d.iterdir() if p.is_file() and p.suffix == ".json")
        counts[subdir] = len(files)
        for p in files:
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
            except json.JSONDecodeError as exc:
                return {"ok": False, "validator": "python_fallback", "error": f"Invalid JSON in {subdir}/{p.name}: {exc}", "stdout": "", "stderr": ""}
            if isinstance(data, dict) and subdir in ("blocks", "items", "entities", "biomes", "recipes"):
                val_errs = _validate_catalog_entry(subdir, data)
                if val_errs:
                    return {
                        "ok": False,
                        "validator": "python_fallback",
                        "error": f"Validation error in {subdir}/{p.name}: {'; '.join(val_errs)}",
                        "stdout": "",
                        "stderr": "",
                    }
            if subdir == "blocks" and isinstance(data, dict):
                for comp in data.get("components", []) if isinstance(data.get("components"), list) else []:
                    if not isinstance(comp, dict):
                        continue
                    ctype = comp.get("type")
                    if ctype == "container" and comp.get("layout_id"):
                        if not (root / "containers" / f"{comp['layout_id']}.json").is_file():
                            return {"ok": False, "validator": "python_fallback", "error": f"Missing container layout '{comp['layout_id']}' referenced by {p.name}", "stdout": "", "stderr": ""}
                    if ctype in ("interactable", "tickable"):
                        if comp.get("trigger_graph") and not (root / "graphs" / f"{comp['trigger_graph']}.json").is_file():
                            return {"ok": False, "validator": "python_fallback", "error": f"Missing trigger_graph '{comp['trigger_graph']}' referenced by {p.name}", "stdout": "", "stderr": ""}
                        if comp.get("script") and not (root / "scripts" / f"{comp['script']}.rhai").is_file():
                            return {"ok": False, "validator": "python_fallback", "error": f"Missing script '{comp['script']}' referenced by {p.name}", "stdout": "", "stderr": ""}

    return {
        "ok": True,
        "validator": "python_fallback",
        "stdout": f"OK: project '{proj_id}' (python_fallback: {counts['blocks']} blocks, {counts['containers']} containers, {counts['graphs']} graphs)",
        "stderr": "",
    }


def _tool_project_validate() -> dict[str, Any]:
    root = _require_project_root()
    cmd = _voxel_schema_cli_cmd(["validate", "--project", str(root), "--base-pack", str(BASE_PACK)])
    if cmd is None:
        return _python_fallback_validate_project(root)
    proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=180)
    return {
        "ok": proc.returncode == 0,
        "validator": "rust_cli",
        "returncode": proc.returncode,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }


def _tool_project_export(args: dict[str, Any]) -> dict[str, Any]:
    root = _require_project_root()
    out_dir = str(args.get("out_dir") or "").strip()
    if not out_dir or not os.path.isabs(out_dir):
        return {"ok": False, "error": "out_dir must be a non-empty absolute path"}
    mode = str(args.get("mode") or "game_data").strip()
    if mode not in ("game_data", "pck"):
        return {"ok": False, "error": "mode must be 'game_data' or 'pck'"}
    platform = str(args.get("platform") or "linux-x86_64").strip()
    smoke_test = bool(args.get("smoke_test", False))

    script_path = REPO_ROOT / "scripts" / "export_project.py"
    cmd = [
        sys.executable,
        str(script_path),
        "--project",
        str(root),
        "--out-dir",
        out_dir,
        "--mode",
        mode,
        "--platform",
        platform,
    ]
    if smoke_test:
        cmd.append("--smoke-test")
    proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=180)
    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "out_dir": out_dir,
        "mode": mode,
        "platform": platform,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }


_VISUAL_PROFILE_SCHEMA_KEYS: dict[str, set[str]] = {
    "": {"schema_version", "preset_name", "quality_tier", "lighting", "post_process", "terrain_material", "water", "ecology", "character_and_feel", "weather"},
    "lighting": {"sky_mode", "hdri_path", "sun_energy_day", "sun_energy_night", "shadow_softness", "ambient_sky_contribution", "day_tint", "dusk_tint", "night_tint"},
    "post_process": {"tonemap_mode", "exposure", "white_point", "contrast", "saturation", "brightness", "color_temperature", "bloom_enabled", "bloom_intensity", "bloom_threshold", "ssao_enabled", "ssao_radius", "ssao_intensity", "gi_mode", "volumetric_fog_enabled", "volumetric_fog_density", "distance_fog_density"},
    "terrain_material": {"pbr_enabled", "micro_normal_strength", "world_noise_strength", "foliage_wind_strength", "foliage_sss_strength", "material_overrides"},
    "water": {"wave_amplitude", "wave_speed", "caustics_strength", "foam_depth_fade", "fresnel_strength", "tint_shallow", "tint_deep", "roughness"},
    "ecology": {"foliage_instancing_enabled", "foliage_density", "foliage_draw_distance", "ambient_particles_enabled", "fireflies_night_only", "decals_enabled", "max_decals"},
    "character_and_feel": {"fresnel_rim_enabled", "fresnel_rim_strength", "fresnel_rim_color", "hit_stop_ms", "screen_shake_strength", "squash_stretch_strength", "secondary_motion_strength", "camera_damping", "dof_in_dialogue_enabled", "dof_blur_amount"},
    "weather": {"enabled", "default_weather", "auto_cycle_enabled", "clear_duration_sec", "rain_duration_sec", "thunder_chance", "clouds_enabled", "cloud_height", "cloud_coverage", "cloud_speed", "stars_enabled", "star_density", "moon_phases_enabled", "rain_intensity", "wet_ground_enabled", "wet_ground_gloss", "lightning_enabled"},
}

_VISUAL_PROFILE_RANGES: dict[tuple[str, str], tuple[float, float]] = {
    ("lighting", "sun_energy_day"): (0.0, 8.0),
    ("lighting", "sun_energy_night"): (0.0, 4.0),
    ("lighting", "shadow_softness"): (0.0, 6.0),
    ("lighting", "ambient_sky_contribution"): (0.0, 1.0),
    ("post_process", "exposure"): (0.2, 4.0),
    ("post_process", "contrast"): (0.5, 2.0),
    ("post_process", "saturation"): (0.0, 2.5),
    ("post_process", "brightness"): (0.2, 2.5),
    ("post_process", "color_temperature"): (-1.0, 1.0),
    ("post_process", "bloom_intensity"): (0.0, 3.0),
    ("post_process", "bloom_threshold"): (0.1, 4.0),
    ("post_process", "ssao_radius"): (0.1, 4.0),
    ("post_process", "ssao_intensity"): (0.0, 4.0),
    ("post_process", "volumetric_fog_density"): (0.0, 0.2),
    ("post_process", "distance_fog_density"): (0.0, 0.1),
    ("terrain_material", "micro_normal_strength"): (0.0, 2.0),
    ("terrain_material", "world_noise_strength"): (0.0, 0.35),
    ("terrain_material", "foliage_wind_strength"): (0.0, 0.35),
    ("terrain_material", "foliage_sss_strength"): (0.0, 1.5),
    ("water", "wave_amplitude"): (0.0, 0.3),
    ("water", "wave_speed"): (0.0, 5.0),
    ("water", "caustics_strength"): (0.0, 1.5),
    ("water", "foam_depth_fade"): (0.05, 3.0),
    ("water", "fresnel_strength"): (0.0, 1.5),
    ("water", "roughness"): (0.02, 1.0),
    ("ecology", "foliage_density"): (0.0, 1.0),
    ("ecology", "foliage_draw_distance"): (4.0, 96.0),
    ("ecology", "max_decals"): (0.0, 256.0),
    ("character_and_feel", "fresnel_rim_strength"): (0.0, 1.5),
    ("character_and_feel", "hit_stop_ms"): (0.0, 150.0),
    ("character_and_feel", "screen_shake_strength"): (0.0, 1.0),
    ("character_and_feel", "squash_stretch_strength"): (0.0, 2.0),
    ("character_and_feel", "secondary_motion_strength"): (0.0, 2.0),
    ("character_and_feel", "camera_damping"): (2.0, 40.0),
    ("character_and_feel", "dof_blur_amount"): (0.0, 0.5),
    ("weather", "clear_duration_sec"): (10.0, 86400.0),
    ("weather", "rain_duration_sec"): (10.0, 86400.0),
    ("weather", "thunder_chance"): (0.0, 1.0),
    ("weather", "cloud_height"): (24.0, 256.0),
    ("weather", "cloud_coverage"): (0.0, 1.0),
    ("weather", "cloud_speed"): (0.0, 5.0),
    ("weather", "star_density"): (0.0, 1.5),
    ("weather", "rain_intensity"): (0.0, 2.0),
    ("weather", "wet_ground_gloss"): (0.0, 1.0),
}


def _deep_merge_dict(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for k, v in patch.items():
        if isinstance(out.get(k), dict) and isinstance(v, dict):
            out[k] = _deep_merge_dict(out[k], v)
        else:
            out[k] = v
    return out


def _validate_visual_profile_dict(profile: dict[str, Any]) -> list[str]:
    errs: list[str] = []
    if not isinstance(profile, dict):
        return ["visual_profile must be a JSON object"]
    unknown_top = set(profile.keys()) - _VISUAL_PROFILE_SCHEMA_KEYS[""]
    if unknown_top:
        errs.append(f"Unknown top-level visual_profile keys: {sorted(unknown_top)}")
    qt = profile.get("quality_tier")
    if qt is not None and qt not in ("low", "medium", "high"):
        errs.append(f"Invalid quality_tier: {qt!r} (expected low|medium|high)")
    for sec_name, allowed in _VISUAL_PROFILE_SCHEMA_KEYS.items():
        if not sec_name or sec_name not in profile:
            continue
        sec_val = profile[sec_name]
        if not isinstance(sec_val, dict):
            errs.append(f"Section '{sec_name}' must be an object")
            continue
        unknown = set(sec_val.keys()) - allowed
        if unknown:
            errs.append(f"Unknown keys in '{sec_name}': {sorted(unknown)}")
        for key, val in sec_val.items():
            if val is None:
                continue
            bounds = _VISUAL_PROFILE_RANGES.get((sec_name, key))
            if bounds is not None:
                if not isinstance(val, (int, float)) or isinstance(val, bool):
                    errs.append(f"{sec_name}.{key} must be a number")
                elif float(val) < bounds[0] or float(val) > bounds[1]:
                    errs.append(f"{sec_name}.{key} ({val}) out of range [{bounds[0]}, {bounds[1]}]")
    pp = profile.get("post_process")
    if isinstance(pp, dict):
        tm = pp.get("tonemap_mode")
        if tm is not None and tm not in ("agx", "aces", "filmic", "linear"):
            errs.append(f"Invalid post_process.tonemap_mode: {tm!r}")
        gi = pp.get("gi_mode")
        if gi is not None and gi not in ("none", "ssil", "sdfgi"):
            errs.append(f"Invalid post_process.gi_mode: {gi!r}")
    lt = profile.get("lighting")
    if isinstance(lt, dict):
        sm = lt.get("sky_mode")
        if sm is not None and sm not in ("procedural", "hdri_panorama"):
            errs.append(f"Invalid lighting.sky_mode: {sm!r}")
    wt = profile.get("weather")
    if isinstance(wt, dict):
        dw = wt.get("default_weather")
        if dw is not None and dw not in ("clear", "rain", "thunder"):
            errs.append(f"Invalid weather.default_weather: {dw!r}")
    return errs


def _load_effective_visual_profile(project_root: Path | None = None) -> tuple[dict[str, Any], Path]:
    base_path = BASE_PACK / "visual_profile.json"
    base_doc = _read_json_file(base_path, {})
    if not isinstance(base_doc, dict):
        base_doc = {}
    if project_root is not None:
        target = _resolve_in_project(project_root, "visual_profile.json")
        ov_doc = _read_json_file(target, {})
        if isinstance(ov_doc, dict) and ov_doc:
            return _deep_merge_dict(base_doc, ov_doc), target
        return base_doc, target
    return base_doc, base_path


def _tool_get_visual_profile(*, require_project: bool = False) -> dict[str, Any]:
    root = _require_project_root() if require_project else PROJECT_ROOT
    profile, target = _load_effective_visual_profile(root)
    return {
        "ok": True,
        "file": _rel_path(target),
        "project_sandbox": root is not None,
        "visual_profile": profile,
    }


def _tool_upsert_visual_profile(args: dict[str, Any], *, require_project: bool = False) -> dict[str, Any]:
    root = _require_project_root() if require_project else PROJECT_ROOT
    patch = args.get("patch") if isinstance(args.get("patch"), dict) else args.get("data")
    if not isinstance(patch, dict):
        # Allow passing top-level visual_profile sections directly.
        patch = {k: v for k, v in args.items() if k not in ("replace",)}
    if not isinstance(patch, dict) or not patch:
        return {"ok": False, "error": "Missing non-empty 'patch' (or 'data') object"}
    replace_all = bool(args.get("replace", False))
    current, target = _load_effective_visual_profile(root)
    merged = dict(patch) if replace_all else _deep_merge_dict(current, patch)
    errors = _validate_visual_profile_dict(merged)
    if errors:
        return {"ok": False, "errors": errors, "error": "; ".join(errors)}
    _write_json_file(target, merged)
    return {
        "ok": True,
        "file": _rel_path(target),
        "project_sandbox": root is not None,
        "visual_profile": merged,
    }


def _tool_project_upsert_json(subdir: str, id_field: str, args: dict[str, Any]) -> dict[str, Any]:
    root = _require_project_root()
    entry_id = str(args.get(id_field) or "").strip()
    if not re.fullmatch(r"[a-z0-9_]+", entry_id):
        return {"ok": False, "error": f"Invalid {id_field} {entry_id!r}: must match ^[a-z0-9_]+$"}
    target = _resolve_in_project(root, f"{subdir}/{entry_id}.json")
    raw_payload = args.get("data", args)
    payload = dict(raw_payload) if isinstance(raw_payload, dict) else {"value": raw_payload}
    payload[id_field] = entry_id
    action = "updated" if target.exists() else "inserted"
    existing = _read_json_file(target, None) if target.exists() else None
    merged = {**existing, **payload} if isinstance(existing, dict) else payload
    if subdir in ("blocks", "items", "entities", "biomes", "recipes"):
        errors = _validate_catalog_entry(subdir, merged)
        if errors:
            return {"ok": False, "errors": errors, "error": "; ".join(errors)}
    baseline = existing if isinstance(existing, dict) else _find_base_entry(subdir, entry_id)
    drift_warnings = _compute_numeric_drift(subdir, baseline, merged)
    auto_snap_id: str | None = None
    if drift_warnings and baseline is not None:
        snap_res = _tool_project_create_snapshot({"label": f"auto-before-{subdir}-{entry_id}-drift"})
        if snap_res.get("ok"):
            auto_snap_id = snap_res["snapshot"]["id"]
    _write_json_file(target, merged)
    res: dict[str, Any] = {"ok": True, "action": action, "file": f"{subdir}/{entry_id}.json", id_field: entry_id}
    if drift_warnings:
        res["drift_warnings"] = drift_warnings
    if auto_snap_id:
        res["auto_snapshot"] = auto_snap_id
    return res


def _tool_project_write_rhai_script(args: dict[str, Any]) -> dict[str, Any]:
    root = _require_project_root()
    name = str(args.get("name") or "").strip()
    if not re.fullmatch(r"[a-z0-9_]+", name):
        return {"ok": False, "error": f"Invalid name {name!r}: must match ^[a-z0-9_]+$"}
    content = args.get("content")
    if not isinstance(content, str):
        return {"ok": False, "error": "Missing required string 'content'"}
    target = _resolve_in_project(root, f"scripts/{name}.rhai")
    action = "updated" if target.exists() else "inserted"
    _write_text_file(target, content)
    return {"ok": True, "action": action, "file": f"scripts/{name}.rhai", "name": name}


def _snapshots_dir(root: Path) -> Path:
    return _resolve_in_project(root, ".studio/snapshots")


def _tool_project_list_snapshots() -> dict[str, Any]:
    root = _require_project_root()
    snap_root = _snapshots_dir(root)
    if not snap_root.exists():
        return {"ok": True, "snapshots": []}
    snapshots: list[dict[str, Any]] = []
    for meta_path in sorted(snap_root.glob("*/meta.json")):
        try:
            snapshots.append(json.loads(meta_path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError):
            continue
    return {"ok": True, "snapshots": snapshots}


def _tool_project_create_snapshot(args: dict[str, Any]) -> dict[str, Any]:
    root = _require_project_root()
    snap_id = str(args.get("id") or "").strip()
    if not snap_id:
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        snap_id = f"{ts}_{uuid.uuid4().hex[:8]}"
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", snap_id):
        return {"ok": False, "error": f"Invalid snapshot id {snap_id!r}"}
    snap_dir = _resolve_in_project(root, f".studio/snapshots/{snap_id}")
    files_dir = snap_dir / "files"
    files_dir.mkdir(parents=True, exist_ok=True)
    for item in root.iterdir():
        if item.name == ".studio":
            continue
        dest = files_dir / item.name
        if item.is_dir():
            shutil.copytree(item, dest, dirs_exist_ok=True)
        else:
            shutil.copy2(item, dest)
    meta = {
        "id": snap_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "label": str(args.get("label") or ""),
    }
    _write_json_file(snap_dir / "meta.json", meta)
    return {"ok": True, "snapshot": meta}


def _tool_project_restore_snapshot(args: dict[str, Any]) -> dict[str, Any]:
    root = _require_project_root()
    snap_id = str(args.get("id") or "").strip()
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", snap_id):
        return {"ok": False, "error": f"Invalid snapshot id {snap_id!r}"}
    snap_dir = _resolve_in_project(root, f".studio/snapshots/{snap_id}")
    meta_path = snap_dir / "meta.json"
    files_dir = snap_dir / "files"
    if not meta_path.exists() or not files_dir.exists():
        return {"ok": False, "error": f"Snapshot not found: {snap_id}"}
    for item in list(root.iterdir()):
        if item.name == ".studio":
            continue
        if item.is_dir():
            shutil.rmtree(item)
        else:
            item.unlink()
    for item in files_dir.iterdir():
        dest = root / item.name
        if item.is_dir():
            shutil.copytree(item, dest, dirs_exist_ok=True)
        else:
            shutil.copy2(item, dest)
    return {"ok": True, "restored": snap_id}


PROJECT_TOOL_SPECS: list[dict[str, Any]] = [
    {"name": "project_get_manifest", "description": "Read <project>/project.json manifest.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "workspace_list_cards", "description": "List editable workspace cards under <project>/workspace/.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "workspace_get_card", "description": "Read an editable workspace card and its ETag.", "inputSchema": {"type": "object", "properties": {"card_id": {"type": "string"}, "step_path": {"type": "string"}}, "required": ["card_id", "step_path"]}},
    {"name": "workspace_upsert_card", "description": "Atomically upsert an editable workspace card with optional expected_etag optimistic lock.", "inputSchema": {"type": "object", "properties": {"card_id": {"type": "string"}, "step_path": {"type": "string"}, "card_data": {"type": "object"}, "expected_etag": {"type": "string"}}, "required": ["card_id", "step_path", "card_data"]}},
    {"name": "workspace_verify_delivery", "description": "Verify a SHA-256 delivery.manifest.json inside the sandboxed project.", "inputSchema": {"type": "object", "properties": {"manifest_path": {"type": "string"}}, "required": ["manifest_path"]}},
    {"name": "workspace_get_context", "description": "Read a workspace context markdown file (brief.md, goals.md, style.md, preferences.md).", "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "workspace_put_context", "description": "Write a workspace context markdown file (brief.md, goals.md, style.md, preferences.md).", "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}, "content": {"type": "string"}}, "required": ["name", "content"]}},
    {"name": "workspace_list_chipsets", "description": "List available Voxel Genre Chipsets metadata.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "workspace_get_chipset", "description": "Load one Voxel Genre Chipset sheet on demand.", "inputSchema": {"type": "object", "properties": {"chipset_id": {"type": "string"}}, "required": ["chipset_id"]}},
    {"name": "project_scan_gaps", "description": "Scan the sandboxed project for brief, checklist, gameplay-loop, asset, and delivery gaps.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "project_get_schemas", "description": "Export JSON schemas from voxel-schema-cli.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "project_validate", "description": "Validate the sandboxed project with voxel-schema-cli.", "inputSchema": {"type": "object", "properties": {}}},
    {
        "name": "project_export",
        "description": "Export the sandboxed project via scripts/export_project.py.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "out_dir": {"type": "string", "description": "Absolute output directory path."},
                "mode": {"type": "string", "enum": ["game_data", "pck"]},
                "platform": {"type": "string"},
                "smoke_test": {"type": "boolean"},
            },
            "required": ["out_dir"],
        },
    },
    {"name": "project_upsert_block", "description": "Atomically write <project>/blocks/<key>.json.", "inputSchema": {"type": "object", "properties": {"key": {"type": "string"}, "data": {"type": "object"}}, "required": ["key"]}},
    {"name": "project_get_visual_profile", "description": "Read the effective merged visual_profile.json (base pack + <project>/visual_profile.json).", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "project_upsert_visual_profile", "description": "Validate and merge visual/lighting/shader/game-feel overrides into <project>/visual_profile.json.", "inputSchema": {"type": "object", "properties": {"patch": {"type": "object"}, "replace": {"type": "boolean", "default": False}}, "required": ["patch"]}},
    {"name": "project_upsert_container", "description": "Atomically write <project>/containers/<id>.json.", "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}, "data": {"type": "object"}}, "required": ["id"]}},
    {"name": "project_upsert_trigger_graph", "description": "Atomically write <project>/graphs/<key>.json.", "inputSchema": {"type": "object", "properties": {"key": {"type": "string"}, "data": {"type": "object"}}, "required": ["key"]}},
    {"name": "project_write_rhai_script", "description": "Atomically write <project>/scripts/<name>.rhai.", "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}, "content": {"type": "string"}}, "required": ["name", "content"]}},
    {"name": "project_list_snapshots", "description": "List snapshots in <project>/.studio/snapshots/.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "project_create_snapshot", "description": "Create a snapshot in <project>/.studio/snapshots/<id>/.", "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}, "label": {"type": "string"}}}},
    {"name": "project_restore_snapshot", "description": "Restore a snapshot from <project>/.studio/snapshots/<id>/.", "inputSchema": {"type": "object", "properties": {"id": {"type": "string"}}, "required": ["id"]}},
    {"name": "godot_reload_project", "description": "Send reload_project to Godot EditorPlugin TCP bridge (:18085).", "inputSchema": {"type": "object", "properties": {}}},
]


def _godot_call(op: str, args: dict[str, Any] | None = None, *, headless_fallback: bool = True) -> dict[str, Any]:
    resp = _godot_tcp_request(op, args)
    if resp is not None:
        return resp
    if headless_fallback:
        if op == "status":
            return {
                "ok": True,
                "mode": "headless_fallback",
                "bridge_connected": False,
                "headless_available": shutil.which("flatpak") is not None,
                "capabilities": ["scene_tree", "add_node", "update_node", "delete_node", "save_scene", "reimport", "errors"],
            }
        if op == "reimport":
            return _godot_headless_reimport()
        if op in {"scene_tree", "add_node", "update_node", "delete_node", "save_scene", "errors"}:
            return _godot_headless_op(op, args)
        if op == "screenshot":
            return {
                "ok": False,
                "error": "3D viewport screenshot requires Godot Editor bridge (:18085); scene editing, reimport, and verification work headlessly.",
            }
    return {"ok": False, "error": f"Godot EditorPlugin bridge not reachable on {GODOT_BRIDGE_HOST}:{GODOT_BRIDGE_PORT}"}


TOOL_SPECS: list[dict[str, Any]] = [
    {"name": "eg_get_catalog", "description": "Read game data catalogs (blocks, items, recipes, entities, biomes, or all).", "inputSchema": {"type": "object", "properties": {"kind": {"type": "string", "default": "all"}}}},
    {"name": "eg_upsert_block", "description": "Insert or update a block definition in data/blocks.json.", "inputSchema": {"type": "object", "properties": {"key": {"type": "string"}}, "required": ["key"]}},
    {"name": "eg_upsert_item", "description": "Insert or update an item definition in data/items.json.", "inputSchema": {"type": "object", "properties": {"key": {"type": "string"}}, "required": ["key"]}},
    {"name": "eg_upsert_recipe", "description": "Insert or update a recipe definition in data/recipes.json.", "inputSchema": {"type": "object", "properties": {"key": {"type": "string"}}, "required": ["key"]}},
    {"name": "eg_upsert_entity", "description": "Insert or update an entity definition in data/entities.json.", "inputSchema": {"type": "object", "properties": {"key": {"type": "string"}}, "required": ["key"]}},
    {"name": "eg_upsert_biome", "description": "Insert or update a biome definition in data/biomes.json.", "inputSchema": {"type": "object", "properties": {"key": {"type": "string"}}, "required": ["key"]}},
    {"name": "eg_upsert_map", "description": "Insert or update a map definition in data/maps/<key>.json.", "inputSchema": {"type": "object", "properties": {"key": {"type": "string"}, "data": {"type": "object"}}, "required": ["key"]}},
    {"name": "eg_upsert_structure", "description": "Insert or update a structure definition in data/structures/<key>.json.", "inputSchema": {"type": "object", "properties": {"key": {"type": "string"}, "data": {"type": "object"}}, "required": ["key"]}},
    {"name": "eg_get_visual_profile", "description": "Read effective visual_profile.json (lighting, post-processing, PBR terrain, water, ecology, game feel).", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "eg_upsert_visual_profile", "description": "Validate and patch visual_profile.json (data/visual_profile.json or active project overlay) using standard graphics/feel terms.", "inputSchema": {"type": "object", "properties": {"patch": {"type": "object"}, "replace": {"type": "boolean", "default": False}}, "required": ["patch"]}},
    {"name": "eg_run_verify", "description": "Run project verification (scripts/verify.py --fast or scripts/verify.sh --full).", "inputSchema": {"type": "object", "properties": {"full": {"type": "boolean", "default": False}}}},
    {"name": "art_scan_gaps", "description": "Scan assets/manifest.json for missing or outdated art assets via create_art_bridge.py.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "art_enqueue_create_art", "description": "Enqueue missing art jobs to CreateArt via create_art_bridge.py.", "inputSchema": {"type": "object", "properties": {"asset_id": {"type": "string"}}}},
    {"name": "art_sync_create_art", "description": "Sync completed CreateArt outputs into repo assets via create_art_bridge.py.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "art_generate_via_gateway", "description": "Generate an art asset directly via CreateArt gateway in create_art_bridge.py.", "inputSchema": {"type": "object", "properties": {"asset_id": {"type": "string"}, "prompt": {"type": "string"}}}},
    {"name": "art_media_doctor", "description": "Check 4-tier media router availability (CreateArt, Gemini API, OpenAI API, Codex/Agy CLI, procedural) without spending quota.", "inputSchema": {"type": "object", "properties": {"create_art_url": {"type": "string"}}}},
    {"name": "art_generate_routed", "description": "Generate an art asset via adaptive 4-tier media router in create_art_bridge.py (dry-run by default unless execute=true or route=procedural).", "inputSchema": {"type": "object", "properties": {"asset_id": {"type": "string"}, "route": {"type": "string", "default": "auto"}, "execute": {"type": "boolean", "default": False}, "prompt": {"type": "string"}, "max_colors": {"type": "integer"}}, "required": ["asset_id"]}},
    {"name": "art_list_style_chipsets", "description": "List built-in Art Style Chipsets for Layer 1 Style Bible.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "art_get_style_chipset", "description": "Load one Art Style Chipset markdown sheet on demand.", "inputSchema": {"type": "object", "properties": {"chipset_id": {"type": "string"}}, "required": ["chipset_id"]}},
    {"name": "art_apply_style_chipset", "description": "Write workspace/context/style.md from a style chipset and optional overrides.", "inputSchema": {"type": "object", "properties": {"chipset_id": {"type": "string"}, "overrides": {"type": "object"}}, "required": ["chipset_id"]}},
    {"name": "art_get_prompt_spec", "description": "Read active Style Bible, structured art_spec, and compiled prompt for an asset.", "inputSchema": {"type": "object", "properties": {"asset_id": {"type": "string"}, "kind": {"type": "string", "default": "entity_concept"}, "view_mode": {"type": "string"}}}},
    {"name": "art_upsert_prompt_spec", "description": "Atomically save structured art_spec to workspace/context/art_specs.json and recompile prompt.", "inputSchema": {"type": "object", "properties": {"asset_id": {"type": "string"}, "spec": {"type": "object"}, "sync_entity": {"type": "boolean", "default": False}}, "required": ["asset_id", "spec"]}},
    {"name": "art_compile_prompt", "description": "Dry-run compile a pipeline-aware art prompt without modifying disk.", "inputSchema": {"type": "object", "properties": {"asset_id": {"type": "string"}, "kind": {"type": "string", "default": "entity_concept"}, "view_mode": {"type": "string"}, "spec": {"type": "object"}}, "required": ["asset_id"]}},
    {"name": "entity_get_3d_status", "description": "Get 3D character studio status (Blender availability, 3D providers, and entity models/concepts).", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "entity_generate_3d_voxel", "description": "Generate or recompile a 3D .glb model for an entity via Blender 5.3 / entity_3d_pipeline.py supporting all 4 Style Bible chipsets (sunlit-cedar-voxel, crisp-minecraft-voxel, cozy-storybook-lowpoly, dark-dungeon-voxel).", "inputSchema": {"type": "object", "properties": {"entity_key": {"type": "string"}, "style": {"type": "string"}, "style_chipset": {"type": "string", "enum": ["sunlit-cedar-voxel", "crisp-minecraft-voxel", "cozy-storybook-lowpoly", "dark-dungeon-voxel"]}, "prompt": {"type": "string"}, "blueprint_path": {"type": "string"}, "recompile_existing": {"type": "boolean", "default": False}, "activate": {"type": "boolean", "default": True}, "no_inspect": {"type": "boolean", "default": False}, "include_image": {"type": "boolean", "default": False}}, "required": ["entity_key"]}},
    {"name": "entity_inspect_3d_model", "description": "Run deterministic structural defect audit and 4-view orthographic contact-sheet render on a 3D .glb model.", "inputSchema": {"type": "object", "properties": {"entity_key": {"type": "string"}, "glb_path": {"type": "string"}, "blueprint_path": {"type": "string"}, "max_tris": {"type": "integer", "default": 3000}, "no_symmetry": {"type": "boolean", "default": False}, "include_image": {"type": "boolean", "default": True}}}},
    {"name": "entity_upsert_blueprint_and_build", "description": "Atomically write an entity 3D blueprint JSON (supporting voxel boxes, pixel textures/UVs, plus Blender low-poly primitives: shape=box|cylinder|cone|sphere|capsule|wedge, bevel, bevel_segments, top_scale, rotation_deg, segments, metallic, smooth, default_bevel, style_chipset), build .glb via Blender 5.3, and return defect audit + 4-view contact sheet.", "inputSchema": {"type": "object", "properties": {"entity_key": {"type": "string"}, "blueprint": {"type": "object"}, "style": {"type": "string"}, "activate": {"type": "boolean", "default": True}, "use_blender": {"type": "boolean", "default": True}, "max_tris": {"type": "integer", "default": 3000}, "include_image": {"type": "boolean", "default": True}}, "required": ["entity_key", "blueprint"]}},
    {"name": "entity_project_voxel_skin", "description": "Project a 32 px/m orthographic painted skin sheet onto a voxel entity's UV atlas and build its .glb.", "inputSchema": {"type": "object", "properties": {"entity_key": {"type": "string"}, "texels_per_meter": {"type": "integer", "default": 32}, "route": {"type": "string", "default": "auto"}, "painted_sheet_path": {"type": "string"}, "prompt": {"type": "string"}, "style_brief": {"type": "string"}, "execute": {"type": "boolean", "default": False}, "activate": {"type": "boolean", "default": False}, "use_blender": {"type": "boolean", "default": True}, "include_image": {"type": "boolean", "default": True}}, "required": ["entity_key"]}},
    {"name": "entity_assemble_parts", "description": "Assemble multiple external 3D part files (.glb/.obj/.fbx) with named socket transforms ({name, path, offset, rotation_deg, scale, parent}), optional AO+Normal PBR map baking, grounding/height/poly normalization, and 4-view QA inspection.", "inputSchema": {"type": "object", "properties": {"entity_key": {"type": "string"}, "prop_slug": {"type": "string"}, "model_slug": {"type": "string"}, "parts": {"type": "array", "items": {"type": "object", "properties": {"name": {"type": "string"}, "path": {"type": "string"}, "offset": {"type": "array", "items": {"type": "number"}}, "rotation_deg": {"type": "array", "items": {"type": "number"}}, "scale": {"type": "array", "items": {"type": "number"}}, "parent": {"type": "string"}}, "required": ["name", "path"]}}, "target_height": {"type": "number"}, "target_tris": {"type": "integer", "default": 3000}, "yaw_deg": {"type": "number", "default": 0.0}, "voxel_size": {"type": "number", "default": 0.0}, "bake_pbr": {"type": "boolean", "default": False}, "bake_size": {"type": "integer", "default": 256}, "grounded": {"type": "boolean", "default": True}, "activate": {"type": "boolean", "default": False}, "use_blender": {"type": "boolean", "default": True}, "inspect": {"type": "boolean", "default": True}, "include_image": {"type": "boolean", "default": True}}, "required": ["parts"]}},
    {"name": "entity_list_animations", "description": "List built-in and custom keyframe animation clips, available 3D model parts, and coordinate conventions for an entity.", "inputSchema": {"type": "object", "properties": {"entity_key": {"type": "string"}}, "required": ["entity_key"]}},
    {"name": "entity_upsert_animation", "description": "Validate and save a declarative keyframe animation clip (e.g. jump, wave, mine, sit, attack) into assets/models/entities/<slug>.animations.json and bake it into <slug>.glb for Web 3D preview and Godot AnimationPlayer. Coordinates: +Y up, +Z front, +X character-left; rotation_deg [rx,ry,rz] (negative rx swings hanging limbs forward/up; ArmL +rz / ArmR -rz flares outward).", "inputSchema": {"type": "object", "properties": {"entity_key": {"type": "string"}, "clip_id": {"type": "string", "description": "Lowercase snake_case clip id, e.g. jump, wave, mine, sit, celebrate"}, "clip": {"type": "object", "description": "Clip object: {label, category (locomotion|combat|emote|interact|custom), duration (0.08..12), loop (bool), tracks: {PartName: [{t, position?, rotation_deg?, scale?, easing?}]}}"}, "bake": {"type": "boolean", "default": True}}, "required": ["entity_key", "clip_id", "clip"]}},
    {"name": "entity_delete_animation", "description": "Delete a custom animation clip from assets/models/entities/<slug>.animations.json (or revert a builtin override) and re-bake <slug>.glb.", "inputSchema": {"type": "object", "properties": {"entity_key": {"type": "string"}, "clip_id": {"type": "string"}}, "required": ["entity_key", "clip_id"]}},
    {"name": "cc0_search_assets", "description": "Search CC0 3D models, textures, and Poly Haven HDRI skies across Poly Haven, ambientCG, Kenney, rigged_catalog, and local CC0 catalogs.", "inputSchema": {"type": "object", "properties": {"query": {"type": "string"}, "kind": {"type": "string", "enum": ["model", "texture", "hdri", "all"], "default": "model"}, "source": {"type": "string", "enum": ["all", "polyhaven", "ambientcg", "kenney", "rigged_catalog", "local_catalog"], "default": "all"}, "asset_type": {"type": "string"}, "rigged_only": {"type": "boolean", "default": False}, "limit": {"type": "integer", "default": 10}}, "required": ["query"]}},
    {"name": "cc0_import_asset", "description": "Download a CC0 asset, normalize & inspect it (3D), resize to power-of-two (texture), or save equirectangular sky panorama (hdri with visual_profile_patch), update manifest.json, and record CC0 attribution.", "inputSchema": {"type": "object", "properties": {"source": {"type": "string", "enum": ["polyhaven", "ambientcg", "kenney", "rigged_catalog", "quaternius", "local_catalog"]}, "asset_id": {"type": "string"}, "kind": {"type": "string", "enum": ["model", "texture", "hdri"], "default": "model"}, "entity_key": {"type": "string"}, "prop_slug": {"type": "string"}, "texture_slug": {"type": "string"}, "hdri_slug": {"type": "string"}, "hdri_resolution": {"type": "string", "enum": ["1k", "2k", "4k"], "default": "1k"}, "target_height": {"type": "number", "default": 1.6}, "target_tris": {"type": "integer", "default": 2000}, "yaw_deg": {"type": "number", "default": 0.0}, "voxel_size": {"type": "number", "default": 0.0}, "preserve_rig": {"type": "string", "enum": ["auto", "always", "never"], "default": "auto"}, "texture_size": {"type": "integer", "default": 16}, "activate": {"type": "boolean", "default": False}, "include_image": {"type": "boolean", "default": True}}, "required": ["source", "asset_id"]}},
    {"name": "audio_get_status", "description": "Get local Mirli (Soundbox) + Stable Audio 3.0 audio pipeline status.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "audio_scan_gaps", "description": "Scan assets/manifest.json for missing or present audio cues via audio_bridge.py.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "audio_generate_sfx", "description": "Generate an audio cue via Mirli/Stable Audio 3.0, hybrid, or procedural synthesizer and register it in assets/manifest.json.", "inputSchema": {"type": "object", "properties": {"asset_id": {"type": "string"}, "prompt": {"type": "string"}, "category": {"type": "string", "enum": ["sfx", "ui", "ambient", "bgm"]}, "duration": {"type": "number"}, "loop": {"type": "boolean"}, "provider": {"type": "string", "enum": ["auto", "mirli", "hybrid", "procedural"], "default": "auto"}, "fallback_procedural": {"type": "boolean", "default": False}, "model": {"type": "string"}, "format": {"type": "string", "enum": ["ogg", "wav"], "default": "ogg"}}, "required": ["asset_id"]}},
    {"name": "audio_generate_bgm", "description": "Generate a loopable background music (BGM) track (e.g. bgm_day_grove, bgm_night_camp, bgm_combat_tension) and register it in assets/manifest.json.", "inputSchema": {"type": "object", "properties": {"asset_id": {"type": "string"}, "prompt": {"type": "string"}, "duration": {"type": "number", "default": 24.0}, "provider": {"type": "string", "enum": ["auto", "mirli", "procedural"], "default": "auto"}, "fallback_procedural": {"type": "boolean", "default": True}, "model": {"type": "string"}, "format": {"type": "string", "enum": ["ogg", "wav"], "default": "ogg"}}, "required": ["asset_id"]}},
    {"name": "godot_get_status", "description": "Get Godot EditorPlugin bridge status (with headless fallback).", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "godot_get_scene_tree", "description": "Get current Godot scene tree (with headless Flatpak fallback).", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "godot_get_runtime_errors", "description": "Get recorded Godot EditorPlugin runtime errors.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "godot_add_node", "description": "Add a node to the currently edited Godot scene.", "inputSchema": {"type": "object", "properties": {"parent_path": {"type": "string"}, "node_type": {"type": "string"}, "node_name": {"type": "string"}}, "required": ["node_type", "node_name"]}},
    {"name": "godot_update_node_properties", "description": "Update properties on a node in the currently edited Godot scene.", "inputSchema": {"type": "object", "properties": {"node_path": {"type": "string"}, "properties": {"type": "object"}}, "required": ["node_path", "properties"]}},
    {"name": "godot_delete_node", "description": "Delete a node from the currently edited Godot scene.", "inputSchema": {"type": "object", "properties": {"node_path": {"type": "string"}}, "required": ["node_path"]}},
    {"name": "godot_save_scene", "description": "Save the currently edited Godot scene.", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "godot_reimport_assets", "description": "Trigger Godot EditorFileSystem reimport or scan.", "inputSchema": {"type": "object", "properties": {"paths": {"type": "array", "items": {"type": "string"}}}}},
    {"name": "godot_capture_screenshot", "description": "Capture a 3D viewport screenshot into outputs/godot-captures/.", "inputSchema": {"type": "object", "properties": {"filename": {"type": "string", "default": "editor_capture.png"}}}},
]


def dispatch_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
    if PROJECT_ROOT is not None and name in ENGINE_ONLY_MCP_TOOLS:
        return {
            "ok": False,
            "error": (
                f"Tool '{name}' is disabled in project sandbox mode; "
                "use project_validate / godot_reload_project instead."
            ),
        }
    if name == "eg_get_catalog":
        return _tool_eg_get_catalog(args)
    if name == "eg_upsert_block":
        return _upsert_catalog_entry("blocks.json", args)
    if name == "eg_upsert_item":
        return _upsert_catalog_entry("items.json", args)
    if name == "eg_upsert_recipe":
        return _upsert_catalog_entry("recipes.json", args)
    if name == "eg_upsert_entity":
        return _upsert_catalog_entry("entities.json", args)
    if name == "eg_upsert_biome":
        return _upsert_catalog_entry("biomes.json", args)
    if name == "eg_upsert_map":
        return _tool_eg_upsert_named_file("maps", args)
    if name == "eg_upsert_structure":
        return _tool_eg_upsert_named_file("structures", args)
    if name == "eg_get_visual_profile":
        return _tool_get_visual_profile(require_project=False)
    if name == "eg_upsert_visual_profile":
        return _tool_upsert_visual_profile(args, require_project=False)
    if name == "eg_run_verify":
        return _tool_eg_run_verify(args)

    if name == "art_scan_gaps":
        return _run_create_art_bridge("scan")
    if name == "art_enqueue_create_art":
        extra: list[str] = []
        raw_ids = args.get("asset_ids") or args.get("asset_id")
        if isinstance(raw_ids, list):
            joined = ",".join(str(x).strip() for x in raw_ids if str(x).strip())
            if joined:
                extra.extend(["--asset-ids", joined])
        elif isinstance(raw_ids, str) and raw_ids.strip():
            extra.extend(["--asset-ids", raw_ids.strip()])
        if args.get("include_placeholders"):
            extra.append("--include-placeholders")
        if args.get("job_name"):
            extra.extend(["--job-name", str(args["job_name"])])
        return _run_create_art_bridge("enqueue", extra)
    if name == "art_sync_create_art":
        extra = []
        if args.get("job_id"):
            extra.extend(["--job-id", str(args["job_id"])])
        if args.get("allow_unapproved"):
            extra.append("--allow-unapproved")
        return _run_create_art_bridge("sync", extra)
    if name == "art_generate_via_gateway":
        extra = []
        if args.get("asset_id"):
            extra.extend(["--asset-id", str(args["asset_id"])])
        if args.get("prompt"):
            extra.extend(["--prompt", str(args["prompt"])])
        if args.get("model"):
            extra.extend(["--model", str(args["model"])])
        return _run_create_art_bridge("generate", extra)
    if name == "art_media_doctor":
        if not MEDIA_ROUTER.exists():
            return {"ok": False, "error": f"Missing {MEDIA_ROUTER.relative_to(REPO_ROOT)}"}
        root_arg = PROJECT_ROOT if PROJECT_ROOT is not None else REPO_ROOT
        cmd = [sys.executable, str(MEDIA_ROUTER), "--root", str(root_arg), "doctor"]
        if args.get("create_art_url"):
            cmd.extend(["--create-art-url", str(args["create_art_url"])])
        env = dict(os.environ)
        env["PYTHONPATH"] = f"{REPO_ROOT}{os.pathsep}{env['PYTHONPATH']}" if env.get("PYTHONPATH") else str(REPO_ROOT)
        proc = subprocess.run(cmd, cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=20)
        out = proc.stdout.strip()
        try:
            parsed = json.loads(out) if out else {}
        except json.JSONDecodeError:
            parsed = {"raw": out}
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "result": parsed,
            "stderr": proc.stderr.strip(),
        }
    if name == "art_generate_routed":
        route_val = str(args.get("route") or "auto")
        if "execute" in args:
            execute_val = bool(args["execute"])
        else:
            execute_val = route_val == "procedural"
        extra = ["--asset-id", str(args["asset_id"]), "--route", route_val]
        extra.append("--execute" if execute_val else "--dry-run")
        if args.get("prompt"):
            extra.extend(["--prompt", str(args["prompt"])])
        if args.get("max_colors") is not None:
            extra.extend(["--max-colors", str(int(args["max_colors"]))])
        return _run_create_art_bridge("generate", extra)
    if name == "entity_get_3d_status":
        cmd = [sys.executable, str(REPO_ROOT / "tools" / "assets" / "entity_3d_pipeline.py"), "status", "--root", str(REPO_ROOT)]
        if PROJECT_ROOT is not None:
            cmd.extend(["--project", str(PROJECT_ROOT)])
        env = dict(os.environ)
        env["PYTHONPATH"] = f"{REPO_ROOT}{os.pathsep}{env['PYTHONPATH']}" if env.get("PYTHONPATH") else str(REPO_ROOT)
        proc = subprocess.run(cmd, cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=20)
        return json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {"ok": False, "error": proc.stderr}
    if name == "entity_generate_3d_voxel":
        active_root = _active_data_dir()
        cmd = [sys.executable, str(REPO_ROOT / "tools" / "assets" / "entity_3d_pipeline.py"), "generate-voxel", "--root", str(REPO_ROOT), "--entity-key", str(args["entity_key"])]
        if PROJECT_ROOT is not None:
            cmd.extend(["--project", str(PROJECT_ROOT)])
        if args.get("style"):
            cmd.extend(["--style", str(args["style"])])
        if args.get("style_chipset"):
            cmd.extend(["--style-chipset", str(args["style_chipset"])])
        if args.get("prompt"):
            cmd.extend(["--prompt", str(args["prompt"])])
        if args.get("blueprint_path"):
            bp_resolved = _resolve_in_project(active_root, str(args["blueprint_path"]))
            cmd.extend(["--blueprint-json", str(bp_resolved)])
        if args.get("recompile_existing"):
            cmd.append("--recompile-existing")
        if args.get("activate", True):
            cmd.append("--activate")
        if args.get("no_inspect"):
            cmd.append("--no-inspect")
        proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=90)
        res = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {"ok": False, "error": proc.stderr}
        if args.get("include_image") and res.get("sheet_path"):
            res["_mcp_image_path"] = res["sheet_path"]
        return res
    if name == "entity_project_voxel_skin":
        active_root = _active_data_dir()
        cmd = [
            sys.executable,
            str(REPO_ROOT / "tools" / "assets" / "entity_3d_pipeline.py"),
            "project-skin",
            "--root",
            str(REPO_ROOT),
            "--entity-key",
            str(args["entity_key"]),
            "--texels-per-meter",
            str(int(args.get("texels_per_meter", 32))),
            "--route",
            str(args.get("route", "auto")),
        ]
        if PROJECT_ROOT is not None:
            cmd.extend(["--project", str(PROJECT_ROOT)])
        if args.get("painted_sheet_path"):
            painted_resolved = _resolve_in_project(active_root, str(args["painted_sheet_path"]))
            cmd.extend(["--painted-sheet", str(painted_resolved)])
        if args.get("prompt"):
            cmd.extend(["--prompt", str(args["prompt"])])
        if args.get("style_brief"):
            cmd.extend(["--style-brief", str(args["style_brief"])])
        if args.get("execute", False):
            cmd.append("--execute")
        else:
            cmd.append("--dry-run")
        if args.get("activate", False):
            cmd.append("--activate")
        if not args.get("use_blender", True):
            cmd.append("--no-blender")
        proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=120)
        res = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {"ok": False, "error": proc.stderr}
        if args.get("include_image", True):
            img_path = res.get("sheet_path") or res.get("whitebox_path")
            if img_path:
                res["_mcp_image_path"] = img_path
        return res
    if name == "entity_inspect_3d_model":
        active_root = _active_data_dir()
        cmd = [sys.executable, str(REPO_ROOT / "tools" / "assets" / "entity_3d_pipeline.py"), "inspect", "--root", str(REPO_ROOT)]
        if PROJECT_ROOT is not None:
            cmd.extend(["--project", str(PROJECT_ROOT)])
        if args.get("entity_key"):
            cmd.extend(["--entity-key", str(args["entity_key"])])
        if args.get("glb_path"):
            cmd.extend(["--glb", str(_resolve_in_project(active_root, str(args["glb_path"])))])
        if args.get("blueprint_path"):
            cmd.extend(["--blueprint", str(_resolve_in_project(active_root, str(args["blueprint_path"])))])
        if args.get("max_tris") is not None:
            cmd.extend(["--max-tris", str(int(args["max_tris"]))])
        if args.get("no_symmetry"):
            cmd.append("--no-symmetry")
        proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=60)
        res = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {"ok": False, "error": proc.stderr}
        if args.get("include_image", True) and res.get("sheet_path"):
            res["_mcp_image_path"] = res["sheet_path"]
        return res
    if name == "entity_upsert_blueprint_and_build":
        active_root = _active_data_dir()
        ent_key = str(args.get("entity_key") or "").strip()
        if not re.fullmatch(r"[a-z0-9_]+", ent_key):
            return {"ok": False, "error": f"Invalid entity_key {ent_key!r}"}
        bp_obj = args.get("blueprint")
        if not isinstance(bp_obj, dict):
            return {"ok": False, "error": "blueprint must be a JSON object"}
        bp_target = _resolve_in_project(active_root, f"assets/models/entities/{ent_key}.blueprint.json")
        _write_json_file(bp_target, bp_obj)
        cmd = [
            sys.executable, str(REPO_ROOT / "tools" / "assets" / "entity_3d_pipeline.py"),
            "generate-voxel", "--root", str(REPO_ROOT),
            "--entity-key", ent_key,
            "--blueprint-json", str(bp_target),
        ]
        if PROJECT_ROOT is not None:
            cmd.extend(["--project", str(PROJECT_ROOT)])
        if args.get("style"):
            cmd.extend(["--style", str(args["style"])])
        if args.get("activate", True):
            cmd.append("--activate")
        if not args.get("use_blender", True):
            cmd.append("--no-blender")
        if args.get("max_tris") is not None:
            cmd.extend(["--max-tris", str(int(args["max_tris"]))])
        proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=90)
        res = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {"ok": False, "error": proc.stderr}
        if args.get("include_image", True) and res.get("sheet_path"):
            res["_mcp_image_path"] = res["sheet_path"]
        return res
    if name == "entity_assemble_parts":
        active_root = PROJECT_ROOT if PROJECT_ROOT is not None else REPO_ROOT
        raw_parts = args.get("parts")
        if not isinstance(raw_parts, list) or not raw_parts:
            return {"ok": False, "error": "parts must be a non-empty list"}
        ent_key = str(args.get("entity_key") or "").strip()
        prop_slug = str(args.get("prop_slug") or "").strip()
        model_slug = str(args.get("model_slug") or "").strip()
        if not ent_key and not prop_slug:
            return {"ok": False, "error": "entity_assemble_parts requires either entity_key or prop_slug"}
        if ent_key and not re.fullmatch(r"[a-z0-9_]+", ent_key):
            return {"ok": False, "error": f"Invalid entity_key {ent_key!r}"}
        if prop_slug and not re.fullmatch(r"[a-z0-9_]+", prop_slug):
            return {"ok": False, "error": f"Invalid prop_slug {prop_slug!r}"}
        if model_slug and not re.fullmatch(r"[a-z0-9_]+", model_slug):
            return {"ok": False, "error": f"Invalid model_slug {model_slug!r}"}
        resolved_parts: list[dict[str, Any]] = []
        for raw_p in raw_parts:
            if not isinstance(raw_p, dict):
                return {"ok": False, "error": "Each part entry must be an object"}
            part_path_str = str(raw_p.get("path") or "").strip()
            resolved_path = _resolve_in_project(active_root, part_path_str)
            part_copy = dict(raw_p)
            part_copy["path"] = str(resolved_path)
            resolved_parts.append(part_copy)
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            prefix="eg_mcp_parts_",
            suffix=".json",
            delete=False,
        ) as tf:
            json.dump({"parts": resolved_parts}, tf, ensure_ascii=False)
            parts_tmp = Path(tf.name)
        try:
            cmd = [
                sys.executable,
                str(REPO_ROOT / "tools" / "assets" / "entity_3d_pipeline.py"),
                "assemble",
                "--root",
                str(REPO_ROOT),
                "--parts-json",
                str(parts_tmp),
            ]
            if PROJECT_ROOT is not None:
                cmd.extend(["--project", str(PROJECT_ROOT)])
            if ent_key:
                cmd.extend(["--entity-key", ent_key])
            if prop_slug:
                cmd.extend(["--prop-slug", prop_slug])
            if model_slug:
                cmd.extend(["--model-slug", model_slug])
            if args.get("target_height") is not None:
                cmd.extend(["--target-height", str(float(args["target_height"]))])
            if args.get("target_tris") is not None:
                cmd.extend(["--target-tris", str(int(args["target_tris"]))])
            if args.get("yaw_deg") is not None:
                cmd.extend(["--yaw-deg", str(float(args["yaw_deg"]))])
            if args.get("voxel_size") is not None:
                cmd.extend(["--voxel-size", str(float(args["voxel_size"]))])
            if args.get("bake_pbr"):
                cmd.append("--bake-pbr")
            if args.get("bake_size") is not None:
                cmd.extend(["--bake-size", str(int(args["bake_size"]))])
            if args.get("grounded", True) is False:
                cmd.append("--no-ground")
            if args.get("activate"):
                cmd.append("--activate")
            if not args.get("use_blender", True):
                cmd.append("--no-blender")
            if not args.get("inspect", True):
                cmd.append("--no-inspect")
            proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=150)
            res = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {"ok": False, "error": proc.stderr}
            if args.get("include_image", True) and res.get("sheet_path"):
                res["_mcp_image_path"] = res["sheet_path"]
            return res
        finally:
            parts_tmp.unlink(missing_ok=True)
    if name == "entity_list_animations":
        cmd = [
            sys.executable,
            str(REPO_ROOT / "tools" / "assets" / "entity_anim_pipeline.py"),
            "list",
            "--root",
            str(REPO_ROOT),
            "--entity-key",
            str(args["entity_key"]),
        ]
        if PROJECT_ROOT is not None:
            cmd.extend(["--project", str(PROJECT_ROOT)])
        proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=20)
        return json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {"ok": False, "error": proc.stderr}
    if name == "entity_upsert_animation":
        clip_obj = args.get("clip")
        if not isinstance(clip_obj, dict):
            return {"ok": False, "error": "clip must be a JSON object"}
        cmd = [
            sys.executable,
            str(REPO_ROOT / "tools" / "assets" / "entity_anim_pipeline.py"),
            "upsert",
            "--root",
            str(REPO_ROOT),
            "--entity-key",
            str(args["entity_key"]),
            "--clip-id",
            str(args["clip_id"]),
            "--clip-json",
            json.dumps(clip_obj, ensure_ascii=False),
        ]
        if PROJECT_ROOT is not None:
            cmd.extend(["--project", str(PROJECT_ROOT)])
        if not args.get("bake", True):
            cmd.append("--no-bake")
        proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=30)
        return json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {"ok": False, "error": proc.stderr}
    if name == "entity_delete_animation":
        cmd = [
            sys.executable,
            str(REPO_ROOT / "tools" / "assets" / "entity_anim_pipeline.py"),
            "delete",
            "--root",
            str(REPO_ROOT),
            "--entity-key",
            str(args["entity_key"]),
            "--clip-id",
            str(args["clip_id"]),
        ]
        if PROJECT_ROOT is not None:
            cmd.extend(["--project", str(PROJECT_ROOT)])
        proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=30)
        return json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {"ok": False, "error": proc.stderr}
    if name == "cc0_search_assets":
        cmd = [
            sys.executable, str(REPO_ROOT / "tools" / "assets" / "cc0_asset_library.py"),
            "search",
            "--query", str(args.get("query") or ""),
            "--kind", str(args.get("kind") or "model"),
            "--source", str(args.get("source") or "all"),
            "--limit", str(int(args.get("limit") or 10)),
        ]
        if args.get("asset_type"):
            cmd.extend(["--asset-type", str(args["asset_type"])])
        if args.get("rigged_only"):
            cmd.append("--rigged-only")
        proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=45)
        return json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {"ok": False, "error": proc.stderr}
    if name == "cc0_import_asset":
        cmd = [
            sys.executable, str(REPO_ROOT / "tools" / "assets" / "cc0_asset_library.py"),
            "import",
            "--source", str(args["source"]),
            "--asset-id", str(args["asset_id"]),
            "--kind", str(args.get("kind") or "model"),
            "--root", str(REPO_ROOT),
        ]
        if PROJECT_ROOT is not None:
            cmd.extend(["--project", str(PROJECT_ROOT)])
        if args.get("entity_key"):
            cmd.extend(["--entity-key", str(args["entity_key"])])
        if args.get("prop_slug"):
            cmd.extend(["--prop-slug", str(args["prop_slug"])])
        if args.get("texture_slug"):
            cmd.extend(["--texture-slug", str(args["texture_slug"])])
        if args.get("hdri_slug"):
            cmd.extend(["--hdri-slug", str(args["hdri_slug"])])
        if args.get("hdri_resolution"):
            cmd.extend(["--hdri-resolution", str(args["hdri_resolution"])])
        if args.get("target_height") is not None:
            cmd.extend(["--target-height", str(float(args["target_height"]))])
        if args.get("target_tris") is not None:
            cmd.extend(["--target-tris", str(int(args["target_tris"]))])
        if args.get("yaw_deg") is not None:
            cmd.extend(["--yaw-deg", str(float(args["yaw_deg"]))])
        if args.get("preserve_rig") is not None:
            cmd.extend(["--preserve-rig", str(args["preserve_rig"])])
        if args.get("voxel_size") is not None:
            cmd.extend(["--voxel-size", str(float(args["voxel_size"]))])
        if args.get("texture_size") is not None:
            cmd.extend(["--texture-size", str(int(args["texture_size"]))])
        if args.get("activate"):
            cmd.append("--activate")
        proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=120)
        res = json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {"ok": False, "error": proc.stderr}
        if args.get("include_image", True) and res.get("sheet_path"):
            res["_mcp_image_path"] = res["sheet_path"]
        return res

    if name == "audio_get_status":
        cmd = [sys.executable, str(REPO_ROOT / "tools" / "assets" / "audio_bridge.py"), "status", "--root", str(REPO_ROOT)]
        if PROJECT_ROOT is not None:
            cmd.extend(["--project", str(PROJECT_ROOT)])
        env = dict(os.environ)
        env["PYTHONPATH"] = f"{REPO_ROOT}{os.pathsep}{env['PYTHONPATH']}" if env.get("PYTHONPATH") else str(REPO_ROOT)
        proc = subprocess.run(cmd, cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=20)
        return json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {"ok": False, "error": proc.stderr}
    if name == "audio_scan_gaps":
        cmd = [sys.executable, str(REPO_ROOT / "tools" / "assets" / "audio_bridge.py"), "scan", "--root", str(REPO_ROOT)]
        if PROJECT_ROOT is not None:
            cmd.extend(["--project", str(PROJECT_ROOT)])
        env = dict(os.environ)
        env["PYTHONPATH"] = f"{REPO_ROOT}{os.pathsep}{env['PYTHONPATH']}" if env.get("PYTHONPATH") else str(REPO_ROOT)
        proc = subprocess.run(cmd, cwd=REPO_ROOT, env=env, capture_output=True, text=True, timeout=20)
        return json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {"ok": False, "error": proc.stderr}
    if name == "audio_generate_bgm":
        bgm_args = dict(args)
        bgm_args["category"] = "bgm"
        bgm_args["loop"] = True
        bgm_args.setdefault("duration", 24.0)
        bgm_args.setdefault("fallback_procedural", True)
        return dispatch_tool("audio_generate_sfx", bgm_args)

    if name == "audio_generate_sfx":
        aid = str(args.get("asset_id") or "").strip()
        if not re.fullmatch(r"[a-z0-9_]+", aid):
            return {"ok": False, "error": f"Invalid asset_id {aid!r}"}
        cmd = [
            sys.executable, str(REPO_ROOT / "tools" / "assets" / "audio_bridge.py"),
            "generate", "--root", str(REPO_ROOT), "--asset-id", aid,
        ]
        if PROJECT_ROOT is not None:
            cmd.extend(["--project", str(PROJECT_ROOT)])
        if args.get("prompt"):
            cmd.extend(["--prompt", str(args["prompt"])])
        if args.get("category"):
            cmd.extend(["--category", str(args["category"])])
        if args.get("duration") is not None:
            cmd.extend(["--duration", str(float(args["duration"]))])
        if args.get("loop"):
            cmd.append("--loop")
        if args.get("provider"):
            cmd.extend(["--provider", str(args["provider"])])
        if args.get("fallback_procedural"):
            cmd.append("--fallback-procedural")
        if args.get("model"):
            cmd.extend(["--model", str(args["model"])])
        if args.get("format"):
            cmd.extend(["--format", str(args["format"])])
        proc = subprocess.run(cmd, cwd=REPO_ROOT, capture_output=True, text=True, timeout=180)
        return json.loads(proc.stdout) if proc.stdout.strip().startswith("{") else {"ok": False, "error": proc.stderr}

    if name == "godot_get_status":
        return _godot_call("status", headless_fallback=True)
    if name == "godot_get_scene_tree":
        return _godot_call("scene_tree", args, headless_fallback=True)
    if name == "godot_get_runtime_errors":
        return _godot_call("errors", args, headless_fallback=True)
    if name == "godot_add_node":
        return _godot_call("add_node", args, headless_fallback=True)
    if name == "godot_update_node_properties":
        return _godot_call("update_node", args, headless_fallback=True)
    if name == "godot_delete_node":
        return _godot_call("delete_node", args, headless_fallback=True)
    if name == "godot_save_scene":
        return _godot_call("save_scene", args, headless_fallback=True)
    if name == "godot_reimport_assets":
        return _godot_call("reimport", args, headless_fallback=True)
    if name == "godot_capture_screenshot":
        return _godot_call("screenshot", args, headless_fallback=True)
    if name == "godot_reload_project":
        root = _require_project_root()
        return _godot_call("reload_project", {"project_path": str(root)}, headless_fallback=False)

    if name == "project_get_manifest":
        return _tool_project_get_manifest()
    if name == "project_get_schemas":
        return _tool_project_get_schemas()
    if name == "project_validate":
        return _tool_project_validate()
    if name == "project_export":
        return _tool_project_export(args)
    if name == "project_upsert_block":
        return _tool_project_upsert_json("blocks", "key", args)
    if name == "project_get_visual_profile":
        return _tool_get_visual_profile(require_project=True)
    if name == "project_upsert_visual_profile":
        return _tool_upsert_visual_profile(args, require_project=True)
    if name == "project_upsert_container":
        return _tool_project_upsert_json("containers", "id", args)
    if name == "project_upsert_trigger_graph":
        return _tool_project_upsert_json("graphs", "key", args)
    if name == "project_write_rhai_script":
        return _tool_project_write_rhai_script(args)
    if name == "project_list_snapshots":
        return _tool_project_list_snapshots()
    if name == "project_create_snapshot":
        return _tool_project_create_snapshot(args)
    if name == "project_restore_snapshot":
        return _tool_project_restore_snapshot(args)
    if name == "workspace_list_cards":
        root = _require_project_root()
        sys.path.insert(0, str(REPO_ROOT / "tools" / "assets"))
        import workspace_cards
        return workspace_cards.list_cards(root)
    if name == "workspace_get_card":
        root = _require_project_root()
        sys.path.insert(0, str(REPO_ROOT / "tools" / "assets"))
        import workspace_cards
        return workspace_cards.read_card(root, str(args.get("card_id", "")), str(args.get("step_path", "")))
    if name == "workspace_upsert_card":
        root = _require_project_root()
        sys.path.insert(0, str(REPO_ROOT / "tools" / "assets"))
        import workspace_cards
        return workspace_cards.upsert_card(
            root,
            str(args.get("card_id", "")),
            str(args.get("step_path", "")),
            args.get("card_data", {}),
            expected_etag=args.get("expected_etag"),
        )
    if name == "workspace_verify_delivery":
        root = _require_project_root()
        manifest_path = _resolve_in_project(root, str(args.get("manifest_path", "")))
        sys.path.insert(0, str(REPO_ROOT / "tools" / "assets"))
        import delivery_manifest
        return delivery_manifest.verify_delivery_manifest(manifest_path, root)
    if name == "workspace_get_context":
        root = _require_project_root()
        sys.path.insert(0, str(REPO_ROOT / "tools" / "assets"))
        import workspace_cards
        return workspace_cards.read_context_file(root, str(args.get("name", "")))
    if name == "workspace_put_context":
        root = _require_project_root()
        sys.path.insert(0, str(REPO_ROOT / "tools" / "assets"))
        import workspace_cards
        return workspace_cards.write_context_file(root, str(args.get("name", "")), args.get("content", ""))
    if name == "workspace_list_chipsets":
        sys.path.insert(0, str(REPO_ROOT / "tools" / "assets"))
        import project_gap_scanner
        return project_gap_scanner.list_voxel_chipsets(REPO_ROOT)
    if name == "workspace_get_chipset":
        sys.path.insert(0, str(REPO_ROOT / "tools" / "assets"))
        import project_gap_scanner
        return project_gap_scanner.get_voxel_chipset(REPO_ROOT, str(args.get("chipset_id", "")))
    if name == "project_scan_gaps":
        root = _require_project_root()
        sys.path.insert(0, str(REPO_ROOT / "tools" / "assets"))
        import project_gap_scanner
        return project_gap_scanner.scan_project_gaps(root)
    if name in {
        "art_list_style_chipsets",
        "art_get_style_chipset",
        "art_apply_style_chipset",
        "art_get_prompt_spec",
        "art_upsert_prompt_spec",
        "art_compile_prompt",
    }:
        sys.path.insert(0, str(REPO_ROOT / "tools" / "assets"))
        import prompt_compiler
        target_root = PROJECT_ROOT or REPO_ROOT
        if name == "art_list_style_chipsets":
            return prompt_compiler.list_style_chipsets(REPO_ROOT)
        if name == "art_get_style_chipset":
            return prompt_compiler.get_style_chipset(str(args.get("chipset_id", "")), REPO_ROOT)
        if name == "art_apply_style_chipset":
            return prompt_compiler.apply_style_chipset(
                target_root,
                str(args.get("chipset_id", "")),
                overrides=args.get("overrides") if isinstance(args.get("overrides"), dict) else None,
                repo_root=REPO_ROOT,
            )
        if name == "art_get_prompt_spec":
            aid = str(args.get("asset_id") or "").strip()
            if aid:
                return prompt_compiler.compile_prompt(
                    target_root,
                    aid,
                    kind=str(args.get("kind") or "entity_concept"),
                    view_mode=args.get("view_mode"),
                    repo_root=REPO_ROOT,
                )
            return {
                "ok": True,
                "style_bible": prompt_compiler.load_style_bible(target_root, repo_root=REPO_ROOT),
                "items": prompt_compiler.load_art_specs(target_root, repo_root=REPO_ROOT),
            }
        if name == "art_upsert_prompt_spec":
            return prompt_compiler.upsert_art_spec(
                target_root,
                str(args.get("asset_id", "")),
                args.get("spec") if isinstance(args.get("spec"), dict) else {},
                sync_entity=bool(args.get("sync_entity", False)),
                repo_root=REPO_ROOT,
            )
        return prompt_compiler.compile_prompt(
            target_root,
            str(args.get("asset_id", "")),
            kind=str(args.get("kind") or "entity_concept"),
            view_mode=args.get("view_mode"),
            spec_override=args.get("spec") if isinstance(args.get("spec"), dict) else None,
            repo_root=REPO_ROOT,
        )

    return {"ok": False, "error": f"Unknown tool: {name}"}


def handle_rpc_request(req: dict[str, Any]) -> dict[str, Any] | None:
    req_id = req.get("id")
    method = req.get("method", "")
    params = req.get("params") or {}

    if method == "notifications/initialized":
        return None

    if method == "initialize":
        result = {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": SERVER_INFO,
        }
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    if method == "tools/list":
        if PROJECT_ROOT is None:
            tools = TOOL_SPECS
        else:
            tools = [t for t in TOOL_SPECS if t["name"] not in ENGINE_ONLY_MCP_TOOLS] + PROJECT_TOOL_SPECS
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools}}

    if method == "tools/call":
        tool_name = params.get("name", "")
        tool_args = params.get("arguments") or {}
        img_path_str: str | None = None
        try:
            payload = dispatch_tool(tool_name, tool_args)
            if isinstance(payload, dict) and "_mcp_image_path" in payload:
                img_path_str = str(payload.pop("_mcp_image_path") or "")
            is_error = not bool(payload.get("ok", True))
        except Exception as exc:
            payload = {"ok": False, "error": str(exc)}
            is_error = True
        content_items: list[dict[str, Any]] = [
            {"type": "text", "text": json.dumps(payload, ensure_ascii=False)}
        ]
        if img_path_str:
            img_p = Path(img_path_str)
            if img_p.is_file():
                content_items.append({
                    "type": "image",
                    "data": base64.b64encode(img_p.read_bytes()).decode("ascii"),
                    "mimeType": "image/png",
                })
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "content": content_items,
                "isError": is_error,
            },
        }

    if req_id is None:
        return None
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}


def _read_message(stream: Any) -> tuple[dict[str, Any] | None, str]:
    while True:
        raw_line = stream.readline()
        if not raw_line:
            return None, "newline"
        line = raw_line.decode("utf-8", errors="replace").strip()
        if not line:
            continue
        if line.startswith("{") or line.startswith("["):
            return json.loads(line), "newline"
        headers: dict[str, str] = {}
        while line:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
            raw_hdr = stream.readline()
            if not raw_hdr:
                break
            line = raw_hdr.decode("utf-8", errors="replace").strip()
        if "content-length" in headers:
            length = int(headers["content-length"])
            body = stream.read(length)
            return json.loads(body.decode("utf-8")), "content-length"
        raise ValueError("Missing Content-Length header")


def _write_message(stream: Any, payload: dict[str, Any], framing: str) -> None:
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if framing == "content-length":
        header = f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii")
        stream.write(header + encoded)
    else:
        stream.write(encoded + b"\n")
    stream.flush()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Everyone's Game MCP Server")
    parser.add_argument("--project", default=os.environ.get("EG_PROJECT_ROOT"))
    parser.add_argument("--base-pack", default=os.environ.get("EG_BASE_PACK"))
    parsed, _ = parser.parse_known_args(argv)
    if parsed.project or parsed.base_pack:
        configure_project(parsed.project, parsed.base_pack)

    stdin = sys.stdin.buffer
    stdout = sys.stdout.buffer
    while True:
        try:
            req, framing = _read_message(stdin)
        except Exception as exc:
            _write_message(
                stdout,
                {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": str(exc)}},
                "newline",
            )
            continue
        if req is None:
            break
        resp = handle_rpc_request(req)
        if resp is not None:
            _write_message(stdout, resp, framing)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
