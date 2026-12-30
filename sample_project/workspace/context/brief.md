# Game Brief: Smelter Hub

## Vision
A compact survival-craft vertical slice where the player gathers surface ore, builds a tier-1 smelter hub, and refines copper ingots before dusk.

## First Minute
- **M1**: Spawn in a sunlit clearing beside a ruined stone hearth and visible copper ore veins.
- **M2**: Harvest wood and stone to hand-craft a starter pickaxe.
- **M3**: Mine copper ore and place the smelter hub block.

## Core Loop & Challenge
- **C1**: Gather raw ore and fuel -> smelt into ingots -> craft upgraded tools/fixtures.
- **C2**: Manage inventory space and finish first smelt before dusk hazard ticks.

## Slice Features
- **F1**: Surface copper ore block (`blocks`) and starter pickaxe (`items`, `recipes`).
- **F2**: Placeable smelter hub (`blocks`, `containers`, `recipes`) with fuel/ore input and ingot output.
- **F3**: Dusk trigger (`graphs`, `scripts`) that signals nightfall and activates shelter warmth check.

## Out of Scope
- Multi-tier tech trees, NPC traders, and procedural biome generation beyond the starter clearing.

## Keep
- Immediate first-minute resource visibility within 15 blocks of spawn.
- Clear diegetic feedback on smelter progress (glow/smoke/audio).

## Avoid
- Multi-hop (>3 step) crafting chains before the first ingot reward.
- Unsignaled instant-kill hazards in the first minute.
