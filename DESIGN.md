# Everyone's Game — Design System (`Sunlit Cedar & Terracotta Fieldcraft`)

## Part A: Visual Direction & Anti-Cliché Stance
- **Theme**: Sunlit Cedar & Terracotta Fieldcraft — warm, tactile, daylight-first voxel sandbox UI inspired by hand-planed cedar wood, unglazed terracotta, and clean field-journal typography.
- **Anti-Cliché Rules**:
  - No neon-cyan/purple sci-fi gradients, no dark-glassmorphism blur slabs, no generic "gamer" HUD clutter.
  - Zero programmer jargon (`FPS`, `Chunks`, `Tick`, `3P`, `ERR:`, `snake_case` item IDs) on default player-facing surfaces. All developer telemetry is hidden behind `F3`.
  - Clean, readable Simplified Chinese (`Noto Sans CJK SC`) with tabular numerals for counts, coordinates, and time.

## Part B: Color, Typography & Surface Tokens
- **Palette**:
  - `bg_surface`: `#F4EFE6` (Warm Parchment, 92% opacity for modals)
  - `bg_hud_pill`: `#2B241D` (Deep Cedar Espresso, 82% opacity for HUD pills & hotbar)
  - `bg_slot`: `#3B3127` (Planed Cedar Slot)
  - `bg_slot_hover`: `#4D4033` (Warm Cedar Hover)
  - `accent_terracotta`: `#C85A32` (Terracotta Primary Action / Selected Hotbar Ring)
  - `accent_sage`: `#5B7A5E` (Moss Sage / Craftable & Success)
  - `accent_amber`: `#D49B38` (Sunlit Amber / Beacon & Warning)
  - `text_primary_light`: `#F7F3EB` (On dark cedar HUD)
  - `text_primary_dark`: `#261F18` (On parchment modals)
  - `text_muted`: `#8A7E70` (Secondary hints & keycaps)
  - `border_subtle`: `#6B5B4B` (1px warm timber border)
- **Typography**:
  - Primary UI Font: `Noto Sans CJK SC`, fallback `Inter`, `sans-serif`.
  - Hierarchy: Modal Title `20px` Bold, Section Header `14px` SemiBold, Body/Item Name `14px` Regular, Keycap/Hint `12px` Medium.
- **Spacing & Radii**:
  - Base unit `4px`; Modal padding `20px`; Slot size `48x48px` with `6px` gap.
  - Corner radius: `10px` modals, `8px` hotbar/pills, `6px` item slots, `4px` keycaps.

## Part C: Motion & Interaction Rules (Emil Kowalski Craft)
- **Frequency Gate**:
  - `100+/day` actions (hotbar slot switch `1-9`, crosshair feedback, item count tick): `0ms` instant snap, zero animation delay.
  - `10-30/day` actions (modal open/close for Workbench, Backpack, Menu): `140ms` ease-out enter (`scale 0.96 -> 1.0`, `opacity 0 -> 1`), `100ms` ease-in exit.
- **Tactile Press Feedback**:
  - Interactive buttons and recipe cards scale to `0.97` on pointer down and spring back on release.
- **No Perpetual Loops**:
  - Zero idle pulsing, bobbing, or infinite shimmer animations.
