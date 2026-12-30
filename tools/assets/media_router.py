#!/usr/bin/env python3
"""4-tier adaptive media router, sandboxed local CLI bridge, and audit ledger."""

from __future__ import annotations

import argparse
import base64
import fcntl
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence
from urllib.parse import urlparse

from PIL import Image, ImageDraw

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools.assets.phase_a_contracts import (
    EXIT_DRY_RUN,
    EXIT_ERROR,
    EXIT_NO_ROUTE,
    EXIT_OK,
    EXIT_QA_WARN,
    LEDGER_REL_PATH,
    NON_RETRYABLE_ERROR_CODES,
    PAID_OR_CLI_ROUTES,
    ROUTE_ORDER,
    STRIPPED_CLI_ENV_KEYS,
    RouteError,
)

DEFAULT_CREATE_ART_URL = "http://127.0.0.1:43215"
DEFAULT_HTTP_TIMEOUT_S = 15.0
DOCTOR_PROBE_TIMEOUT_S = 0.75

_URL_RE = re.compile(r"https?://[^\s\"'<>]+")
_TOKEN_RE = re.compile(
    r"(?:sk-[A-Za-z0-9_-]{8,}|AIza[A-Za-z0-9_-]{12,}|Bearer\s+[A-Za-z0-9._-]+)"
)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")

_ALLOWED_CLI_TOOLS = frozenset({"image_gen", "generate_image", "create_image"})


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _scrub_text(value: str) -> str:
    value = _URL_RE.sub("[REDACTED_URL]", value)
    value = _TOKEN_RE.sub("[REDACTED_TOKEN]", value)
    value = _EMAIL_RE.sub("[REDACTED_EMAIL]", value)
    return value


def _scrub_obj(obj: Any) -> Any:
    if isinstance(obj, str):
        return _scrub_text(obj)
    if isinstance(obj, dict):
        return {str(k): _scrub_obj(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_scrub_obj(v) for v in obj]
    if isinstance(obj, tuple):
        return [_scrub_obj(v) for v in obj]
    return obj


def _resolve_create_art_url(create_art_url: str | None = None) -> str:
    url = (
        create_art_url
        or os.environ.get("EG_CREATE_ART_URL")
        or os.environ.get("CREATE_ART_URL")
        or DEFAULT_CREATE_ART_URL
    )
    return url.rstrip("/")


def _probe_http_available(url: str, timeout: float = DOCTOR_PROBE_TIMEOUT_S) -> tuple[bool, str]:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return False, "invalid_url"
    for path in ("/health", "/"):
        req = urllib.request.Request(f"{url}{path}", method="GET")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if 200 <= resp.status < 500:
                    return True, f"http_{resp.status}"
        except urllib.error.HTTPError as exc:
            if 200 <= exc.code < 500:
                return True, f"http_{exc.code}"
        except Exception:
            continue
    return False, "unreachable"


def _resolve_cli_bin(env_var: str, binary_name: str) -> str | None:
    explicit = os.environ.get(env_var, "").strip()
    if explicit:
        p = Path(explicit)
        if p.is_file() and os.access(p, os.X_OK):
            return str(p)
        found = shutil.which(explicit)
        return found
    return shutil.which(binary_name)


def doctor(root: Path, *, create_art_url: str | None = None) -> dict[str, Any]:
    """Check 4-tier route availability without spending quota."""
    root = Path(root)
    resolved_url = _resolve_create_art_url(create_art_url)
    create_art_ok, create_art_detail = _probe_http_available(resolved_url)
    gemini_ok = bool(os.environ.get("GEMINI_API_KEY", "").strip())
    openai_ok = bool(os.environ.get("OPENAI_API_KEY", "").strip())
    codex_bin = _resolve_cli_bin("EG_CODEX_BIN", "codex")
    agy_bin = _resolve_cli_bin("EG_AGY_BIN", "agy")

    routes: dict[str, dict[str, Any]] = {
        "create_art": {
            "available": create_art_ok,
            "tier": 1,
            "detail": create_art_detail,
        },
        "gemini_api": {
            "available": gemini_ok,
            "tier": 2,
            "detail": "api_key_set" if gemini_ok else "missing_GEMINI_API_KEY",
        },
        "openai_api": {
            "available": openai_ok,
            "tier": 2,
            "detail": "api_key_set" if openai_ok else "missing_OPENAI_API_KEY",
        },
        "codex_cli": {
            "available": codex_bin is not None,
            "tier": 3,
            "detail": codex_bin or "missing_codex_bin",
        },
        "agy_cli": {
            "available": agy_bin is not None,
            "tier": 3,
            "detail": agy_bin or "missing_agy_bin",
        },
        "procedural": {
            "available": True,
            "tier": 4,
            "detail": "always_available",
        },
    }

    recommended = next(
        (name for name in ROUTE_ORDER if routes[name]["available"]),
        "procedural",
    )
    return {
        "ok": True,
        "routes": routes,
        "recommended_route": recommended,
        "ledger_path": str(root / LEDGER_REL_PATH),
    }


def _has_valid_image_magic(raw: bytes) -> bool:
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if raw.startswith(b"\xff\xd8\xff"):
        return True
    if len(raw) >= 12 and raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return True
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return True
    return False


def _validate_and_normalize_png(raw: bytes, *, route: str) -> bytes:
    if not raw or not _has_valid_image_magic(raw):
        raise RouteError(
            "invalid image magic bytes",
            code="invalid_image",
            retryable=True,
            exit_code=EXIT_ERROR,
            route=route,
        )
    try:
        with Image.open(io.BytesIO(raw)) as probe:
            probe.verify()
        with Image.open(io.BytesIO(raw)) as img:
            rgba = img.convert("RGBA")
            out = io.BytesIO()
            rgba.save(out, format="PNG")
            return out.getvalue()
    except Exception as exc:
        raise RouteError(
            f"image verification failed: {exc}",
            code="invalid_image",
            retryable=True,
            exit_code=EXIT_ERROR,
            route=route,
        ) from exc


def _run_create_art(
    *,
    create_art_url: str,
    asset_id: str,
    prompt: str,
    kind: str,
    target_size: Sequence[int],
    model: str | None,
) -> bytes:
    payload = {
        "asset_id": asset_id,
        "prompt": prompt,
        "kind": kind,
        "target_size": [int(target_size[0]), int(target_size[1])],
        "model": model,
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        f"{create_art_url}/generate",
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=DEFAULT_HTTP_TIMEOUT_S) as resp:
            body = resp.read()
            ctype = resp.headers.get("Content-Type", "")
    except urllib.error.HTTPError as exc:
        raise RouteError(
            f"create_art HTTP {exc.code}",
            code="create_art_http_error",
            retryable=exc.code >= 500 or exc.code == 429,
            exit_code=EXIT_ERROR,
            route="create_art",
        ) from exc
    except Exception as exc:
        raise RouteError(
            f"create_art request failed: {exc}",
            code="create_art_unreachable",
            retryable=True,
            exit_code=EXIT_ERROR,
            route="create_art",
        ) from exc

    if "application/json" in ctype or body.lstrip().startswith(b"{"):
        parsed = json.loads(body.decode("utf-8"))
        b64 = parsed.get("png_base64") or parsed.get("image_base64")
        if not b64:
            raise RouteError(
                "create_art JSON missing image payload",
                code="invalid_response",
                retryable=True,
                exit_code=EXIT_ERROR,
                route="create_art",
            )
        raw = base64.b64decode(b64)
    else:
        raw = body
    return _validate_and_normalize_png(raw, route="create_art")


def _classify_http_error(code: int, body_text: str, route: str) -> RouteError:
    lower = body_text.lower()
    if code in (400, 403, 451) and any(
        tok in lower for tok in ("moderation", "safety", "content_policy", "refusal", "blocked")
    ):
        return RouteError(
            f"{route} moderation refusal (HTTP {code})",
            code="moderation_refusal",
            retryable=False,
            exit_code=EXIT_ERROR,
            route=route,
        )
    if code == 402 or any(
        tok in lower for tok in ("insufficient_quota", "billing", "payment_required")
    ):
        return RouteError(
            f"{route} possible charge/quota failure (HTTP {code})",
            code="possible_charge_failure",
            retryable=False,
            exit_code=EXIT_ERROR,
            route=route,
        )
    return RouteError(
        f"{route} HTTP {code}",
        code="http_error",
        retryable=code >= 500 or code == 429,
        exit_code=EXIT_ERROR,
        route=route,
    )


def _run_gemini_api(
    *,
    asset_id: str,
    prompt: str,
    kind: str,
    target_size: Sequence[int],
    model: str | None,
) -> bytes:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RouteError(
            "GEMINI_API_KEY not set",
            code="route_unavailable",
            retryable=True,
            exit_code=EXIT_NO_ROUTE,
            route="gemini_api",
        )
    base_url = (
        os.environ.get("EG_GEMINI_BASE_URL")
        or os.environ.get("GEMINI_BASE_URL")
        or "https://generativelanguage.googleapis.com"
    ).rstrip("/")
    chosen_model = model or "imagen-3.0-generate-002"
    url = f"{base_url}/v1beta/models/{chosen_model}:predict"
    payload = {
        "instances": [{"prompt": f"[{kind}] {prompt} ({target_size[0]}x{target_size[1]})"}],
        "parameters": {"sampleCount": 1, "assetId": asset_id},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=DEFAULT_HTTP_TIMEOUT_S) as resp:
            parsed = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body_text = exc.read().decode("utf-8", errors="replace")
        raise _classify_http_error(exc.code, body_text, "gemini_api") from exc
    except Exception as exc:
        raise RouteError(
            f"gemini_api request failed: {exc}",
            code="network_error",
            retryable=True,
            exit_code=EXIT_ERROR,
            route="gemini_api",
        ) from exc

    preds = parsed.get("predictions") or []
    b64 = preds[0].get("bytesBase64Encoded") if preds and isinstance(preds[0], dict) else None
    if not b64:
        raise RouteError(
            "gemini_api response missing image bytes",
            code="invalid_response",
            retryable=True,
            exit_code=EXIT_ERROR,
            route="gemini_api",
        )
    return _validate_and_normalize_png(base64.b64decode(b64), route="gemini_api")


def _run_openai_api(
    *,
    asset_id: str,
    prompt: str,
    kind: str,
    target_size: Sequence[int],
    model: str | None,
) -> bytes:
    api_key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not api_key:
        raise RouteError(
            "OPENAI_API_KEY not set",
            code="route_unavailable",
            retryable=True,
            exit_code=EXIT_NO_ROUTE,
            route="openai_api",
        )
    base_url = (
        os.environ.get("EG_OPENAI_BASE_URL")
        or os.environ.get("OPENAI_BASE_URL")
        or "https://api.openai.com"
    ).rstrip("/")
    chosen_model = model or "gpt-image-1"
    url = f"{base_url}/v1/images/generations"
    payload = {
        "model": chosen_model,
        "prompt": f"[{kind}] {prompt}",
        "size": f"{int(target_size[0])}x{int(target_size[1])}",
        "response_format": "b64_json",
        "user": asset_id,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=DEFAULT_HTTP_TIMEOUT_S) as resp:
            parsed = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body_text = exc.read().decode("utf-8", errors="replace")
        raise _classify_http_error(exc.code, body_text, "openai_api") from exc
    except Exception as exc:
        raise RouteError(
            f"openai_api request failed: {exc}",
            code="network_error",
            retryable=True,
            exit_code=EXIT_ERROR,
            route="openai_api",
        ) from exc

    data_list = parsed.get("data") or []
    b64 = data_list[0].get("b64_json") if data_list and isinstance(data_list[0], dict) else None
    if not b64:
        raise RouteError(
            "openai_api response missing b64_json",
            code="invalid_response",
            retryable=True,
            exit_code=EXIT_ERROR,
            route="openai_api",
        )
    return _validate_and_normalize_png(base64.b64decode(b64), route="openai_api")


def _run_sandboxed_cli(
    *,
    route_name: str,
    bin_path: str,
    asset_id: str,
    prompt: str,
    kind: str,
    target_size: Sequence[int],
    model: str | None,
) -> bytes:
    child_env = os.environ.copy()
    for key in STRIPPED_CLI_ENV_KEYS:
        child_env.pop(key, None)

    with tempfile.TemporaryDirectory(prefix=f"eg_{route_name}_") as tmpdir:
        tmp_path = Path(tmpdir)
        out_file = tmp_path / "output.png"
        child_env["TMPDIR"] = tmpdir
        child_env["TEMP"] = tmpdir
        child_env["TMP"] = tmpdir

        cmd = [
            bin_path,
            "--output",
            str(out_file),
            "--prompt",
            prompt,
            "--asset-id",
            asset_id,
            "--kind",
            kind,
            "--size",
            f"{int(target_size[0])}x{int(target_size[1])}",
        ]
        if model:
            cmd.extend(["--model", model])

        proc = subprocess.Popen(
            cmd,
            cwd=tmpdir,
            env=child_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            bufsize=1,
        )

        image_gen_calls = 0
        assert proc.stdout is not None
        try:
            for raw_line in proc.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(event, dict):
                    continue
                ev_type = str(event.get("type", "")).lower()
                tool_name = str(event.get("tool") or event.get("name") or "").lower()
                if ev_type in {"tool_call", "tool_use", "function_call"} or tool_name:
                    if tool_name and tool_name not in _ALLOWED_CLI_TOOLS:
                        proc.kill()
                        proc.wait()
                        raise RouteError(
                            f"{route_name} attempted disallowed tool call: {tool_name}",
                            code="policy_violation",
                            retryable=False,
                            exit_code=EXIT_ERROR,
                            route=route_name,
                        )
                    image_gen_calls += 1
                    if image_gen_calls > 1:
                        proc.kill()
                        proc.wait()
                        raise RouteError(
                            f"{route_name} exceeded max image_gen calls ({image_gen_calls})",
                            code="policy_violation",
                            retryable=False,
                            exit_code=EXIT_ERROR,
                            route=route_name,
                        )
        finally:
            if proc.poll() is None:
                proc.wait(timeout=30)

        stderr_text = proc.stderr.read() if proc.stderr is not None else ""
        if proc.returncode != 0:
            raise RouteError(
                f"{route_name} exited with {proc.returncode}: {_scrub_text(stderr_text[:200])}",
                code="cli_failed",
                retryable=True,
                exit_code=EXIT_ERROR,
                route=route_name,
            )

        if not out_file.exists() or out_file.is_symlink():
            raise RouteError(
                f"{route_name} output missing or symlink",
                code="policy_violation" if out_file.is_symlink() else "missing_output",
                retryable=not out_file.is_symlink(),
                exit_code=EXIT_ERROR,
                route=route_name,
            )
        raw = out_file.read_bytes()
        return _validate_and_normalize_png(raw, route=route_name)


def _run_procedural(
    *,
    asset_id: str,
    prompt: str,
    kind: str,
    target_size: Sequence[int],
) -> bytes:
    w = max(1, int(target_size[0]))
    h = max(1, int(target_size[1]))
    digest = hashlib.sha256(f"{asset_id}:{prompt}:{kind}".encode("utf-8")).digest()
    bg = (digest[0], digest[1], digest[2], 255)
    fg = (digest[3], digest[4], digest[5], 255)
    accent = (digest[6], digest[7], digest[8], 255)

    img = Image.new("RGBA", (w, h), bg)
    draw = ImageDraw.Draw(img)
    pad_x = max(1, w // 6)
    pad_y = max(1, h // 6)
    draw.rectangle([pad_x, pad_y, max(pad_x, w - pad_x - 1), max(pad_y, h - pad_y - 1)], fill=fg)
    draw.ellipse(
        [w // 3, h // 3, max(w // 3, (2 * w) // 3), max(h // 3, (2 * h) // 3)],
        fill=accent,
    )
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def append_ledger_entry(root: Path, entry: dict[str, Any]) -> Path:
    """Append a scrubbed JSON line to <root>/.forge/ledger.jsonl with flock + fsync."""
    root = Path(root)
    ledger_path = root / LEDGER_REL_PATH
    ledger_path.parent.mkdir(parents=True, exist_ok=True)
    scrubbed = _scrub_obj(dict(entry))
    if "ts" not in scrubbed:
        scrubbed["ts"] = _utc_now_iso()
    line = json.dumps(scrubbed, sort_keys=True) + "\n"

    with open(ledger_path, "a", encoding="utf-8") as fh:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            fh.write(line)
            fh.flush()
            os.fsync(fh.fileno())
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    return ledger_path


def read_ledger_summary(root: Path) -> dict[str, Any]:
    """Read <root>/.forge/ledger.jsonl and return aggregated counts and entries."""
    root = Path(root)
    ledger_path = root / LEDGER_REL_PATH
    by_route: dict[str, int] = {}
    by_status: dict[str, int] = {}
    total_cost = 0.0
    entries: list[dict[str, Any]] = []

    if ledger_path.is_file():
        with open(ledger_path, "r", encoding="utf-8") as fh:
            for raw_line in fh:
                line = raw_line.strip()
                if not line:
                    continue
                item = json.loads(line)
                entries.append(item)
                r = str(item.get("route", "unknown"))
                s = str(item.get("status", "unknown"))
                by_route[r] = by_route.get(r, 0) + 1
                by_status[s] = by_status.get(s, 0) + 1
                total_cost += float(item.get("cost_estimate_usd", 0.0) or 0.0)

    return {
        "ledger_path": str(ledger_path),
        "total_entries": len(entries),
        "by_route": by_route,
        "by_status": by_status,
        "total_cost_usd": round(total_cost, 6),
        "entries": entries,
    }


def _write_output_atomic(output_path: Path, png_bytes: bytes) -> None:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".eg_out_", dir=str(output_path.parent))
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(png_bytes)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, output_path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def route_image(
    root: Path,
    *,
    asset_id: str,
    prompt: str,
    kind: str,
    target_size: Sequence[int],
    route: str = "auto",
    execute: bool = False,
    create_art_url: str | None = None,
    model: str | None = None,
    reference_images: Sequence[Path] | None = None,
    output_path: Path | None = None,
) -> dict[str, Any]:
    """Route an image generation request across 4 tiers with dry-run & audit ledger."""
    del reference_images  # reserved for future reference-image-aware providers
    root = Path(root)
    started = time.monotonic()

    if route != "auto" and route not in ROUTE_ORDER:
        raise RouteError(
            f"unknown route: {route}",
            code="unknown_route",
            retryable=False,
            exit_code=EXIT_ERROR,
            route=route,
        )

    doc = doctor(root, create_art_url=create_art_url)
    routes_info = doc["routes"]

    if route == "auto":
        candidates = [name for name in ROUTE_ORDER if routes_info[name]["available"]]
    else:
        if not routes_info[route]["available"]:
            raise RouteError(
                f"requested route unavailable: {route}",
                code="route_unavailable",
                retryable=False,
                exit_code=EXIT_NO_ROUTE,
                route=route,
            )
        candidates = [route]

    resolved_url = _resolve_create_art_url(create_art_url)
    last_error: RouteError | None = None

    for candidate in candidates:
        if candidate in PAID_OR_CLI_ROUTES and not execute:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            entry = {
                "ts": _utc_now_iso(),
                "asset_id": asset_id,
                "route": candidate,
                "dry_run": True,
                "status": "dry_run",
                "exit_code": EXIT_DRY_RUN,
                "elapsed_ms": elapsed_ms,
                "cost_estimate_usd": 0.0,
            }
            append_ledger_entry(root, entry)
            return {
                "ok": True,
                "route": candidate,
                "dry_run": True,
                "exit_code": EXIT_DRY_RUN,
                "png_bytes": None,
                "sha256": "",
                "elapsed_ms": elapsed_ms,
                "cost_estimate_usd": 0.0,
                "ledger_entry": entry,
                "warnings": ["dry_run_only: pass execute=True to run paid/CLI route"],
            }

        try:
            if candidate == "create_art":
                png_bytes = _run_create_art(
                    create_art_url=resolved_url,
                    asset_id=asset_id,
                    prompt=prompt,
                    kind=kind,
                    target_size=target_size,
                    model=model,
                )
                cost = 0.0
            elif candidate == "gemini_api":
                png_bytes = _run_gemini_api(
                    asset_id=asset_id,
                    prompt=prompt,
                    kind=kind,
                    target_size=target_size,
                    model=model,
                )
                cost = 0.04
            elif candidate == "openai_api":
                png_bytes = _run_openai_api(
                    asset_id=asset_id,
                    prompt=prompt,
                    kind=kind,
                    target_size=target_size,
                    model=model,
                )
                cost = 0.04
            elif candidate == "codex_cli":
                bin_path = str(routes_info["codex_cli"]["detail"])
                png_bytes = _run_sandboxed_cli(
                    route_name="codex_cli",
                    bin_path=bin_path,
                    asset_id=asset_id,
                    prompt=prompt,
                    kind=kind,
                    target_size=target_size,
                    model=model,
                )
                cost = 0.0
            elif candidate == "agy_cli":
                bin_path = str(routes_info["agy_cli"]["detail"])
                png_bytes = _run_sandboxed_cli(
                    route_name="agy_cli",
                    bin_path=bin_path,
                    asset_id=asset_id,
                    prompt=prompt,
                    kind=kind,
                    target_size=target_size,
                    model=model,
                )
                cost = 0.0
            else:
                png_bytes = _run_procedural(
                    asset_id=asset_id,
                    prompt=prompt,
                    kind=kind,
                    target_size=target_size,
                )
                cost = 0.0

            sha256 = hashlib.sha256(png_bytes).hexdigest()
            if output_path is not None:
                _write_output_atomic(output_path, png_bytes)

            elapsed_ms = int((time.monotonic() - started) * 1000)
            entry = {
                "ts": _utc_now_iso(),
                "asset_id": asset_id,
                "route": candidate,
                "dry_run": False,
                "status": "ok",
                "exit_code": EXIT_OK,
                "sha256": sha256,
                "output_path": str(output_path) if output_path is not None else "",
                "elapsed_ms": elapsed_ms,
                "cost_estimate_usd": cost,
            }
            append_ledger_entry(root, entry)
            return {
                "ok": True,
                "route": candidate,
                "dry_run": False,
                "exit_code": EXIT_OK,
                "png_bytes": png_bytes,
                "sha256": sha256,
                "elapsed_ms": elapsed_ms,
                "cost_estimate_usd": cost,
                "ledger_entry": entry,
                "warnings": [],
            }
        except RouteError as exc:
            elapsed_ms = int((time.monotonic() - started) * 1000)
            err_entry = {
                "ts": _utc_now_iso(),
                "asset_id": asset_id,
                "route": candidate,
                "dry_run": False,
                "status": "error",
                "exit_code": exc.exit_code,
                "elapsed_ms": elapsed_ms,
                "error_code": exc.code,
            }
            append_ledger_entry(root, err_entry)
            if not exc.retryable or exc.code in NON_RETRYABLE_ERROR_CODES:
                raise
            last_error = exc
            continue

    if last_error is not None:
        raise last_error
    raise RouteError(
        "no available route",
        code="no_route",
        retryable=False,
        exit_code=EXIT_NO_ROUTE,
    )


def _parse_size(raw: str) -> tuple[int, int]:
    parts = raw.lower().split("x", 1)
    if len(parts) != 2:
        raise argparse.ArgumentTypeError("size must be WxH, e.g. 64x64")
    return int(parts[0]), int(parts[1])


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="media_router", description="4-tier adaptive media router")
    parser.add_argument("--root", type=Path, default=Path.cwd())
    sub = parser.add_subparsers(dest="command", required=True)

    p_doc = sub.add_parser("doctor", help="Check route availability")
    p_doc.add_argument("--create-art-url", default=None)

    p_gen = sub.add_parser("generate", help="Route and generate an image")
    p_gen.add_argument("--asset-id", required=True)
    p_gen.add_argument("--prompt", required=True)
    p_gen.add_argument("--kind", default="sprite")
    p_gen.add_argument("--size", type=_parse_size, default=(64, 64))
    p_gen.add_argument("--route", default="auto")
    p_gen.add_argument("--execute", action="store_true")
    p_gen.add_argument("--create-art-url", default=None)
    p_gen.add_argument("--model", default=None)
    p_gen.add_argument("--output", type=Path, default=None)

    sub.add_parser("ledger", help="Show ledger summary")

    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.command == "doctor":
        print(json.dumps(doctor(args.root, create_art_url=args.create_art_url), indent=2))
        return EXIT_OK
    if args.command == "ledger":
        print(json.dumps(read_ledger_summary(args.root), indent=2))
        return EXIT_OK
    if args.command == "generate":
        try:
            res = route_image(
                args.root,
                asset_id=args.asset_id,
                prompt=args.prompt,
                kind=args.kind,
                target_size=args.size,
                route=args.route,
                execute=args.execute,
                create_art_url=args.create_art_url,
                model=args.model,
                output_path=args.output,
            )
        except RouteError as exc:
            print(json.dumps({"ok": False, "error": str(exc), "error_code": exc.code}), file=sys.stderr)
            return exc.exit_code
        out = {k: v for k, v in res.items() if k != "png_bytes"}
        print(json.dumps(out, indent=2))
        return int(res.get("exit_code", EXIT_OK))
    return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
