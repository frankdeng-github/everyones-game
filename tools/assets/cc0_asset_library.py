#!/usr/bin/env python3
"""CC0 Game Asset Library (Poly Haven, ambientCG, Kenney, Local Catalog) with normalization & attribution."""

from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import entity_3d_pipeline  # noqa: E402
from phase_c_contracts import DEFAULT_PRESERVE_RIG, PRESERVE_RIG_MODES  # noqa: E402
from sync_assets import atomic_write_bytes, is_power_of_two, load_manifest, save_manifest  # noqa: E402

POLYHAVEN_API_BASE = os.environ.get("EG_POLYHAVEN_API_URL", "https://api.polyhaven.com").rstrip("/")
AMBIENTCG_API_BASE = os.environ.get("EG_AMBIENTCG_API_URL", "https://ambientcg.com/api/v2").rstrip("/")
USER_AGENT = "everyones-game/1.0 (https://github.com/everyones-game)"
MAX_DOWNLOAD_BYTES = 64 * 1024 * 1024
_CACHE_TTL_SEC = 900.0
_SLUG_RE = re.compile(r"^[a-z0-9_]+$")
HDRI_RESOLUTIONS: tuple[str, ...] = ("1k", "2k", "4k")
HDRI_EXTS: tuple[str, ...] = (".hdr", ".exr", ".jpg", ".jpeg")

# Curated offline metadata fallback for Poly Haven CC0 HDRI skies when network/API is unavailable.
POLYHAVEN_HDRI_OFFLINE_CATALOG: list[dict[str, Any]] = [
    {
        "asset_id": "sunflowers_puresky",
        "name": "Sunflowers (Pure Sky)",
        "kind": "hdri",
        "categories": ["skies", "outdoor", "clear", "day"],
        "tags": ["sky", "sunny", "day", "meadow", "warm", "puresky", "clear"],
        "license": "CC0-1.0",
        "author": "Jarod Guest & Sergej Majboroda",
        "source": "polyhaven",
        "source_url": "https://polyhaven.com/a/sunflowers_puresky",
        "resolutions": ["1k", "2k", "4k"],
    },
    {
        "asset_id": "kloppenheim_06_puresky",
        "name": "Kloppenheim 06 (Pure Sky)",
        "kind": "hdri",
        "categories": ["skies", "outdoor", "sunrise-sunset", "golden hour"],
        "tags": ["sky", "sunset", "dusk", "golden", "clouds", "warm", "puresky"],
        "license": "CC0-1.0",
        "author": "Greg Zaal & Jarod Guest",
        "source": "polyhaven",
        "source_url": "https://polyhaven.com/a/kloppenheim_06_puresky",
        "resolutions": ["1k", "2k", "4k"],
    },
    {
        "asset_id": "kloofendal_48d_partly_cloudy_puresky",
        "name": "Kloofendal 48d Partly Cloudy (Pure Sky)",
        "kind": "hdri",
        "categories": ["skies", "outdoor", "partly cloudy", "day"],
        "tags": ["sky", "clouds", "day", "bright", "cedar", "puresky"],
        "license": "CC0-1.0",
        "author": "Greg Zaal & Jarod Guest",
        "source": "polyhaven",
        "source_url": "https://polyhaven.com/a/kloofendal_48d_partly_cloudy_puresky",
        "resolutions": ["1k", "2k", "4k"],
    },
    {
        "asset_id": "meadow_2",
        "name": "Meadow 2",
        "kind": "hdri",
        "categories": ["outdoor", "nature", "midday"],
        "tags": ["meadow", "grass", "field", "forest", "nature", "sunlit"],
        "license": "CC0-1.0",
        "author": "Greg Zaal",
        "source": "polyhaven",
        "source_url": "https://polyhaven.com/a/meadow_2",
        "resolutions": ["1k", "2k", "4k"],
    },
    {
        "asset_id": "evening_road_01_puresky",
        "name": "Evening Road 01 (Pure Sky)",
        "kind": "hdri",
        "categories": ["skies", "outdoor", "sunrise-sunset", "evening"],
        "tags": ["evening", "dusk", "sunset", "twilight", "orange", "puresky"],
        "license": "CC0-1.0",
        "author": "Jarod Guest & Sergej Majboroda",
        "source": "polyhaven",
        "source_url": "https://polyhaven.com/a/evening_road_01_puresky",
        "resolutions": ["1k", "2k", "4k"],
    },
    {
        "asset_id": "moonless_golf",
        "name": "Moonless Golf",
        "kind": "hdri",
        "categories": ["outdoor", "night", "stars"],
        "tags": ["night", "stars", "dark", "camp", "sky"],
        "license": "CC0-1.0",
        "author": "Greg Zaal",
        "source": "polyhaven",
        "source_url": "https://polyhaven.com/a/moonless_golf",
        "resolutions": ["1k", "2k", "4k"],
    },
]


def get_offline_hdri_catalog() -> list[dict[str, Any]]:
    """Return a copy of the built-in offline Poly Haven CC0 HDRI metadata catalog."""
    return [
        {
            **item,
            "categories": list(item["categories"]),
            "tags": list(item["tags"]),
            "resolutions": list(item["resolutions"]),
            "attribution": f"{item['name']} by {item['author']} via Poly Haven (CC0-1.0)",
            "offline_fallback": True,
        }
        for item in POLYHAVEN_HDRI_OFFLINE_CATALOG
    ]


def _load_manifest_full(root: Path) -> dict[str, Any]:
    """Load assets/manifest.json preserving all sections including 'hdri'."""
    manifest_path = root / "assets" / "manifest.json"
    manifest: dict[str, Any] = load_manifest(root)
    manifest["hdri"] = []
    if manifest_path.is_file():
        loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            for k, v in loaded.items():
                if k not in manifest:
                    manifest[k] = v
                elif k == "hdri" and isinstance(v, list):
                    manifest["hdri"] = v
    return manifest


def _save_manifest_full(root: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    """Atomically save assets/manifest.json preserving standard sections and 'hdri'."""
    manifest_path = root / "assets" / "manifest.json"
    out: dict[str, Any] = {
        "textures": sorted(manifest.get("textures", []), key=lambda x: x["name"]),
        "sprites": sorted(manifest.get("sprites", []), key=lambda x: x["name"]),
    }
    for key in ("icons", "audio", "models", "concepts", "hdri"):
        items = manifest.get(key)
        if items:
            out[key] = sorted(items, key=lambda x: x["name"])
    for key, val in manifest.items():
        if key not in ("textures", "sprites", "icons", "audio", "models", "concepts", "hdri") and val:
            out[key] = val
    atomic_write_bytes(manifest_path, (json.dumps(out, indent=2) + "\n").encode("utf-8"))
    return out

CC0_RIGGED_CATALOG: list[dict[str, Any]] = [
    {
        "asset_id": "quaternius-universal-character",
        "name": "Quaternius Universal Animated Character",
        "kind": "model",
        "asset_type": "character",
        "rigged": True,
        "categories": ["character", "humanoid", "rigged"],
        "tags": ["character", "humanoid", "rigged", "animated", "quaternius", "biped"],
        "license": "CC0-1.0",
        "author": "Quaternius",
        "source": "quaternius",
        "source_url": "https://quaternius.com/packs/universalcharacter.html",
        "download_mode": "manual_local_catalog",
    },
    {
        "asset_id": "quaternius-cute-monsters",
        "name": "Quaternius Cute Monsters (Rigged)",
        "kind": "model",
        "asset_type": "character",
        "rigged": True,
        "categories": ["character", "monster", "creature", "rigged"],
        "tags": ["monster", "creature", "enemy", "rigged", "animated", "quaternius"],
        "license": "CC0-1.0",
        "author": "Quaternius",
        "source": "quaternius",
        "source_url": "https://quaternius.com/packs/cutemonsters.html",
        "download_mode": "manual_local_catalog",
    },
    {
        "asset_id": "quaternius-modular-hero",
        "name": "Quaternius Modular Hero (Rigged)",
        "kind": "model",
        "asset_type": "character",
        "rigged": True,
        "categories": ["character", "hero", "rpg", "rigged"],
        "tags": ["hero", "player", "rpg", "rigged", "animated", "quaternius"],
        "license": "CC0-1.0",
        "author": "Quaternius",
        "source": "quaternius",
        "source_url": "https://quaternius.com/packs/modularhero.html",
        "download_mode": "manual_local_catalog",
    },
    {
        "asset_id": "kenney-animated-characters",
        "name": "Kenney Animated Characters (Rigged)",
        "kind": "model",
        "asset_type": "character",
        "rigged": True,
        "categories": ["character", "humanoid", "rigged"],
        "tags": ["character", "humanoid", "rigged", "animated", "kenney"],
        "license": "CC0-1.0",
        "author": "Kenney",
        "source": "kenney",
        "source_url": "https://kenney.nl/assets/animated-characters-1",
        "download_mode": "manual_local_catalog",
    },
]

KENNEY_CC0_CATALOG: list[dict[str, Any]] = [
    {
        "asset_id": "kenney_nature_kit",
        "name": "Nature Kit (3D Trees, Rocks, Foliage)",
        "kind": "model",
        "categories": ["nature", "environment"],
        "tags": ["tree", "rock", "grass", "bush", "log", "nature", "lowpoly"],
        "license": "CC0-1.0",
        "author": "Kenney",
        "source_url": "https://kenney.nl/assets/nature-kit",
        "download_url": "https://kenney.nl/media/pages/assets/nature-kit/d28b691009-1677576533/kenney_nature-kit.zip",
    },
    {
        "asset_id": "kenney_furniture_kit",
        "name": "Furniture Kit (3D Chairs, Tables, Chests)",
        "kind": "model",
        "categories": ["furniture", "interior"],
        "tags": ["chair", "table", "bed", "chest", "lamp", "furniture", "prop"],
        "license": "CC0-1.0",
        "author": "Kenney",
        "source_url": "https://kenney.nl/assets/furniture-kit",
        "download_url": "https://kenney.nl/media/pages/assets/furniture-kit/97b0ecdf32-1677576181/kenney_furniture-kit.zip",
    },
    {
        "asset_id": "kenney_castle_kit",
        "name": "Castle Kit (3D Walls, Towers, Gates)",
        "kind": "model",
        "categories": ["architecture", "medieval"],
        "tags": ["castle", "wall", "tower", "gate", "bridge", "medieval"],
        "license": "CC0-1.0",
        "author": "Kenney",
        "source_url": "https://kenney.nl/assets/castle-kit",
        "download_url": "https://kenney.nl/media/pages/assets/castle-kit/b46bf0346b-1677576097/kenney_castle-kit.zip",
    },
    {
        "asset_id": "kenney_mini_dungeon",
        "name": "Mini Dungeon (3D Props, Crates, Barrels)",
        "kind": "model",
        "categories": ["dungeon", "props"],
        "tags": ["barrel", "crate", "chest", "torch", "dungeon", "coin"],
        "license": "CC0-1.0",
        "author": "Kenney",
        "source_url": "https://kenney.nl/assets/mini-dungeon",
        "download_url": "https://kenney.nl/media/pages/assets/mini-dungeon/2262598d77-1677576342/kenney_mini-dungeon.zip",
    },
    {
        "asset_id": "kenney_voxel_pack",
        "name": "Voxel Pack (Textures & Tiles)",
        "kind": "texture",
        "categories": ["voxel", "textures"],
        "tags": ["voxel", "stone", "wood", "grass", "brick", "tile"],
        "license": "CC0-1.0",
        "author": "Kenney",
        "source_url": "https://kenney.nl/assets/voxel-pack",
        "download_url": "https://kenney.nl/media/pages/assets/voxel-pack/949f9b271a-1677576850/kenney_voxel-pack.zip",
    },
]


def _cache_dir() -> Path:
    d = Path(tempfile.gettempdir()) / "eg_cc0_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _validate_http_url(url: str) -> None:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Unsupported URL scheme or host: {url}")


def _http_get_json(url: str, *, cache_key: str | None = None, timeout: float = 15.0) -> Any:
    _validate_http_url(url)
    if cache_key:
        cp = _cache_dir() / f"{cache_key}.json"
        if cp.is_file() and (time.time() - cp.stat().st_mtime) < _CACHE_TTL_SEC:
            try:
                return json.loads(cp.read_text(encoding="utf-8"))
            except Exception:
                pass
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(MAX_DOWNLOAD_BYTES + 1)
    if len(raw) > MAX_DOWNLOAD_BYTES:
        raise ValueError(f"Response exceeds {MAX_DOWNLOAD_BYTES} bytes")
    data = json.loads(raw.decode("utf-8"))
    if cache_key:
        try:
            atomic_write_bytes(_cache_dir() / f"{cache_key}.json", json.dumps(data).encode("utf-8"))
        except Exception:
            pass
    return data


def _http_get_bytes(url: str, *, timeout: float = 30.0) -> bytes:
    _validate_http_url(url)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read(MAX_DOWNLOAD_BYTES + 1)
    if len(raw) > MAX_DOWNLOAD_BYTES:
        raise ValueError(f"Download exceeds {MAX_DOWNLOAD_BYTES} bytes: {url}")
    return raw


def _safe_extract_zip(zip_bytes: bytes, dest_dir: Path) -> list[Path]:
    dest_res = dest_dir.resolve()
    extracted: list[Path] = []
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            rel = Path(info.filename)
            if rel.is_absolute() or ".." in rel.parts:
                raise ValueError(f"Unsafe zip member path (Zip Slip blocked): {info.filename}")
            target = (dest_res / rel).resolve()
            if not target.is_relative_to(dest_res):
                raise ValueError(f"Zip member escapes destination: {info.filename}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, open(target, "wb") as dst:
                dst.write(src.read())
            extracted.append(target)
    return extracted


def _slugify(val: str) -> str:
    s = re.sub(r"[^a-z0-9_]+", "_", val.lower()).strip("_")
    return s or "cc0_asset"


def _matches_query(terms: list[str], *haystacks: Any) -> bool:
    if not terms:
        return True
    blob = " ".join(
        " ".join(str(x) for x in h) if isinstance(h, (list, tuple)) else str(h or "")
        for h in haystacks
    ).lower()
    return all(t in blob for t in terms)


def _should_use_disk_cache(base_url: str, custom_fetcher: Any) -> bool:
    if custom_fetcher is not None:
        return False
    host = (urllib.parse.urlparse(base_url).hostname or "").lower()
    return host not in ("127.0.0.1", "localhost", "::1")


def _search_polyhaven_offline_hdris(query: str, limit: int) -> list[dict[str, Any]]:
    terms = [t for t in query.lower().split() if t]
    out: list[dict[str, Any]] = []
    for item in get_offline_hdri_catalog():
        if _matches_query(terms, item["asset_id"], item["name"], item["categories"], item["tags"]):
            out.append(item)
            if len(out) >= limit:
                break
    return out


def _search_polyhaven(
    query: str,
    kind: str,
    limit: int,
    base_url: str,
    *,
    http_get_json: Any = None,
    warnings: list[str] | None = None,
) -> list[dict[str, Any]]:
    terms = [t for t in query.lower().split() if t]
    if kind == "all":
        types = ["models", "textures", "hdris"]
    elif kind == "model":
        types = ["models"]
    elif kind == "texture":
        types = ["textures"]
    elif kind == "hdri":
        types = ["hdris"]
    else:
        types = []
    getter = http_get_json or _http_get_json
    use_cache = _should_use_disk_cache(base_url, http_get_json)
    results: list[dict[str, Any]] = []
    for ptype in types:
        url = f"{base_url}/assets?type={ptype}"
        try:
            if http_get_json is not None:
                data = getter(url)
            else:
                data = getter(url, cache_key=(f"polyhaven_{ptype}" if use_cache else None))
        except Exception as exc:
            if ptype == "hdris":
                if warnings is not None:
                    warnings.append(f"polyhaven(hdris): {exc}; using offline HDRI metadata fallback")
                rem = max(0, limit - len(results))
                if rem > 0:
                    results.extend(_search_polyhaven_offline_hdris(query, rem))
                if len(results) >= limit:
                    return results[:limit]
                continue
            raise
        if not isinstance(data, dict):
            continue
        item_kind = "model" if ptype == "models" else ("hdri" if ptype == "hdris" else "texture")
        for aid, meta in data.items():
            if not isinstance(meta, dict):
                continue
            name = str(meta.get("name") or aid)
            cats = meta.get("categories") or []
            tags = meta.get("tags") or []
            if _matches_query(terms, aid, name, cats, tags):
                authors = meta.get("authors")
                author_str = ", ".join(authors.keys()) if isinstance(authors, dict) and authors else "Poly Haven"
                entry: dict[str, Any] = {
                    "source": "polyhaven",
                    "asset_id": aid,
                    "name": name,
                    "kind": item_kind,
                    "license": "CC0-1.0",
                    "author": author_str,
                    "categories": list(cats),
                    "tags": list(tags),
                    "source_url": f"https://polyhaven.com/a/{aid}",
                    "attribution": f"{name} by {author_str} via Poly Haven (CC0-1.0)",
                }
                if item_kind == "hdri":
                    entry["resolutions"] = list(HDRI_RESOLUTIONS)
                results.append(entry)
                if len(results) >= limit:
                    return results
    return results


def _search_ambientcg(query: str, kind: str, limit: int, base_url: str, *, http_get_json: Any = None) -> list[dict[str, Any]]:
    if kind == "hdri":
        return []
    types = ["3DModel", "Material"] if kind == "all" else (["3DModel"] if kind == "model" else ["Material"])
    getter = http_get_json or _http_get_json
    results: list[dict[str, Any]] = []
    for atype in types:
        params = urllib.parse.urlencode({
            "type": atype,
            "q": query,
            "sort": "Popular",
            "limit": min(max(1, limit), 50),
            "include": "tagData",
        })
        data = getter(f"{base_url}/full_json?{params}")
        assets = data.get("foundAssets") if isinstance(data, dict) else []
        if not isinstance(assets, list):
            continue
        item_kind = "model" if atype == "3DModel" else "texture"
        for meta in assets:
            if not isinstance(meta, dict):
                continue
            aid = str(meta.get("assetId") or "").strip()
            if not aid:
                continue
            tags = meta.get("tags") or []
            results.append({
                "source": "ambientcg",
                "asset_id": aid,
                "name": aid,
                "kind": item_kind,
                "license": "CC0-1.0",
                "author": "ambientCG (Lennart Demes)",
                "categories": [str(meta.get("category") or atype)],
                "tags": list(tags),
                "source_url": f"https://ambientcg.com/view?id={aid}",
                "attribution": f"{aid} by ambientCG (CC0-1.0)",
            })
            if len(results) >= limit:
                return results
    return results


def _search_kenney(query: str, kind: str, limit: int) -> list[dict[str, Any]]:
    terms = [t for t in query.lower().split() if t]
    out: list[dict[str, Any]] = []
    for item in KENNEY_CC0_CATALOG:
        if kind != "all" and item["kind"] != kind:
            continue
        if _matches_query(terms, item["asset_id"], item["name"], item["categories"], item["tags"]):
            out.append({
                "source": "kenney",
                "asset_id": item["asset_id"],
                "name": item["name"],
                "kind": item["kind"],
                "license": item["license"],
                "author": item["author"],
                "categories": item["categories"],
                "tags": item["tags"],
                "source_url": item["source_url"],
                "attribution": f"{item['name']} by Kenney (CC0-1.0)",
            })
            if len(out) >= limit:
                break
    return out


def _scan_local_catalog(local_dir: Path | None) -> list[dict[str, Any]]:
    if local_dir is None or not local_dir.is_dir():
        return []
    cat_file = local_dir / "catalog.json"
    if cat_file.is_file():
        data = json.loads(cat_file.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [dict(x) for x in data if isinstance(x, dict)]
    items: list[dict[str, Any]] = []
    for p in sorted(local_dir.rglob("*")):
        if not p.is_file():
            continue
        ext = p.suffix.lower()
        if ext in {".glb", ".gltf", ".obj", ".fbx"}:
            kind = "model"
        elif ext in {".hdr", ".exr"}:
            kind = "hdri"
        elif ext in {".png", ".jpg", ".jpeg"}:
            kind = "texture"
        else:
            continue
        rel = p.relative_to(local_dir).as_posix()
        items.append({
            "source": "local_catalog",
            "asset_id": rel,
            "name": p.stem,
            "kind": kind,
            "license": "CC0-1.0",
            "author": "Local CC0 Catalog",
            "categories": [p.parent.name],
            "tags": [p.stem],
            "source_url": "",
            "file_path": str(p),
            "attribution": f"{p.stem} (Local CC0-1.0)",
        })
    return items


def _search_local_catalog(query: str, kind: str, limit: int, local_dir: Path | None) -> list[dict[str, Any]]:
    terms = [t for t in query.lower().split() if t]
    out: list[dict[str, Any]] = []
    for item in _scan_local_catalog(local_dir):
        ikind = str(item.get("kind", "model"))
        if kind != "all" and ikind != kind:
            continue
        if _matches_query(terms, item.get("asset_id"), item.get("name"), item.get("categories"), item.get("tags")):
            entry = {
                "source": "local_catalog",
                "asset_id": str(item.get("asset_id")),
                "name": str(item.get("name") or item.get("asset_id")),
                "kind": ikind,
                "rigged": bool(item.get("rigged", False)),
                "license": str(item.get("license") or "CC0-1.0"),
                "author": str(item.get("author") or "Local CC0 Catalog"),
                "categories": list(item.get("categories") or []),
                "tags": list(item.get("tags") or []),
                "source_url": str(item.get("source_url") or ""),
                "attribution": str(item.get("attribution") or f"{item.get('name')} (CC0-1.0)"),
            }
            if item.get("asset_type"):
                entry["asset_type"] = str(item["asset_type"])
            elif entry["rigged"]:
                entry["asset_type"] = "character"
            out.append(entry)
            if len(out) >= limit:
                break
    return out


def _search_rigged_catalog(query: str, kind: str, limit: int) -> list[dict[str, Any]]:
    if kind not in {"model", "all"}:
        return []
    terms = [t for t in query.lower().split() if t]
    out: list[dict[str, Any]] = []
    for item in CC0_RIGGED_CATALOG:
        if _matches_query(terms, item["asset_id"], item["name"], item["categories"], item["tags"]):
            out.append({
                "source": item.get("source", "quaternius"),
                "asset_id": item["asset_id"],
                "name": item["name"],
                "kind": item["kind"],
                "asset_type": item["asset_type"],
                "rigged": item["rigged"],
                "license": item["license"],
                "author": item["author"],
                "categories": item["categories"],
                "tags": item["tags"],
                "source_url": item["source_url"],
                "download_mode": item.get("download_mode", "manual_local_catalog"),
                "attribution": f"{item['name']} by {item['author']} (CC0-1.0)",
            })
            if len(out) >= limit:
                break
    return out


def search_cc0_assets(
    query: str,
    *,
    kind: str = "model",
    source: str = "all",
    limit: int = 10,
    asset_type: str | None = None,
    rigged_only: bool = False,
    local_catalog_dir: Path | None = None,
    polyhaven_base: str | None = None,
    ambientcg_base: str | None = None,
    http_get_json: Any = None,
) -> dict[str, Any]:
    """Search CC0 models, textures, and HDRI skies across Poly Haven, ambientCG, Kenney, rigged packs, and local catalogs."""
    if kind not in {"model", "texture", "hdri", "all"}:
        raise ValueError(f"Invalid kind: {kind}")
    if source not in {"all", "polyhaven", "ambientcg", "kenney", "rigged_catalog", "local_catalog"}:
        raise ValueError(f"Invalid source: {source}")

    ph_base = (polyhaven_base or POLYHAVEN_API_BASE).rstrip("/")
    acg_base = (ambientcg_base or AMBIENTCG_API_BASE).rstrip("/")
    loc_dir = local_catalog_dir or (Path(os.environ["EG_CC0_LOCAL_DIR"]) if os.environ.get("EG_CC0_LOCAL_DIR") else None)

    sources = ["local_catalog", "rigged_catalog", "kenney", "polyhaven", "ambientcg"] if source == "all" else [source]
    items: list[dict[str, Any]] = []
    warnings: list[str] = []

    for src in sources:
        if len(items) >= limit:
            break
        rem = max(1, limit - len(items))
        try:
            if src == "local_catalog":
                items.extend(_search_local_catalog(query, kind, rem, loc_dir))
            elif src == "rigged_catalog":
                items.extend(_search_rigged_catalog(query, kind, rem))
            elif src == "kenney":
                items.extend(_search_kenney(query, kind, rem))
                seen_ids = {it["asset_id"] for it in items}
                for rit in _search_rigged_catalog(query, kind, rem):
                    if rit.get("source") == "kenney" and rit["asset_id"] not in seen_ids:
                        items.append(rit)
                        seen_ids.add(rit["asset_id"])
            elif src == "polyhaven":
                items.extend(_search_polyhaven(query, kind, rem, ph_base, http_get_json=http_get_json, warnings=warnings))
            elif src == "ambientcg":
                items.extend(_search_ambientcg(query, kind, rem, acg_base, http_get_json=http_get_json))
        except Exception as exc:
            warnings.append(f"{src}: {exc}")

    if asset_type is not None:
        items = [it for it in items if it.get("asset_type") == asset_type]
    if rigged_only:
        items = [it for it in items if bool(it.get("rigged"))]

    return {"ok": True, "query": query, "kind": kind, "source": source, "count": len(items[:limit]), "items": items[:limit], "warnings": warnings}


def _resolution_preference(requested: str) -> tuple[str, ...]:
    req = requested.lower().strip()
    if req not in HDRI_RESOLUTIONS:
        raise ValueError(f"Unsupported hdri_resolution: {requested!r}; expected one of {HDRI_RESOLUTIONS}")
    order = [req] + [r for r in HDRI_RESOLUTIONS if r != req]
    return tuple(order)


def _pick_polyhaven_file(
    files_data: dict[str, Any],
    kind: str,
    *,
    hdri_resolution: str = "1k",
) -> tuple[str, dict[str, Any], str]:
    if kind == "model":
        fmt_map = files_data.get("gltf") or files_data.get("fbx")
        if not isinstance(fmt_map, dict):
            raise ValueError("Poly Haven asset has no gltf or fbx files")
        for res in ("1k", "2k", "4k"):
            if res in fmt_map and isinstance(fmt_map[res], dict):
                inner = fmt_map[res].get("gltf") or fmt_map[res].get("fbx")
                if isinstance(inner, dict) and inner.get("url"):
                    return ("gltf" if "gltf" in fmt_map[res] else "fbx"), inner, res
    elif kind == "hdri":
        hdri_map = files_data.get("hdri") or files_data.get("HDRI")
        if isinstance(hdri_map, dict):
            for res in _resolution_preference(hdri_resolution):
                res_node = hdri_map.get(res)
                if not isinstance(res_node, dict):
                    continue
                for fmt in ("hdr", "exr", "jpg", "jpeg"):
                    inner = res_node.get(fmt)
                    if isinstance(inner, dict) and inner.get("url"):
                        return ("jpg" if fmt == "jpeg" else fmt), inner, res
        tonemapped = files_data.get("tonemapped")
        if isinstance(tonemapped, dict) and tonemapped.get("url"):
            return "jpg", tonemapped, hdri_resolution
        raise ValueError(f"No downloadable hdri ({hdri_resolution}) file found in Poly Haven response")
    else:
        diff = files_data.get("Diffuse") or files_data.get("diffuse")
        if isinstance(diff, dict):
            for res in ("1k", "2k", "4k"):
                if res in diff and isinstance(diff[res], dict):
                    inner = diff[res].get("png") or diff[res].get("jpg")
                    if isinstance(inner, dict) and inner.get("url"):
                        return "texture", inner, res
    raise ValueError(f"No downloadable {kind} file found in Poly Haven response")


def _download_polyhaven(
    asset_id: str,
    kind: str,
    tmp_dir: Path,
    base_url: str,
    *,
    hdri_resolution: str = "1k",
    http_get_json: Any = None,
    http_get_bytes: Any = None,
) -> tuple[Path, dict[str, str]]:
    get_json = http_get_json or _http_get_json
    get_bytes = http_get_bytes or _http_get_bytes
    files_data = get_json(f"{base_url}/files/{urllib.parse.quote(asset_id)}")
    fmt, main_spec, picked_res = _pick_polyhaven_file(files_data, kind, hdri_resolution=hdri_resolution)
    main_url = str(main_spec["url"])
    if fmt == "gltf":
        ext = ".gltf"
    elif fmt == "fbx":
        ext = ".fbx"
    elif fmt in ("hdr", "exr", "jpg"):
        ext = f".{fmt}"
    else:
        ext = Path(urllib.parse.urlparse(main_url).path).suffix or ".png"
    main_path = tmp_dir / f"{_slugify(asset_id)}{ext}"
    atomic_write_bytes(main_path, get_bytes(main_url))

    includes = main_spec.get("include")
    if isinstance(includes, dict):
        for rel_inc, inc_spec in includes.items():
            if not isinstance(inc_spec, dict) or not inc_spec.get("url"):
                continue
            rel_p = Path(str(rel_inc))
            if rel_p.is_absolute() or ".." in rel_p.parts:
                continue
            inc_target = (tmp_dir / rel_p).resolve()
            if inc_target.is_relative_to(tmp_dir.resolve()):
                atomic_write_bytes(inc_target, get_bytes(str(inc_spec["url"])))

    meta = {
        "license": "CC0-1.0",
        "author": "Poly Haven",
        "source_url": f"https://polyhaven.com/a/{asset_id}",
        "attribution": f"{asset_id} via Poly Haven (CC0-1.0)",
        "resolution": picked_res,
    }
    return main_path, meta


def _download_ambientcg(asset_id: str, kind: str, tmp_dir: Path, base_url: str) -> tuple[Path, dict[str, str]]:
    params = urllib.parse.urlencode({"id": asset_id, "include": "downloadData"})
    data = _http_get_json(f"{base_url}/full_json?{params}")
    found = data.get("foundAssets") if isinstance(data, dict) else []
    if not found:
        raise ValueError(f"ambientCG asset not found: {asset_id}")
    dl_cats = found[0].get("downloadFolders", {}).get("default", {}).get("downloadFiletypeCategories", {})

    dl_url = ""
    if kind == "model":
        for cat in ("GLB", "OBJ", "FBX"):
            dls = dl_cats.get(cat, {}).get("downloads", [])
            if dls and dls[0].get("downloadLink"):
                dl_url = str(dls[0]["downloadLink"])
                break
    else:
        dls = dl_cats.get("ZIP", {}).get("downloads", [])
        for d in dls:
            attr = str(d.get("attribute") or "")
            if "1K-PNG" in attr or "1K-JPG" in attr:
                dl_url = str(d.get("downloadLink") or "")
                break
        if not dl_url and dls:
            dl_url = str(dls[0].get("downloadLink") or "")

    if not dl_url:
        raise ValueError(f"No suitable download URL for ambientCG {asset_id} ({kind})")

    raw = _http_get_bytes(dl_url)
    url_path = urllib.parse.urlparse(dl_url).path.lower()
    if url_path.endswith(".zip") or raw[:2] == b"PK":
        extracted = _safe_extract_zip(raw, tmp_dir)
        exts = {".glb", ".gltf", ".obj", ".fbx"} if kind == "model" else {".png", ".jpg", ".jpeg"}
        for p in extracted:
            if p.suffix.lower() in exts and (kind == "model" or "color" in p.name.lower() or "diff" in p.name.lower()):
                picked = p
                break
        else:
            cands = [p for p in extracted if p.suffix.lower() in exts]
            if not cands:
                raise ValueError(f"No {kind} file inside ambientCG zip for {asset_id}")
            picked = cands[0]
    else:
        ext = Path(url_path).suffix or (".glb" if kind == "model" else ".png")
        picked = tmp_dir / f"{_slugify(asset_id)}{ext}"
        atomic_write_bytes(picked, raw)

    meta = {
        "license": "CC0-1.0",
        "author": "ambientCG (Lennart Demes)",
        "source_url": f"https://ambientcg.com/view?id={asset_id}",
        "attribution": f"{asset_id} by ambientCG (CC0-1.0)",
    }
    return picked, meta


def record_attribution(root: Path, entry: dict[str, str]) -> Path:
    """Atomically upsert a CC0 attribution row into <root>/assets/CC0_ATTRIBUTION.md."""
    attr_path = root / "assets" / "CC0_ATTRIBUTION.md"
    rows: dict[tuple[str, str], dict[str, str]] = {}
    if attr_path.is_file():
        for line in attr_path.read_text(encoding="utf-8").splitlines():
            if not line.startswith("|") or line.startswith("| Kind") or line.startswith("| ---"):
                continue
            cols = [c.strip() for c in line.strip("|").split("|")]
            if len(cols) >= 6:
                rows[(cols[0], cols[1])] = {
                    "kind": cols[0],
                    "slug": cols[1],
                    "source": cols[2],
                    "license": cols[3],
                    "author": cols[4],
                    "source_url": cols[5],
                }
    rows[(entry["kind"], entry["slug"])] = entry

    lines = [
        "# Third-Party CC0 Assets Attribution",
        "",
        "Assets imported via `tools/assets/cc0_asset_library.py`:",
        "",
        "| Kind | Slug | Source | License | Author | Source URL |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for (_, _), r in sorted(rows.items()):
        lines.append(
            f"| {r['kind']} | {r['slug']} | {r['source']} | {r['license']} | {r['author']} | {r['source_url']} |"
        )
    lines.append("")
    atomic_write_bytes(attr_path, ("\n".join(lines)).encode("utf-8"))
    return attr_path


def import_cc0_asset(
    root: Path,
    *,
    source: str,
    asset_id: str,
    kind: str = "model",
    entity_key: str | None = None,
    prop_slug: str | None = None,
    texture_slug: str | None = None,
    hdri_slug: str | None = None,
    hdri_resolution: str = "1k",
    target_height: float = 1.6,
    target_tris: int = 2000,
    yaw_deg: float = 0.0,
    voxel_size: float = 0.0,
    texture_size: int = 16,
    activate: bool = False,
    inspect: bool = True,
    preserve_rig: str = DEFAULT_PRESERVE_RIG,
    subfile: str | None = None,
    local_catalog_dir: Path | None = None,
    polyhaven_base: str | None = None,
    ambientcg_base: str | None = None,
    http_get_json: Any = None,
    http_get_bytes: Any = None,
) -> dict[str, Any]:
    """Download a CC0 asset (model, texture, or HDRI), normalize/inspect it, update manifest.json, and record attribution."""
    if kind not in {"model", "texture", "hdri"}:
        raise ValueError(f"Unsupported kind: {kind}")
    if preserve_rig not in PRESERVE_RIG_MODES:
        raise ValueError(f"Unsupported preserve_rig mode: {preserve_rig!r}; expected one of {PRESERVE_RIG_MODES}")
    if kind == "hdri":
        _resolution_preference(hdri_resolution)
    ph_base = (polyhaven_base or POLYHAVEN_API_BASE).rstrip("/")
    acg_base = (ambientcg_base or AMBIENTCG_API_BASE).rstrip("/")
    loc_dir = local_catalog_dir or (Path(os.environ["EG_CC0_LOCAL_DIR"]) if os.environ.get("EG_CC0_LOCAL_DIR") else None)

    with tempfile.TemporaryDirectory(prefix="eg_cc0_") as td:
        tmp_dir = Path(td)
        if source == "polyhaven":
            src_file, meta = _download_polyhaven(
                asset_id,
                kind,
                tmp_dir,
                ph_base,
                hdri_resolution=hdri_resolution,
                http_get_json=http_get_json,
                http_get_bytes=http_get_bytes,
            )
        elif source == "ambientcg":
            if kind == "hdri":
                raise ValueError("ambientCG does not support HDRI panorama import; use source='polyhaven' or 'local_catalog'")
            src_file, meta = _download_ambientcg(asset_id, kind, tmp_dir, acg_base)
        elif source in ("rigged_catalog", "quaternius") or (
            source == "kenney" and any(r["asset_id"] == asset_id for r in CC0_RIGGED_CATALOG)
        ):
            if kind == "hdri":
                raise ValueError(f"Source '{source}' does not support HDRI import; use source='polyhaven' or 'local_catalog'")
            rig_entry = next((r for r in CC0_RIGGED_CATALOG if r["asset_id"] == asset_id), None)
            if not rig_entry:
                raise ValueError(f"Unknown rigged CC0 pack: {asset_id}")
            local_items = _scan_local_catalog(loc_dir)
            local_match = next(
                (
                    i
                    for i in local_items
                    if i.get("asset_id") == asset_id or i.get("pack_id") == asset_id
                ),
                None,
            )
            if not local_match:
                raise ValueError(
                    f"Pack '{asset_id}' ({rig_entry['author']}, {rig_entry['license']}) requires manual download from "
                    f"{rig_entry['source_url']}; extract into EG_CC0_LOCAL_DIR and import via source='local_catalog'."
                )
            src_file = Path(local_match["file_path"])
            meta = {
                "license": str(rig_entry["license"]),
                "author": str(rig_entry["author"]),
                "source_url": str(rig_entry["source_url"]),
                "attribution": f"{rig_entry['name']} by {rig_entry['author']} ({rig_entry['license']})",
            }
        elif source == "kenney":
            if kind == "hdri":
                raise ValueError("Kenney catalog does not support HDRI import; use source='polyhaven' or 'local_catalog'")
            match = next((k for k in KENNEY_CC0_CATALOG if k["asset_id"] == asset_id), None)
            if not match:
                raise ValueError(f"Unknown Kenney pack: {asset_id}")
            raw_zip = _http_get_bytes(match["download_url"])
            extracted = _safe_extract_zip(raw_zip, tmp_dir)
            exts = {".glb", ".gltf", ".obj", ".fbx"} if kind == "model" else {".png", ".jpg", ".jpeg"}
            cands = [p for p in extracted if p.suffix.lower() in exts and (not subfile or subfile.lower() in p.name.lower())]
            if not cands:
                raise ValueError(f"No matching {kind} file in {asset_id}")
            src_file = cands[0]
            meta = {
                "license": match["license"],
                "author": match["author"],
                "source_url": match["source_url"],
                "attribution": f"{match['name']} by Kenney (CC0-1.0)",
            }
        elif source == "local_catalog":
            items = _scan_local_catalog(loc_dir)
            match = next((i for i in items if i["asset_id"] == asset_id), None)
            if not match:
                raise ValueError(f"Local catalog asset not found: {asset_id}")
            src_file = Path(match["file_path"])
            meta = {
                "license": str(match.get("license") or "CC0-1.0"),
                "author": str(match.get("author") or "Local CC0 Catalog"),
                "source_url": str(match.get("source_url") or ""),
                "attribution": str(match.get("attribution") or f"{asset_id} (CC0-1.0)"),
                "resolution": str(match.get("resolution") or hdri_resolution),
            }
        else:
            raise ValueError(f"Unsupported source: {source}")

        manifest_extra = {
            "license": meta["license"],
            "author": meta["author"],
            "source_url": meta["source_url"],
            "attribution": meta["attribution"],
        }

        if kind == "model":
            if entity_key:
                res = entity_3d_pipeline.normalize_model_for_entity(
                    root,
                    entity_key=entity_key,
                    input_path=src_file,
                    target_height=target_height,
                    target_tris=target_tris,
                    yaw_deg=yaw_deg,
                    voxel_size=voxel_size,
                    preserve_rig=preserve_rig,
                    source=f"cc0:{source}",
                    activate=activate,
                    inspect=inspect,
                    manifest_extra=manifest_extra,
                )
                slug = str(res["model_slug"])
            else:
                slug = _slugify(prop_slug or asset_id)
                res = entity_3d_pipeline.normalize_prop_model(
                    root,
                    prop_slug=slug,
                    input_path=src_file,
                    target_height=target_height,
                    target_tris=target_tris,
                    yaw_deg=yaw_deg,
                    voxel_size=voxel_size,
                    source=f"cc0:{source}",
                    inspect=inspect,
                    manifest_extra=manifest_extra,
                )
            attr_path = record_attribution(root, {
                "kind": "model",
                "slug": slug,
                "source": f"{source}:{asset_id}",
                "license": meta["license"],
                "author": meta["author"],
                "source_url": meta["source_url"],
            })
            return {**res, "attribution_path": str(attr_path), **manifest_extra}

        if kind == "texture":
            if not is_power_of_two(texture_size):
                raise ValueError(f"texture_size must be power-of-two, got {texture_size}")
            slug = _slugify(texture_slug or asset_id)
            if not _SLUG_RE.match(slug):
                raise ValueError(f"Invalid texture slug: {slug}")
            dest = root / "assets" / "textures" / "blocks" / f"{slug}.png"
            with Image.open(src_file) as im:
                rgba = im.convert("RGBA")
                resample = Image.Resampling.NEAREST if rgba.width <= 32 else Image.Resampling.LANCZOS
                resized = rgba.resize((texture_size, texture_size), resample)
                buf = io.BytesIO()
                resized.save(buf, format="PNG")
                atomic_write_bytes(dest, buf.getvalue())

            rel_path = f"assets/textures/blocks/{slug}.png"
            manifest = _load_manifest_full(root)
            by_name = {item["name"]: item for item in manifest.get("textures", []) if "name" in item}
            by_name[slug] = {
                "name": slug,
                "path": rel_path,
                "size": [texture_size, texture_size],
                "source": f"cc0:{source}",
                **manifest_extra,
            }
            manifest["textures"] = list(by_name.values())
            _save_manifest_full(root, manifest)
            attr_path = record_attribution(root, {
                "kind": "texture",
                "slug": slug,
                "source": f"{source}:{asset_id}",
                "license": meta["license"],
                "author": meta["author"],
                "source_url": meta["source_url"],
            })
            return {
                "ok": True,
                "texture_slug": slug,
                "texture_path": rel_path,
                "size": [texture_size, texture_size],
                "attribution_path": str(attr_path),
                **manifest_extra,
            }

        if kind == "hdri":
            slug = _slugify(hdri_slug or asset_id)
            if not _SLUG_RE.match(slug):
                raise ValueError(f"Invalid hdri slug: {slug}")
            raw_ext = src_file.suffix.lower()
            if raw_ext not in HDRI_EXTS:
                raise ValueError(f"Unsupported HDRI file extension: {raw_ext}; expected one of {HDRI_EXTS}")
            norm_ext = "jpg" if raw_ext == ".jpeg" else raw_ext.lstrip(".")
            raw_bytes = src_file.read_bytes()
            if not raw_bytes:
                raise ValueError(f"Downloaded HDRI file is empty: {asset_id}")
            rel_path = f"assets/hdri/{slug}.{norm_ext}"
            dest = root / rel_path
            atomic_write_bytes(dest, raw_bytes)

            picked_res = str(meta.get("resolution") or hdri_resolution)
            manifest = _load_manifest_full(root)
            by_name = {item["name"]: item for item in manifest.get("hdri", []) if "name" in item}
            by_name[slug] = {
                "name": slug,
                "path": rel_path,
                "format": norm_ext,
                "resolution": picked_res,
                "asset_id": asset_id,
                "source": f"cc0:{source}",
                **manifest_extra,
            }
            manifest["hdri"] = list(by_name.values())
            _save_manifest_full(root, manifest)
            attr_path = record_attribution(root, {
                "kind": "hdri",
                "slug": slug,
                "source": f"{source}:{asset_id}",
                "license": meta["license"],
                "author": meta["author"],
                "source_url": meta["source_url"],
            })
            visual_profile_patch = {
                "lighting": {
                    "sky_mode": "hdri_panorama",
                    "hdri_path": rel_path,
                }
            }
            return {
                "ok": True,
                "kind": "hdri",
                "hdri_slug": slug,
                "hdri_path": rel_path,
                "format": norm_ext,
                "resolution": picked_res,
                "file_size_bytes": len(raw_bytes),
                "attribution_path": str(attr_path),
                "visual_profile_patch": visual_profile_patch,
                **manifest_extra,
            }

        raise ValueError(f"Unsupported kind: {kind}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="CC0 Asset Library search and normalization importer.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_search = sub.add_parser("search")
    p_search.add_argument("--query", required=True)
    p_search.add_argument("--kind", default="model", choices=["model", "texture", "hdri", "all"])
    p_search.add_argument("--source", default="all", choices=["all", "polyhaven", "ambientcg", "kenney", "rigged_catalog", "local_catalog"])
    p_search.add_argument("--limit", type=int, default=10)
    p_search.add_argument("--asset-type", default=None)
    p_search.add_argument("--rigged-only", action="store_true")
    p_search.add_argument("--local-catalog", type=Path, default=None)

    p_imp = sub.add_parser("import")
    p_imp.add_argument("--source", required=True, choices=["polyhaven", "ambientcg", "kenney", "rigged_catalog", "quaternius", "local_catalog"])
    p_imp.add_argument("--asset-id", required=True)
    p_imp.add_argument("--kind", default="model", choices=["model", "texture", "hdri"])
    p_imp.add_argument("--root", type=Path, default=ROOT)
    p_imp.add_argument("--project", type=Path, default=None)
    p_imp.add_argument("--entity-key", default=None)
    p_imp.add_argument("--prop-slug", default=None)
    p_imp.add_argument("--texture-slug", default=None)
    p_imp.add_argument("--hdri-slug", default=None)
    p_imp.add_argument("--hdri-resolution", default="1k", choices=list(HDRI_RESOLUTIONS))
    p_imp.add_argument("--target-height", type=float, default=1.6)
    p_imp.add_argument("--target-tris", type=int, default=2000)
    p_imp.add_argument("--yaw-deg", type=float, default=0.0)
    p_imp.add_argument("--voxel-size", type=float, default=0.0)
    p_imp.add_argument("--texture-size", type=int, default=16)
    p_imp.add_argument("--activate", action="store_true")
    p_imp.add_argument("--no-inspect", action="store_true")
    p_imp.add_argument("--preserve-rig", default=DEFAULT_PRESERVE_RIG, choices=list(PRESERVE_RIG_MODES))
    p_imp.add_argument("--subfile", default=None)
    p_imp.add_argument("--local-catalog", type=Path, default=None)

    p_attr = sub.add_parser("attributions")
    p_attr.add_argument("--root", type=Path, default=ROOT)
    p_attr.add_argument("--project", type=Path, default=None)

    args = parser.parse_args(argv)
    try:
        if args.command == "search":
            out = search_cc0_assets(
                args.query,
                kind=args.kind,
                source=args.source,
                limit=args.limit,
                asset_type=args.asset_type,
                rigged_only=args.rigged_only,
                local_catalog_dir=args.local_catalog,
            )
        elif args.command == "import":
            target_root = args.project.resolve() if args.project is not None else args.root
            out = import_cc0_asset(
                target_root,
                source=args.source,
                asset_id=args.asset_id,
                kind=args.kind,
                entity_key=args.entity_key,
                prop_slug=args.prop_slug,
                texture_slug=args.texture_slug,
                hdri_slug=args.hdri_slug,
                hdri_resolution=args.hdri_resolution,
                target_height=args.target_height,
                target_tris=args.target_tris,
                yaw_deg=args.yaw_deg,
                voxel_size=args.voxel_size,
                texture_size=args.texture_size,
                activate=args.activate,
                inspect=not args.no_inspect,
                preserve_rig=args.preserve_rig,
                subfile=args.subfile,
                local_catalog_dir=args.local_catalog,
            )
        else:
            target_root = args.project.resolve() if args.project is not None else args.root
            attr_p = target_root / "assets" / "CC0_ATTRIBUTION.md"
            out = {
                "ok": True,
                "path": str(attr_p),
                "content": attr_p.read_text(encoding="utf-8") if attr_p.is_file() else "",
            }
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 1

    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
