use std::io::Read;
use std::path::PathBuf;
use std::process;

use voxel_data::{GameDataRegistry, WorldPresetDef};
use voxel_world::preview::generate_map_preview;

#[allow(clippy::type_complexity)]
fn parse_args() -> Result<(PathBuf, Option<String>, bool, i32, i32, u32, u32), String> {
    let mut args = std::env::args().skip(1);
    let mut data_dir: Option<PathBuf> = None;
    let mut map_key: Option<String> = None;
    let mut preset_stdin = false;
    let mut center_x: i32 = 0;
    let mut center_z: i32 = 0;
    let mut size: u32 = 128;
    let mut step: u32 = 2;

    while let Some(arg) = args.next() {
        match arg.as_str() {
            "--data-dir" => {
                let val = args
                    .next()
                    .ok_or_else(|| "--data-dir requires a path".to_string())?;
                data_dir = Some(PathBuf::from(val));
            }
            "--map" => {
                let val = args
                    .next()
                    .ok_or_else(|| "--map requires a key".to_string())?;
                map_key = Some(val);
            }
            "--preset-stdin" => {
                preset_stdin = true;
            }
            "--center-x" => {
                let val = args
                    .next()
                    .ok_or_else(|| "--center-x requires an i32".to_string())?;
                center_x = val
                    .parse::<i32>()
                    .map_err(|e| format!("invalid --center-x '{val}': {e}"))?;
            }
            "--center-z" => {
                let val = args
                    .next()
                    .ok_or_else(|| "--center-z requires an i32".to_string())?;
                center_z = val
                    .parse::<i32>()
                    .map_err(|e| format!("invalid --center-z '{val}': {e}"))?;
            }
            "--size" => {
                let val = args
                    .next()
                    .ok_or_else(|| "--size requires a u32".to_string())?;
                size = val
                    .parse::<u32>()
                    .map_err(|e| format!("invalid --size '{val}': {e}"))?
                    .clamp(16, 256);
            }
            "--step" => {
                let val = args
                    .next()
                    .ok_or_else(|| "--step requires a u32".to_string())?;
                step = val
                    .parse::<u32>()
                    .map_err(|e| format!("invalid --step '{val}': {e}"))?
                    .clamp(1, 16);
            }
            other => return Err(format!("unknown argument: {other}")),
        }
    }

    let data_dir = data_dir.ok_or_else(|| "--data-dir <path> is required".to_string())?;
    Ok((
        data_dir,
        map_key,
        preset_stdin,
        center_x,
        center_z,
        size,
        step,
    ))
}

fn main() {
    let (data_dir, map_key, preset_stdin, center_x, center_z, size, step) = match parse_args() {
        Ok(parsed) => parsed,
        Err(err) => {
            eprintln!("voxel-map-preview: {err}");
            process::exit(2);
        }
    };

    let registry = match GameDataRegistry::load_from_dir(&data_dir) {
        Ok(reg) => reg,
        Err(err) => {
            eprintln!("voxel-map-preview: failed to load data dir: {err}");
            process::exit(1);
        }
    };

    let stdin_preset: Option<WorldPresetDef> = if preset_stdin {
        let mut buf = String::new();
        if let Err(err) = std::io::stdin().read_to_string(&mut buf) {
            eprintln!("voxel-map-preview: failed to read stdin: {err}");
            process::exit(1);
        }
        match serde_json::from_str::<WorldPresetDef>(&buf) {
            Ok(p) => Some(p),
            Err(err) => {
                eprintln!("voxel-map-preview: invalid preset JSON on stdin: {err}");
                process::exit(1);
            }
        }
    } else {
        None
    };

    let preset: Option<&WorldPresetDef> = if let Some(ref p) = stdin_preset {
        Some(p)
    } else if let Some(ref key) = map_key {
        match registry.map_by_id(key) {
            Some(p) => Some(p),
            None => {
                eprintln!("voxel-map-preview: unknown map key '{key}'");
                process::exit(1);
            }
        }
    } else {
        registry.active_map_preset()
    };

    let out = generate_map_preview(&registry, preset, center_x, center_z, size, step);
    match serde_json::to_string(&out) {
        Ok(json) => println!("{json}"),
        Err(err) => {
            eprintln!("voxel-map-preview: failed to serialize output: {err}");
            process::exit(1);
        }
    }
}
