use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

use voxel_core::{ChunkData, ChunkPos};
use voxel_data::GameDataRegistry;
use voxel_sim::{SimCommand, SimEvent, SimRuntime};

fn load_registry() -> Arc<GameDataRegistry> {
    let manifest_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR"));
    let data_dir = manifest_dir
        .parent()
        .unwrap()
        .parent()
        .unwrap()
        .parent()
        .unwrap()
        .join("data");
    Arc::new(GameDataRegistry::load_from_dir(&data_dir).expect("load data/"))
}

#[test]
fn dig_adds_drop_to_inventory_and_place_deducts_and_marks_neighbor_dirty() {
    let reg = load_registry();
    let mut sim = SimRuntime::new(42, Arc::clone(&reg));

    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    let stone_id = reg.block_id("stone").unwrap();
    chunk.set(2, 5, 2, stone_id);
    sim.insert_chunk_for_test(chunk);
    sim.tick(0.05);

    // Dig stone at (2, 5, 2) -> cobblestone in inventory (starts with 16 -> 17)
    sim.enqueue(SimCommand::BreakBlock { x: 2, y: 5, z: 2 });
    let events = sim.tick(0.05);
    assert!(events.contains(&SimEvent::InventoryChanged));
    let snap = sim.snapshot();
    let cobble = snap
        .inventory
        .iter()
        .find(|s| s.item_key == "cobblestone")
        .unwrap();
    assert_eq!(cobble.count, 17);

    // Place cobblestone at chunk boundary (0, 5, 2) -> deducts to 16 and marks (-1, 0, 0) dirty
    sim.enqueue(SimCommand::PlaceBlock {
        x: 0,
        y: 5,
        z: 2,
        item_key: "cobblestone".to_string(),
    });
    let events = sim.tick(0.05);
    assert!(events.contains(&SimEvent::ChunkDirty {
        pos: ChunkPos::new(0, 0, 0)
    }));
    assert!(events.contains(&SimEvent::ChunkDirty {
        pos: ChunkPos::new(-1, 0, 0)
    }));
    let snap = sim.snapshot();
    let cobble = snap
        .inventory
        .iter()
        .find(|s| s.item_key == "cobblestone")
        .unwrap();
    assert_eq!(cobble.count, 16);
}

#[test]
fn craft_recipe_validation() {
    let reg = load_registry();
    let mut sim = SimRuntime::new(42, Arc::clone(&reg));

    // Missing oak_log for craft_planks
    sim.enqueue(SimCommand::Craft {
        recipe_key: "craft_planks".to_string(),
    });
    let events = sim.tick(0.05);
    assert!(events.iter().any(|e| matches!(e, SimEvent::Error { .. })));

    // Give oak_log via breaking a block
    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    chunk.set(1, 1, 1, reg.block_id("oak_log").unwrap());
    sim.insert_chunk_for_test(chunk);
    sim.tick(0.05);

    sim.enqueue(SimCommand::BreakBlock { x: 1, y: 1, z: 1 });
    sim.tick(0.05);

    sim.enqueue(SimCommand::Craft {
        recipe_key: "craft_planks".to_string(),
    });
    let events = sim.tick(0.05);
    assert!(events.contains(&SimEvent::Crafted {
        recipe_key: "craft_planks".to_string()
    }));
    let snap = sim.snapshot();
    let planks = snap
        .inventory
        .iter()
        .find(|s| s.item_key == "planks")
        .unwrap();
    assert_eq!(planks.count, 20); // 16 starter + 4 crafted
}

#[test]
fn camp_beacon_spawns_companions_and_completes_gather_cycle() {
    let reg = load_registry();
    let mut sim = SimRuntime::new(7, Arc::clone(&reg));

    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    let dirt_id = reg.block_id("dirt").unwrap();
    let log_id = reg.block_id("oak_log").unwrap();
    for z in 0..16 {
        for x in 0..16 {
            chunk.set(x, 4, z, dirt_id);
        }
    }
    // 1-block step-up obstacle + oak_log target
    chunk.set(6, 5, 5, dirt_id);
    chunk.set(8, 6, 5, log_id);
    sim.insert_chunk_for_test(chunk);
    sim.tick(0.05);

    sim.enqueue(SimCommand::PlaceBlock {
        x: 5,
        y: 5,
        z: 5,
        item_key: "camp_beacon".to_string(),
    });
    sim.tick(0.05);

    let snap = sim.snapshot();
    assert_eq!(snap.companions.len(), 2);

    // Run 20 Hz ticks for up to 5 seconds (100 ticks)
    for _ in 0..120 {
        sim.tick(0.05);
        if !sim.snapshot().camp_stockpile.is_empty() {
            break;
        }
    }

    let snap = sim.snapshot();
    assert!(
        !snap.camp_stockpile.is_empty(),
        "companion should have harvested oak_log and deposited into camp_stockpile"
    );
    // Verify oak_log was genuinely broken in the world
    let c = sim.get_chunk(ChunkPos::new(0, 0, 0)).unwrap();
    assert_eq!(c.get(8, 6, 5), reg.block_id("air").unwrap());
}

#[test]
fn async_egmc_save_and_reload_round_trip() {
    let reg = load_registry();
    let temp_dir = std::env::temp_dir().join(format!(
        "everyones_game_sim_test_{}_{}",
        std::process::id(),
        42
    ));
    let _ = std::fs::remove_dir_all(&temp_dir);

    {
        let mut sim = SimRuntime::new_with_storage(99, Arc::clone(&reg), temp_dir.clone());
        sim.enqueue(SimCommand::PlaceBlock {
            x: 3,
            y: 7,
            z: 4,
            item_key: "cobblestone".to_string(),
        });
        sim.tick(0.05);
        // Give background storage thread a moment to flush EGMC file
        std::thread::sleep(Duration::from_millis(80));
    }

    {
        let mut sim2 = SimRuntime::new_with_storage(99, Arc::clone(&reg), temp_dir.clone());
        sim2.ensure_chunks_around_player(0);
        for _ in 0..20 {
            sim2.tick(0.05);
            if sim2.get_chunk(ChunkPos::new(0, 0, 0)).is_some() {
                break;
            }
            std::thread::sleep(Duration::from_millis(15));
        }
        let chunk = sim2
            .get_chunk(ChunkPos::new(0, 0, 0))
            .expect("chunk (0,0,0) should reload from EGMC");
        assert_eq!(chunk.get(3, 7, 4), reg.block_id("cobblestone").unwrap());
    }

    let _ = std::fs::remove_dir_all(&temp_dir);
}
