use std::collections::{HashMap, HashSet, VecDeque};

use voxel_schema::{TriggerEdgeDef, TriggerGraphDef, TriggerNodeDef, TriggerNodeKind};

use crate::events::{ExecutionContext, TriggerEvent, WorldAction};
use crate::rhai_sandbox::ScriptSandbox;
use crate::ScriptingError;

pub struct TriggerValidator;

impl TriggerValidator {
    pub fn validate_graph(graph: &TriggerGraphDef) -> Result<(), ScriptingError> {
        if graph.id.trim().is_empty() {
            return Err(ScriptingError::TriggerValidation {
                id: graph.id.clone(),
                reason: "graph id must not be empty".to_string(),
            });
        }
        let mut node_ids = HashSet::new();
        for node in &graph.nodes {
            if !node_ids.insert(node.id.as_str()) {
                return Err(ScriptingError::TriggerValidation {
                    id: graph.id.clone(),
                    reason: format!("duplicate node id '{}'", node.id),
                });
            }
        }
        for edge in &graph.edges {
            if !node_ids.contains(edge.from_node.as_str()) {
                return Err(ScriptingError::TriggerValidation {
                    id: graph.id.clone(),
                    reason: format!("edge references missing from_node '{}'", edge.from_node),
                });
            }
            if !node_ids.contains(edge.to_node.as_str()) {
                return Err(ScriptingError::TriggerValidation {
                    id: graph.id.clone(),
                    reason: format!("edge references missing to_node '{}'", edge.to_node),
                });
            }
        }
        if graph.has_cycle() {
            return Err(ScriptingError::TriggerValidation {
                id: graph.id.clone(),
                reason: "trigger graph contains a cycle".to_string(),
            });
        }
        Ok(())
    }
}

pub struct TriggerGraphExecutor;

impl TriggerGraphExecutor {
    pub fn execute(
        graph: &TriggerGraphDef,
        event: &TriggerEvent,
        ctx: &ExecutionContext,
        sandbox: &ScriptSandbox,
    ) -> Result<Vec<WorldAction>, ScriptingError> {
        TriggerValidator::validate_graph(graph)?;

        let nodes_by_id: HashMap<&str, &TriggerNodeDef> =
            graph.nodes.iter().map(|n| (n.id.as_str(), n)).collect();
        let mut outgoing: HashMap<&str, Vec<&TriggerEdgeDef>> = HashMap::new();
        for edge in &graph.edges {
            outgoing
                .entry(edge.from_node.as_str())
                .or_default()
                .push(edge);
        }

        let mut queue = VecDeque::new();
        let mut visited = HashSet::new();
        for node in &graph.nodes {
            if event.matches_node_kind(&node.kind) && visited.insert(node.id.as_str()) {
                queue.push_back(node.id.as_str());
            }
        }

        let mut actions = Vec::new();
        while let Some(node_id) = queue.pop_front() {
            let Some(node) = nodes_by_id.get(node_id).copied() else {
                continue;
            };

            let branch_taken = match &node.kind {
                TriggerNodeKind::OnBlockInteract
                | TriggerNodeKind::OnBlockBreak
                | TriggerNodeKind::OnBlockTick
                | TriggerNodeKind::OnContainerChanged
                | TriggerNodeKind::OnEntityDeath => Some(true),
                TriggerNodeKind::ConditionHasItem { item, count } => {
                    let have = ctx.inventory_counts.get(item).copied().unwrap_or(0);
                    Some(have >= *count)
                }
                TriggerNodeKind::ConditionCompareMeta { key, expected } => {
                    Some(ctx.meta.get(key).is_some_and(|v| v == expected))
                }
                TriggerNodeKind::ConditionRandomChance { probability } => {
                    Some(*probability >= 1.0 || (*probability > 0.0 && ctx.rng_roll < *probability))
                }
                TriggerNodeKind::ActionOpenContainer { layout_id } => {
                    actions.push(WorldAction::OpenContainer {
                        pos: ctx.origin_pos,
                        layout_id: layout_id.clone(),
                    });
                    None
                }
                TriggerNodeKind::ActionSetBlock { block, offset } => {
                    actions.push(WorldAction::SetBlock {
                        pos: [
                            ctx.origin_pos[0].saturating_add(offset[0]),
                            ctx.origin_pos[1].saturating_add(offset[1]),
                            ctx.origin_pos[2].saturating_add(offset[2]),
                        ],
                        block_key: block.clone(),
                    });
                    None
                }
                TriggerNodeKind::ActionGiveItem { item, count } => {
                    actions.push(WorldAction::GiveItem {
                        item_key: item.clone(),
                        count: *count,
                    });
                    None
                }
                TriggerNodeKind::ActionSpawnEntity { entity, offset } => {
                    actions.push(WorldAction::SpawnEntity {
                        entity_key: entity.clone(),
                        pos: [
                            ctx.origin_pos[0] as f32 + offset[0],
                            ctx.origin_pos[1] as f32 + offset[1],
                            ctx.origin_pos[2] as f32 + offset[2],
                        ],
                    });
                    None
                }
                TriggerNodeKind::ActionEmitToast { message } => {
                    actions.push(WorldAction::EmitToast {
                        message: message.clone(),
                    });
                    None
                }
                TriggerNodeKind::ActionRunScript { script } => {
                    actions.extend(sandbox.run_script(script, ctx)?);
                    None
                }
            };

            if let Some(edges) = outgoing.get(node_id) {
                for edge in edges {
                    let allow = match branch_taken {
                        None => true,
                        Some(true) => edge.from_port != "false",
                        Some(false) => edge.from_port == "false",
                    };
                    if allow && visited.insert(edge.to_node.as_str()) {
                        queue.push_back(edge.to_node.as_str());
                    }
                }
            }
        }

        Ok(actions)
    }
}
