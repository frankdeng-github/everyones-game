# Survival Craft Chipset

## First-Minute Defaults
- **M1**: Spawn in a safe clearing next to visible surface ore/wood and a ruined shelter landmark.
- **M2**: Harvest 2–3 starter blocks/items and craft a basic tool or torch.
- **M3**: Place or activate a starter station (campfire/smelter) before first dusk/hazard tick.

## Minimum Playable Slice Floor
- `blocks`: 4–6 (terrain, wood/stone, 1–2 ore/resource blocks, 1 station block).
- `items`: 6–8 (raw materials, 1–2 tools, 1 consumable, 1 crafted output).
- `recipes`: 3–4 (hand-craft tool, station-craft refined material, consumable).
- `containers`: 1–2 (starter crate, station input/output).
- `entities`: 1–2 (1 passive/resource mob or 1 dusk hazard).
- `biomes`: 1–2 (starter clearing + 1 resource pocket).
- `structures`: 1 (starter landmark/shelter).
- `graphs`: 1 (station or hazard trigger graph).
- `scripts`: 1–2 (harvest/craft feedback, basic survival tick).

## Clarifying Questions (With Defaults)
1. **Primary survival pressure?** (Default: day/night temperature & hunger; alt: oxygen/toxicity)
2. **Starting tool tier?** (Default: bare hands -> wood/stone; alt: starter multi-tool)
3. **Death penalty?** (Default: drop inventory at death marker; alt: keep hotbar)
4. **Slice goal?** (Default: build and light a tier-1 smelter hub)

## Avoid
- Empty starting spawns with no visible resource within 15 blocks.
- Multi-step crafting trees (>3 hops) before the player's first reward.
- Unsignaled instant-kill hazards in the first minute.
