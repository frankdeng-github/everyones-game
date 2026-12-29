use std::collections::HashMap;
use std::sync::{Arc, Mutex};

use rhai::{Dynamic, Engine, Scope, AST};

use crate::events::{ExecutionContext, WorldAction};
use crate::host_api::{register_host_functions, HostState};
use crate::ScriptingError;

pub struct ScriptSandbox {
    engine: Engine,
    host_state: Arc<Mutex<HostState>>,
    scripts: HashMap<String, AST>,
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
        engine.set_max_string_size(4096);
        engine.set_max_array_size(256);
        engine.set_max_map_size(128);

        let host_state = Arc::new(Mutex::new(HostState::default()));
        register_host_functions(&mut engine, Arc::clone(&host_state));

        Self {
            engine,
            host_state,
            scripts: HashMap::new(),
        }
    }

    pub fn compile_script(&self, src: &str) -> Result<AST, ScriptingError> {
        self.engine
            .compile(src)
            .map_err(|e| ScriptingError::Syntax(e.to_string()))
    }

    pub fn eval_dry_run(&self, src: &str) -> Result<Dynamic, ScriptingError> {
        let ast = self.compile_script(src)?;
        if let Ok(mut guard) = self.host_state.lock() {
            guard.reset_from_context(&ExecutionContext::default());
        }
        let mut scope = Scope::new();
        self.engine
            .eval_ast_with_scope::<Dynamic>(&mut scope, &ast)
            .map_err(|e| ScriptingError::Runtime(e.to_string()))
    }

    pub fn load_script(&mut self, name: &str, src: &str) -> Result<(), ScriptingError> {
        let ast = self.compile_script(src)?;
        self.scripts.insert(name.to_string(), ast);
        Ok(())
    }

    pub fn run_script(
        &self,
        name: &str,
        ctx: &ExecutionContext,
    ) -> Result<Vec<WorldAction>, ScriptingError> {
        let ast = self
            .scripts
            .get(name)
            .ok_or_else(|| ScriptingError::ScriptNotFound(name.to_string()))?;

        {
            let mut guard = self
                .host_state
                .lock()
                .map_err(|e| ScriptingError::Runtime(format!("host state lock poisoned: {e}")))?;
            guard.reset_from_context(ctx);
        }

        let mut scope = Scope::new();
        let _ = self
            .engine
            .eval_ast_with_scope::<Dynamic>(&mut scope, ast)
            .map_err(|e| ScriptingError::Runtime(e.to_string()))?;

        let mut guard = self
            .host_state
            .lock()
            .map_err(|e| ScriptingError::Runtime(format!("host state lock poisoned: {e}")))?;
        Ok(guard.take_actions())
    }
}
