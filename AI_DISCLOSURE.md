# AI Content & Asset Provenance Disclosure (`everyones-game`)

本文档说明 `everyones-game` 发行包中所有音频、贴图、模型与开发期素材的真实来源、开源/商业授权边界，以及面向数字发行平台（如 Steam）的预生成 AI 内容披露文本。

This document records the provenance of all audio, texture, and 3D model assets in `everyones-game`, their licensing boundaries, and the storefront disclosure text for pre-generated AI content.

---

## 1. 音频资产来源清单 / Audio Asset Provenance (`assets/audio/`)

| File | Category | Source | Tool / Model | License / Terms |
| --- | --- | --- | --- | --- |
| `assets/audio/ambient_grove.ogg` | ambient | `mirli_stable_audio_3` | Mirli (`mirli-ai/soundbox`) + `audiocpp-stable-audio-3-sfx` | Stability AI Community License |
| `assets/audio/block_break.ogg` | sfx | `hybrid_mirli_procedural` | Mirli (`mirli-ai/soundbox`) + `audiocpp-stable-audio-3-sfx` + procedural transient | Stability AI Community License |
| `assets/audio/block_place.ogg` | sfx | `hybrid_mirli_procedural` | Mirli (`mirli-ai/soundbox`) + `audiocpp-stable-audio-3-sfx` + procedural transient | Stability AI Community License |
| `assets/audio/combat_hit.ogg` | sfx | `hybrid_mirli_procedural` | Mirli (`mirli-ai/soundbox`) + `audiocpp-stable-audio-3-sfx` + procedural transient | Stability AI Community License |
| `assets/audio/interact_chime.ogg` | ui | `hybrid_mirli_procedural` | Mirli (`mirli-ai/soundbox`) + `audiocpp-stable-audio-3-sfx` + procedural transient | Stability AI Community License |
| `assets/audio/player_footstep.ogg` | sfx | `hybrid_mirli_procedural` | Mirli (`mirli-ai/soundbox`) + `audiocpp-stable-audio-3-sfx` + procedural transient | Stability AI Community License |
| `assets/audio/player_jump.ogg` | sfx | `procedural_sfx` | `tools/assets/audio_bridge.py` (pure Python math synthesis) | `everyones-game` Original |
| `assets/audio/ui_click.ogg` | ui | `procedural_sfx` | `tools/assets/audio_bridge.py` (pure Python math synthesis) | `everyones-game` Original |
| `assets/audio/earth_break.ogg`, `earth_place.ogg`, `earth_step.ogg` | sfx | `procedural_sfx` | `tools/assets/audio_bridge.py` (pure Python math synthesis) | `everyones-game` Original |
| `assets/audio/stone_break.ogg`, `stone_place.ogg`, `stone_step.ogg` | sfx | `procedural_sfx` | `tools/assets/audio_bridge.py` (pure Python math synthesis) | `everyones-game` Original |
| `assets/audio/wood_break.ogg`, `wood_place.ogg`, `wood_step.ogg` | sfx | `procedural_sfx` | `tools/assets/audio_bridge.py` (pure Python math synthesis) | `everyones-game` Original |
| `assets/audio/sand_break.ogg`, `sand_place.ogg`, `sand_step.ogg` | sfx | `procedural_sfx` | `tools/assets/audio_bridge.py` (pure Python math synthesis) | `everyones-game` Original |
| `assets/audio/foliage_break.ogg`, `foliage_place.ogg`, `foliage_step.ogg` | sfx | `procedural_sfx` | `tools/assets/audio_bridge.py` (pure Python math synthesis) | `everyones-game` Original |
| `assets/audio/water_splash.ogg`, `water_step.ogg` | sfx | `procedural_sfx` | `tools/assets/audio_bridge.py` (pure Python math synthesis) | `everyones-game` Original |
| `assets/audio/beacon_chime.ogg`, `smelter_open.ogg` | sfx | `procedural_sfx` | `tools/assets/audio_bridge.py` (pure Python math synthesis) | `everyones-game` Original |
| `assets/audio/sword_wood_hit.ogg`, `sword_stone_hit.ogg` | sfx | `procedural_sfx` | `tools/assets/audio_bridge.py` (pure Python math synthesis) | `everyones-game` Original |
| `assets/audio/player_hurt.ogg`, `slime_hurt.ogg`, `slime_attack.ogg`, `goblin_hurt.ogg`, `goblin_attack.ogg`, `golem_hurt.ogg`, `golem_attack.ogg` | sfx | `procedural_sfx` | `tools/assets/audio_bridge.py` (pure Python math synthesis) | `everyones-game` Original |

### Stability AI Community License 商业门槛说明 / Commercial Revenue Threshold
- **Mirli (`mirli-ai/soundbox`)**: MIT License; **`audio.cpp`**: Apache-2.0.
- **`audiocpp-stable-audio-3-sfx`** (Stability AI model weights): Governed by the **Stability AI Community License**.
  - **Free commercial use** is permitted as long as you and your affiliates generate **less than US $1,000,000** in annual gross revenue.
  - **At or above US $1,000,000/year**, a separate **Stability AI Enterprise License** is required.

---

## 2. 贴图、精灵与 3D 模型来源 / Textures, Sprites & 3D Models

- **Block Textures (`assets/textures/blocks/*.png`, 14 files)** & **Entity Sprites (`assets/sprites/*.png`, 6 files)**:
  - Deterministically generated offline by `tools/assets/generate_starter_pixels.py` (Pillow). No AI generation.
- **3D Entity Models (`assets/models/entities/*.glb`, 6 files)**:
  - Built locally from voxel blueprints (`*.blueprint.json`) via `tools/assets/blender_voxel_builder.py` (Blender).
- **Development-Only Assets (Excluded from Exported Player Builds)**:
  - `assets/concepts/entities/*` (e.g., `hero.png`, `source: create_art`, generated via CreateArt / Google Gemini `gemini-3.1-flash-image-preview`), `.forge/` (including `.forge/ledger.jsonl`), `*.sheet.png`, `*.blueprint.json`, `*.inspect.json`, `*.skin.png`, `*.whitebox.png`, `*.whitebox_parts.png`, `*.painted.png`, and `*.projection.json` are excluded from exported `game_data/` and `.pck` player bundles by `scripts/export_project.py`.
- **Phase A Adaptive Media Router & Pixel Refinement**:
  - The 4-tier adaptive media router logs generation provenance to `<project>/.forge/ledger.jsonl`, and deterministic Pillow + NumPy pixel refinement (`tools/assets/pixel_refine.py`) post-processes pixel-art textures without runtime AI generation.
- **OpenGame GCD (`opengame.io/gcd`) Legal Boundary**:
  - OpenGame GCD assets are **excluded** from this repository, runtime templates, plugins, and engine asset catalogs, and are usable only externally by creators in independent closed-source games.

---

## 3. 发行平台披露模板 / Storefront Pre-Generated AI Content Disclosure (e.g. Steam)

> **Pre-Generated AI Content Disclosure (Audio):**
> Six in-game sound effects and ambient audio cues (`ambient_grove.ogg`, `block_break.ogg`, `block_place.ogg`, `combat_hit.ogg`, `interact_chime.ogg`, `player_footstep.ogg`) were pre-generated during development using Mirli (`mirli-ai/soundbox`) with the `audiocpp-stable-audio-3-sfx` model (Stability AI) and post-processed/layered with deterministic procedural transients. No live/runtime AI generation is used during gameplay.
