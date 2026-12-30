---
name: workspace-authoring
description: Author and maintain file-backed workspace cards with ETag optimistic locking, candidate/accepted separation, and delivery verification.
---

# Workspace Authoring

Manage `eg-workspace` / `eg-card` artifacts safely using `workspace_*` MCP tools (available in **Project Mode** only).

## Core Rules
- **No Silent Overwrites**: Always read first with `workspace_get_card` to obtain the current `etag`, and pass `expected_etag` to `workspace_upsert_card`.
- **Lifecycle Separation**: Keep `candidate`, `review`, `accepted`, `rejected`, and `integrated` states distinct. Never delete `rejected` takes—preserve them with a `review_note` for auditability.
- **Templates**: Use `gallery`, `research`, `comparison`, `audio`, or `checklist` as defined in `tools/assets/wave1_workspace_contracts.py`.
  - `checklist` cards track feature/guardrail verification with per-item `verdict` (`pass | missing | broken | not_assessed`), `evidence`, and `human_playtested` (default `false`).
- **Context Files**: Store project-level context such as `brief.md` in `workspace/context/` using `workspace_get_context` and `workspace_put_context`.
- **No Secrets**: Never write API keys, tokens, or credentials into card titles, bodies, or metadata.

## Workflow
1. Read `brief.md` or other context via `workspace_get_context` when aligning work.
2. List existing cards with `workspace_list_cards`.
3. Read target card state and `etag` via `workspace_get_card`.
4. Upsert updates via `workspace_upsert_card` with `expected_etag`.
5. Before handoff, run `workspace_verify_delivery` to verify `eg-delivery-manifest` SHA-256 integrity and approval state.
