# Workspace Authoring Process

File-backed workspace cards (`eg-workspace` v1 / `eg-card` v1) provide auditable collaboration between agents and reviewers.

## 1. Contracts & Templates
Canonical schemas and limits are frozen in `tools/assets/wave1_workspace_contracts.py`:
- **Templates**: `gallery`, `research`, `comparison`, `audio`.
- **Item Statuses**: `candidate`, `review`, `accepted`, `rejected`, `integrated`.
- **Approval States**: `unreviewed`, `visual_accepted`, `engine_integrated`.

## 2. Optimistic Locking (`expected_etag`)
1. List cards with `workspace_list_cards`.
2. Read the target card and its current `etag` via `workspace_get_card`.
3. Pass `expected_etag` when calling `workspace_upsert_card`. Concurrent modifications fail fast instead of silently overwriting prior work.

## 3. Delivery Manifest Verification
Before final handoff, run `workspace_verify_delivery` to validate `eg-delivery-manifest` SHA-256 checksums, file sizes, and approval state.
