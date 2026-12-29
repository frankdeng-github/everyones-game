use std::collections::{HashMap, HashSet};

use schemars::JsonSchema;
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize, JsonSchema)]
pub struct TriggerGraphDef {
    pub id: String,
    #[serde(default)]
    pub description: String,
    #[serde(default)]
    pub nodes: Vec<TriggerNodeDef>,
    #[serde(default)]
    pub edges: Vec<TriggerEdgeDef>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize, JsonSchema)]
pub struct TriggerNodeDef {
    pub id: String,
    pub kind: TriggerNodeKind,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize, JsonSchema)]
pub struct TriggerEdgeDef {
    pub from_node: String,
    #[serde(default)]
    pub from_port: String,
    pub to_node: String,
    #[serde(default)]
    pub to_port: String,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize, JsonSchema)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum TriggerNodeKind {
    // Events
    OnBlockInteract,
    OnBlockBreak,
    OnBlockTick,
    OnContainerChanged,
    OnEntityDeath,
    // Conditions
    ConditionHasItem {
        item: String,
        #[serde(default = "default_one_u16")]
        count: u16,
    },
    ConditionCompareMeta {
        key: String,
        expected: String,
    },
    ConditionRandomChance {
        probability: f32,
    },
    // Actions
    ActionOpenContainer {
        layout_id: String,
    },
    ActionSetBlock {
        block: String,
        #[serde(default)]
        offset: [i32; 3],
    },
    ActionGiveItem {
        item: String,
        #[serde(default = "default_one_u16")]
        count: u16,
    },
    ActionSpawnEntity {
        entity: String,
        #[serde(default)]
        offset: [f32; 3],
    },
    ActionEmitToast {
        message: String,
    },
    ActionRunScript {
        script: String,
    },
}

fn default_one_u16() -> u16 {
    1
}

impl TriggerGraphDef {
    /// Returns `true` if the directed graph formed by `edges` contains a cycle.
    pub fn has_cycle(&self) -> bool {
        let mut adj: HashMap<&str, Vec<&str>> = HashMap::new();
        for edge in &self.edges {
            adj.entry(edge.from_node.as_str())
                .or_default()
                .push(edge.to_node.as_str());
        }

        let mut visiting = HashSet::new();
        let mut visited = HashSet::new();

        for node in &self.nodes {
            if !visited.contains(node.id.as_str())
                && dfs_cycle(node.id.as_str(), &adj, &mut visiting, &mut visited)
            {
                return true;
            }
        }
        false
    }
}

fn dfs_cycle<'a>(
    node: &'a str,
    adj: &HashMap<&'a str, Vec<&'a str>>,
    visiting: &mut HashSet<&'a str>,
    visited: &mut HashSet<&'a str>,
) -> bool {
    if visited.contains(node) {
        return false;
    }
    if !visiting.insert(node) {
        return true;
    }
    if let Some(neighbors) = adj.get(node) {
        for &next in neighbors {
            if dfs_cycle(next, adj, visiting, visited) {
                return true;
            }
        }
    }
    visiting.remove(node);
    visited.insert(node);
    false
}
