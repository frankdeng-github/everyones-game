#!/usr/bin/env python3
"""Stdlib-only editable workspace card store for Everyone's Game."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from wave1_workspace_contracts import (
    ALLOWED_AUDIO_EXTS,
    ALLOWED_IMAGE_EXTS,
    CARD_FORMAT,
    CARD_ID_PATTERN,
    CARD_ITEM_STATUSES,
    CARD_TEMPLATES,
    CARD_VERSION,
    CHECKLIST_VERDICTS,
    CONTEXT_FILES,
    MAX_BODY_LEN,
    MAX_CARD_BYTES,
    MAX_CARD_ITEMS,
    MAX_MEDIA_BYTES,
    MAX_SUMMARY_LEN,
    MAX_TITLE_LEN,
    SECRET_PREFIXES,
    WORKSPACE_FORMAT,
    WORKSPACE_VERSION,
)

_CARD_ID_RE = re.compile(CARD_ID_PATTERN)

_WORKSPACE_TOP_KEYS = frozenset({
    "format",
    "version",
    "project_id",
    "title",
    "updated",
    "context_dir",
    "steps",
    "cards",
    "sample",
})

_WORKSPACE_ENTRY_KEYS = frozenset({
    "id",
    "title",
    "path",
    "step_path",
    "card_id",
    "template",
    "status",
    "updated",
    "sample",
    "summary",
    "tags",
})

_CARD_TOP_KEYS = frozenset({
    "format",
    "version",
    "template",
    "title",
    "summary",
    "items",
    "sample",
    "step_id",
    "updated",
    "human_playtested",
    "brief_ref",
})

_CARD_ITEM_KEYS = frozenset({
    "id",
    "title",
    "body",
    "status",
    "image",
    "compare_image",
    "compare_label_a",
    "compare_label_b",
    "audio",
    "alt",
    "prompt",
    "url",
    "link_label",
    "asset_ref",
    "source_sha256",
    "provider",
    "model",
    "receipt_id",
    "review_note",
    "brief_item_id",
    "verdict",
    "evidence",
})


def compute_etag(raw_bytes: bytes) -> str:
    return f"sha256:{hashlib.sha256(raw_bytes).hexdigest()}"


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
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


def _validate_rel_subpath(rel_str: str, label: str) -> list[str]:
    errors: list[str] = []
    if not isinstance(rel_str, str) or not rel_str.strip():
        return [f"{label}: must be a non-empty string"]
    if rel_str.startswith("/") or rel_str.startswith("\\"):
        errors.append(f"{label}: leading slash not allowed ({rel_str})")
    p = Path(rel_str)
    if p.is_absolute():
        errors.append(f"{label}: absolute path not allowed ({rel_str})")
    for part in p.parts:
        if part == "..":
            errors.append(f"{label}: '..' traversal not allowed ({rel_str})")
        elif part.startswith("."):
            errors.append(f"{label}: hidden directory/file not allowed ({rel_str})")
    return errors


def _validate_media_path(
    rel_str: str,
    allowed_exts: tuple[str, ...],
    label: str,
    card_dir: Path | None,
) -> list[str]:
    errors = _validate_rel_subpath(rel_str, label)
    if errors:
        return errors
    ext = Path(rel_str).suffix.lower()
    if ext not in allowed_exts:
        errors.append(f"{label}: unsupported extension '{ext}', expected one of {allowed_exts}")
    if card_dir is not None:
        base_resolved = card_dir.resolve()
        candidate = (base_resolved / rel_str).resolve()
        if not candidate.is_relative_to(base_resolved):
            errors.append(f"{label}: symlink escape outside card directory ({rel_str})")
        elif candidate.exists() and candidate.is_file() and candidate.stat().st_size > MAX_MEDIA_BYTES:
            errors.append(f"{label}: media file exceeds {MAX_MEDIA_BYTES} bytes")
    return errors


def _validate_url(url_str: str, label: str) -> list[str]:
    if not isinstance(url_str, str) or not url_str.strip():
        return [f"{label}: url must be a non-empty string"]
    parsed = urlparse(url_str)
    if parsed.scheme not in ("http", "https"):
        return [f"{label}: url scheme must be http or https"]
    if not parsed.netloc:
        return [f"{label}: url must include host"]
    if parsed.username is not None or parsed.password is not None:
        return [f"{label}: url must not contain embedded credentials"]
    return []


def validate_workspace_registry(data: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return {"ok": False, "errors": ["workspace registry must be a JSON object"]}

    unknown = set(data.keys()) - _WORKSPACE_TOP_KEYS
    if unknown:
        errors.append(f"unknown workspace fields: {sorted(unknown)}")

    if data.get("format") != WORKSPACE_FORMAT:
        errors.append(f"format must be '{WORKSPACE_FORMAT}'")
    if data.get("version") != WORKSPACE_VERSION:
        errors.append(f"version must be {WORKSPACE_VERSION}")

    for list_key in ("steps", "cards"):
        if list_key in data:
            entries = data[list_key]
            if not isinstance(entries, list):
                errors.append(f"{list_key} must be a list")
            else:
                for idx, entry in enumerate(entries):
                    if not isinstance(entry, dict):
                        errors.append(f"{list_key}[{idx}] must be an object")
                        continue
                    unk_e = set(entry.keys()) - _WORKSPACE_ENTRY_KEYS
                    if unk_e:
                        errors.append(f"{list_key}[{idx}] unknown fields: {sorted(unk_e)}")

    return {"ok": len(errors) == 0, "errors": errors}


def validate_card_document(data: dict[str, Any], card_dir: Path | None = None) -> dict[str, Any]:
    errors: list[str] = []
    if not isinstance(data, dict):
        return {"ok": False, "errors": ["card document must be a JSON object"]}

    unknown = set(data.keys()) - _CARD_TOP_KEYS
    if unknown:
        errors.append(f"unknown card fields: {sorted(unknown)}")

    if data.get("format") != CARD_FORMAT:
        errors.append(f"format must be '{CARD_FORMAT}'")
    if data.get("version") != CARD_VERSION:
        errors.append(f"version must be {CARD_VERSION}")

    template = data.get("template")
    if template not in CARD_TEMPLATES:
        errors.append(f"template must be one of {CARD_TEMPLATES}")

    title = data.get("title")
    if not isinstance(title, str) or not title.strip():
        errors.append("title must be a non-empty string")
    elif len(title) > MAX_TITLE_LEN:
        errors.append(f"title exceeds {MAX_TITLE_LEN} characters")

    if "summary" in data:
        summary = data["summary"]
        if not isinstance(summary, str):
            errors.append("summary must be a string")
        elif len(summary) > MAX_SUMMARY_LEN:
            errors.append(f"summary exceeds {MAX_SUMMARY_LEN} characters")
    if "human_playtested" in data and not isinstance(data["human_playtested"], bool):
        errors.append("human_playtested must be a boolean")
    if "brief_ref" in data:
        errors.extend(_validate_rel_subpath(data["brief_ref"], "brief_ref"))

    items = data.get("items")
    if not isinstance(items, list):
        errors.append("items must be a list")
    else:
        if len(items) > MAX_CARD_ITEMS:
            errors.append(f"items count {len(items)} exceeds max {MAX_CARD_ITEMS}")
        seen_ids: set[str] = set()
        for idx, item in enumerate(items):
            if not isinstance(item, dict):
                errors.append(f"items[{idx}] must be an object")
                continue
            unk_item = set(item.keys()) - _CARD_ITEM_KEYS
            if unk_item:
                errors.append(f"items[{idx}] unknown fields: {sorted(unk_item)}")

            item_id = item.get("id")
            if not isinstance(item_id, str) or not _CARD_ID_RE.match(item_id):
                errors.append(f"items[{idx}].id invalid: {item_id!r}")
            elif item_id in seen_ids:
                errors.append(f"items[{idx}].id duplicate: {item_id!r}")
            else:
                seen_ids.add(item_id)

            if "status" in item and item["status"] not in CARD_ITEM_STATUSES:
                errors.append(f"items[{idx}].status invalid: {item['status']!r}")
            if "verdict" in item and item["verdict"] not in CHECKLIST_VERDICTS:
                errors.append(f"items[{idx}].verdict invalid: {item['verdict']!r}")
            if "brief_item_id" in item and (not isinstance(item["brief_item_id"], str) or not item["brief_item_id"].strip()):
                errors.append(f"items[{idx}].brief_item_id must be a non-empty string")
            if "evidence" in item:
                errors.extend(_validate_rel_subpath(item["evidence"], f"items[{idx}].evidence"))
            if "title" in item and (not isinstance(item["title"], str) or len(item["title"]) > MAX_TITLE_LEN):
                errors.append(f"items[{idx}].title invalid or too long")
            if "body" in item and (not isinstance(item["body"], str) or len(item["body"]) > MAX_BODY_LEN):
                errors.append(f"items[{idx}].body invalid or too long")

            if "image" in item:
                errors.extend(_validate_media_path(item["image"], ALLOWED_IMAGE_EXTS, f"items[{idx}].image", card_dir))
            if "compare_image" in item:
                errors.extend(_validate_media_path(item["compare_image"], ALLOWED_IMAGE_EXTS, f"items[{idx}].compare_image", card_dir))
            if "audio" in item:
                errors.extend(_validate_media_path(item["audio"], ALLOWED_AUDIO_EXTS, f"items[{idx}].audio", card_dir))
            if "url" in item:
                errors.extend(_validate_url(item["url"], f"items[{idx}].url"))

    try:
        raw_bytes = json.dumps(data, ensure_ascii=False).encode("utf-8")
        if len(raw_bytes) > MAX_CARD_BYTES:
            errors.append(f"card JSON size {len(raw_bytes)} exceeds {MAX_CARD_BYTES} bytes")
    except (TypeError, ValueError) as exc:
        errors.append(f"card JSON serialization failed: {exc}")

    return {"ok": len(errors) == 0, "errors": errors}


def _resolve_card_path(project_root: Path, card_id: str, step_path: str) -> Path:
    if not isinstance(card_id, str) or not _CARD_ID_RE.match(card_id):
        raise ValueError(f"Invalid card_id: {card_id!r}")
    step_errors = _validate_rel_subpath(step_path, "step_path")
    if step_errors:
        raise ValueError("; ".join(step_errors))
    ws_root = (project_root / "workspace").resolve()
    card_path = (ws_root / step_path / f"{card_id}.card.json").resolve()
    if not card_path.is_relative_to(ws_root):
        raise ValueError(f"Card path escapes workspace root: {step_path}/{card_id}")
    return card_path


def list_cards(project_root: Path) -> dict[str, Any]:
    ws_root = project_root / "workspace"
    if not ws_root.is_dir():
        return {"ok": True, "cards": []}
    cards: list[dict[str, Any]] = []
    for card_file in sorted(ws_root.rglob("*.card.json")):
        if not card_file.is_file():
            continue
        rel = card_file.relative_to(ws_root)
        if any(part.startswith(".") for part in rel.parts):
            continue
        raw = card_file.read_bytes()
        try:
            doc = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        card_id = card_file.name[: -len(".card.json")]
        step_path = str(rel.parent) if str(rel.parent) != "." else ""
        cards.append({
            "card_id": card_id,
            "step_path": step_path,
            "template": doc.get("template"),
            "title": doc.get("title"),
            "etag": compute_etag(raw),
            "item_count": len(doc.get("items", [])) if isinstance(doc.get("items"), list) else 0,
        })
    return {"ok": True, "cards": cards}


def read_card(project_root: Path, card_id: str, step_path: str) -> dict[str, Any]:
    try:
        card_path = _resolve_card_path(project_root, card_id, step_path)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if not card_path.is_file():
        return {"ok": False, "error": f"Card not found: {step_path}/{card_id}.card.json"}
    raw = card_path.read_bytes()
    doc = json.loads(raw.decode("utf-8"))
    return {
        "ok": True,
        "card_id": card_id,
        "step_path": step_path,
        "etag": compute_etag(raw),
        "card": doc,
    }


def upsert_card(
    project_root: Path,
    card_id: str,
    step_path: str,
    card_data: dict[str, Any],
    *,
    expected_etag: str | None = None,
) -> dict[str, Any]:
    try:
        card_path = _resolve_card_path(project_root, card_id, step_path)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}

    validation = validate_card_document(card_data, card_dir=card_path.parent)
    if not validation["ok"]:
        return {"ok": False, "error": "validation_failed", "errors": validation["errors"]}

    if card_path.is_file():
        disk_raw = card_path.read_bytes()
        current_etag = compute_etag(disk_raw)
        disk_card = json.loads(disk_raw.decode("utf-8"))
        if expected_etag is not None and expected_etag != current_etag:
            return {
                "ok": False,
                "error": "conflict",
                "current_etag": current_etag,
                "disk_card": disk_card,
            }
        # Backup overwritten card + receipt metadata before atomic replace
        ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_dir = project_root / ".studio" / "card-backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        backup_card = backup_dir / f"{card_id}_{ts}.card.json"
        _atomic_write_bytes(backup_card, disk_raw)
        receipt = {
            "card_id": card_id,
            "step_path": step_path,
            "previous_etag": current_etag,
            "backed_up_at": ts,
            "backup_file": backup_card.name,
        }
        _atomic_write_bytes(
            backup_dir / f"{card_id}_{ts}.receipt.json",
            (json.dumps(receipt, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
        )
    elif expected_etag is not None:
        return {
            "ok": False,
            "error": "conflict",
            "current_etag": None,
            "disk_card": None,
        }

    new_bytes = (json.dumps(card_data, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    if len(new_bytes) > MAX_CARD_BYTES:
        return {"ok": False, "error": "validation_failed", "errors": [f"card JSON exceeds {MAX_CARD_BYTES} bytes"]}

    _atomic_write_bytes(card_path, new_bytes)

    ws_json_path = project_root / "workspace" / "workspace.json"
    if ws_json_path.is_file():
        try:
            ws_doc = json.loads(ws_json_path.read_text(encoding="utf-8"))
            if isinstance(ws_doc, dict):
                ws_doc["updated"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
                _atomic_write_bytes(
                    ws_json_path,
                    (json.dumps(ws_doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8"),
                )
        except (OSError, json.JSONDecodeError):
            pass

    return {
        "ok": True,
        "card_id": card_id,
        "step_path": step_path,
        "etag": compute_etag(new_bytes),
        "card": card_data,
    }


MAX_CONTEXT_BYTES = 64 * 1024


def _resolve_context_path(project_root: Path, name: str) -> Path:
    if not isinstance(name, str) or name not in CONTEXT_FILES:
        raise ValueError(f"Invalid context file {name!r}; allowed: {list(CONTEXT_FILES)}")
    ctx_root = (project_root / "workspace" / "context").resolve()
    target = (ctx_root / name).resolve()
    if not target.is_relative_to(ctx_root):
        raise ValueError(f"Context path escapes workspace/context: {name!r}")
    return target


def read_context_file(project_root: Path, name: str) -> dict[str, Any]:
    try:
        target = _resolve_context_path(project_root, name)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if not target.is_file():
        return {"ok": True, "name": name, "exists": False, "content": ""}
    return {
        "ok": True,
        "name": name,
        "exists": True,
        "content": target.read_text(encoding="utf-8"),
    }


def write_context_file(project_root: Path, name: str, content: str) -> dict[str, Any]:
    try:
        target = _resolve_context_path(project_root, name)
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    if not isinstance(content, str):
        return {"ok": False, "error": "content must be a string"}
    raw = content.encode("utf-8")
    if len(raw) > MAX_CONTEXT_BYTES:
        return {"ok": False, "error": f"content exceeds {MAX_CONTEXT_BYTES} bytes ({len(raw)} bytes)"}
    for prefix in SECRET_PREFIXES:
        if prefix in content:
            return {"ok": False, "error": f"content rejected: contains forbidden secret prefix {prefix!r}"}
    _atomic_write_bytes(target, raw)
    return {
        "ok": True,
        "name": name,
        "bytes": len(raw),
        "path": str(target.relative_to(project_root)),
    }
