use crate::{DimensionId, WorldVoxelPos};
use serde::{Deserialize, Serialize};
use serde_json::json;
use std::collections::{BTreeMap, HashMap};
use thiserror::Error;
use voxel_schema::{
    BlockComponent, BlockDef, ContainerLayoutDef, GameDataRegistry, ItemStack, ResourceId, TagKind,
};

/// Unique identifier for a container instance in a dimension at a voxel position.
#[derive(Debug, Clone, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct ContainerId {
    pub dim: DimensionId,
    pub pos: WorldVoxelPos,
}

/// Runtime state of a container instance.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ContainerInstance {
    pub layout_id: String,
    pub slots: Vec<Option<ItemStack>>,
    #[serde(default)]
    pub meta: BTreeMap<String, String>,
}

/// Errors returned by container item transfer operations.
#[derive(Debug, Clone, PartialEq, Eq, Error)]
pub enum ContainerTransferError {
    #[error("Invalid container slot index")]
    InvalidSlot,
    #[error("Item rejected by slot accept_tags filter")]
    SlotFilterRejected,
    #[error("Insufficient item count in slot")]
    InsufficientCount,
    #[error("Item count exceeds stack limit")]
    StackOverflow,
    #[error("Unknown item in registry")]
    UnknownItem,
    #[error("Container does not exist")]
    MissingContainer,
}

/// Manages runtime container instances and enforces MVC slot/tag/stack rules.
#[derive(Debug, Default, Clone)]
pub struct ContainerManager {
    containers: HashMap<ContainerId, ContainerInstance>,
}

impl ContainerManager {
    pub fn new() -> Self {
        Self::default()
    }

    /// Opens an existing container or creates a new one sized to `layout`.
    pub fn open_or_create(
        &mut self,
        id: ContainerId,
        layout: &ContainerLayoutDef,
    ) -> &mut ContainerInstance {
        let slot_count = (layout.rows as usize)
            .saturating_mul(layout.cols as usize)
            .max(layout.slots.len());
        self.containers
            .entry(id)
            .or_insert_with(|| ContainerInstance {
                layout_id: layout.id.clone(),
                slots: vec![None; slot_count],
                meta: BTreeMap::new(),
            })
    }

    pub fn get(&self, id: &ContainerId) -> Option<&ContainerInstance> {
        self.containers.get(id)
    }

    /// Places `stack` into `slot`, enforcing `accept_tags`, `max_stack`, and `ItemStack::can_stack_with`.
    /// Returns `Ok(None)` if fully placed, `Ok(Some(remainder_or_swapped))` on partial merge or swap.
    pub fn put_item(
        &mut self,
        id: &ContainerId,
        slot: usize,
        stack: ItemStack,
        layout: &ContainerLayoutDef,
        registry: &GameDataRegistry,
    ) -> Result<Option<ItemStack>, ContainerTransferError> {
        let instance = self
            .containers
            .get_mut(id)
            .ok_or(ContainerTransferError::MissingContainer)?;
        if slot >= instance.slots.len() {
            return Err(ContainerTransferError::InvalidSlot);
        }

        let item_idx = registry
            .item_by_rid
            .get(&stack.item)
            .copied()
            .ok_or(ContainerTransferError::UnknownItem)?;
        let max_stack = registry.items[item_idx].max_stack.max(1);

        if let Some(slot_def) = layout.slots.iter().find(|s| s.index as usize == slot) {
            if !slot_def.accept_tags.is_empty() {
                let accepted = slot_def.accept_tags.iter().any(|tag_str| {
                    ResourceId::parse_tag(tag_str)
                        .or_else(|_| ResourceId::parse(tag_str))
                        .map(|tag_rid| registry.tags.contains(TagKind::Item, &tag_rid, &stack.item))
                        .unwrap_or(false)
                });
                if !accepted {
                    return Err(ContainerTransferError::SlotFilterRejected);
                }
            }
        }

        if stack.count == 0 {
            return Ok(None);
        }

        match &mut instance.slots[slot] {
            None => {
                if stack.count <= max_stack {
                    instance.slots[slot] = Some(stack);
                    Ok(None)
                } else {
                    let mut placed = stack.clone();
                    placed.count = max_stack;
                    let mut remainder = stack;
                    remainder.count -= max_stack;
                    instance.slots[slot] = Some(placed);
                    Ok(Some(remainder))
                }
            }
            Some(existing) => {
                if existing.can_stack_with(&stack) {
                    if existing.count >= max_stack {
                        return Err(ContainerTransferError::StackOverflow);
                    }
                    let available = max_stack - existing.count;
                    if stack.count <= available {
                        existing.count += stack.count;
                        Ok(None)
                    } else {
                        existing.count = max_stack;
                        let mut remainder = stack;
                        remainder.count -= available;
                        Ok(Some(remainder))
                    }
                } else if stack.count <= max_stack {
                    let old = existing.clone();
                    *existing = stack;
                    Ok(Some(old))
                } else {
                    Err(ContainerTransferError::StackOverflow)
                }
            }
        }
    }

    /// Removes up to `count` items from `slot`.
    pub fn take_item(
        &mut self,
        id: &ContainerId,
        slot: usize,
        count: u16,
    ) -> Result<ItemStack, ContainerTransferError> {
        let instance = self
            .containers
            .get_mut(id)
            .ok_or(ContainerTransferError::MissingContainer)?;
        if slot >= instance.slots.len() {
            return Err(ContainerTransferError::InvalidSlot);
        }
        let Some(existing) = &mut instance.slots[slot] else {
            return Err(ContainerTransferError::InsufficientCount);
        };
        if count == 0 || existing.count < count {
            return Err(ContainerTransferError::InsufficientCount);
        }
        if existing.count == count {
            Ok(instance.slots[slot].take().expect("slot is Some"))
        } else {
            existing.count -= count;
            let mut taken = existing.clone();
            taken.count = count;
            Ok(taken)
        }
    }

    /// Atomically moves `count` items from `from_slot` to `to_slot`, rolling back on any error.
    pub fn move_slot(
        &mut self,
        id: &ContainerId,
        from_slot: usize,
        to_slot: usize,
        count: u16,
        layout: &ContainerLayoutDef,
        registry: &GameDataRegistry,
    ) -> Result<(), ContainerTransferError> {
        let (saved_from, saved_to) = {
            let instance = self
                .containers
                .get(id)
                .ok_or(ContainerTransferError::MissingContainer)?;
            if from_slot >= instance.slots.len() || to_slot >= instance.slots.len() {
                return Err(ContainerTransferError::InvalidSlot);
            }
            if from_slot == to_slot {
                return Ok(());
            }
            (
                instance.slots[from_slot].clone(),
                instance.slots[to_slot].clone(),
            )
        };

        let taken = self.take_item(id, from_slot, count)?;
        match self.put_item(id, to_slot, taken, layout, registry) {
            Ok(None) => Ok(()),
            Ok(Some(remainder)) => {
                // If `from_slot` is now empty (full stack moved and swapped), place swapped item back;
                // otherwise roll back to preserve atomicity.
                let from_empty = self
                    .containers
                    .get(id)
                    .and_then(|c| c.slots.get(from_slot))
                    .is_some_and(Option::is_none);
                if from_empty {
                    if let Some(instance) = self.containers.get_mut(id) {
                        instance.slots[from_slot] = Some(remainder);
                    }
                    Ok(())
                } else {
                    if let Some(instance) = self.containers.get_mut(id) {
                        instance.slots[from_slot] = saved_from;
                        instance.slots[to_slot] = saved_to;
                    }
                    Err(ContainerTransferError::StackOverflow)
                }
            }
            Err(err) => {
                if let Some(instance) = self.containers.get_mut(id) {
                    instance.slots[from_slot] = saved_from;
                    instance.slots[to_slot] = saved_to;
                }
                Err(err)
            }
        }
    }

    /// Serializes the container state into a UI-ready JSON snapshot.
    pub fn snapshot_json(
        &self,
        id: &ContainerId,
        layout: &ContainerLayoutDef,
    ) -> serde_json::Value {
        let instance = self.containers.get(id);
        let slot_count = instance.map(|c| c.slots.len()).unwrap_or_else(|| {
            (layout.rows as usize)
                .saturating_mul(layout.cols as usize)
                .max(layout.slots.len())
        });

        let slots: Vec<serde_json::Value> = (0..slot_count)
            .map(|i| {
                let slot_def = layout.slots.iter().find(|s| s.index as usize == i);
                let label = slot_def.map(|s| s.label.as_str()).unwrap_or("");
                let accept_tags: Vec<String> =
                    slot_def.map(|s| s.accept_tags.clone()).unwrap_or_default();
                let stack = instance
                    .and_then(|c| c.slots.get(i))
                    .and_then(|s| s.as_ref());
                let item: Option<String> = stack.map(|s| s.item.to_string());
                let count: u16 = stack.map(|s| s.count).unwrap_or(0);
                json!({
                    "index": i,
                    "label": label,
                    "accept_tags": accept_tags,
                    "item": item,
                    "count": count,
                })
            })
            .collect();

        json!({
            "id": layout.id,
            "title": layout.title,
            "rows": layout.rows,
            "cols": layout.cols,
            "slots": slots,
        })
    }
}

/// A block entity tick that is due for execution at the current simulation tick.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct DueBlockTick {
    pub pos: WorldVoxelPos,
    pub block_key: String,
    pub trigger_graph: Option<String>,
    pub script: Option<String>,
}

#[derive(Debug, Clone)]
struct TickableBlockEntry {
    block_key: String,
    interval_ticks: u32,
    trigger_graph: Option<String>,
    script: Option<String>,
    next_tick: u64,
}

/// Tracks placed `BlockComponent::Tickable` blocks and collects due ticks.
#[derive(Debug, Default, Clone)]
pub struct BlockEntityTicker {
    entries: HashMap<WorldVoxelPos, TickableBlockEntry>,
}

impl BlockEntityTicker {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn register_block(&mut self, pos: WorldVoxelPos, block_def: &BlockDef) {
        let tickable = block_def.components.iter().find_map(|c| match c {
            BlockComponent::Tickable {
                interval_ticks,
                trigger_graph,
                script,
            } if *interval_ticks > 0 => {
                Some((*interval_ticks, trigger_graph.clone(), script.clone()))
            }
            _ => None,
        });

        if let Some((interval_ticks, trigger_graph, script)) = tickable {
            self.entries.insert(
                pos,
                TickableBlockEntry {
                    block_key: block_def.key.clone(),
                    interval_ticks,
                    trigger_graph,
                    script,
                    next_tick: 0,
                },
            );
        } else {
            self.entries.remove(&pos);
        }
    }

    pub fn unregister_block(&mut self, pos: WorldVoxelPos) {
        self.entries.remove(&pos);
    }

    pub fn collect_due_ticks(&mut self, current_tick: u64) -> Vec<DueBlockTick> {
        let mut due = Vec::new();
        for (pos, entry) in &mut self.entries {
            if current_tick >= entry.next_tick {
                due.push(DueBlockTick {
                    pos: *pos,
                    block_key: entry.block_key.clone(),
                    trigger_graph: entry.trigger_graph.clone(),
                    script: entry.script.clone(),
                });
                entry.next_tick = current_tick.saturating_add(entry.interval_ticks as u64);
            }
        }
        due
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::BTreeSet;
    use voxel_schema::{BlockTextures, ContainerSlotDef, ItemDef, ResourceId, TagRegistry};

    fn test_registry() -> GameDataRegistry {
        let data_dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../data");
        let mut registry = GameDataRegistry::load_from_dir(&data_dir).unwrap();
        let ore_rid = ResourceId::new("base", "iron_ore").unwrap();
        let wood_rid = ResourceId::new("base", "oak_log").unwrap();

        let ore_idx = registry.items.len();
        registry.items.push(ItemDef {
            key: "base:iron_ore".to_string(),
            name: "Iron Ore".to_string(),
            max_stack: 16,
            place_block: None,
            kind: None,
            attack_damage: 1.0,
            attack_speed: 4.0,
            heal_amount: 0.0,
            tool_type: None,
            mining_speed: 1.0,
            harvest_tier: 0,
            max_durability: 0,
            food_hunger: 0,
            food_saturation: 0.0,
            sounds: None,
        });
        registry
            .item_by_key
            .insert("base:iron_ore".to_string(), ore_idx);
        registry.item_by_rid.insert(ore_rid.clone(), ore_idx);
        registry.item_ids.push(ore_rid.clone());

        let wood_idx = registry.items.len();
        registry.items.push(ItemDef {
            key: "base:oak_log".to_string(),
            name: "Oak Log".to_string(),
            max_stack: 64,
            place_block: None,
            kind: None,
            attack_damage: 1.0,
            attack_speed: 4.0,
            heal_amount: 0.0,
            tool_type: None,
            mining_speed: 1.0,
            harvest_tier: 0,
            max_durability: 0,
            food_hunger: 0,
            food_saturation: 0.0,
            sounds: None,
        });
        registry
            .item_by_key
            .insert("base:oak_log".to_string(), wood_idx);
        registry.item_by_rid.insert(wood_rid.clone(), wood_idx);
        registry.item_ids.push(wood_rid);

        let mut ores = BTreeSet::new();
        ores.insert(ore_rid);
        let mut item_tags = HashMap::new();
        item_tags.insert(ResourceId::new("base", "ores").unwrap(), ores);
        registry.tags =
            TagRegistry::from_resolved(HashMap::new(), item_tags, HashMap::new(), HashMap::new());
        registry
    }

    fn test_layout() -> ContainerLayoutDef {
        ContainerLayoutDef {
            id: "furnace".to_string(),
            title: "Furnace".to_string(),
            rows: 1,
            cols: 2,
            slots: vec![
                ContainerSlotDef {
                    index: 0,
                    label: "Input".to_string(),
                    accept_tags: vec!["#base:ores".to_string()],
                },
                ContainerSlotDef {
                    index: 1,
                    label: "Output".to_string(),
                    accept_tags: vec![],
                },
            ],
        }
    }

    fn test_id() -> ContainerId {
        ContainerId {
            dim: DimensionId::overworld(),
            pos: WorldVoxelPos::new(1, 2, 3),
        }
    }

    #[test]
    fn tag_filtering_enforced_on_put_item() {
        let registry = test_registry();
        let layout = test_layout();
        let id = test_id();
        let mut mgr = ContainerManager::new();
        mgr.open_or_create(id.clone(), &layout);

        let log = ItemStack::new(ResourceId::new("base", "oak_log").unwrap(), 4);
        assert_eq!(
            mgr.put_item(&id, 0, log.clone(), &layout, &registry),
            Err(ContainerTransferError::SlotFilterRejected)
        );

        let ore = ItemStack::new(ResourceId::new("base", "iron_ore").unwrap(), 4);
        assert_eq!(mgr.put_item(&id, 0, ore, &layout, &registry), Ok(None));
        // Slot 1 has no tag filter, so oak_log is accepted there.
        assert_eq!(mgr.put_item(&id, 1, log, &layout, &registry), Ok(None));
    }

    #[test]
    fn max_stack_enforced_and_remainder_returned() {
        let registry = test_registry();
        let layout = test_layout();
        let id = test_id();
        let mut mgr = ContainerManager::new();
        mgr.open_or_create(id.clone(), &layout);

        let ore10 = ItemStack::new(ResourceId::new("base", "iron_ore").unwrap(), 10);
        assert_eq!(mgr.put_item(&id, 0, ore10, &layout, &registry), Ok(None));

        // iron_ore max_stack is 16; adding 10 more should fill to 16 and return 4.
        let ore10_b = ItemStack::new(ResourceId::new("base", "iron_ore").unwrap(), 10);
        let rem = mgr
            .put_item(&id, 0, ore10_b, &layout, &registry)
            .unwrap()
            .expect("expected remainder");
        assert_eq!(rem.count, 4);
        assert_eq!(mgr.get(&id).unwrap().slots[0].as_ref().unwrap().count, 16);

        // Putting into an already-full stack returns StackOverflow.
        let ore1 = ItemStack::new(ResourceId::new("base", "iron_ore").unwrap(), 1);
        assert_eq!(
            mgr.put_item(&id, 0, ore1, &layout, &registry),
            Err(ContainerTransferError::StackOverflow)
        );
    }

    #[test]
    fn move_slot_rolls_back_atomically_on_error() {
        let registry = test_registry();
        let layout = test_layout();
        let id = test_id();
        let mut mgr = ContainerManager::new();
        mgr.open_or_create(id.clone(), &layout);

        let log = ItemStack::new(ResourceId::new("base", "oak_log").unwrap(), 8);
        mgr.put_item(&id, 1, log, &layout, &registry).unwrap();

        // Moving oak_log from slot 1 to slot 0 (which only accepts #base:ores) must fail and roll back.
        let res = mgr.move_slot(&id, 1, 0, 5, &layout, &registry);
        assert_eq!(res, Err(ContainerTransferError::SlotFilterRejected));
        assert_eq!(mgr.get(&id).unwrap().slots[1].as_ref().unwrap().count, 8);
        assert!(mgr.get(&id).unwrap().slots[0].is_none());
    }

    #[test]
    fn snapshot_json_matches_contract_shape() {
        let registry = test_registry();
        let layout = test_layout();
        let id = test_id();
        let mut mgr = ContainerManager::new();
        mgr.open_or_create(id.clone(), &layout);
        let ore = ItemStack::new(ResourceId::new("base", "iron_ore").unwrap(), 3);
        mgr.put_item(&id, 0, ore, &layout, &registry).unwrap();

        let snap = mgr.snapshot_json(&id, &layout);
        assert_eq!(snap["id"], "furnace");
        assert_eq!(snap["title"], "Furnace");
        assert_eq!(snap["rows"], 1);
        assert_eq!(snap["cols"], 2);
        assert_eq!(snap["slots"][0]["index"], 0);
        assert_eq!(snap["slots"][0]["label"], "Input");
        assert_eq!(snap["slots"][0]["item"], "base:iron_ore");
        assert_eq!(snap["slots"][0]["count"], 3);
        assert_eq!(snap["slots"][1]["item"], serde_json::Value::Null);
        assert_eq!(snap["slots"][1]["count"], 0);
    }

    #[test]
    fn block_entity_ticker_collects_and_unregisters() {
        let mut ticker = BlockEntityTicker::new();
        let pos = WorldVoxelPos::new(10, 20, 30);
        let block_def = BlockDef {
            id: 5,
            key: "base:furnace".to_string(),
            name: "Furnace".to_string(),
            solid: true,
            transparent: false,
            hardness: 2.0,
            light_emission: 0,
            textures: BlockTextures {
                top: "furnace".to_string(),
                bottom: "furnace".to_string(),
                side: "furnace".to_string(),
            },
            drop_item: None,
            preferred_tool: None,
            requires_tool: false,
            min_harvest_tier: 0,
            slipperiness: 0.6,
            replaceable: false,
            gravity_fall: false,
            sound_group: None,
            sounds: None,
            components: vec![BlockComponent::Tickable {
                interval_ticks: 5,
                trigger_graph: Some("furnace_smelt".to_string()),
                script: None,
            }],
        };

        ticker.register_block(pos, &block_def);
        let due0 = ticker.collect_due_ticks(0);
        assert_eq!(due0.len(), 1);
        assert_eq!(due0[0].block_key, "base:furnace");
        assert_eq!(due0[0].trigger_graph.as_deref(), Some("furnace_smelt"));

        // Not due at tick 4, due again at tick 5.
        assert!(ticker.collect_due_ticks(4).is_empty());
        assert_eq!(ticker.collect_due_ticks(5).len(), 1);

        ticker.unregister_block(pos);
        assert!(ticker.collect_due_ticks(100).is_empty());
    }
}
