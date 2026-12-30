#!/usr/bin/env python3
"""Frozen Phase A contracts for media_router, pixel_refine, and create_art_bridge.

Read-only during Phase 1 parallel execution. Canonical signatures:
- pixel_refine.matte_key_rgba(img, *, key_color="auto", tolerance=24.0, despill=True) -> tuple[Image.Image, dict[str, Any]]
- pixel_refine.invert_pixel_grid(img, *, target_size=None) -> tuple[Image.Image, dict[str, Any]]
- pixel_refine.quantize_oklab(img, *, max_colors=24, palette_hex=None, protect_small_accents=True) -> tuple[Image.Image, dict[str, Any]]
- pixel_refine.refine_pixel_asset(raw_bytes: bytes, target_size: Sequence[int], kind: str, *, palette_hex: Sequence[str] | None = None, max_colors: int | None = None, key_color: str = "auto") -> tuple[bytes, dict[str, Any]]
- media_router.doctor(root: Path, *, create_art_url: str | None = None) -> dict[str, Any]
- media_router.route_image(root: Path, *, asset_id: str, prompt: str, kind: str, target_size: Sequence[int], route: str = "auto", execute: bool = False, create_art_url: str | None = None, model: str | None = None, reference_images: Sequence[Path] | None = None, output_path: Path | None = None) -> dict[str, Any]
- media_router.append_ledger_entry(root: Path, entry: dict[str, Any]) -> Path
- media_router.read_ledger_summary(root: Path) -> dict[str, Any]
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, Sequence, TypedDict

from PIL import Image

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_DRY_RUN = 2
EXIT_NO_ROUTE = 3
EXIT_QA_WARN = 4

ROUTE_ORDER: tuple[str, ...] = (
    "create_art",
    "gemini_api",
    "openai_api",
    "codex_cli",
    "agy_cli",
    "procedural",
)
PAID_OR_CLI_ROUTES: frozenset[str] = frozenset(
    {"gemini_api", "openai_api", "codex_cli", "agy_cli"}
)
NON_RETRYABLE_ERROR_CODES: frozenset[str] = frozenset(
    {"moderation_refusal", "possible_charge_failure", "policy_violation", "dry_run_required"}
)
STRIPPED_CLI_ENV_KEYS: tuple[str, ...] = (
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "ANTHROPIC_API_KEY",
    "XAI_API_KEY",
    "TRIPO_API_KEY",
    "MESHY_API_KEY",
)
LEDGER_REL_PATH = ".forge/ledger.jsonl"


class RouteError(RuntimeError):
    """Typed failure for media routing with retryability and graded exit code."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "route_error",
        retryable: bool = False,
        exit_code: int = EXIT_ERROR,
        route: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable
        self.exit_code = exit_code
        self.route = route


class PixelRefineQA(TypedDict, total=False):
    detected_cell_px: int
    grid_confidence: float
    unique_colors: int
    transparent_ratio: float
    matte_residue_ratio: float
    qa_status: str
    warnings: list[str]
    not_proven: list[str]
    exit_code: int
    target_size: list[int]


class LedgerEntry(TypedDict, total=False):
    ts: str
    job_id: str
    asset_id: str
    route: str
    dry_run: bool
    status: str
    exit_code: int
    sha256: str
    output_path: str
    elapsed_ms: int
    cost_estimate_usd: float
    qa_status: str
    error_code: str


class RouteImageResult(TypedDict, total=False):
    ok: bool
    route: str
    dry_run: bool
    exit_code: int
    png_bytes: bytes | None
    sha256: str
    elapsed_ms: int
    cost_estimate_usd: float
    ledger_entry: LedgerEntry
    warnings: list[str]
    error: str
    error_code: str


class PixelRefineModule(Protocol):
    def matte_key_rgba(
        self,
        img: Image.Image,
        *,
        key_color: str = "auto",
        tolerance: float = 24.0,
        despill: bool = True,
    ) -> tuple[Image.Image, dict[str, Any]]: ...

    def invert_pixel_grid(
        self,
        img: Image.Image,
        *,
        target_size: Sequence[int] | None = None,
    ) -> tuple[Image.Image, dict[str, Any]]: ...

    def quantize_oklab(
        self,
        img: Image.Image,
        *,
        max_colors: int = 24,
        palette_hex: Sequence[str] | None = None,
        protect_small_accents: bool = True,
    ) -> tuple[Image.Image, dict[str, Any]]: ...

    def refine_pixel_asset(
        self,
        raw_bytes: bytes,
        target_size: Sequence[int],
        kind: str,
        *,
        palette_hex: Sequence[str] | None = None,
        max_colors: int | None = None,
        key_color: str = "auto",
    ) -> tuple[bytes, dict[str, Any]]: ...


class MediaRouterModule(Protocol):
    def doctor(
        self,
        root: Path,
        *,
        create_art_url: str | None = None,
    ) -> dict[str, Any]: ...

    def route_image(
        self,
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
    ) -> dict[str, Any]: ...

    def append_ledger_entry(self, root: Path, entry: dict[str, Any]) -> Path: ...

    def read_ledger_summary(self, root: Path) -> dict[str, Any]: ...
