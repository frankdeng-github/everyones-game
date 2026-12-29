use std::env;
use std::fs;
use std::path::PathBuf;
use std::process;

use voxel_schema::{export_all_schemas, ProjectLoader};

fn main() {
    let args: Vec<String> = env::args().collect();
    if args.len() < 2 {
        eprintln!("Usage: voxel-schema-cli <validate|export-schemas> [options]");
        process::exit(2);
    }

    match args[1].as_str() {
        "export-schemas" => {
            let mut out_path: Option<PathBuf> = None;
            let mut i = 2;
            while i < args.len() {
                if args[i] == "--out" && i + 1 < args.len() {
                    out_path = Some(PathBuf::from(&args[i + 1]));
                    i += 2;
                } else {
                    eprintln!("Unknown argument: {}", args[i]);
                    process::exit(2);
                }
            }
            let schemas = export_all_schemas();
            let json = serde_json::to_string_pretty(&schemas).expect("serialize schemas");
            if let Some(path) = out_path {
                if let Some(parent) = path.parent() {
                    let _ = fs::create_dir_all(parent);
                }
                fs::write(&path, json).unwrap_or_else(|e| {
                    eprintln!("Failed to write {}: {e}", path.display());
                    process::exit(1);
                });
            } else {
                println!("{json}");
            }
        }
        "validate" => {
            let mut project_dir: Option<PathBuf> = None;
            let mut base_pack: Option<PathBuf> = None;
            let mut i = 2;
            while i < args.len() {
                if args[i] == "--project" && i + 1 < args.len() {
                    project_dir = Some(PathBuf::from(&args[i + 1]));
                    i += 2;
                } else if args[i] == "--base-pack" && i + 1 < args.len() {
                    base_pack = Some(PathBuf::from(&args[i + 1]));
                    i += 2;
                } else {
                    eprintln!("Unknown argument: {}", args[i]);
                    process::exit(2);
                }
            }
            let project_dir = project_dir.unwrap_or_else(|| {
                eprintln!("--project <dir> is required");
                process::exit(2);
            });
            match ProjectLoader::load(base_pack.as_deref(), &project_dir) {
                Ok(loaded) => {
                    println!(
                        "OK: project '{}' ({} blocks, {} items, {} containers, {} graphs, {} scripts)",
                        loaded.manifest.id,
                        loaded.registry.blocks.len(),
                        loaded.registry.items.len(),
                        loaded.containers.len(),
                        loaded.graphs.len(),
                        loaded.scripts.len()
                    );
                }
                Err(e) => {
                    eprintln!("Validation failed: {e}");
                    process::exit(1);
                }
            }
        }
        other => {
            eprintln!("Unknown subcommand: {other}");
            process::exit(2);
        }
    }
}
