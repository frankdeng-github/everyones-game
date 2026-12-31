---
name: visual-polish-terminology
description: Translate vague visual or game-feel requests into standard 5-dimension graphics terms, incremental visual_profile.json MCP patches, and tiered before/after reviews.
---

# Visual Polish Terminology & Layered Tuning

Never leave visual feedback as vague adjectives ("make it look nicer", "more AAA", "less plastic"). Translate requests into standard game-dev graphics & game-feel terms mapped directly to `visual_profile.json` via `eg_get_visual_profile` / `eg_upsert_visual_profile` (Engine Mode) or `project_get_visual_profile` / `project_upsert_visual_profile` (Project Mode).

## 5-Dimension 25-Term Mapping to `visual_profile.json`

| Dimension | Standard Term | `visual_profile.json` Field(s) | Typical Fix Target |
|---|---|---|---|
| **1. Lighting & Base** | HDRI / Sky Lighting | `lighting.sky_mode`, `lighting.hdri_path`, `lighting.day_tint`, `lighting.dusk_tint`, `lighting.night_tint` | Flat mood, washed-out sky or lifeless night |
| | Soft Shadows | `lighting.shadow_softness`, `lighting.sun_energy_day` | Floating objects, harsh jagged shadow edges |
| | Ambient Occlusion (SSAO + Voxel AO) | `post_process.ssao_enabled`, `post_process.ssao_radius`, `post_process.ssao_intensity` | Shallow corners and lack of block/prop grounding |
| **2. Materials & Surface** | Stylized Voxel PBR | `terrain_material.pbr_enabled`, `terrain_material.material_overrides` (`roughness`, `metallic`, `specular`) | Uniform plastic look across stone, grass, wood, ore |
| | Pixel Micro-Normals | `terrain_material.micro_normal_strength` (plus optional `<tex>_n.png`) | Flat surfaces with zero directional light response |
| | World Procedural Noise | `terrain_material.world_noise_strength` | Noticeable 16×16 grid tiling across large terrain |
| | Subsurface Scattering (Backlight) | `terrain_material.foliage_sss_strength` | Opaque, heavy foliage canopy |
| | Interaction Decals | `ecology.decals_enabled`, `ecology.max_decals` | Missing footprints on sand/dirt or impact scorch marks |
| **3. Ecology & Motion** | GPU Instancing (`MultiMeshInstance3D`) | `ecology.foliage_instancing_enabled`, `ecology.foliage_density`, `ecology.foliage_draw_distance` | Bare grass planes needing swaying tufts & wildflowers |
| | Vertex Wind Animation | `terrain_material.foliage_wind_strength` | Static, frozen leaves and grass |
| | Stylized Water 3-Piece | `water.wave_amplitude`, `water.wave_speed`, `water.caustics_strength`, `water.foam_depth_fade`, `water.fresnel_strength`, `water.tint_shallow`, `water.tint_deep` | Flat translucent water sheets |
| | GPU Particles (`GPUParticles3D`) | `ecology.ambient_particles_enabled`, `ecology.fireflies_night_only` | Lifeless air lacking sunlit motes or nocturnal fireflies |
| **4. Post & Atmosphere** | Tone Mapping & Color Grading | `post_process.tonemap_mode` (`agx`/`aces`/`filmic`), `exposure`, `contrast`, `saturation`, `brightness`, `color_temperature` | Blown-out highlights or muddy/uncohesive palette |
| | Global Illumination (SSIL / SDFGI) | `post_process.gi_mode` (`none`/`ssil`/`sdfgi`) | Harsh dark shadows lacking warm bounce light (High tier) |
| | Fresnel Rim Light | `character_and_feel.fresnel_rim_enabled`, `fresnel_rim_strength`, `fresnel_rim_color` | Characters blending into night or tree shadows |
| | Emissive Bloom | `post_process.bloom_enabled`, `bloom_intensity`, `bloom_threshold` | Torches and camp beacons lacking warm halo |
| | Distance & Volumetric Fog | `post_process.distance_fog_density`, `volumetric_fog_enabled`, `volumetric_fog_density` | Hard horizon cutoff or missing sunlit depth haze |
| **5. Camera & Game Feel** | Depth of Field & Camera Damping | `character_and_feel.dof_in_dialogue_enabled`, `dof_blur_amount`, `camera_damping` | Stiff camera follow or unfocused NPC dialogue framing |
| | Squash & Stretch | `character_and_feel.squash_stretch_strength` | Rigid jump takeoff, landing, or hurt animation |
| | Hit Stop & Micro-Shake | `character_and_feel.hit_stop_ms`, `screen_shake_strength` | Floaty melee hits (presentation-only; never freeze 20 TPS sim) |
| | Secondary Motion | `character_and_feel.secondary_motion_strength` | Rigid hats, capes, ears, or tails |

## Layered Tuning Workflow (One Dimension at a Time)
1. **Inspect Baseline**:
   - Call `eg_get_visual_profile` (or `project_get_visual_profile` in Project Mode) and capture a baseline frame with `godot_capture_screenshot` when the live Godot bridge is available.
2. **Apply Minimal Single-Dimension Patch**:
   - Change **one dimension at a time** via `eg_upsert_visual_profile` / `project_upsert_visual_profile` (never dump every heavy effect on at once).
   - Keep `DESIGN.md` (`Sunlit Cedar & Terracotta Fieldcraft`) guardrails: preserve crisp 16×16 nearest-neighbor pixel edges and avoid neon-cyan/purple sci-fi post-processing.
3. **Respect Quality Tier Budgets**:
   - Verify `low` disables heavy SSAO/GI/volumetric fog/foliage/decals, `medium` keeps default 60 FPS balance, and `high` enables SSIL/volumetric fog/decals.
   - Creators can also fine-tune live in-game with **`F4`** or Studio Viewport's **「画面调优」** drawer and save straight back to `visual_profile.json`.
4. **Compare & Verify**:
   - Reload with `godot_reload_project` (Project Mode), capture after screenshot with `godot_capture_screenshot`, record before/after takes in `workspace_upsert_card` (`comparison` template), check `godot_get_runtime_errors`, and run `eg_run_verify` / `project_validate` + `workspace_verify_delivery`.
