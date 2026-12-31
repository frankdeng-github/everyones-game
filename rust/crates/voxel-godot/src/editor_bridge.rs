use godot::prelude::*;

use crate::world_node::{OurWorld, VoxelWorldBridge};

#[derive(GodotClass)]
#[class(base=Node, internal)]
pub struct EditorToolBridge {
    base: Base<Node>,
    world: Option<Gd<Node>>,
}

#[godot_api]
impl INode for EditorToolBridge {
    fn init(base: Base<Node>) -> Self {
        Self { base, world: None }
    }
}

macro_rules! delegate_world_mut {
    ($self:expr, $method:ident ( $($arg:expr),* ), $default:expr) => {{
        let Some(node) = $self.world.as_ref() else {
            return $default;
        };
        if let Ok(mut w) = node.clone().try_cast::<VoxelWorldBridge>() {
            w.bind_mut().$method($($arg),*)
        } else if let Ok(mut w) = node.clone().try_cast::<OurWorld>() {
            w.bind_mut().$method($($arg),*)
        } else {
            $default
        }
    }};
}

macro_rules! delegate_world_ref {
    ($self:expr, $method:ident ( $($arg:expr),* ), $default:expr) => {{
        let Some(node) = $self.world.as_ref() else {
            return $default;
        };
        if let Ok(w) = node.clone().try_cast::<VoxelWorldBridge>() {
            w.bind().$method($($arg),*)
        } else if let Ok(w) = node.clone().try_cast::<OurWorld>() {
            w.bind().$method($($arg),*)
        } else {
            $default
        }
    }};
}

#[godot_api]
impl EditorToolBridge {
    #[func]
    pub fn attach_world(&mut self, world: Gd<Node>) -> bool {
        let is_valid = world.clone().try_cast::<VoxelWorldBridge>().is_ok()
            || world.clone().try_cast::<OurWorld>().is_ok();
        if is_valid {
            self.world = Some(world);
            true
        } else {
            false
        }
    }

    #[func]
    pub fn apply_brush_box(&mut self, min: Vector3i, max: Vector3i, block_key: GString) -> i32 {
        delegate_world_mut!(self, apply_brush_box(min, max, block_key), 0)
    }

    #[func]
    pub fn apply_brush_sphere(&mut self, center: Vector3i, radius: f32, block_key: GString) -> i32 {
        delegate_world_mut!(self, apply_brush_sphere(center, radius, block_key), 0)
    }

    #[func]
    pub fn apply_brush_replace(
        &mut self,
        min: Vector3i,
        max: Vector3i,
        from_key: GString,
        to_key: GString,
    ) -> i32 {
        delegate_world_mut!(self, apply_brush_replace(min, max, from_key, to_key), 0)
    }

    #[func]
    pub fn undo_edit(&mut self) -> bool {
        delegate_world_mut!(self, undo_edit(), false)
    }

    #[func]
    pub fn redo_edit(&mut self) -> bool {
        delegate_world_mut!(self, redo_edit(), false)
    }

    #[func]
    pub fn can_undo(&self) -> bool {
        delegate_world_ref!(self, can_undo(), false)
    }

    #[func]
    pub fn can_redo(&self) -> bool {
        delegate_world_ref!(self, can_redo(), false)
    }

    #[func]
    pub fn export_selection_structure_json(
        &mut self,
        key: GString,
        name: GString,
        min: Vector3i,
        max: Vector3i,
    ) -> GString {
        delegate_world_mut!(
            self,
            export_selection_structure_json(key, name, min, max),
            GString::from("{}")
        )
    }

    #[func]
    pub fn export_schemas_json(&self) -> GString {
        delegate_world_ref!(self, export_schemas_json(), GString::from("{}"))
    }

    #[func]
    pub fn get_visual_profile_json(&self) -> GString {
        delegate_world_ref!(self, get_visual_profile_json(), GString::from("{}"))
    }

    #[func]
    pub fn reload_project_hot(&mut self) -> bool {
        delegate_world_mut!(self, reload_project_hot(), false)
    }
}
