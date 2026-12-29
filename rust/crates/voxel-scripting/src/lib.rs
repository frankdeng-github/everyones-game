pub mod events;
pub mod graph_exec;
pub mod host_api;
pub mod rhai_sandbox;

use std::collections::HashMap;

use thiserror::Error;
use voxel_schema::TriggerGraphDef;

pub use events::{ExecutionContext, TriggerEvent, WorldAction};
pub use graph_exec::{TriggerGraphExecutor, TriggerValidator};
pub use rhai_sandbox::ScriptSandbox;

#[derive(Debug, Error)]
pub enum ScriptingError {
    #[error("rhai syntax error: {0}")]
    Syntax(String),
    #[error("rhai runtime error: {0}")]
    Runtime(String),
    #[error("script '{0}' is not loaded")]
    ScriptNotFound(String),
    #[error("trigger graph '{0}' is not loaded")]
    GraphNotFound(String),
    #[error("trigger graph '{id}' validation error: {reason}")]
    TriggerValidation { id: String, reason: String },
}

pub struct ScriptingRuntime {
    sandbox: ScriptSandbox,
    graphs: HashMap<String, TriggerGraphDef>,
}

impl Default for ScriptingRuntime {
    fn default() -> Self {
        Self::new()
    }
}

impl ScriptingRuntime {
    pub fn new() -> Self {
        Self {
            sandbox: ScriptSandbox::new(),
            graphs: HashMap::new(),
        }
    }

    pub fn load_project_assets(
        &mut self,
        graphs: &[TriggerGraphDef],
        scripts: &[(String, String)],
    ) -> Result<(), ScriptingError> {
        for (name, src) in scripts {
            self.sandbox.load_script(name, src)?;
        }
        for graph in graphs {
            TriggerValidator::validate_graph(graph)?;
            self.graphs.insert(graph.id.clone(), graph.clone());
        }
        Ok(())
    }

    pub fn dispatch_event(
        &self,
        graph_id: &str,
        event: &TriggerEvent,
        ctx: &ExecutionContext,
    ) -> Result<Vec<WorldAction>, ScriptingError> {
        let graph = self
            .graphs
            .get(graph_id)
            .ok_or_else(|| ScriptingError::GraphNotFound(graph_id.to_string()))?;
        TriggerGraphExecutor::execute(graph, event, ctx, &self.sandbox)
    }

    pub fn run_script(
        &self,
        script_name: &str,
        ctx: &ExecutionContext,
    ) -> Result<Vec<WorldAction>, ScriptingError> {
        self.sandbox.run_script(script_name, ctx)
    }

    pub fn validate_script(&self, src: &str) -> Result<(), ScriptingError> {
        self.sandbox.compile_script(src)?;
        Ok(())
    }

    pub fn validate_graph(&self, graph: &TriggerGraphDef) -> Result<(), ScriptingError> {
        TriggerValidator::validate_graph(graph)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;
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
    fn string_and_array_quotas_are_enforced() {
        let sandbox = ScriptSandbox::new();
        let big_str = sandbox
            .eval_dry_run(
                r#"
                let s = "a";
                for i in 0..13 { s = s + s; }
                s
            "#,
            )
            .unwrap_err();
        assert!(matches!(big_str, ScriptingError::Runtime(_)));

        let big_arr = sandbox
            .eval_dry_run(
                r#"
                let arr = [];
                for i in 0..300 { arr.push(i); }
                arr
            "#,
            )
            .unwrap_err();
        assert!(matches!(big_arr, ScriptingError::Runtime(_)));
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

    #[test]
    fn rhai_host_api_emits_world_actions() {
        let mut sandbox = ScriptSandbox::new();
        sandbox
            .load_script(
                "host_test",
                r#"
                if has_item("iron_ore", 2) && get_meta("mode") == "auto" {
                    emit_toast("Smelting");
                    set_block(0, 1, 0, "stone");
                    give_item("iron_ingot", 1);
                    open_container("smelter_3slot");
                    set_meta("last_run", "ok");
                }
            "#,
            )
            .unwrap();

        let mut ctx = ExecutionContext {
            origin_pos: [10, 20, 30],
            rng_roll: 0.5,
            ..Default::default()
        };
        ctx.inventory_counts.insert("iron_ore".to_string(), 3);
        ctx.meta.insert("mode".to_string(), "auto".to_string());

        let actions = sandbox.run_script("host_test", &ctx).unwrap();
        assert_eq!(
            actions,
            vec![
                WorldAction::EmitToast {
                    message: "Smelting".to_string()
                },
                WorldAction::SetBlock {
                    pos: [10, 21, 30],
                    block_key: "stone".to_string()
                },
                WorldAction::GiveItem {
                    item_key: "iron_ingot".to_string(),
                    count: 1
                },
                WorldAction::OpenContainer {
                    pos: [10, 20, 30],
                    layout_id: "smelter_3slot".to_string()
                },
                WorldAction::SetMeta {
                    key: "last_run".to_string(),
                    value: "ok".to_string()
                },
            ]
        );
    }

    #[test]
    fn dag_execution_evaluates_conditions_and_runs_scripts() {
        let mut runtime = ScriptingRuntime::new();
        let graph = TriggerGraphDef {
            id: "cond_graph".to_string(),
            description: String::new(),
            nodes: vec![
                TriggerNodeDef {
                    id: "t".to_string(),
                    kind: TriggerNodeKind::OnBlockInteract,
                },
                TriggerNodeDef {
                    id: "c_item".to_string(),
                    kind: TriggerNodeKind::ConditionHasItem {
                        item: "key".to_string(),
                        count: 1,
                    },
                },
                TriggerNodeDef {
                    id: "a_ok".to_string(),
                    kind: TriggerNodeKind::ActionRunScript {
                        script: "unlock".to_string(),
                    },
                },
                TriggerNodeDef {
                    id: "a_no".to_string(),
                    kind: TriggerNodeKind::ActionEmitToast {
                        message: "Locked".to_string(),
                    },
                },
            ],
            edges: vec![
                TriggerEdgeDef {
                    from_node: "t".to_string(),
                    from_port: "out".to_string(),
                    to_node: "c_item".to_string(),
                    to_port: "in".to_string(),
                },
                TriggerEdgeDef {
                    from_node: "c_item".to_string(),
                    from_port: "out".to_string(),
                    to_node: "a_ok".to_string(),
                    to_port: "in".to_string(),
                },
                TriggerEdgeDef {
                    from_node: "c_item".to_string(),
                    from_port: "false".to_string(),
                    to_node: "a_no".to_string(),
                    to_port: "in".to_string(),
                },
            ],
        };

        runtime
            .load_project_assets(
                &[graph],
                &[(
                    "unlock".to_string(),
                    r#"emit_toast("Unlocked");"#.to_string(),
                )],
            )
            .unwrap();

        let event = TriggerEvent::BlockInteract {
            pos: [1, 2, 3],
            block_key: "chest".to_string(),
        };

        let ctx_missing = ExecutionContext {
            origin_pos: [1, 2, 3],
            ..Default::default()
        };
        assert_eq!(
            runtime
                .dispatch_event("cond_graph", &event, &ctx_missing)
                .unwrap(),
            vec![WorldAction::EmitToast {
                message: "Locked".to_string()
            }]
        );

        let mut ctx_has = ctx_missing;
        ctx_has.inventory_counts.insert("key".to_string(), 1);
        assert_eq!(
            runtime
                .dispatch_event("cond_graph", &event, &ctx_has)
                .unwrap(),
            vec![WorldAction::EmitToast {
                message: "Unlocked".to_string()
            }]
        );
    }

    #[test]
    fn loads_sample_project_smelter_assets() {
        let repo_root = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .join("../../..")
            .canonicalize()
            .unwrap();
        let graph_json =
            std::fs::read_to_string(repo_root.join("sample_project/graphs/smelter_interact.json"))
                .unwrap();
        let script_src =
            std::fs::read_to_string(repo_root.join("sample_project/scripts/smelter_tick.rhai"))
                .unwrap();
        let graph: TriggerGraphDef = serde_json::from_str(&graph_json).unwrap();

        let mut runtime = ScriptingRuntime::new();
        runtime
            .load_project_assets(&[graph], &[("smelter_tick".to_string(), script_src)])
            .unwrap();

        let ctx = ExecutionContext {
            origin_pos: [4, 5, 6],
            ..Default::default()
        };
        let event = TriggerEvent::BlockInteract {
            pos: [4, 5, 6],
            block_key: "smelter".to_string(),
        };
        let actions = runtime
            .dispatch_event("smelter_interact", &event, &ctx)
            .unwrap();
        assert_eq!(
            actions,
            vec![WorldAction::OpenContainer {
                pos: [4, 5, 6],
                layout_id: "smelter_3slot".to_string(),
            }]
        );
        assert!(runtime.run_script("smelter_tick", &ctx).unwrap().is_empty());
    }
}
