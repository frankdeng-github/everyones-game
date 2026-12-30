# Base Defense Chipset

## First-Minute Defaults
- **M1**: Spawn beside a glowing core/beacon with 1 starter turret or wall kit in hotbar.
- **M2**: Place 2–3 barricades/turrets along a visible enemy lane before the first wave timer ends.
- **M3**: Survive Wave 1 and collect dropped scrap to upgrade or repair.

## Minimum Playable Slice Floor
- `blocks`: 4–5 (ground, core/beacon, wall/barricade, turret base, spawn pad).
- `items`: 4–5 (wall kit, turret kit, repair wrench, scrap currency).
- `recipes`: 2–3 (craft wall, turret, upgrade).
- `containers`: 1 (supply crate/core storage).
- `entities`: 2 (1 rusher enemy, 1 ranged/siege enemy).
- `biomes`: 1 (defensible valley/outpost).
- `structures`: 1–2 (core outpost, enemy spawn gate).
- `graphs`: 1–2 (wave timer/spawner, core HP & fail/win state).
- `scripts`: 2 (wave spawner, turret targeting/damage).

## Clarifying Questions (With Defaults)
1. **Build vs. combat balance?** (Default: active player + turrets; alt: pure tower placement)
2. **Enemy pathing?** (Default: 1–2 clear lanes toward core; alt: open terrain)
3. **Between-wave pacing?** (Default: 20s prep timer + ready-up button; alt: continuous)
4. **Slice goal?** (Default: survive 3 escalating waves)

## Avoid
- Unclear enemy spawn directions or invisible pathing.
- Overwhelming resource grind before Wave 1.
- Unbalanced wave spikes that one-shot the core without warning.
