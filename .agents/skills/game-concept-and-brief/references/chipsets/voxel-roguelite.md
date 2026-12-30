# Voxel Roguelite Chipset

## First-Minute Defaults
- **M1**: Spawn in a compact hub or entry room with 1 weapon/ability pickup.
- **M2**: Clear first 2–3 enemies in an adjacent combat room using destructible cover.
- **M3**: Open a reward chest/altar offering 2–3 run upgrades before the next room.

## Minimum Playable Slice Floor
- `blocks`: 4–5 (floor, wall, destructible cover, hazard/trap, portal/door).
- `items`: 5–6 (1–2 weapons, 2–3 passive/stat relics, 1 heal).
- `recipes`: 0–1 (optional hub unlock).
- `containers`: 1 (reward chest).
- `entities`: 2–3 (1 melee, 1 ranged/charger, 1 mini-boss or elite).
- `biomes`: 1 (dungeon/ruin theme).
- `structures`: 2–3 (entry room, combat room, reward room).
- `graphs`: 1–2 (room lock/unlock on clear, trap trigger).
- `scripts`: 2 (enemy wave/room clear, upgrade selection).

## Clarifying Questions (With Defaults)
1. **Combat feel?** (Default: fast melee + dash; alt: ranged/wand)
2. **Destructible terrain role?** (Default: cover & secret walls; alt: full digging)
3. **Meta-progression?** (Default: none in slice, focus on 1-run loop; alt: hub currency)
4. **Run length for slice?** (Default: 3 rooms + 1 elite)

## Avoid
- Large empty corridors with no combat or cover.
- Bullet-sponge enemies with no telegraphing or knockback.
- Unbounded procedural generation before 3 hand-tuned rooms feel fun.
