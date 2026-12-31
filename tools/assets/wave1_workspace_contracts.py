#!/usr/bin/env python3
"""Frozen Phase 0 contracts for Wave 1 (workspace_cards, delivery_manifest, skills, and MCP tools).

Read-only during Phase 1 parallel execution. Canonical signatures:
- workspace_cards.validate_workspace_registry(data: dict) -> dict
- workspace_cards.validate_card_document(data: dict, card_dir: Path | None = None) -> dict
- workspace_cards.compute_etag(raw_bytes: bytes) -> str
- workspace_cards.list_cards(project_root: Path) -> dict
- workspace_cards.read_card(project_root: Path, card_id: str, step_path: str) -> dict
- workspace_cards.upsert_card(project_root: Path, card_id: str, step_path: str, card_data: dict, *, expected_etag: str | None = None) -> dict
- delivery_manifest.build_delivery_manifest(card_dir: Path, plan: dict, project_root: Path, *, out_path: Path | None = None, overwrite: bool = False) -> dict
- delivery_manifest.verify_delivery_manifest(manifest_path: Path, project_root: Path) -> dict
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Protocol, TypedDict

WORKSPACE_FORMAT = "eg-workspace"
WORKSPACE_VERSION = 1

CARD_FORMAT = "eg-card"
CARD_VERSION = 1

DELIVERY_FORMAT = "eg-delivery-manifest"
DELIVERY_VERSION = 1

CARD_TEMPLATES: tuple[str, ...] = ("gallery", "research", "comparison", "audio", "checklist")
CHECKLIST_VERDICTS: tuple[str, ...] = ("pass", "missing", "broken", "not_assessed")
CARD_ITEM_STATUSES: tuple[str, ...] = ("candidate", "review", "accepted", "rejected", "integrated")
APPROVAL_STATES: tuple[str, ...] = ("unreviewed", "visual_accepted", "engine_integrated")
PROJECT_STAGES: tuple[str, ...] = ("concept", "brief_ready", "vertical_slice", "playtest_pending", "ready_for_export")

CARD_ID_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,79}$"

ALLOWED_IMAGE_EXTS: tuple[str, ...] = (".png", ".jpg", ".jpeg", ".webp", ".gif")
ALLOWED_AUDIO_EXTS: tuple[str, ...] = (".ogg", ".wav", ".mp3")

MAX_CARD_ITEMS = 200
MAX_CARD_BYTES = 1024 * 1024
MAX_MEDIA_BYTES = 16 * 1024 * 1024
MAX_TITLE_LEN = 200
MAX_SUMMARY_LEN = 20000
MAX_BODY_LEN = 40000

SECRET_PREFIXES: tuple[str, ...] = (
    "sk-",
    "ghp_",
    "gho_",
    "ghu_",
    "ghs_",
    "github_pat_",
    "AIza",
    "Bearer ",
    "xoxb-",
    "xoxp-",
    "AKIA",
)

CONTEXT_FILES: tuple[str, ...] = ("brief.md", "goals.md", "style.md", "preferences.md")

SKILL_NAMES: tuple[str, ...] = (
    "3d-production-routing",
    "art-prompt-direction",
    "character-voxel-and-rig",
    "game-audio-workflow",
    "game-concept-and-brief",
    "game-level-design",
    "game-ui-workflow",
    "game-vfx-workflow",
    "gameplay-visual-review",
    "visual-polish-terminology",
    "workspace-authoring",
    "feature-handoff",
)

NEW_WORKSPACE_MCP_TOOLS: tuple[str, ...] = (
    "workspace_list_cards",
    "workspace_get_card",
    "workspace_upsert_card",
    "workspace_verify_delivery",
    "workspace_get_context",
    "workspace_put_context",
    "workspace_list_chipsets",
    "workspace_get_chipset",
    "project_scan_gaps",
)

ENGINE_ONLY_MCP_TOOLS: tuple[str, ...] = (
    "godot_add_node",
    "godot_update_node_properties",
    "godot_delete_node",
    "godot_save_scene",
    "godot_reimport_assets",
    "eg_run_verify",
)

PROJECT_SAFE_GODOT_TOOLS: tuple[str, ...] = (
    "godot_get_status",
    "godot_get_scene_tree",
    "godot_get_runtime_errors",
    "godot_capture_screenshot",
    "godot_reload_project",
)


class CardItem(TypedDict, total=False):
    id: str
    title: str
    body: str
    status: str
    image: str
    compare_image: str
    compare_label_a: str
    compare_label_b: str
    audio: str
    alt: str
    prompt: str
    url: str
    link_label: str
    asset_ref: dict[str, Any]
    source_sha256: str
    provider: str
    model: str
    receipt_id: str
    review_note: str
    brief_item_id: str
    verdict: str
    evidence: str


class CardDocument(TypedDict, total=False):
    format: str
    version: int
    template: str
    title: str
    summary: str
    human_playtested: bool
    brief_ref: str
    items: list[CardItem]


class DeliveryFileEntry(TypedDict, total=False):
    path: str
    sha256: str
    bytes: int
    role: str
    asset_id: str


class DeliveryVerifyResult(TypedDict, total=False):
    ok: bool
    integrity_verified: bool
    visual_approved: bool
    engine_ready: bool
    approval_state: str
    errors: list[str]
    manifest: dict[str, Any]


class WorkspaceCardsModule(Protocol):
    def validate_workspace_registry(self, data: dict[str, Any]) -> dict[str, Any]: ...
    def validate_card_document(self, data: dict[str, Any], card_dir: Path | None = None) -> dict[str, Any]: ...
    def compute_etag(self, raw_bytes: bytes) -> str: ...
    def list_cards(self, project_root: Path) -> dict[str, Any]: ...
    def read_card(self, project_root: Path, card_id: str, step_path: str) -> dict[str, Any]: ...
    def upsert_card(
        self,
        project_root: Path,
        card_id: str,
        step_path: str,
        card_data: dict[str, Any],
        *,
        expected_etag: str | None = None,
    ) -> dict[str, Any]: ...


class DeliveryManifestModule(Protocol):
    def build_delivery_manifest(
        self,
        card_dir: Path,
        plan: dict[str, Any],
        project_root: Path,
        *,
        out_path: Path | None = None,
        overwrite: bool = False,
    ) -> dict[str, Any]: ...
    def verify_delivery_manifest(self, manifest_path: Path, project_root: Path) -> dict[str, Any]: ...
