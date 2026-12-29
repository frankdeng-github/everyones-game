use std::collections::HashSet;

use rhai::{Dynamic, Engine, Scope, AST};
use thiserror::Error;
use voxel_schema::TriggerGraphDef;

#[derive(Debug, Error)]
pub enum ScriptingError {
    #[error("rhai syntax error: {0}")]
    Syntax(String),
    #[error("rhai runtime error: {0}")]
    Runtime(String),
    #[error("trigger graph '{id}' validation error: {reason}")]
    TriggerValidation { id: String, reason: String },
}

pub struct ScriptSandbox {
    engine: Engine,
}

impl Default for ScriptSandbox {
    fn default() -> Self {
        Self::new()
    }
}

impl ScriptSandbox {
    pub fn new() -> Self {
        let mut engine = Engine::new();
        engine.set_max_operations(10_000);
        engine.set_max_expr_depths(32, 16);
        Self { engine }
    }

    pub fn compile_script(&self, src: &str) -> Result<AST, ScriptingError> {
        self.engine
            .compile(src)
            .map_err(|e| ScriptingError::Syntax(e.to_string()))
    }

    pub fn eval_dry_run(&self, src: &str) -> Result<Dynamic, ScriptingError> {
        let ast = self.compile_script(src)?;
        let mut scope = Scope::new();
        self.engine
            .eval_ast_with_scope::<Dynamic>(&mut scope, &ast)
            .map_err(|e| ScriptingError::Runtime(e.to_string()))
    }
}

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

#[cfg(test)]
mod tests {
    use super::*;
    use voxel_schema::{TriggerEdgeDef, TriggerNodeDef, TriggerNodeKind};

    #[test]
    fn valid_script_eval_dry_run() {
        let sandbox = ScriptSandbox::new();
        let res = sandbox.eval_dry_run("let x = 2 + 3; x * 4").unwrap();
        assert_eq!(res.as_int().unwrap(), 20);
    }

    #[test]
    fn syntax_error_is_rejected() {
        let sandbox = ScriptSandbox::new();
        let err = sandbox.compile_script("let x = (1 + ;").unwrap_err();
        assert!(matches!(err, ScriptingError::Syntax(_)));
    }

    #[test]
    fn infinite_loop_terminates_by_step_quota() {
        let sandbox = ScriptSandbox::new();
        let err = sandbox.eval_dry_run("loop { let x = 1; }").unwrap_err();
        assert!(matches!(err, ScriptingError::Runtime(_)));
    }

    #[test]
    fn trigger_validator_accepts_acyclic_and_rejects_cycle() {
        let valid = TriggerGraphDef {
            id: "door_open".to_string(),
            description: String::new(),
            nodes: vec![
                TriggerNodeDef {
                    id: "n1".to_string(),
                    kind: TriggerNodeKind::OnBlockInteract,
                },
                TriggerNodeDef {
                    id: "n2".to_string(),
                    kind: TriggerNodeKind::ActionEmitToast {
                        message: "Opened!".to_string(),
                    },
                },
            ],
            edges: vec![TriggerEdgeDef {
                from_node: "n1".to_string(),
                from_port: "out".to_string(),
                to_node: "n2".to_string(),
                to_port: "in".to_string(),
            }],
        };
        assert!(TriggerValidator::validate_graph(&valid).is_ok());

        let mut cyclic = valid;
        cyclic.edges.push(TriggerEdgeDef {
            from_node: "n2".to_string(),
            from_port: "out".to_string(),
            to_node: "n1".to_string(),
            to_port: "in".to_string(),
        });
        assert!(TriggerValidator::validate_graph(&cyclic).is_err());
    }
}
