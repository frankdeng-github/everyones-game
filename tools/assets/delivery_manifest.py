#!/usr/bin/env python3
"""Stdlib-only SHA-256 delivery manifest builder & verifier for Everyone's Game."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

from wave1_workspace_contracts import (
    APPROVAL_STATES,
    DELIVERY_FORMAT,
    DELIVERY_VERSION,
    SECRET_PREFIXES,
)

_MANIFEST_TOP_KEYS = frozenset({
    "format",
    "version",
    "step_id",
    "approval_state",
    "created_at",
    "inputs",
    "outputs",
    "provenance",
    "notes",
})

_FILE_ENTRY_KEYS = frozenset({
    "path",
    "sha256",
    "bytes",
    "role",
    "asset_id",
})

_PROVENANCE_KEYS = frozenset({
    "provider",
    "model",
    "receipt_id",
    "seed",
    "prompt_sha256",
})

_PLAN_KEYS = frozenset({
    "step_id",
    "approval_state",
    "inputs",
    "outputs",
    "provenance",
    "notes",
})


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


def _resolve_safe_file(rel_path: str, base_dir: Path, project_root: Path) -> Path:
    if not isinstance(rel_path, str) or not rel_path.strip():
        raise ValueError("file path must be a non-empty string")
    if rel_path.startswith("/") or rel_path.startswith("\\"):
        raise ValueError(f"absolute path not allowed: {rel_path}")
    p = Path(rel_path)
    if p.is_absolute() or ".." in p.parts:
        raise ValueError(f"path traversal not allowed: {rel_path}")
    root_resolved = project_root.resolve()
    candidate = (base_dir.resolve() / p).resolve()
    if not candidate.is_relative_to(root_resolved):
        raise ValueError(f"symlink escape outside project_root: {rel_path}")
    if not candidate.exists() or not candidate.is_file() or candidate.is_symlink():
        if candidate.is_symlink() and not candidate.is_relative_to(root_resolved):
            raise ValueError(f"symlink escape outside project_root: {rel_path}")
        if not candidate.is_file():
            raise ValueError(f"non-regular or missing file: {rel_path}")
    return candidate


def _sha256_and_size(path: Path) -> tuple[str, int]:
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
            size += len(chunk)
    return h.hexdigest(), size


def _validate_provenance(prov: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(prov, dict):
        return ["provenance must be an object"]
    unk = set(prov.keys()) - _PROVENANCE_KEYS
    if unk:
        errors.append(f"unknown provenance fields: {sorted(unk)}")
    for field in ("provider", "model", "receipt_id"):
        if field in prov:
            val = prov[field]
            if not isinstance(val, str):
                errors.append(f"provenance.{field} must be a string")
                continue
            low = val.lower()
            if "http://" in low or "https://" in low or "://" in low:
                errors.append(f"provenance.{field} must not contain URLs")
            for prefix in SECRET_PREFIXES:
                if prefix in val:
                    errors.append(f"provenance.{field} must not contain secret-like prefix '{prefix}'")
    return errors


def build_delivery_manifest(
    card_dir: Path,
    plan: dict[str, Any],
    project_root: Path,
    *,
    out_path: Path | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    if not isinstance(plan, dict):
        return {"ok": False, "error": "plan must be a JSON object"}

    unk_plan = set(plan.keys()) - _PLAN_KEYS
    if unk_plan:
        return {"ok": False, "error": f"unknown plan fields: {sorted(unk_plan)}"}

    target_path = out_path if out_path is not None else (card_dir / "delivery.manifest.json")
    if target_path.exists() and not overwrite:
        return {"ok": False, "error": f"manifest already exists at {target_path} (use overwrite=True)"}

    approval_state = plan.get("approval_state", "unreviewed")
    if approval_state not in APPROVAL_STATES:
        return {"ok": False, "error": f"invalid approval_state: {approval_state!r}"}

    errors: list[str] = []
    if "provenance" in plan:
        errors.extend(_validate_provenance(plan["provenance"]))

    def _process_entries(key: str) -> list[dict[str, Any]]:
        raw_list = plan.get(key, [])
        if not isinstance(raw_list, list):
            errors.append(f"{key} must be a list")
            return []
        result: list[dict[str, Any]] = []
        for idx, item in enumerate(raw_list):
            if isinstance(item, str):
                entry: dict[str, Any] = {"path": item}
            elif isinstance(item, dict):
                unk_e = set(item.keys()) - _FILE_ENTRY_KEYS
                if unk_e:
                    errors.append(f"{key}[{idx}] unknown fields: {sorted(unk_e)}")
                    continue
                entry = dict(item)
            else:
                errors.append(f"{key}[{idx}] must be string or object")
                continue

            rel_p = entry.get("path")
            try:
                resolved = _resolve_safe_file(rel_p, card_dir, project_root)
                digest, size = _sha256_and_size(resolved)
                entry["sha256"] = digest
                entry["bytes"] = size
                result.append(entry)
            except ValueError as exc:
                errors.append(f"{key}[{idx}]: {exc}")
        return result

    inputs = _process_entries("inputs")
    outputs = _process_entries("outputs")

    if errors:
        return {"ok": False, "error": "validation_failed", "errors": errors}

    manifest: dict[str, Any] = {
        "format": DELIVERY_FORMAT,
        "version": DELIVERY_VERSION,
        "step_id": plan.get("step_id", card_dir.name),
        "approval_state": approval_state,
        "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "inputs": inputs,
        "outputs": outputs,
    }
    if "provenance" in plan:
        manifest["provenance"] = plan["provenance"]
    if "notes" in plan:
        manifest["notes"] = plan["notes"]

    _atomic_write_text(target_path, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n")
    return {"ok": True, "manifest_path": str(target_path), "manifest": manifest}


def verify_delivery_manifest(manifest_path: Path, project_root: Path) -> dict[str, Any]:
    errors: list[str] = []
    if not manifest_path.is_file():
        return {
            "ok": False,
            "integrity_verified": False,
            "visual_approved": False,
            "engine_ready": False,
            "approval_state": "unreviewed",
            "errors": [f"manifest not found: {manifest_path}"],
        }

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {
            "ok": False,
            "integrity_verified": False,
            "visual_approved": False,
            "engine_ready": False,
            "approval_state": "unreviewed",
            "errors": [f"failed to parse manifest: {exc}"],
        }

    if not isinstance(manifest, dict):
        return {
            "ok": False,
            "integrity_verified": False,
            "visual_approved": False,
            "engine_ready": False,
            "approval_state": "unreviewed",
            "errors": ["manifest must be a JSON object"],
        }

    unk = set(manifest.keys()) - _MANIFEST_TOP_KEYS
    if unk:
        errors.append(f"unknown manifest fields: {sorted(unk)}")
    if manifest.get("format") != DELIVERY_FORMAT:
        errors.append(f"format must be '{DELIVERY_FORMAT}'")
    if manifest.get("version") != DELIVERY_VERSION:
        errors.append(f"version must be {DELIVERY_VERSION}")

    approval_state = manifest.get("approval_state", "unreviewed")
    if approval_state not in APPROVAL_STATES:
        errors.append(f"invalid approval_state: {approval_state!r}")

    if "provenance" in manifest:
        errors.extend(_validate_provenance(manifest["provenance"]))

    card_dir = manifest_path.parent
    for key in ("inputs", "outputs"):
        entries = manifest.get(key)
        if not isinstance(entries, list):
            errors.append(f"{key} must be a list")
            continue
        for idx, entry in enumerate(entries):
            if not isinstance(entry, dict):
                errors.append(f"{key}[{idx}] must be an object")
                continue
            unk_e = set(entry.keys()) - _FILE_ENTRY_KEYS
            if unk_e:
                errors.append(f"{key}[{idx}] unknown fields: {sorted(unk_e)}")
                continue
            rel_p = entry.get("path")
            try:
                resolved = _resolve_safe_file(rel_p, card_dir, project_root)
                digest, size = _sha256_and_size(resolved)
                if entry.get("sha256") != digest:
                    errors.append(f"{key}[{idx}] sha256 mismatch for {rel_p}")
                if entry.get("bytes") != size:
                    errors.append(f"{key}[{idx}] byte size mismatch for {rel_p}")
            except ValueError as exc:
                errors.append(f"{key}[{idx}]: {exc}")

    integrity_verified = len(errors) == 0
    visual_approved = integrity_verified and approval_state in ("visual_accepted", "engine_integrated")
    engine_ready = integrity_verified and approval_state == "engine_integrated"

    return {
        "ok": integrity_verified,
        "integrity_verified": integrity_verified,
        "visual_approved": visual_approved,
        "engine_ready": engine_ready,
        "approval_state": approval_state,
        "errors": errors,
        "manifest": manifest,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build or verify eg-delivery-manifest v1")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_build = sub.add_parser("build", help="Build delivery manifest from a plan JSON")
    p_build.add_argument("--card-dir", type=Path, required=True)
    p_build.add_argument("--plan", type=Path, required=True)
    p_build.add_argument("--project-root", type=Path, required=True)
    p_build.add_argument("--out", type=Path, default=None)
    p_build.add_argument("--overwrite", action="store_true")

    p_verify = sub.add_parser("verify", help="Verify a delivery manifest")
    p_verify.add_argument("--manifest", type=Path, required=True)
    p_verify.add_argument("--project-root", type=Path, required=True)

    args = parser.parse_args(argv)
    if args.cmd == "build":
        plan = json.loads(args.plan.read_text(encoding="utf-8"))
        res = build_delivery_manifest(
            args.card_dir,
            plan,
            args.project_root,
            out_path=args.out,
            overwrite=args.overwrite,
        )
    else:
        res = verify_delivery_manifest(args.manifest, args.project_root)

    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
