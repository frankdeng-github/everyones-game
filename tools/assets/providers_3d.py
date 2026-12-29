#!/usr/bin/env python3
"""Pluggable Image-to-3D / Text-to-3D provider adapters for Everyone's Game."""

from __future__ import annotations

import base64
import json
import os
import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any


class ProviderNotConfiguredError(RuntimeError):
    """Raised when an external 3D provider lacks required env configuration."""

    def __init__(self, provider: str, required_env: list[str], hint: str) -> None:
        super().__init__(f"{provider} not configured: missing {', '.join(required_env)}")
        self.provider = provider
        self.required_env = required_env
        self.hint = hint


def _load_provider_overrides(root: Path) -> dict[str, dict[str, Any]]:
    cfg_path = root / "data" / "art3d_providers.json"
    if not cfg_path.is_file():
        return {}
    try:
        data = json.loads(cfg_path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _http_json(
    url: str,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 30.0,
) -> Any:
    req_headers = {"Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _http_bytes(
    url: str,
    method: str = "GET",
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 60.0,
) -> bytes:
    req = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def get_provider_statuses(root: Path) -> list[dict[str, Any]]:
    overrides = _load_provider_overrides(root)
    blender_bin = shutil.which("blender")

    tripo_key = bool(os.environ.get("TRIPO_API_KEY", "").strip())
    meshy_key = bool(os.environ.get("MESHY_API_KEY", "").strip())
    hunyuan_url = (
        os.environ.get("HUNYUAN3D_API_URL", "").strip()
        or str(overrides.get("hunyuan3d", {}).get("api_url", "")).strip()
    )
    trellis_url = (
        os.environ.get("TRELLIS_API_URL", "").strip()
        or str(overrides.get("trellis", {}).get("api_url", "")).strip()
    )

    return [
        {
            "id": "local_voxel_blender",
            "label": "本地体素 / 方块低模 (Blender 5.3)",
            "kind": "builtin",
            "configured": True,
            "blender_available": blender_bin is not None,
            "required_env": [],
            "hint": "内置零额外付费，支持骨骼分部件体素角色与概念图自动取色。",
        },
        {
            "id": "tripo3d",
            "label": "Tripo3D API (图/文生 3D)",
            "kind": "cloud_api",
            "configured": tripo_key,
            "required_env": ["TRIPO_API_KEY"],
            "optional_env": ["TRIPO_API_URL"],
            "hint": "设置环境变量 TRIPO_API_KEY 后即可从概念图直接生成低模 .glb 并自动标准化。",
        },
        {
            "id": "meshy",
            "label": "Meshy AI API (图/文生 3D)",
            "kind": "cloud_api",
            "configured": meshy_key,
            "required_env": ["MESHY_API_KEY"],
            "optional_env": ["MESHY_API_URL"],
            "hint": "设置环境变量 MESHY_API_KEY 后即可调用 Meshy image-to-3d 并自动减面标准化。",
        },
        {
            "id": "hunyuan3d",
            "label": "腾讯混元 3D (本地/自建端点)",
            "kind": "self_hosted_or_cloud",
            "configured": bool(hunyuan_url),
            "required_env": ["HUNYUAN3D_API_URL"],
            "hint": "部署 Hunyuan3D-2 / 2.1 WebUI 或网关并设置 HUNYUAN3D_API_URL（如 http://127.0.0.1:8080）。",
        },
        {
            "id": "trellis",
            "label": "Microsoft TRELLIS.2 (O-Voxel)",
            "kind": "self_hosted",
            "configured": bool(trellis_url),
            "required_env": ["TRELLIS_API_URL"],
            "hint": "部署 TRELLIS.2 HTTP 服务并设置 TRELLIS_API_URL，原生输出稀疏体素 PBR .glb。",
        },
    ]


def _generate_tripo3d(
    root: Path,
    prompt: str,
    concept_path: Path | None,
    target_tris: int,
) -> bytes:
    api_key = os.environ.get("TRIPO_API_KEY", "").strip()
    if not api_key:
        raise ProviderNotConfiguredError(
            "tripo3d",
            ["TRIPO_API_KEY"],
            "请先配置环境变量 TRIPO_API_KEY（可选 TRIPO_API_URL）。",
        )
    overrides = _load_provider_overrides(root)
    base = (
        os.environ.get("TRIPO_API_URL", "").strip()
        or str(overrides.get("tripo3d", {}).get("api_url", "")).strip()
        or "https://api.tripo3d.ai/v2/openapi"
    ).rstrip("/")
    headers = {"Authorization": f"Bearer {api_key}"}

    task_payload: dict[str, Any] = {"type": "text_to_model", "prompt": prompt}
    if target_tris > 0:
        task_payload["face_limit"] = target_tris
    if concept_path and concept_path.is_file():
        img_b64 = base64.b64encode(concept_path.read_bytes()).decode("ascii")
        task_payload = {
            "type": "image_to_model",
            "file": {"type": "png", "data": img_b64},
        }
        if target_tris > 0:
            task_payload["face_limit"] = target_tris

    created = _http_json(f"{base}/task", method="POST", payload=task_payload, headers=headers)
    task_id = (created.get("data") or {}).get("task_id") or created.get("task_id")
    if not task_id:
        raise RuntimeError(f"Tripo3D did not return task_id: {created}")

    deadline = time.monotonic() + 180.0
    model_url = None
    while time.monotonic() < deadline:
        polled = _http_json(f"{base}/task/{task_id}", headers=headers)
        data = polled.get("data") or polled
        status = str(data.get("status", "")).lower()
        if status == "success":
            out = data.get("output") or {}
            model_url = out.get("pbr_model") or out.get("model") or out.get("base_model")
            break
        if status in {"failed", "cancelled", "banned"}:
            raise RuntimeError(f"Tripo3D task {task_id} failed: {data}")
        time.sleep(2.0)

    if not model_url:
        raise RuntimeError(f"Tripo3D task {task_id} timed out without model URL")
    return _http_bytes(model_url)


def _generate_meshy(
    root: Path,
    prompt: str,
    concept_path: Path | None,
    target_tris: int,
) -> bytes:
    api_key = os.environ.get("MESHY_API_KEY", "").strip()
    if not api_key:
        raise ProviderNotConfiguredError(
            "meshy",
            ["MESHY_API_KEY"],
            "请先配置环境变量 MESHY_API_KEY（可选 MESHY_API_URL）。",
        )
    overrides = _load_provider_overrides(root)
    base = (
        os.environ.get("MESHY_API_URL", "").strip()
        or str(overrides.get("meshy", {}).get("api_url", "")).strip()
        or "https://api.meshy.ai/openapi"
    ).rstrip("/")
    headers = {"Authorization": f"Bearer {api_key}"}

    if concept_path and concept_path.is_file():
        b64 = base64.b64encode(concept_path.read_bytes()).decode("ascii")
        endpoint = f"{base}/v1/image-to-3d"
        payload: dict[str, Any] = {
            "image_url": f"data:image/png;base64,{b64}",
            "enable_pbr": True,
            "topology": "quad",
        }
        if target_tris > 0:
            payload["target_polycount"] = target_tris
    else:
        endpoint = f"{base}/v2/text-to-3d"
        payload = {
            "mode": "preview",
            "prompt": prompt,
            "art_style": "sculpture",
            "topology": "quad",
        }
        if target_tris > 0:
            payload["target_polycount"] = target_tris

    created = _http_json(endpoint, method="POST", payload=payload, headers=headers)
    task_id = created.get("result") or created.get("id")
    if not task_id:
        raise RuntimeError(f"Meshy did not return task id: {created}")

    poll_url = f"{endpoint}/{task_id}"
    deadline = time.monotonic() + 180.0
    glb_url = None
    while time.monotonic() < deadline:
        polled = _http_json(poll_url, headers=headers)
        status = str(polled.get("status", "")).upper()
        if status == "SUCCEEDED":
            glb_url = (polled.get("model_urls") or {}).get("glb")
            break
        if status in {"FAILED", "EXPIRED"}:
            raise RuntimeError(f"Meshy task {task_id} failed: {polled}")
        time.sleep(2.0)

    if not glb_url:
        raise RuntimeError(f"Meshy task {task_id} timed out without glb URL")
    return _http_bytes(glb_url)


def _generate_http_glb_service(
    root: Path,
    provider: str,
    env_var: str,
    prompt: str,
    concept_path: Path | None,
    target_tris: int,
) -> bytes:
    overrides = _load_provider_overrides(root)
    base = (
        os.environ.get(env_var, "").strip()
        or str(overrides.get(provider, {}).get("api_url", "")).strip()
    ).rstrip("/")
    if not base:
        raise ProviderNotConfiguredError(
            provider,
            [env_var],
            f"请先部署 {provider} 服务并设置环境变量 {env_var}。",
        )

    payload: dict[str, Any] = {"prompt": prompt, "format": "glb"}
    if target_tris > 0:
        payload["target_tris"] = target_tris
    if concept_path and concept_path.is_file():
        payload["image_base64"] = base64.b64encode(concept_path.read_bytes()).decode("ascii")

    req = urllib.request.Request(
        f"{base}/generate",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "model/gltf-binary, application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=180.0) as resp:
        raw = resp.read()
        ct = (resp.headers.get("Content-Type") or "").lower()
        if raw[:4] == b"glTF":
            return raw
        if "json" in ct or raw.lstrip().startswith(b"{"):
            parsed = json.loads(raw.decode("utf-8"))
            if parsed.get("glb_base64"):
                return base64.b64decode(parsed["glb_base64"])
            if parsed.get("glb_url"):
                return _http_bytes(parsed["glb_url"])
            raise RuntimeError(f"{provider} returned JSON without glb_base64/glb_url: {parsed}")
        raise RuntimeError(f"{provider} returned unexpected non-glTF payload")


def generate_glb_with_provider(
    root: Path,
    provider: str,
    prompt: str,
    concept_path: Path | None = None,
    target_tris: int = 3000,
) -> bytes:
    if provider == "tripo3d":
        return _generate_tripo3d(root, prompt, concept_path, target_tris)
    if provider == "meshy":
        return _generate_meshy(root, prompt, concept_path, target_tris)
    if provider == "hunyuan3d":
        return _generate_http_glb_service(root, "hunyuan3d", "HUNYUAN3D_API_URL", prompt, concept_path, target_tris)
    if provider == "trellis":
        return _generate_http_glb_service(root, "trellis", "TRELLIS_API_URL", prompt, concept_path, target_tris)
    raise ValueError(f"Unknown external 3D provider: {provider}")
