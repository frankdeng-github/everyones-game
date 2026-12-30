#!/usr/bin/env python3
"""Stdlib-only project gap scanner and Voxel Genre Chipset loader."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from wave1_workspace_contracts import CHECKLIST_VERDICTS, PROJECT_STAGES

_KEEP_RE = re.compile(r"^##\s+Keep\b", re.IGNORECASE | re.MULTILINE)
_AVOID_RE = re.compile(r"^##\s+Avoid\b", re.IGNORECASE | re.MULTILINE)
_BRIEF_ID_RE = re.compile(r"\b([FMCL]\d+)\b")
_CHIPSET_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


def _load_json_safe(path: Path) -> Any | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def _scan_gameplay_loop(project_root: Path) -> dict[str, Any]:
    """Check custom blocks/items vs recipes and entities vs drops/models."""
    block_ids: set[str] = set()
    item_ids: set[str] = set()
    recipe_refs: set[str] = set()
    entity_gaps: list[dict[str, str]] = []

    for sub, target in (("blocks", block_ids), ("items", item_ids)):
        d = project_root / "data" / sub
        if d.is_dir():
            for f in sorted(d.glob("*.json")):
                doc = _load_json_safe(f)
                if isinstance(doc, dict) and isinstance(doc.get("id"), str):
                    target.add(doc["id"])
                else:
                    target.add(f.stem)

    recipes_dir = project_root / "data" / "recipes"
    if recipes_dir.is_dir():
        for f in sorted(recipes_dir.glob("*.json")):
            doc = _load_json_safe(f)
            if not isinstance(doc, dict):
                continue
            for key in ("output", "result", "item", "block"):
                val = doc.get(key)
                if isinstance(val, str):
                    recipe_refs.add(val)
            ingredients = doc.get("ingredients")
            if isinstance(ingredients, list):
                for ing in ingredients:
                    if isinstance(ing, str):
                        recipe_refs.add(ing)
                    elif isinstance(ing, dict) and isinstance(ing.get("id"), str):
                        recipe_refs.add(ing["id"])

    entities_dir = project_root / "data" / "entities"
    if entities_dir.is_dir():
        for f in sorted(entities_dir.glob("*.json")):
            doc = _load_json_safe(f)
            if not isinstance(doc, dict):
                continue
            eid = str(doc.get("id") or f.stem)
            if not doc.get("model"):
                entity_gaps.append({"entity_id": eid, "issue": "missing_model"})
            if "drops" not in doc:
                entity_gaps.append({"entity_id": eid, "issue": "missing_drops"})

    unreferenced_blocks = sorted(block_ids - recipe_refs) if recipes_dir.is_dir() else []
    unreferenced_items = sorted(item_ids - recipe_refs) if recipes_dir.is_dir() else []

    return {
        "blocks_count": len(block_ids),
        "items_count": len(item_ids),
        "unreferenced_blocks": unreferenced_blocks,
        "unreferenced_items": unreferenced_items,
        "entity_gaps": entity_gaps,
    }


def scan_project_gaps(project_root: Path) -> dict[str, Any]:
    """Scan a sandboxed project for brief, checklist, gameplay-loop, asset, and delivery gaps."""
    brief_path = project_root / "workspace" / "context" / "brief.md"
    brief_exists = brief_path.is_file()
    brief_text = brief_path.read_text(encoding="utf-8") if brief_exists else ""
    has_keep = bool(_KEEP_RE.search(brief_text)) if brief_exists else False
    has_avoid = bool(_AVOID_RE.search(brief_text)) if brief_exists else False
    brief_item_ids: list[str] = list(dict.fromkeys(_BRIEF_ID_RE.findall(brief_text)))

    ws_root = project_root / "workspace"
    checklist_cards: list[dict[str, Any]] = []
    covered_ids: set[str] = set()
    verdict_counts: dict[str, int] = {v: 0 for v in CHECKLIST_VERDICTS}
    failing_items: list[dict[str, str]] = []
    human_playtested = False

    if ws_root.is_dir():
        for card_file in sorted(ws_root.rglob("*.card.json")):
            doc = _load_json_safe(card_file)
            if not isinstance(doc, dict) or doc.get("template") != "checklist":
                continue
            if doc.get("human_playtested") is True:
                human_playtested = True
            items = doc.get("items") or []
            checklist_cards.append({
                "path": str(card_file.relative_to(project_root)),
                "title": doc.get("title", ""),
                "human_playtested": bool(doc.get("human_playtested", False)),
                "item_count": len(items) if isinstance(items, list) else 0,
            })
            if isinstance(items, list):
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    bid = item.get("brief_item_id")
                    if isinstance(bid, str) and bid:
                        covered_ids.add(bid)
                    verdict = item.get("verdict", "not_assessed")
                    if verdict in verdict_counts:
                        verdict_counts[verdict] += 1
                    if verdict in ("missing", "broken", "not_assessed"):
                        failing_items.append({
                            "id": str(item.get("id", "")),
                            "brief_item_id": str(bid or ""),
                            "verdict": str(verdict),
                        })

    uncovered_brief_items = [bid for bid in brief_item_ids if bid not in covered_ids]
    assets_manifest_exists = (project_root / "assets" / "manifest.json").is_file()
    delivery_manifest_exists = (project_root / "delivery.manifest.json").is_file()
    gameplay_loop = _scan_gameplay_loop(project_root)

    brief_ready = brief_exists and has_keep and has_avoid and len(brief_item_ids) > 0
    has_blocking_verdicts = verdict_counts["missing"] > 0 or verdict_counts["broken"] > 0

    if not brief_ready:
        stage = "concept"
    elif not checklist_cards or uncovered_brief_items or has_blocking_verdicts:
        stage = "brief_ready"
    elif not assets_manifest_exists or verdict_counts["not_assessed"] > 0:
        stage = "vertical_slice"
    elif not human_playtested:
        stage = "playtest_pending"
    else:
        stage = "ready_for_export"

    assert stage in PROJECT_STAGES

    next_steps: list[dict[str, Any]] = []
    if not brief_exists:
        next_steps.append({"priority": 1, "action": "Create workspace/context/brief.md", "reason": "No game brief found."})
    else:
        if not has_keep or not has_avoid:
            next_steps.append({"priority": 1, "action": "Add ## Keep and ## Avoid sections to brief.md", "reason": "Guardrails missing."})
        if not brief_item_ids:
            next_steps.append({"priority": 1, "action": "Add F*/M*/C*/L* item IDs to brief.md", "reason": "No trackable slice items found."})
    if brief_ready and not checklist_cards:
        next_steps.append({"priority": 2, "action": "Create a checklist workspace card", "reason": "No checklist card tracks brief items."})
    if uncovered_brief_items:
        next_steps.append({"priority": 2, "action": f"Cover brief items in checklist: {', '.join(uncovered_brief_items)}", "reason": "Uncovered brief items remain."})
    if has_blocking_verdicts:
        next_steps.append({"priority": 2, "action": "Resolve missing/broken checklist verdicts", "reason": "Checklist has failing items."})
    if not assets_manifest_exists:
        next_steps.append({"priority": 3, "action": "Generate assets/manifest.json", "reason": "Asset manifest missing."})
    if not human_playtested and brief_ready:
        next_steps.append({"priority": 4, "action": "Run human playtest and set human_playtested=true on checklist card", "reason": "Playtest sign-off pending."})
    if not delivery_manifest_exists:
        next_steps.append({"priority": 5, "action": "Build delivery.manifest.json for final handoff", "reason": "Delivery manifest missing."})

    next_steps.sort(key=lambda s: s["priority"])

    return {
        "ok": True,
        "stage": stage,
        "brief": {
            "exists": brief_exists,
            "has_keep": has_keep,
            "has_avoid": has_avoid,
            "item_ids": brief_item_ids,
        },
        "checklist": {
            "cards_count": len(checklist_cards),
            "cards": checklist_cards,
            "human_playtested": human_playtested,
            "covered_item_ids": sorted(covered_ids),
            "uncovered_brief_items": uncovered_brief_items,
            "verdict_counts": verdict_counts,
            "failing_items": failing_items,
        },
        "gameplay_loop": gameplay_loop,
        "manifests": {
            "assets_manifest_exists": assets_manifest_exists,
            "delivery_manifest_exists": delivery_manifest_exists,
        },
        "next_steps": next_steps,
    }


def _chipsets_dir(repo_root: Path) -> Path | None:
    candidates = (
        repo_root / ".agents" / "skills" / "game-concept-and-brief" / "references" / "chipsets",
        repo_root / "references" / "voxel_chipsets",
    )
    for c in candidates:
        if (c / "index.json").is_file():
            return c
    return None


def list_voxel_chipsets(repo_root: Path) -> dict[str, Any]:
    """List available Voxel Genre Chipsets metadata, gracefully handling missing/empty index."""
    cdir = _chipsets_dir(repo_root)
    if cdir is None:
        return {"ok": True, "chipsets": []}
    doc = _load_json_safe(cdir / "index.json")
    if isinstance(doc, dict) and isinstance(doc.get("chipsets"), list):
        return {"ok": True, "chipsets": doc["chipsets"]}
    if isinstance(doc, list):
        return {"ok": True, "chipsets": doc}
    return {"ok": True, "chipsets": []}


def get_voxel_chipset(repo_root: Path, chipset_id: str) -> dict[str, Any]:
    """Load one Voxel Genre Chipset sheet on demand."""
    if not isinstance(chipset_id, str) or not _CHIPSET_ID_RE.match(chipset_id):
        return {"ok": False, "error": f"Invalid chipset_id: {chipset_id!r}"}
    cdir = _chipsets_dir(repo_root)
    if cdir is None:
        return {"ok": False, "error": f"Chipset not found: {chipset_id!r}"}
    target = (cdir / f"{chipset_id}.md").resolve()
    if not target.is_relative_to(cdir.resolve()) or not target.is_file():
        json_target = (cdir / f"{chipset_id}.json").resolve()
        if json_target.is_relative_to(cdir.resolve()) and json_target.is_file():
            return {"ok": True, "chipset_id": chipset_id, "content": json_target.read_text(encoding="utf-8")}
        return {"ok": False, "error": f"Chipset not found: {chipset_id!r}"}
    return {"ok": True, "chipset_id": chipset_id, "content": target.read_text(encoding="utf-8")}
