---
name: game-concept-and-brief
description: Turn a creator's rough game idea into a one-page Game Brief (with Keep/Avoid guardrails and F1..Fn slice features) using on-demand Voxel Genre Chipsets.
---

# Game Concept & Brief

Turn a creator's rough game idea into a concrete, one-page `brief.md` before any world, asset, or script authoring begins.

## Workflow
1. **Load Existing Context**:
   - Call `workspace_get_context` for `brief.md` (and `goals.md` / `style.md` if present) to avoid overwriting prior decisions.
2. **Select & Load One Voxel Genre Chipset (On-Demand)**:
   - Call `workspace_list_chipsets` to inspect available genre chipsets (`survival-craft`, `voxel-roguelite`, `cozy-homestead`, `base-defense`, `voxel-puzzle-adventure`, `co-op-sandbox`).
   - Load **only the single best-matching chipset** via `workspace_get_chipset`. Do not load all chipsets into context.
3. **One-Round Clarifying Questions (With Defaults)**:
   - Ask at most **3–4** targeted questions adapted from the loaded chipset, each with a clear sensible default so the creator can reply in one short message (or accept defaults).
4. **Write One-Page `brief.md`**:
   - Save `brief.md` via `workspace_put_context` using these exact top-level sections:
     - `## Vision` — 1–2 sentence pitch, player fantasy, and target tone.
     - `## First Minute` — `M1..Mn` concrete beats from spawn to first reward.
     - `## Core Loop & Challenge` — `C1..Cn` repeatable loop and primary tension/failure mode.
     - `## Slice Features` — `F1..Fn` scoped, testable vertical-slice features mapped to `everyones-game` primitives (`blocks`, `items`, `recipes`, `containers`, `entities`, `biomes`, `structures`, `graphs`, `scripts`).
     - `## Out of Scope` — explicit deferrals for this slice.
     - `## Keep` — non-negotiable pillars and invariants to preserve.
     - `## Avoid` — genre pitfalls and anti-patterns to reject.
5. **Scan Project Gaps**:
   - Call `project_scan_gaps` immediately after saving `brief.md` to surface missing blocks, items, recipes, entities, structures, or scripts needed for `F1..Fn`.
