use std::collections::BTreeMap;

use serde::{Deserialize, Serialize};

use crate::resource_id::ResourceId;

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "kind", content = "value", rename_all = "snake_case")]
pub enum DataComponentValue {
    Int(i64),
    Float(f64),
    Bool(bool),
    Text(String),
    Resource(ResourceId),
}

/// Sparse per-stack component map (zero heap allocations when empty).
#[derive(Debug, Clone, Default, PartialEq, Serialize, Deserialize)]
pub struct DataComponentMap(BTreeMap<ResourceId, DataComponentValue>);

impl DataComponentMap {
    pub fn new() -> Self {
        Self(BTreeMap::new())
    }

    pub fn is_empty(&self) -> bool {
        self.0.is_empty()
    }

    pub fn len(&self) -> usize {
        self.0.len()
    }

    pub fn get(&self, key: &ResourceId) -> Option<&DataComponentValue> {
        self.0.get(key)
    }

    pub fn insert(
        &mut self,
        key: ResourceId,
        value: DataComponentValue,
    ) -> Option<DataComponentValue> {
        self.0.insert(key, value)
    }

    pub fn remove(&mut self, key: &ResourceId) -> Option<DataComponentValue> {
        self.0.remove(key)
    }

    pub fn iter(&self) -> impl Iterator<Item = (&ResourceId, &DataComponentValue)> {
        self.0.iter()
    }
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ItemStack {
    pub item: ResourceId,
    pub count: u16,
    #[serde(default, skip_serializing_if = "DataComponentMap::is_empty")]
    pub components: DataComponentMap,
}

impl ItemStack {
    pub fn new(item: ResourceId, count: u16) -> Self {
        Self {
            item,
            count,
            components: DataComponentMap::new(),
        }
    }

    pub fn with_component(mut self, key: ResourceId, value: DataComponentValue) -> Self {
        self.components.insert(key, value);
        self
    }

    pub fn can_stack_with(&self, other: &Self) -> bool {
        self.item == other.item && self.components == other.components
    }
}
