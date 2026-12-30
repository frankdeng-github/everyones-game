---
name: feature-handoff
description: Package verified features, project exports, and delivery manifests for final acceptance without unverified claims.
---

# Feature Handoff

Prepare a complete, verifiable handoff package after implementation and visual review.

## Checklist
1. **Brief & Gap Alignment**:
   - Read `brief.md` via `workspace_get_context` to confirm `## Keep`, `## Avoid`, and `F1..Fn` slice features.
   - Run `project_scan_gaps` to verify no unaddressed catalog, asset, or script gaps remain for the target features.
2. **Snapshot & Export (Project Mode)**:
   - Run `project_validate` and `project_create_snapshot` before packaging.
   - Export project artifacts via `project_export` if applicable.
3. **Engine & Catalog Verification**:
   - Run `eg_run_verify` (**Engine Dev Mode only**; in **Project Mode**, use `project_validate` + `godot_reload_project`) and confirm `godot_get_runtime_errors` reports zero errors.
   - Verify `art_scan_gaps` and `audio_scan_gaps` have no unaddressed blockers for the feature.
4. **Handover Checklist Card**:
   - Upsert a `checklist` template card (e.g. `handover.card.json`) via `workspace_upsert_card` (passing `expected_etag` if updating).
   - Record each `F1..Fn` and guardrail check with `verdict: "pass" | "missing" | "broken" | "not_assessed"`, concrete `evidence`, and `human_playtested: false` by default (only set `true` when a human has actually playtested).
5. **Delivery Manifest Gate**:
   - Run `workspace_verify_delivery` and confirm `ok: true`, `integrity_verified: true`, `visual_approved: true`, and `engine_ready: true`.
6. **Handoff Summary**:
   - Reference only verified card IDs, `workspace_get_card` statuses, and command outputs observed after the final edit.
   - Preserve all `rejected` takes in the card history; never claim unverified state as `accepted`.
