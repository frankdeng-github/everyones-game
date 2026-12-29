use std::collections::HashMap;
use std::sync::{Arc, Mutex};

use rhai::Engine;

use crate::events::{ExecutionContext, WorldAction};

#[derive(Debug, Default)]
pub struct HostState {
    pub origin_pos: [i32; 3],
    pub inventory_counts: HashMap<String, u16>,
    pub meta: HashMap<String, String>,
    pub actions: Vec<WorldAction>,
}

impl HostState {
    pub fn reset_from_context(&mut self, ctx: &ExecutionContext) {
        self.origin_pos = ctx.origin_pos;
        self.inventory_counts = ctx.inventory_counts.clone();
        self.meta = ctx.meta.clone();
        self.actions.clear();
    }

    pub fn take_actions(&mut self) -> Vec<WorldAction> {
        std::mem::take(&mut self.actions)
    }
}

pub fn register_host_functions(engine: &mut Engine, state: Arc<Mutex<HostState>>) {
    let s = Arc::clone(&state);
    engine.register_fn("emit_toast", move |msg: &str| {
        if let Ok(mut guard) = s.lock() {
            guard.actions.push(WorldAction::EmitToast {
                message: msg.to_string(),
            });
        }
    });

    let s = Arc::clone(&state);
    engine.register_fn("set_block", move |dx: i64, dy: i64, dz: i64, key: &str| {
        if let Ok(mut guard) = s.lock() {
            let pos = [
                guard.origin_pos[0].saturating_add(dx as i32),
                guard.origin_pos[1].saturating_add(dy as i32),
                guard.origin_pos[2].saturating_add(dz as i32),
            ];
            guard.actions.push(WorldAction::SetBlock {
                pos,
                block_key: key.to_string(),
            });
        }
    });

    let s = Arc::clone(&state);
    engine.register_fn("give_item", move |item: &str, count: i64| {
        if let Ok(mut guard) = s.lock() {
            let clamped = count.clamp(0, u16::MAX as i64) as u16;
            guard.actions.push(WorldAction::GiveItem {
                item_key: item.to_string(),
                count: clamped,
            });
        }
    });

    let s = Arc::clone(&state);
    engine.register_fn("open_container", move |layout_id: &str| {
        if let Ok(mut guard) = s.lock() {
            let pos = guard.origin_pos;
            guard.actions.push(WorldAction::OpenContainer {
                pos,
                layout_id: layout_id.to_string(),
            });
        }
    });

    let s = Arc::clone(&state);
    engine.register_fn("get_meta", move |key: &str| -> String {
        s.lock()
            .ok()
            .and_then(|guard| guard.meta.get(key).cloned())
            .unwrap_or_default()
    });

    let s = Arc::clone(&state);
    engine.register_fn("set_meta", move |key: &str, val: &str| {
        if let Ok(mut guard) = s.lock() {
            guard.meta.insert(key.to_string(), val.to_string());
            guard.actions.push(WorldAction::SetMeta {
                key: key.to_string(),
                value: val.to_string(),
            });
        }
    });

    let s = Arc::clone(&state);
    engine.register_fn("has_item", move |item: &str, count: i64| -> bool {
        let required = count.clamp(0, u16::MAX as i64) as u16;
        s.lock()
            .ok()
            .and_then(|guard| guard.inventory_counts.get(item).copied())
            .unwrap_or(0)
            >= required
    });
}
