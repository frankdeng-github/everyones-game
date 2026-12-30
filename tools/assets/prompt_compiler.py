#!/usr/bin/env python3
"""Unified 3-layer art prompt compiler, Style Bible parser, and Asset Spec store."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.assets.wave1_workspace_contracts import SECRET_PREFIXES  # noqa: E402

ART_SPECS_FORMAT = "eg-art-specs"
ART_SPECS_VERSION = 1
DEFAULT_CHIPSET_ID = "sunlit-cedar-voxel"

VALID_VIEW_MODES: tuple[str, ...] = ("single_3d", "turnaround_sheet", "whitebox_paint")
VALID_ASSET_KINDS: tuple[str, ...] = ("entity_concept", "block_texture", "entity_sprite", "item_icon")
SPEC_FIELDS: tuple[str, ...] = (
    "asset_kind",
    "view_mode",
    "archetype",
    "silhouette",
    "outfit_gear",
    "palette",
    "materials",
    "signature_props",
    "mood",
    "extra_notes",
    "manual_override",
    "custom_prompt",
)

_CHIPSET_ID_RE = re.compile(r"^[a-z0-9-]+$")
_ASSET_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$")

_STYLE_HEADING_MAP: dict[str, str] = {
    "style chipset": "chipset_id",
    "art direction": "art_direction",
    "proportions & silhouette": "proportions",
    "palette": "palette",
    "materials & lighting": "materials_lighting",
    "avoid": "avoid",
}


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".eg_tmp_", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def _atomic_write_json(path: Path, payload: Any) -> None:
    raw = (json.dumps(payload, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    _atomic_write_bytes(path, raw)


def _check_no_secrets(value: Any, ctx: str = "payload") -> None:
    if isinstance(value, str):
        for prefix in SECRET_PREFIXES:
            if prefix in value:
                raise ValueError(f"Secret-like token prefix {prefix!r} is not allowed in {ctx}")
    elif isinstance(value, dict):
        for k, v in value.items():
            _check_no_secrets(v, f"{ctx}.{k}")
    elif isinstance(value, list):
        for idx, item in enumerate(value):
            _check_no_secrets(item, f"{ctx}[{idx}]")


def _chipsets_dir(repo_root: Path = REPO_ROOT) -> Path:
    return repo_root / ".agents" / "skills" / "art-prompt-direction" / "references" / "style_chipsets"


def list_style_chipsets(repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    cdir = _chipsets_dir(repo_root)
    idx_path = cdir / "index.json"
    if not idx_path.is_file():
        return {"ok": True, "chipsets": []}
    doc = json.loads(idx_path.read_text(encoding="utf-8"))
    chipsets = doc.get("chipsets") if isinstance(doc, dict) else []
    return {"ok": True, "chipsets": chipsets if isinstance(chipsets, list) else []}


def get_style_chipset(chipset_id: str, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    cid = str(chipset_id or "").strip()
    if not _CHIPSET_ID_RE.match(cid):
        return {"ok": False, "error": f"Invalid chipset_id: {chipset_id!r}"}
    target = (_chipsets_dir(repo_root) / f"{cid}.md").resolve()
    if not target.is_file():
        return {"ok": False, "error": f"Style chipset not found: {cid!r}"}
    content = target.read_text(encoding="utf-8")
    parsed = parse_style_markdown(content, repo_root=repo_root, _fallback_chipset=False)
    return {
        "ok": True,
        "chipset_id": cid,
        "content": content,
        "parsed": parsed,
    }


def _default_style_fields(chipset_id: str = DEFAULT_CHIPSET_ID, repo_root: Path = REPO_ROOT) -> dict[str, str]:
    cid = chipset_id if _CHIPSET_ID_RE.match(chipset_id or "") else DEFAULT_CHIPSET_ID
    target = _chipsets_dir(repo_root) / f"{cid}.md"
    if not target.is_file():
        target = _chipsets_dir(repo_root) / f"{DEFAULT_CHIPSET_ID}.md"
    if target.is_file():
        raw = target.read_text(encoding="utf-8")
        parsed = _parse_markdown_sections(raw)
        return {
            "chipset_id": parsed.get("chipset_id") or cid,
            "art_direction": parsed.get("art_direction") or "Sunlit Cedar & Terracotta Fieldcraft voxel style",
            "proportions": parsed.get("proportions") or "1:2.5 chunky stylized voxel proportions",
            "palette": parsed.get("palette") or "warm cedar brown, terracotta clay, sunlit sage green",
            "materials_lighting": parsed.get("materials_lighting") or "matte painted voxel surfaces, flat even studio lighting",
            "avoid": parsed.get("avoid") or "photorealistic skin, glossy plastic, blurry details, text, watermark",
        }
    return {
        "chipset_id": DEFAULT_CHIPSET_ID,
        "art_direction": "Sunlit Cedar & Terracotta Fieldcraft voxel style",
        "proportions": "1:2.5 chunky stylized voxel proportions",
        "palette": "warm cedar brown, terracotta clay, sunlit sage green",
        "materials_lighting": "matte painted voxel surfaces, flat even studio lighting",
        "avoid": "photorealistic skin, glossy plastic, blurry details, text, watermark",
    }


def _parse_markdown_sections(raw: str) -> dict[str, str]:
    sections: dict[str, str] = {}
    current_key: str | None = None
    buf: list[str] = []
    freeform_lines: list[str] = []

    def _flush() -> None:
        if current_key is not None:
            text = "\n".join(buf).strip()
            if text:
                sections[current_key] = text

    for line in raw.splitlines():
        stripped = line.strip()
        if stripped.startswith("## "):
            _flush()
            buf = []
            heading = stripped[3:].strip().lower()
            current_key = _STYLE_HEADING_MAP.get(heading)
            continue
        if current_key is not None:
            buf.append(line)
        elif stripped and not stripped.startswith("# "):
            freeform_lines.append(stripped.lstrip("- ").strip())

    _flush()
    if "art_direction" not in sections and freeform_lines:
        sections["art_direction"] = "; ".join(freeform_lines)
    return sections


def parse_style_markdown(
    raw: str,
    *,
    repo_root: Path = REPO_ROOT,
    _fallback_chipset: bool = True,
) -> dict[str, str]:
    parsed = _parse_markdown_sections(raw or "")
    cid = (parsed.get("chipset_id") or "").strip() or DEFAULT_CHIPSET_ID
    if _fallback_chipset:
        defaults = _default_style_fields(cid, repo_root=repo_root)
    else:
        defaults = {
            "chipset_id": cid,
            "art_direction": "",
            "proportions": "",
            "palette": "",
            "materials_lighting": "",
            "avoid": "",
        }
    out: dict[str, str] = {}
    for key in ("chipset_id", "art_direction", "proportions", "palette", "materials_lighting", "avoid"):
        val = (parsed.get(key) or "").strip()
        out[key] = val if val else defaults[key]
    return out


def render_style_markdown(
    chipset_id: str,
    overrides: dict[str, Any] | None = None,
    repo_root: Path = REPO_ROOT,
) -> str:
    cid = str(chipset_id or DEFAULT_CHIPSET_ID).strip()
    if not _CHIPSET_ID_RE.match(cid):
        raise ValueError(f"Invalid chipset_id: {chipset_id!r}")
    base = _default_style_fields(cid, repo_root=repo_root)
    ov = overrides or {}
    _check_no_secrets(ov, "style_overrides")
    for key in ("art_direction", "proportions", "palette", "materials_lighting", "avoid"):
        if key in ov and str(ov[key]).strip():
            base[key] = str(ov[key]).strip()
    title = cid.replace("-", " ").title()
    return (
        f"# Style Bible: {title}\n\n"
        f"## Style Chipset\n{cid}\n\n"
        f"## Art Direction\n{base['art_direction']}\n\n"
        f"## Proportions & Silhouette\n{base['proportions']}\n\n"
        f"## Palette\n{base['palette']}\n\n"
        f"## Materials & Lighting\n{base['materials_lighting']}\n\n"
        f"## Avoid\n{base['avoid']}\n"
    )


def load_style_bible(root: Path, repo_root: Path = REPO_ROOT) -> dict[str, Any]:
    proj_style = root / "workspace" / "context" / "style.md"
    repo_style = repo_root / "workspace" / "context" / "style.md"
    source = "default_chipset"
    raw = ""
    if proj_style.is_file():
        raw = proj_style.read_text(encoding="utf-8")
        source = "project_style_md"
    elif repo_style.is_file():
        raw = repo_style.read_text(encoding="utf-8")
        source = "repo_style_md"
    parsed = parse_style_markdown(raw, repo_root=repo_root)
    return {**parsed, "source": source, "raw": raw}


def apply_style_chipset(
    root: Path,
    chipset_id: str,
    overrides: dict[str, Any] | None = None,
    repo_root: Path = REPO_ROOT,
) -> dict[str, Any]:
    res = get_style_chipset(chipset_id, repo_root=repo_root)
    if not res.get("ok"):
        raise ValueError(res.get("error") or f"Unknown chipset: {chipset_id}")
    md = render_style_markdown(chipset_id, overrides=overrides, repo_root=repo_root)
    target = root / "workspace" / "context" / "style.md"
    _atomic_write_bytes(target, md.encode("utf-8"))
    bible = load_style_bible(root, repo_root=repo_root)
    return {"ok": True, "path": str(target), "style_bible": bible}


def _read_specs_file(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {}
    items = doc.get("items") if isinstance(doc, dict) else None
    if not isinstance(items, dict):
        return {}
    return {str(k): dict(v) for k, v in items.items() if isinstance(v, dict)}


def load_art_specs(root: Path, repo_root: Path = REPO_ROOT) -> dict[str, dict[str, Any]]:
    merged: dict[str, dict[str, Any]] = {}
    if root.resolve() != repo_root.resolve():
        merged.update(_read_specs_file(repo_root / "workspace" / "context" / "art_specs.json"))
    merged.update(_read_specs_file(root / "workspace" / "context" / "art_specs.json"))
    return merged


def load_entity_record(root: Path, entity_key: str, repo_root: Path = REPO_ROOT) -> dict[str, Any] | None:
    clean = str(entity_key or "").strip()
    if not clean:
        return None
    proj_ent = root / "entities" / f"{clean}.json"
    if proj_ent.is_file():
        try:
            obj = json.loads(proj_ent.read_text(encoding="utf-8"))
            if isinstance(obj, dict):
                return obj
        except Exception:
            pass
    for base in (root, repo_root):
        ent_file = base / "data" / "entities.json"
        if ent_file.is_file():
            try:
                arr = json.loads(ent_file.read_text(encoding="utf-8"))
                if isinstance(arr, list):
                    for ent in arr:
                        if not isinstance(ent, dict):
                            continue
                        if ent.get("key") == clean or ent.get("model") == clean or ent.get("sprite") == clean:
                            return ent
            except Exception:
                pass
        if base.resolve() == repo_root.resolve():
            break
    return None


def derive_entity_spec(ent: dict[str, Any]) -> dict[str, Any]:
    name = str(ent.get("name") or ent.get("key") or "Character").strip()
    key = str(ent.get("key") or "").strip().lower()
    cat = str(ent.get("category") or "creature").strip().lower()
    faction = str(ent.get("faction") or "neutral").strip().lower()
    h = float(ent.get("height") or 1.6)
    w = float(ent.get("width") or 0.6)
    biomes = [str(b) for b in ((ent.get("spawn_rules") or {}).get("biomes") or []) if b]
    drops = [str(d.get("item")) for d in (ent.get("drops") or []) if isinstance(d, dict) and d.get("item")]

    if cat == "player":
        archetype = f"frontier explorer hero ({name})"
        outfit = "layered field tunic, sturdy leather belt and boots, compact travel pack"
        props = "compact frontier pickaxe or wooden sword"
        mood = "determined, approachable frontier adventurer"
    elif cat == "companion":
        archetype = f"compact helpful companion ({name})"
        outfit = "rounded mechanical or spirit chassis with warm lantern visor"
        props = "tiny glowing beacon core"
        mood = "friendly, curious, loyal"
    elif cat == "npc":
        archetype = f"camp villager NPC ({name})"
        outfit = "weathered woven tunic, utility apron or cloak, simple travel hat"
        props = "carved wooden walking staff or lantern"
        mood = "welcoming, wise, grounded"
    elif cat == "monster":
        archetype = f"hostile {key.replace('_', ' ')} monster ({name})"
        outfit = "rugged weathered leather straps or natural stone/hide plating"
        props = "crude melee weapon or natural claws"
        mood = "alert, menacing, readable silhouette"
    else:
        archetype = f"wild voxel creature ({name})"
        outfit = "natural stylized hide, fur, or translucent gel body"
        props = "none"
        mood = "lively, readable wildlife"

    ratio_note = "tall broad-shouldered build" if h >= 1.8 and w >= 0.8 else ("compact stout build" if h <= 1.2 else "balanced 1:2.5 voxel proportions")
    biome_palette = f"natural tones suited to {', '.join(biomes)}" if biomes else "warm earthy tones with clear accent contrast"
    drop_hint = f"subtle visual motif referencing {', '.join(drops[:2])}" if drops else ""
    extra = "; ".join(p for p in (f"faction: {faction}", drop_hint) if p)

    return {
        "asset_kind": "entity_concept",
        "view_mode": "single_3d",
        "archetype": archetype,
        "silhouette": ratio_note,
        "outfit_gear": outfit,
        "palette": biome_palette,
        "materials": "matte painted voxel surfaces with crisp color blocking",
        "signature_props": props,
        "mood": mood,
        "extra_notes": extra,
        "manual_override": False,
        "custom_prompt": "",
    }


def _resolve_spec_entry(
    root: Path,
    asset_id: str,
    kind: str,
    ent: dict[str, Any] | None,
    repo_root: Path,
) -> tuple[str, dict[str, Any], str]:
    specs = load_art_specs(root, repo_root=repo_root)
    candidates = [asset_id]
    if asset_id.startswith("concept_") and len(asset_id) > 8:
        candidates.append(asset_id[8:])
    if ent:
        for k in (ent.get("key"), ent.get("model"), ent.get("sprite")):
            if k and str(k) not in candidates:
                candidates.append(str(k))
    for cand in candidates:
        if cand in specs:
            return cand, dict(specs[cand]), "art_specs"
    if ent is not None:
        return str(ent.get("key") or asset_id), derive_entity_spec(ent), "derived_entity"
    return asset_id, {"asset_kind": kind, "view_mode": "single_3d"}, "default"


def upsert_art_spec(
    root: Path,
    asset_id: str,
    spec: dict[str, Any],
    *,
    sync_entity: bool = False,
    repo_root: Path = REPO_ROOT,
) -> dict[str, Any]:
    clean_id = str(asset_id or "").strip()
    if not _ASSET_ID_RE.match(clean_id):
        raise ValueError(f"Invalid asset_id: {asset_id!r}")
    if not isinstance(spec, dict):
        raise ValueError("spec must be a JSON object")
    _check_no_secrets(spec, f"art_specs[{clean_id}]")

    if "view_mode" in spec and spec["view_mode"] and spec["view_mode"] not in VALID_VIEW_MODES:
        raise ValueError(f"Invalid view_mode: {spec['view_mode']!r}")

    specs_path = root / "workspace" / "context" / "art_specs.json"
    if specs_path.is_file():
        doc = json.loads(specs_path.read_text(encoding="utf-8"))
        if not isinstance(doc, dict):
            doc = {}
    else:
        doc = {}

    items = doc.get("items")
    if not isinstance(items, dict):
        items = {}

    ent = load_entity_record(root, clean_id, repo_root=repo_root)
    _, base_spec, _ = _resolve_spec_entry(root, clean_id, str(spec.get("asset_kind") or "entity_concept"), ent, repo_root)
    merged = dict(base_spec)
    for field in SPEC_FIELDS:
        if field in spec:
            val = spec[field]
            if field == "manual_override":
                merged[field] = bool(val)
            else:
                merged[field] = str(val or "").strip()

    items[clean_id] = merged
    out_doc = {
        "format": ART_SPECS_FORMAT,
        "version": ART_SPECS_VERSION,
        "items": items,
    }
    _atomic_write_json(specs_path, out_doc)

    compiled = compile_prompt(root, clean_id, kind=merged.get("asset_kind") or "entity_concept", repo_root=repo_root)

    synced_entity = False
    if sync_entity:
        ent_file = root / "data" / "entities.json"
        if ent_file.is_file():
            try:
                entities = json.loads(ent_file.read_text(encoding="utf-8"))
                if isinstance(entities, list):
                    for row in entities:
                        if isinstance(row, dict) and row.get("key") == clean_id:
                            row["art_prompt"] = compiled["prompt"]
                            synced_entity = True
                            break
                    if synced_entity:
                        _atomic_write_json(ent_file, entities)
            except Exception:
                synced_entity = False

    return {
        "ok": True,
        "asset_id": clean_id,
        "spec": merged,
        "synced_entity": synced_entity,
        "compiled": compiled,
    }


def _dedup_join(parts: list[str], sep: str = ", ") -> str:
    seen: set[str] = set()
    out: list[str] = []
    for p in parts:
        clean = str(p or "").strip().strip(",;")
        if not clean:
            continue
        low = clean.lower()
        if low in seen:
            continue
        seen.add(low)
        out.append(clean)
    return sep.join(out)


def compile_prompt(
    root: Path,
    asset_id: str,
    *,
    kind: str = "entity_concept",
    view_mode: str | None = None,
    spec_override: dict[str, Any] | None = None,
    style_md_override: str | None = None,
    item_meta: dict[str, Any] | None = None,
    visual_hint: str | None = None,
    repo_root: Path = REPO_ROOT,
) -> dict[str, Any]:
    clean_id = str(asset_id or "").strip()
    asset_kind = kind if kind in VALID_ASSET_KINDS else "entity_concept"
    if style_md_override is not None:
        style_bible = {**parse_style_markdown(style_md_override, repo_root=repo_root), "source": "override"}
    else:
        style_bible = load_style_bible(root, repo_root=repo_root)

    ent = load_entity_record(root, clean_id, repo_root=repo_root)
    if ent is None and item_meta and item_meta.get("entity_key"):
        ent = load_entity_record(root, str(item_meta["entity_key"]), repo_root=repo_root)

    resolved_key, spec, spec_source = _resolve_spec_entry(root, clean_id, asset_kind, ent, repo_root)
    if isinstance(spec_override, dict):
        for field in SPEC_FIELDS:
            if field in spec_override:
                val = spec_override[field]
                spec[field] = bool(val) if field == "manual_override" else str(val or "").strip()

    chosen_view = (view_mode or spec.get("view_mode") or "single_3d").strip()
    if chosen_view not in VALID_VIEW_MODES:
        chosen_view = "single_3d"

    warnings: list[str] = []
    compat = {
        "single_image_3d": False,
        "palette_extract": False,
        "whitebox_projection": False,
        "turnaround_reference": False,
    }
    aspect_ratio = "1:1"

    display_name = (
        (item_meta or {}).get("name")
        or (ent or {}).get("name")
        or clean_id
    )

    if asset_kind == "block_texture":
        face = str((item_meta or {}).get("face") or "").strip()
        face_label = f", {face} face" if face in ("top", "side", "bottom") else ""
        subject = (
            f"HD-2D pixel art seamless 16x16 block texture for '{display_name}' ({clean_id}{face_label}): {visual_hint}"
            if visual_hint
            else f"HD-2D pixel art seamless 16x16 block texture for '{display_name}' ({clean_id}{face_label}), strictly depict this specific material and color palette only"
        )
        shell = "crisp 16x16 pixel grid, orthographic flat seamless tile, rich pixel shading, no text, no border"
        negative = _dedup_join(["blurry", "3D perspective", "text", "border", style_bible["avoid"]])
        auto_prompt = _dedup_join([subject, f"style palette: {style_bible['palette']}", shell], sep=". ") + "."

    elif asset_kind == "entity_sprite":
        aspect_ratio = "2:3"
        desc = _dedup_join([spec.get("archetype") or str(display_name), spec.get("outfit_gear", ""), spec.get("palette", "")])
        shell = "HD-2D 16x24 pixel art character sprite, front-facing idle pose, crisp pixel grid, solid flat background, no text"
        negative = _dedup_join(["blurry", "photorealistic", "text", "watermark", style_bible["avoid"]])
        auto_prompt = _dedup_join([f"Character sprite for '{display_name}' ({clean_id}): {desc}", shell], sep=". ") + "."

    elif asset_kind == "item_icon":
        desc = _dedup_join([spec.get("archetype") or str(display_name), spec.get("materials", ""), spec.get("palette", "")])
        shell = "HD-2D pixel art 16x16 inventory item icon, centered readable silhouette, crisp pixel grid, solid flat background, no text"
        negative = _dedup_join(["blurry", "text", "border", "cluttered background", style_bible["avoid"]])
        auto_prompt = _dedup_join([f"Inventory item icon for '{display_name}' ({clean_id}): {desc}", shell], sep=". ") + "."

    else:
        # entity_concept
        char_core = _dedup_join([
            spec.get("archetype") or f"stylized voxel game character '{display_name}'",
            spec.get("silhouette", ""),
            spec.get("outfit_gear", ""),
            f"props: {spec['signature_props']}" if spec.get("signature_props") and spec.get("signature_props").lower() != "none" else "",
            f"palette: {spec['palette']}" if spec.get("palette") else "",
            f"materials: {spec['materials']}" if spec.get("materials") else "",
            f"mood: {spec['mood']}" if spec.get("mood") else "",
            spec.get("extra_notes", ""),
        ])

        if chosen_view == "turnaround_sheet":
            aspect_ratio = "16:9"
            compat["turnaround_reference"] = True
            warnings.append(
                "三视图设定表包含多个视角小人，请勿直接喂给单图生 3D API（Tripo3D/Meshy/Hunyuan3D/TRELLIS），否则容易生成粘连模型；请切回「单图 3D 建模图 (1:1)」或仅作人工/蓝图参考。"
            )
            framing = (
                "Orthographic 3-view character turnaround reference sheet showing front view, left side profile view, "
                "and back view side by side in exact horizontal alignment with identical head-to-foot height, neutral symmetrical A-pose"
            )
            lighting = "flat even studio lighting, clean solid neutral light-grey background, no ground shadow"
            negative = _dedup_join([
                "perspective distortion",
                "mismatched heights between views",
                "text labels",
                "callout lines",
                "watermark",
                "floor shadow",
                style_bible["avoid"],
            ])
        elif chosen_view == "whitebox_paint":
            aspect_ratio = "16:9"
            compat["whitebox_projection"] = True
            warnings.append(
                "白模 5 视图涂装提示词专用于 Phase B 体素皮肤反投（entity_project_voxel_skin），需搭配 voxel_whitebox_render 生成的正交白模底图使用。"
            )
            framing = (
                "Orthographic 5-view voxel character skin texture paint-over strictly aligned to the provided white-box guide sheet "
                "(front, back, left, right, top panels), preserve exact blocky box silhouettes and panel layout with zero geometry expansion, "
                "keep #FF00FF magenta key background completely untouched"
            )
            lighting = "crisp 32 px/m pixel-art surface texture detail, flat unlit albedo colors without baked directional shadows"
            negative = _dedup_join([
                "altering block silhouettes",
                "bleeding outside panel bounds",
                "modifying #FF00FF magenta background",
                "baked drop shadows",
                "photorealistic lighting",
                "text",
                style_bible["avoid"],
            ])
        else:
            aspect_ratio = "1:1"
            compat["single_image_3d"] = True
            compat["palette_extract"] = True
            framing = (
                "Single isolated full-body 3D game character, centered in frame with generous margin, front 3/4 view, "
                "neutral symmetrical A-pose with arms relaxed and clearly separated from torso, legs slightly apart, "
                "full figure visible from head to boots with no cropping"
            )
            lighting = "flat even diffuse studio lighting, no cast floor shadow, no pedestal or base, clean solid neutral light-grey background"
            negative = _dedup_join([
                "multiple characters",
                "turnaround sheet",
                "split panels",
                "floor shadow",
                "pedestal",
                "text",
                "watermark",
                style_bible["avoid"],
            ])

        style_clause = _dedup_join([style_bible["art_direction"], style_bible["proportions"], style_bible["materials_lighting"]])
        auto_prompt = (
            f"{framing}. Subject: {char_core}. Style: {style_clause}. Lighting & background: {lighting}. "
            f"Strictly avoid: {negative}."
        )

    is_manual = bool(spec.get("manual_override")) and bool(str(spec.get("custom_prompt") or "").strip())
    final_prompt = str(spec["custom_prompt"]).strip() if is_manual else auto_prompt

    return {
        "ok": True,
        "asset_id": clean_id,
        "resolved_key": resolved_key,
        "kind": asset_kind,
        "view_mode": chosen_view,
        "aspect_ratio": aspect_ratio,
        "prompt": final_prompt,
        "compiled_auto_prompt": auto_prompt,
        "negative_prompt": negative,
        "manual_override": is_manual,
        "spec": spec,
        "spec_source": spec_source,
        "style_bible": {
            "chipset_id": style_bible["chipset_id"],
            "source": style_bible["source"],
            "art_direction": style_bible["art_direction"],
            "proportions": style_bible["proportions"],
            "palette": style_bible["palette"],
            "materials_lighting": style_bible["materials_lighting"],
            "avoid": style_bible["avoid"],
        },
        "pipeline_compatibility": compat,
        "warnings": warnings,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Unified 3-layer art prompt compiler.")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("list-chipsets")

    p_gc = sub.add_parser("get-chipset")
    p_gc.add_argument("--id", required=True)

    p_ac = sub.add_parser("apply-chipset")
    p_ac.add_argument("--root", type=Path, default=REPO_ROOT)
    p_ac.add_argument("--id", required=True)
    p_ac.add_argument("--overrides-json", default=None)

    p_gs = sub.add_parser("get-spec")
    p_gs.add_argument("--root", type=Path, default=REPO_ROOT)
    p_gs.add_argument("--asset-id", default=None)
    p_gs.add_argument("--kind", default="entity_concept")
    p_gs.add_argument("--view-mode", default=None)

    p_us = sub.add_parser("upsert-spec")
    p_us.add_argument("--root", type=Path, default=REPO_ROOT)
    p_us.add_argument("--asset-id", required=True)
    p_us.add_argument("--spec-json", required=True)
    p_us.add_argument("--sync-entity", action="store_true")

    p_cp = sub.add_parser("compile")
    p_cp.add_argument("--root", type=Path, default=REPO_ROOT)
    p_cp.add_argument("--asset-id", required=True)
    p_cp.add_argument("--kind", default="entity_concept")
    p_cp.add_argument("--view-mode", default=None)
    p_cp.add_argument("--spec-json", default=None)
    p_cp.add_argument("--style-md-file", type=Path, default=None)

    args = parser.parse_args(argv)
    try:
        if args.command == "list-chipsets":
            res = list_style_chipsets(REPO_ROOT)
        elif args.command == "get-chipset":
            res = get_style_chipset(args.id, REPO_ROOT)
        elif args.command == "apply-chipset":
            ov = json.loads(args.overrides_json) if args.overrides_json else None
            res = apply_style_chipset(args.root.resolve(), args.id, overrides=ov, repo_root=REPO_ROOT)
        elif args.command == "get-spec":
            target_root = args.root.resolve()
            if args.asset_id:
                res = compile_prompt(
                    target_root,
                    args.asset_id,
                    kind=args.kind,
                    view_mode=args.view_mode,
                    repo_root=REPO_ROOT,
                )
            else:
                res = {
                    "ok": True,
                    "style_bible": load_style_bible(target_root, repo_root=REPO_ROOT),
                    "items": load_art_specs(target_root, repo_root=REPO_ROOT),
                }
        elif args.command == "upsert-spec":
            spec_obj = json.loads(args.spec_json)
            res = upsert_art_spec(
                args.root.resolve(),
                args.asset_id,
                spec_obj,
                sync_entity=args.sync_entity,
                repo_root=REPO_ROOT,
            )
        else:
            spec_ov = json.loads(args.spec_json) if args.spec_json else None
            style_ov = args.style_md_file.read_text(encoding="utf-8") if args.style_md_file else None
            res = compile_prompt(
                args.root.resolve(),
                args.asset_id,
                kind=args.kind,
                view_mode=args.view_mode,
                spec_override=spec_ov,
                style_md_override=style_ov,
                repo_root=REPO_ROOT,
            )
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1

    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0 if res.get("ok", True) else 1


if __name__ == "__main__":
    sys.exit(main())
