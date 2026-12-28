use voxel_data::GameDataRegistry;
use voxel_world::DimensionId;

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct CommandResult {
    pub ok: bool,
    pub message: String,
}

impl CommandResult {
    pub fn ok(message: impl Into<String>) -> Self {
        Self {
            ok: true,
            message: message.into(),
        }
    }

    pub fn err(message: impl Into<String>) -> Self {
        Self {
            ok: false,
            message: message.into(),
        }
    }
}

pub enum ParsedCommand {
    Tp {
        x: f32,
        y: f32,
        z: f32,
    },
    Give {
        item: String,
        count: u16,
    },
    SetBlock {
        x: i32,
        y: i32,
        z: i32,
        block: String,
    },
    Save,
    Companion {
        mode: String,
    },
    Dim {
        dimension: DimensionId,
    },
    Help,
}

pub struct CommandDispatcher;

impl CommandDispatcher {
    pub fn parse(line: &str, registry: &GameDataRegistry) -> Result<ParsedCommand, String> {
        let trimmed = line.trim();
        let without_slash = trimmed.strip_prefix('/').unwrap_or(trimmed);
        let parts: Vec<&str> = without_slash.split_whitespace().collect();
        if parts.is_empty() {
            return Err("Empty command".to_string());
        }

        match parts[0] {
            "help" => Ok(ParsedCommand::Help),
            "save" => Ok(ParsedCommand::Save),
            "tp" => {
                if parts.len() != 4 {
                    return Err("Usage: /tp <x> <y> <z>".to_string());
                }
                let x = parts[1]
                    .parse::<f32>()
                    .map_err(|_| format!("Invalid x coordinate: {}", parts[1]))?;
                let y = parts[2]
                    .parse::<f32>()
                    .map_err(|_| format!("Invalid y coordinate: {}", parts[2]))?;
                let z = parts[3]
                    .parse::<f32>()
                    .map_err(|_| format!("Invalid z coordinate: {}", parts[3]))?;
                Ok(ParsedCommand::Tp { x, y, z })
            }
            "give" => {
                if parts.len() < 2 || parts.len() > 3 {
                    return Err("Usage: /give <item_id> [count]".to_string());
                }
                let Some(item_def) = registry.item_by_id(parts[1]) else {
                    return Err(format!("Unknown item: {}", parts[1]));
                };
                let count = if parts.len() == 3 {
                    parts[2]
                        .parse::<u16>()
                        .map_err(|_| format!("Invalid count: {}", parts[2]))?
                        .max(1)
                } else {
                    1
                };
                Ok(ParsedCommand::Give {
                    item: item_def.key.clone(),
                    count,
                })
            }
            "setblock" => {
                if parts.len() != 5 {
                    return Err("Usage: /setblock <x> <y> <z> <block_id>".to_string());
                }
                let x = parts[1]
                    .parse::<i32>()
                    .map_err(|_| format!("Invalid x: {}", parts[1]))?;
                let y = parts[2]
                    .parse::<i32>()
                    .map_err(|_| format!("Invalid y: {}", parts[2]))?;
                let z = parts[3]
                    .parse::<i32>()
                    .map_err(|_| format!("Invalid z: {}", parts[3]))?;
                if registry.block_id(parts[4]).is_none() {
                    return Err(format!("Unknown block: {}", parts[4]));
                }
                Ok(ParsedCommand::SetBlock {
                    x,
                    y,
                    z,
                    block: parts[4].to_string(),
                })
            }
            "companion" => {
                if parts.len() != 2 {
                    return Err("Usage: /companion <follow|gather|idle>".to_string());
                }
                match parts[1] {
                    "follow" | "gather" | "idle" | "pause" => Ok(ParsedCommand::Companion {
                        mode: parts[1].to_string(),
                    }),
                    other => Err(format!("Unknown companion mode: {other}")),
                }
            }
            "dim" => {
                if parts.len() != 2 {
                    return Err("Usage: /dim <dimension_id>".to_string());
                }
                let dim = DimensionId::parse(parts[1]).map_err(|e| e.to_string())?;
                Ok(ParsedCommand::Dim { dimension: dim })
            }
            other => Err(format!("Unknown command '/{other}'. Try /help")),
        }
    }

    pub fn help_text() -> &'static str {
        "Commands: /tp <x> <y> <z>, /give <item> [count], /setblock <x> <y> <z> <block>, /save, /companion <follow|gather|idle>, /dim <id>, /help"
    }
}
