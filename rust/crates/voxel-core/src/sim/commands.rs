use crate::DimensionId;
use voxel_schema::{GameDataRegistry, GameMode, WeatherKind};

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
    PlaceStructure {
        key: String,
        pos: Option<[i32; 3]>,
    },
    SaveStructure {
        key: String,
        x1: i32,
        y1: i32,
        z1: i32,
        x2: i32,
        y2: i32,
        z2: i32,
    },
    Preset,
    Summon {
        entity_key: String,
        pos: Option<[f32; 3]>,
    },
    Heal,
    KillMobs,
    GameRule {
        rule: String,
        value: Option<String>,
    },
    GameMode {
        mode: GameMode,
    },
    TimeSet {
        ticks: u64,
    },
    TimeQuery,
    WeatherSet {
        weather: WeatherKind,
        duration_sec: Option<u32>,
    },
    WeatherQuery,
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
                if !x.is_finite() || !y.is_finite() || !z.is_finite() {
                    return Err("Coordinates must be finite numbers".to_string());
                }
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
            "place_structure" => {
                if parts.len() != 2 && parts.len() != 5 {
                    return Err("Usage: /place_structure <key> [x y z]".to_string());
                }
                let key = parts[1].to_string();
                let pos = if parts.len() == 5 {
                    let x = parts[2]
                        .parse::<i32>()
                        .map_err(|_| format!("Invalid x: {}", parts[2]))?;
                    let y = parts[3]
                        .parse::<i32>()
                        .map_err(|_| format!("Invalid y: {}", parts[3]))?;
                    let z = parts[4]
                        .parse::<i32>()
                        .map_err(|_| format!("Invalid z: {}", parts[4]))?;
                    Some([x, y, z])
                } else {
                    None
                };
                Ok(ParsedCommand::PlaceStructure { key, pos })
            }
            "save_structure" => {
                if parts.len() != 8 {
                    return Err(
                        "Usage: /save_structure <key> <x1> <y1> <z1> <x2> <y2> <z2>".to_string()
                    );
                }
                let key = parts[1].to_string();
                let parse_i32 = |s: &str, name: &str| {
                    s.parse::<i32>().map_err(|_| format!("Invalid {name}: {s}"))
                };
                let x1 = parse_i32(parts[2], "x1")?;
                let y1 = parse_i32(parts[3], "y1")?;
                let z1 = parse_i32(parts[4], "z1")?;
                let x2 = parse_i32(parts[5], "x2")?;
                let y2 = parse_i32(parts[6], "y2")?;
                let z2 = parse_i32(parts[7], "z2")?;
                Ok(ParsedCommand::SaveStructure {
                    key,
                    x1,
                    y1,
                    z1,
                    x2,
                    y2,
                    z2,
                })
            }
            "preset" => Ok(ParsedCommand::Preset),
            "heal" => Ok(ParsedCommand::Heal),
            "kill_mobs" => Ok(ParsedCommand::KillMobs),
            "gamerule" => {
                if parts.len() < 2 || parts.len() > 3 {
                    return Err(
                        "Usage: /gamerule <keepInventory|doWeatherCycle> [true|false]".to_string(),
                    );
                }
                let rule = parts[1].to_string();
                let value = if parts.len() == 3 {
                    Some(parts[2].to_string())
                } else {
                    None
                };
                Ok(ParsedCommand::GameRule { rule, value })
            }
            "gamemode" => {
                if parts.len() != 2 {
                    return Err("Usage: /gamemode <survival|creative>".to_string());
                }
                let Some(mode) = GameMode::parse_loose(parts[1]) else {
                    return Err(format!(
                        "Unknown gamemode '{}' (use survival or creative)",
                        parts[1]
                    ));
                };
                Ok(ParsedCommand::GameMode { mode })
            }
            "time" => {
                if parts.len() == 2 && parts[1].eq_ignore_ascii_case("query") {
                    return Ok(ParsedCommand::TimeQuery);
                }
                if parts.len() == 3 && parts[1].eq_ignore_ascii_case("set") {
                    let ticks = match parts[2].to_ascii_lowercase().as_str() {
                        "day" => 1_000,
                        "noon" => 6_000,
                        "sunset" | "dusk" => 12_000,
                        "night" => 13_000,
                        "midnight" => 18_000,
                        "sunrise" | "dawn" => 23_000,
                        raw => raw
                            .parse::<u64>()
                            .map_err(|_| {
                                format!(
                                    "Invalid time '{}' (use day|noon|sunset|night|midnight|sunrise|<ticks>)",
                                    parts[2]
                                )
                            })?
                            % crate::DAY_LENGTH_TICKS,
                    };
                    return Ok(ParsedCommand::TimeSet { ticks });
                }
                Err("Usage: /time set <day|noon|sunset|night|midnight|sunrise|<ticks>> | /time query".to_string())
            }
            "weather" => {
                if parts.len() == 2 && parts[1].eq_ignore_ascii_case("query") {
                    return Ok(ParsedCommand::WeatherQuery);
                }
                if parts.len() == 2 || parts.len() == 3 {
                    if let Some(weather) = WeatherKind::parse_loose(parts[1]) {
                        let duration_sec = if parts.len() == 3 {
                            let secs = parts[2]
                                .parse::<u32>()
                                .map_err(|_| format!("Invalid duration seconds: {}", parts[2]))?;
                            Some(secs.clamp(5, 86_400))
                        } else {
                            None
                        };
                        return Ok(ParsedCommand::WeatherSet {
                            weather,
                            duration_sec,
                        });
                    }
                }
                Err(
                    "Usage: /weather <clear|rain|thunder> [duration_sec] | /weather query"
                        .to_string(),
                )
            }
            "summon" => {
                if parts.len() != 2 && parts.len() != 5 {
                    return Err("Usage: /summon <entity_key> [x y z]".to_string());
                }
                let entity_key = parts[1].to_string();
                if registry.entity_by_id(&entity_key).is_none() {
                    return Err(format!("Unknown entity: {entity_key}"));
                }
                let pos = if parts.len() == 5 {
                    let x = parts[2]
                        .parse::<f32>()
                        .map_err(|_| format!("Invalid x: {}", parts[2]))?;
                    let y = parts[3]
                        .parse::<f32>()
                        .map_err(|_| format!("Invalid y: {}", parts[3]))?;
                    let z = parts[4]
                        .parse::<f32>()
                        .map_err(|_| format!("Invalid z: {}", parts[4]))?;
                    if !x.is_finite() || !y.is_finite() || !z.is_finite() {
                        return Err("Coordinates must be finite numbers".to_string());
                    }
                    Some([x, y, z])
                } else {
                    None
                };
                Ok(ParsedCommand::Summon { entity_key, pos })
            }
            other => Err(format!("Unknown command '/{other}'. Try /help")),
        }
    }

    pub fn help_text() -> &'static str {
        "Commands: /tp <x> <y> <z>, /give <item> [count], /setblock <x> <y> <z> <block>, /save, /companion <follow|gather|idle>, /dim <id>, /place_structure <key> [x y z], /save_structure <key> <x1> <y1> <z1> <x2> <y2> <z2>, /preset, /summon <entity_key> [x y z], /heal, /kill_mobs, /gamerule <keepInventory|doWeatherCycle> [true|false], /gamemode <survival|creative>, /time set <day|noon|sunset|night|midnight|<ticks>>, /time query, /weather <clear|rain|thunder> [sec], /weather query, /help"
    }
}
