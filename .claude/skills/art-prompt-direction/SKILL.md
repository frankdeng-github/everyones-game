---
name: art-prompt-direction
description: Guide creators through a short interview to establish a Project Style Bible (style.md) or refine structured per-asset art specs (art_specs.json) and compile pipeline-safe prompts.
---

# Art Prompt Direction

Turn vague asset ideas into consistent, pipeline-ready prompts using a 3-layer architecture:
1. **Layer 1 (Project Style Bible)**: `workspace/context/style.md` (seeded from 4 built-in Style Chipsets).
2. **Layer 2 (Structured Asset Spec)**: `workspace/context/art_specs.json` (archetype, silhouette, outfit/gear, palette, materials, signature props, mood).
3. **Layer 3 (Pipeline-Aware Compiler)**: Compiles Layer 1 + Layer 2 into `single_3d` (`1:1`), `turnaround_sheet` (`16:9`), `whitebox_paint` (`16:9`), block_texture, entity_sprite, or item_icon.

## Workflow A: Project Style Bible (`style.md`)
1. **Inspect Existing Context**:
   - Call `workspace_get_context` for `style.md` (or `art_get_prompt_spec` in Engine Mode).
2. **Load One Style Chipset**:
   - Call `art_list_style_chipsets` and load **only the single best-matching chipset** via `art_get_style_chipset`.
3. **One-Round Clarifying Questions (3–4 Questions with Defaults)**:
   - Ask at most **3–4** concise questions, each with a sensible default:
     1. Overall art direction & proportions (e.g. `sunlit-cedar-voxel` 1:2.5 chunky voxel).
     2. Primary & accent color palette.
     3. Surface materials & lighting feel.
     4. Hard `Avoid` guardrails (e.g. no photorealism, no glossy plastic, no floor shadows).
4. **Persist Style Bible**:
   - Save via `art_apply_style_chipset` (works in both Project Mode and Engine Mode; or `workspace_put_context`).

## Workflow B: Single Character / Asset Spec Interview
1. **Inspect Current Spec**:
   - Call `art_get_prompt_spec` with `asset_id` (and `kind="entity_concept"` for 3D characters).
2. **One-Round Clarifying Questions (2–4 Questions with Defaults)**:
   - Ask at most **2–4** targeted questions, each with a sensible default derived from entity metadata:
     1. Character archetype & vibe (`archetype` / `mood`).
     2. Outfit, armor & silhouette hooks (`outfit_gear` / `silhouette`).
     3. Signature weapon or props (`signature_props`) and palette accents (`palette`).
     4. Target 3D view mode:
        - `single_3d` (`1:1`, default — required for Tripo3D / Meshy / Hunyuan3D / TRELLIS and concept palette extraction).
        - `turnaround_sheet` (`16:9`, 3-view orthographic reference for human/blueprint review only — do NOT feed directly into single-image 3D APIs).
        - `whitebox_paint` (`16:9`, Phase B 5-view orthographic skin paint-over preserving `#FF00FF` key background).
3. **Save & Verify Compiled Prompt**:
   - Write crisp English structured fields via `art_upsert_prompt_spec` (`sync_entity=true` when updating repo entities).
   - Verify the compiled `prompt`, `aspect_ratio`, and any `warnings` via `art_compile_prompt`.
