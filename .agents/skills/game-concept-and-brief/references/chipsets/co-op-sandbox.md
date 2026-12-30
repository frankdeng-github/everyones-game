# Co-op Sandbox Chipset

## First-Minute Defaults
- **M1**: Spawn together at a shared central plaza/beacon with 2–3 starter kits.
- **M2**: Players split simple roles (gather, build, or scout) within sight of the beacon.
- **M3**: Combine resources at a shared station/monument to unlock a group milestone.

## Minimum Playable Slice Floor
- `blocks`: 5–6 (terrain, wood/stone, shared monument/beacon, 2–3 building blocks).
- `items`: 5–6 (starter tools, shared resource items, 1–2 role-flavored items).
- `recipes`: 3–4 (shared building/upgrade recipes).
- `containers`: 1–2 (shared team chest, monument deposit).
- `entities`: 1–2 (ambient wildlife or optional group hazard).
- `biomes`: 1–2 (central plaza + nearby resource zone).
- `structures`: 1–2 (shared plaza, monument frame).
- `graphs`: 1 (shared monument progress / milestone trigger).
- `scripts`: 1–2 (shared deposit sync, multiplayer-safe interaction).

## Clarifying Questions (With Defaults)
1. **Player count target?** (Default: 2–4 players; alt: 2-player duo)
2. **Co-op focus?** (Default: shared building + monument goal; alt: co-op survival)
3. **Friendly fire / griefing?** (Default: off, shared build permissions; alt: role-locked)
4. **Slice goal?** (Default: complete stage 1 of the shared monument together)

## Avoid
- Single-player bottlenecks (1-person-only stations) that leave others idle.
- Desynced container/block state—keep state authoritative on server/host.
- Huge empty worlds that scatter players out of sight in the first minute.
