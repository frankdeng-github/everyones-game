# Voxel Puzzle Adventure Chipset

## First-Minute Defaults
- **M1**: Spawn facing a locked gate/bridge with a glowing pressure plate or switch nearby.
- **M2**: Move/place a voxel block or trigger a switch to open the first barrier.
- **M3**: Enter the main chamber and discover the core traversal/puzzle mechanic.

## Minimum Playable Slice Floor
- `blocks`: 5–6 (stone, movable/pushable block, pressure plate, gate/bridge, goalpedestal).
- `items`: 2–3 (key/relic, optional puzzle tool).
- `recipes`: 0 (avoid crafting unless puzzle-relevant).
- `containers`: 0–1 (relic pedestal).
- `entities`: 0–1 (optional sentinel/patrol hazard).
- `biomes`: 1 (temple/ruin).
- `structures`: 2–3 (tutorial gate, 2 puzzle chambers).
- `graphs`: 2–3 (switch->gate trigger graph, multi-plate AND/OR logic).
- `scripts`: 1–2 (block push/snap, gate animation/state).

## Clarifying Questions (With Defaults)
1. **Core puzzle verb?** (Default: push/place blocks + pressure plates; alt: light/signal routing)
2. **Reset behavior?** (Default: instant room reset button; alt: checkpoint)
3. **Combat presence?** (Default: none, pure puzzle; alt: light hazard avoidance)
4. **Slice goal?** (Default: solve 2 connected chambers to reach the relic)

## Avoid
- Soft-lockable block placements without a quick room reset.
- Ambiguous switch-to-gate visual feedback (always link with clear cues).
- Pixel-hunting or twitchy platforming in a spatial puzzle slice.
