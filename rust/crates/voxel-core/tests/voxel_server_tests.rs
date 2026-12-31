use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

use voxel_core::IntegratedServer;
use voxel_core::{ChunkData, ChunkPos, DimChunkPos, DimensionId};
use voxel_core::{ClientPacket, ClientTransport, LocalTransport, ServerPacket, SimCommand};
use voxel_schema::{GameDataRegistry, RegionCoord, ResourceId, WORLD_META_FILE};

fn load_registry() -> Arc<GameDataRegistry> {
    let data_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../../..")
        .join("data");
    Arc::new(GameDataRegistry::load_from_dir(&data_dir).expect("load data/"))
}

fn temp_dir(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!(
        "everyones_game_srv_{}_{}_{}",
        name,
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos()
    ));
    let _ = std::fs::remove_dir_all(&dir);
    dir
}

#[test]
fn dig_place_block_delta_and_inventory() {
    let reg = load_registry();
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut srv = IntegratedServer::new(42, Arc::clone(&reg), Box::new(server_tx));

    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    let stone_id = reg.block_id("stone").unwrap();
    for x in 0..6 {
        for z in 0..6 {
            chunk.set(x, 4, z, stone_id);
        }
    }
    chunk.set(2, 5, 2, stone_id);
    srv.insert_chunk_for_test(
        DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(0, 0, 0)),
        chunk,
    );
    srv.tick(0.05);

    client_tx.send(ClientPacket::Command(SimCommand::BreakBlock {
        x: 2,
        y: 5,
        z: 2,
    }));
    srv.tick(0.05);

    let mut got_delta = false;
    while let Some(pkt) = client_tx.try_recv() {
        if matches!(pkt, ServerPacket::BlockDelta { block_id: 0, .. }) {
            got_delta = true;
        }
    }
    assert!(got_delta);

    // Block breaks spawn a physical dropped item entity instead of teleporting into inventory.
    let snap_drop = srv.snapshot();
    assert!(
        snap_drop
            .dropped_items
            .iter()
            .any(|d| d.item_key == "cobblestone" && d.count == 1),
        "expected cobblestone dropped item after BreakBlock, got {:?}",
        snap_drop.dropped_items
    );

    // Walk over the dropped item and wait past the 10-tick pickup delay for magnetic pickup.
    client_tx.send(ClientPacket::Command(SimCommand::SetPlayerPos {
        x: 2.5,
        y: 5.0,
        z: 2.5,
    }));
    for _ in 0..16 {
        srv.tick(0.05);
    }

    let snap = srv.snapshot();
    assert!(snap.dropped_items.is_empty());
    let cobble = snap
        .inventory
        .iter()
        .find(|s| s.item_key == "cobblestone")
        .unwrap();
    assert_eq!(cobble.count, 17);
}

#[test]
fn craft_recipe_and_camp_beacon_companions() {
    let reg = load_registry();
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut srv = IntegratedServer::new(7, Arc::clone(&reg), Box::new(server_tx));

    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    let dirt_id = reg.block_id("dirt").unwrap();
    let log_id = reg.block_id("oak_log").unwrap();
    for z in 0..16 {
        for x in 0..16 {
            chunk.set(x, 4, z, dirt_id);
        }
    }
    chunk.set(6, 5, 5, dirt_id);
    chunk.set(8, 6, 5, log_id);
    srv.insert_chunk_for_test(
        DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(0, 0, 0)),
        chunk,
    );
    srv.tick(0.05);

    client_tx.send(ClientPacket::Command(SimCommand::PlaceBlock {
        x: 5,
        y: 5,
        z: 5,
        item_key: "camp_beacon".to_string(),
    }));
    srv.tick(0.05);

    let snap = srv.snapshot();
    assert_eq!(snap.companions.len(), 2);
    assert_eq!(snap.beacons.len(), 1);

    for _ in 0..120 {
        srv.tick(0.05);
        if !srv.snapshot().camp_stockpile.is_empty() {
            break;
        }
    }
    assert!(!srv.snapshot().camp_stockpile.is_empty());
}

#[test]
fn chunk_ticket_unloads_after_teleport_and_commands_work() {
    let reg = load_registry();
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut srv = IntegratedServer::new(42, Arc::clone(&reg), Box::new(server_tx));
    srv.set_unload_grace_ticks(2);

    // Seed initial chunk (0,0,0)
    srv.insert_chunk_for_test(
        DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(0, 0, 0)),
        ChunkData::new(ChunkPos::new(0, 0, 0)),
    );
    srv.tick(0.05);

    // Teleport far away via /tp
    client_tx.send(ClientPacket::Command(SimCommand::RunCommand {
        line: "/tp 512 24 512".to_string(),
    }));
    for _ in 0..6 {
        srv.tick(0.05);
    }

    let mut unloaded_origin = false;
    while let Some(pkt) = client_tx.try_recv() {
        if let ServerPacket::ChunkUnloaded { pos } = pkt {
            if pos.pos == ChunkPos::new(0, 0, 0) {
                unloaded_origin = true;
            }
        }
    }
    assert!(unloaded_origin, "chunk (0,0,0) should unload after /tp");

    let r_give = srv.execute_command_direct("/give planks 8");
    assert!(r_give.ok);
    let r_dim = srv.execute_command_direct("/dim everyones_game:cavern");
    assert!(r_dim.ok);
    assert_eq!(srv.active_dimension().as_str(), "everyones_game:cavern");
}

#[test]
fn async_egr_region_and_world_meta_round_trip() {
    let reg = load_registry();
    let dir = temp_dir("egr_roundtrip");

    {
        let (client_tx, server_tx) = LocalTransport::pair();
        let mut srv = IntegratedServer::new_with_storage(
            99,
            Arc::clone(&reg),
            dir.clone(),
            Box::new(server_tx),
        );
        assert!(srv.execute_command_direct("/setblock 3 7 4 air").ok);
        client_tx.send(ClientPacket::Command(SimCommand::PlaceBlock {
            x: 3,
            y: 7,
            z: 4,
            item_key: "cobblestone".to_string(),
        }));
        srv.tick(0.05);
        let save_res = srv.execute_command_direct("/save");
        assert!(save_res.ok);
    }

    assert!(dir.join(WORLD_META_FILE).is_file());
    let dim_rid = ResourceId::parse("everyones_game:overworld").unwrap();
    let (rc, _) = RegionCoord::from_chunk(0, 0, 0);
    assert!(RegionCoord::path_in_dimension(&dir, &dim_rid, rc).is_file());

    {
        let (_client_tx, server_tx) = LocalTransport::pair();
        let mut srv2 = IntegratedServer::new_with_storage(
            99,
            Arc::clone(&reg),
            dir.clone(),
            Box::new(server_tx),
        );
        for _ in 0..200 {
            srv2.tick(0.05);
            if srv2
                .get_chunk(&DimChunkPos::new(
                    DimensionId::overworld(),
                    ChunkPos::new(0, 0, 0),
                ))
                .is_some()
            {
                break;
            }
            std::thread::sleep(Duration::from_millis(15));
        }
        let chunk = srv2
            .get_chunk(&DimChunkPos::new(
                DimensionId::overworld(),
                ChunkPos::new(0, 0, 0),
            ))
            .expect("chunk (0,0,0) should reload from .egr");
        assert_eq!(chunk.get(3, 7, 4), reg.block_id("cobblestone").unwrap());
    }

    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn preset_seed_spawn_and_world_meta_round_trip() {
    let reg = load_registry();
    let Some(first_preset) = reg.maps.first().cloned() else {
        panic!("expected at least one map preset in data/maps");
    };

    let save_dir = std::env::temp_dir().join(format!(
        "eg_preset_roundtrip_{}_{}",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .expect("clock")
            .as_nanos()
    ));
    let _ = std::fs::remove_dir_all(&save_dir);

    {
        let (_client_rx, server_tx) = LocalTransport::pair();
        let mut server = IntegratedServer::new_with_preset(
            9999,
            Arc::clone(&reg),
            None,
            Some(first_preset.key.clone()),
            Some(save_dir.clone()),
            Box::new(server_tx),
        );
        assert_eq!(server.seed, first_preset.seed);
        assert_eq!(server.snapshot().active_map, first_preset.key);
        assert!((server.player_pos[0] - (first_preset.spawn[0] as f32 + 0.5)).abs() < 0.01);
        assert!((server.player_pos[2] - (first_preset.spawn[2] as f32 + 0.5)).abs() < 0.01);

        let preset_res = server.execute_command_direct("/preset");
        assert!(preset_res.ok);
        assert!(preset_res.message.contains(&first_preset.key));

        server.flush_all_dirty_to_storage();
    }

    let (_client_rx2, server_tx2) = LocalTransport::pair();
    let reloaded = IntegratedServer::new_with_preset(
        1,
        Arc::clone(&reg),
        None,
        None,
        Some(save_dir.clone()),
        Box::new(server_tx2),
    );
    assert_eq!(reloaded.seed, first_preset.seed);
    assert_eq!(reloaded.snapshot().active_map, first_preset.key);

    let _ = std::fs::remove_dir_all(&save_dir);
}

#[test]
fn place_structure_places_blocks_and_emits_deltas() {
    let reg = load_registry();
    let Some(first_struct) = reg.structures.first().cloned() else {
        panic!("expected at least one structure in data/structures");
    };

    let (client_rx, server_tx) = LocalTransport::pair();
    let mut server = IntegratedServer::new(1234, Arc::clone(&reg), Box::new(server_tx));
    let res =
        server.execute_command_direct(&format!("/place_structure {} 4 20 4", first_struct.key));
    assert!(res.ok, "place_structure failed: {}", res.message);

    let mut delta_count = 0usize;
    while let Some(pkt) = client_rx.try_recv() {
        if matches!(pkt, ServerPacket::BlockDelta { .. }) {
            delta_count += 1;
        }
    }
    assert!(
        delta_count > 0,
        "expected BlockDelta packets from /place_structure"
    );
}

#[test]
fn save_structure_writes_json_and_reloads_when_supported() {
    let reg = load_registry();
    let data_dir = std::env::temp_dir().join(format!(
        "eg_save_struct_{}_{}",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .expect("clock")
            .as_nanos()
    ));
    let _ = std::fs::remove_dir_all(&data_dir);

    let (_client_rx, server_tx) = LocalTransport::pair();
    let mut server = IntegratedServer::new_with_preset(
        1234,
        Arc::clone(&reg),
        Some(data_dir.clone()),
        None,
        None,
        Box::new(server_tx),
    );
    assert!(server.execute_command_direct("/setblock 1 20 1 stone").ok);
    let res = server.execute_command_direct("/save_structure test_hut 1 20 1 2 21 2");
    if res.ok {
        let json_path = data_dir.join("structures").join("test_hut.json");
        assert!(
            json_path.exists(),
            "expected structure json at {:?}",
            json_path
        );
        let place_res = server.execute_command_direct("/place_structure test_hut 10 20 10");
        assert!(
            place_res.ok,
            "place_structure failed: {}",
            place_res.message
        );
    } else {
        assert_eq!(res.message, "not implemented");
    }

    let _ = std::fs::remove_dir_all(&data_dir);
}

#[test]
fn summon_command_spawns_entity_in_snapshot() {
    let reg = load_registry();
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut srv = IntegratedServer::new(42, reg, Box::new(server_tx));
    client_tx.send(ClientPacket::Command(SimCommand::RunCommand {
        line: "/summon meadow_slime 5.0 70.0 5.0".to_string(),
    }));
    srv.tick(0.05);
    let snap = srv.snapshot();
    assert!(
        snap.entities.iter().any(|e| e.entity_key == "meadow_slime"),
        "meadow_slime should appear in snapshot entities"
    );
}

#[test]
fn stone_sword_bonus_and_stone_golem_guaranteed_drop() {
    let reg = load_registry();
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut srv = IntegratedServer::new(42, reg.clone(), Box::new(server_tx));
    client_tx.send(ClientPacket::Command(SimCommand::RunCommand {
        line: "/give stone_sword 1".to_string(),
    }));
    srv.tick(0.05);

    let snap = srv.snapshot();
    let sword_slot = snap
        .hotbar
        .iter()
        .position(|h| {
            h.item_key
                .as_deref()
                .is_some_and(|k| k == "stone_sword" || k == "everyones_game:stone_sword")
        })
        .expect("stone_sword in hotbar");
    client_tx.send(ClientPacket::Command(SimCommand::SelectHotbar {
        slot: sword_slot,
    }));

    let px = srv.player_pos[0];
    let py = srv.player_pos[1];
    let pz = srv.player_pos[2];
    client_tx.send(ClientPacket::Command(SimCommand::SummonEntity {
        entity_key: "stone_golem".to_string(),
        x: px + 2.0,
        y: py,
        z: pz,
    }));
    srv.tick(0.05);

    let mut killed = false;
    let mut saw_loot_event = false;
    // Allow initial weapon equip recharge (1.6 attacks/s -> 13 ticks).
    for _ in 0..13 {
        srv.tick(0.05);
    }
    for _ in 0..12 {
        let s_before = srv.snapshot();
        let golem_pos = s_before
            .entities
            .iter()
            .find(|e| e.entity_key == "stone_golem")
            .map(|e| [e.x - 1.0, e.y + 0.5, e.z])
            .unwrap_or([px, py + 0.5, pz]);
        client_tx.send(ClientPacket::Command(SimCommand::PlayerAttack {
            origin: golem_pos,
            dir: [1.0, 0.0, 0.0],
            max_dist: 5.0,
        }));
        srv.tick(0.05);
        let s = srv.snapshot();
        if s.recent_combat_events
            .iter()
            .any(|e| e.kind == "entity_killed")
        {
            killed = true;
        }
        if s.recent_combat_events.iter().any(|e| e.kind == "loot_drop") {
            saw_loot_event = true;
        }
        if killed {
            break;
        }
        // Wait for 1.6/s sword cooldown & 10-tick entity hurt i-frames.
        for _ in 0..13 {
            srv.tick(0.05);
        }
    }
    assert!(killed, "stone_golem should be killed");
    assert!(saw_loot_event, "stone_golem should emit loot_drop event");

    // Walk over the physical mob drops and wait for the 10-tick pickup delay + magnetic pull.
    let drop_snap = srv.snapshot();
    if let Some(first_drop) = drop_snap.dropped_items.first() {
        client_tx.send(ClientPacket::Command(SimCommand::SetPlayerPos {
            x: first_drop.x,
            y: first_drop.y,
            z: first_drop.z,
        }));
    }
    for _ in 0..20 {
        srv.tick(0.05);
    }

    let golem_def = reg.entity_by_id("stone_golem").expect("stone_golem def");
    let final_snap = srv.snapshot();
    for drop in golem_def.drops.iter().filter(|d| d.chance >= 1.0) {
        assert!(
            final_snap.inventory.iter().any(|i| i.item_key == drop.item),
            "guaranteed drop {} should be in player inventory",
            drop.item
        );
    }
}

#[test]
fn hostile_attack_respawns_player_keeping_inventory() {
    let reg = load_registry();
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut srv = IntegratedServer::new(42, reg, Box::new(server_tx));
    assert!(
        srv.execute_command_direct("/gamerule keepInventory true")
            .ok
    );
    client_tx.send(ClientPacket::Command(SimCommand::RunCommand {
        line: "/give stone_sword 1".to_string(),
    }));
    srv.tick(0.05);
    srv.player_hp = 1.0;

    for _ in 0..30 {
        srv.tick(0.05);
        if srv.loaded_chunk_count() > 0 {
            break;
        }
    }

    let px = srv.player_pos[0];
    let py = srv.player_pos[1];
    let pz = srv.player_pos[2];
    client_tx.send(ClientPacket::Command(SimCommand::SummonEntity {
        entity_key: "stone_golem".to_string(),
        x: px + 0.5,
        y: py,
        z: pz,
    }));

    let mut respawned = false;
    for _ in 0..40 {
        srv.tick(0.05);
        let s = srv.snapshot();
        if s.recent_combat_events
            .iter()
            .any(|e| e.kind == "player_respawned")
        {
            respawned = true;
            assert_eq!(s.player_hp, s.player_max_hp);
            assert!(
                s.inventory
                    .iter()
                    .any(|i| i.item_key == "stone_sword"
                        || i.item_key == "everyones_game:stone_sword"),
                "inventory should be preserved on respawn"
            );
            break;
        }
    }
    assert!(
        respawned,
        "player should respawn after fatal hostile attack"
    );
}

#[test]
fn npc_dialogue_opens_and_clears_on_distance() {
    let reg = load_registry();
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut srv = IntegratedServer::new(42, reg, Box::new(server_tx));
    let px = srv.player_pos[0];
    let py = srv.player_pos[1];
    let pz = srv.player_pos[2];

    client_tx.send(ClientPacket::Command(SimCommand::SummonEntity {
        entity_key: "village_elder".to_string(),
        x: px + 2.0,
        y: py,
        z: pz,
    }));
    srv.tick(0.05);
    let npc_id = srv
        .snapshot()
        .entities
        .iter()
        .find(|e| e.entity_key == "village_elder")
        .expect("village_elder spawned")
        .id;

    client_tx.send(ClientPacket::Command(SimCommand::InteractEntity {
        entity_id: npc_id,
    }));
    srv.tick(0.05);
    assert!(
        srv.snapshot().active_dialogue.is_some(),
        "active_dialogue should be set when interacting within 5.5 blocks"
    );

    client_tx.send(ClientPacket::Command(SimCommand::SetPlayerPos {
        x: px + 20.0,
        y: py,
        z: pz,
    }));
    srv.tick(0.05);
    assert!(
        srv.snapshot().active_dialogue.is_none(),
        "active_dialogue should clear when player moves > 8 blocks away"
    );
}

#[test]
fn save_and_reload_preserves_player_hp_and_entities() {
    let dir = temp_dir("hp_entities_save");
    let reg = load_registry();
    let saved_air;
    {
        let (client_tx, server_tx) = LocalTransport::pair();
        let mut srv =
            IntegratedServer::new_with_storage(42, reg.clone(), dir.clone(), Box::new(server_tx));
        srv.player_hp = 13.5;
        srv.survival.hunger = 14;
        srv.survival.air_ticks = 180;
        let px = srv.player_pos[0];
        let py = srv.player_pos[1];
        let pz = srv.player_pos[2];
        client_tx.send(ClientPacket::Command(SimCommand::SummonEntity {
            entity_key: "meadow_slime".to_string(),
            x: px + 3.0,
            y: py,
            z: pz,
        }));
        srv.tick(0.05);
        saved_air = srv.snapshot().player_air_ticks;
        assert!(srv.execute_command_direct("/save").ok);
    }

    let (_client_tx2, server_tx2) = LocalTransport::pair();
    let srv2 = IntegratedServer::new_with_storage(42, reg, dir.clone(), Box::new(server_tx2));
    let snap = srv2.snapshot();
    assert!(
        (snap.player_hp - 13.5).abs() < 0.01,
        "player_hp should be restored on 20 HP scale, got {}",
        snap.player_hp
    );
    assert_eq!(snap.player_max_hp, 20.0);
    assert_eq!(snap.player_hunger, 14);
    assert_eq!(snap.player_air_ticks, saved_air);
    assert!(saved_air < 300);
    assert!(
        snap.entities.iter().any(|e| e.entity_key == "meadow_slime"),
        "saved entities should be restored"
    );
    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn twenty_four_entities_tick_under_five_ms() {
    let reg = load_registry();
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut srv = IntegratedServer::new(42, reg, Box::new(server_tx));
    for _ in 0..20 {
        srv.tick(0.05);
    }
    let px = srv.player_pos[0];
    let py = srv.player_pos[1];
    let pz = srv.player_pos[2];
    for i in 0..24 {
        client_tx.send(ClientPacket::Command(SimCommand::SummonEntity {
            entity_key: "meadow_slime".to_string(),
            x: px + (i % 6) as f32 * 2.0,
            y: py,
            z: pz + (i / 6) as f32 * 2.0,
        }));
    }
    srv.tick(0.05);
    let start = std::time::Instant::now();
    let ticks = 20;
    for _ in 0..ticks {
        srv.tick(0.05);
    }
    let avg_ms = start.elapsed().as_secs_f64() * 1000.0 / ticks as f64;
    assert!(
        avg_ms < 5.0,
        "24-entity tick average {avg_ms:.3} ms/tick exceeded 5.0 ms/tick"
    );
}

#[test]
fn player_at_sea_level_keeps_mountain_peak_and_lake_chunks_loaded() {
    let reg = load_registry();
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut srv = IntegratedServer::new(42, reg, Box::new(server_tx));
    srv.set_unload_grace_ticks(1);

    // Move player down to shore/water elevation (cy == 0, y = 14.0).
    client_tx.send(ClientPacket::Command(SimCommand::SetPlayerPos {
        x: 0.5,
        y: 14.0,
        z: 0.5,
    }));

    let mut loaded_ys = std::collections::HashSet::new();
    let drain_vertical = |client_tx: &dyn ClientTransport,
                          loaded_ys: &mut std::collections::HashSet<i32>| {
        while let Some(pkt) = client_tx.try_recv() {
            match pkt {
                ServerPacket::ChunkLoaded { pos, .. } if pos.pos.x == 0 && pos.pos.z == 0 => {
                    loaded_ys.insert(pos.pos.y);
                }
                ServerPacket::ChunkUnloaded { pos } if pos.pos.x == 0 && pos.pos.z == 0 => {
                    loaded_ys.remove(&pos.pos.y);
                }
                _ => {}
            }
        }
    };

    // Wait for async GenPool to deliver all 5 vertical chunks (cy = -1..=3) under load.
    for _ in 0..200 {
        srv.tick(0.05);
        drain_vertical(&client_tx, &mut loaded_ys);
        if (-1..=3).all(|cy| loaded_ys.contains(&cy)) {
            break;
        }
        std::thread::sleep(Duration::from_millis(5));
    }

    // Tick past the 1-tick unload grace period to verify none of cy = -1..=3 unload.
    for _ in 0..10 {
        srv.tick(0.05);
        drain_vertical(&client_tx, &mut loaded_ys);
    }

    for expected_cy in -1..=3 {
        assert!(
            loaded_ys.contains(&expected_cy),
            "expected vertical chunk cy={expected_cy} to remain loaded at sea level, got {loaded_ys:?}"
        );
    }
}

#[test]
fn place_block_rejects_player_and_entity_overlap_until_jump_clears_voxel() {
    let reg = load_registry();
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut srv = IntegratedServer::new(42, Arc::clone(&reg), Box::new(server_tx));

    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    let grass_id = reg.block_id("grass").unwrap();
    let planks_id = reg.block_id("planks").unwrap();
    for z in 0..16 {
        for x in 0..16 {
            chunk.set(x, 9, z, grass_id);
        }
    }
    let dpos = DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(0, 0, 0));
    srv.insert_chunk_for_test(dpos.clone(), chunk);
    srv.tick(0.05);

    let planks_initial = srv
        .snapshot()
        .inventory
        .iter()
        .find(|s| s.item_key == "planks")
        .map(|s| s.count)
        .unwrap_or(0);
    assert!(planks_initial >= 2);

    // Mid-jump with leg still inside (5, 10, 5): placement must be rejected without consuming planks.
    client_tx.send(ClientPacket::Command(SimCommand::SetPlayerPos {
        x: 4.80,
        y: 10.35,
        z: 5.40,
    }));
    client_tx.send(ClientPacket::Command(SimCommand::PlaceBlock {
        x: 5,
        y: 10,
        z: 5,
        item_key: "planks".to_string(),
    }));
    srv.tick(0.05);

    assert_eq!(srv.get_chunk(&dpos).unwrap().get(5, 10, 5), 0);
    let planks_after_reject = srv
        .snapshot()
        .inventory
        .iter()
        .find(|s| s.item_key == "planks")
        .unwrap()
        .count;
    assert_eq!(planks_after_reject, planks_initial);

    // Jump clears top of (5, 10, 5) (foot_y = 11.05): placement succeeds and consumes 1 plank.
    client_tx.send(ClientPacket::Command(SimCommand::SetPlayerPos {
        x: 5.50,
        y: 11.05,
        z: 5.50,
    }));
    client_tx.send(ClientPacket::Command(SimCommand::PlaceBlock {
        x: 5,
        y: 10,
        z: 5,
        item_key: "planks".to_string(),
    }));
    srv.tick(0.05);

    assert_eq!(srv.get_chunk(&dpos).unwrap().get(5, 10, 5), planks_id);
    let planks_after_ok = srv
        .snapshot()
        .inventory
        .iter()
        .find(|s| s.item_key == "planks")
        .unwrap()
        .count;
    assert_eq!(planks_after_ok, planks_initial - 1);

    // Living entity occupying (7, 10, 7) also blocks solid placement there.
    client_tx.send(ClientPacket::Command(SimCommand::SummonEntity {
        entity_key: "meadow_slime".to_string(),
        x: 7.5,
        y: 10.0,
        z: 7.5,
    }));
    client_tx.send(ClientPacket::Command(SimCommand::PlaceBlock {
        x: 7,
        y: 10,
        z: 7,
        item_key: "planks".to_string(),
    }));
    srv.tick(0.05);

    assert_eq!(srv.get_chunk(&dpos).unwrap().get(7, 10, 7), 0);
    let planks_after_entity_reject = srv
        .snapshot()
        .inventory
        .iter()
        .find(|s| s.item_key == "planks")
        .unwrap()
        .count;
    assert_eq!(planks_after_entity_reject, planks_after_ok);
}

#[test]
fn hold_to_mine_tool_tiers_durability_penalties_and_cooldown() {
    let reg = load_registry();
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut srv = IntegratedServer::new(42, Arc::clone(&reg), Box::new(server_tx));

    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    let stone_id = reg.block_id("stone").unwrap();
    let dirt_id = reg.block_id("dirt").unwrap();
    for x in 0..8 {
        for z in 0..8 {
            chunk.set(x, 4, z, stone_id);
        }
    }
    chunk.set(3, 5, 3, stone_id);
    chunk.set(4, 5, 3, stone_id);
    chunk.set(5, 5, 3, dirt_id);
    let dpos = DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(0, 0, 0));
    srv.insert_chunk_for_test(dpos.clone(), chunk);
    srv.tick(0.05);

    // 1. Mining stone with bare hand (slot 8 empty): takes ~150 ticks and yields ZERO drop.
    client_tx.send(ClientPacket::Command(SimCommand::SelectHotbar { slot: 8 }));
    client_tx.send(ClientPacket::Command(SimCommand::StartMining {
        x: 3,
        y: 5,
        z: 3,
        on_ground: true,
        eyes_underwater: false,
    }));
    for _ in 0..25 {
        srv.tick(0.05);
    }
    assert_eq!(
        srv.get_chunk(&dpos).unwrap().get(3, 5, 3),
        stone_id,
        "stone should NOT break in 25 ticks by bare hand"
    );
    let mid_mining = srv.snapshot().mining.expect("mining should be active");
    assert!(mid_mining.progress > 0.1 && mid_mining.progress < 0.3);

    for _ in 0..140 {
        srv.tick(0.05);
        if srv.get_chunk(&dpos).unwrap().get(3, 5, 3) == 0 {
            break;
        }
    }
    assert_eq!(srv.get_chunk(&dpos).unwrap().get(3, 5, 3), 0);
    let drops = srv.snapshot().dropped_items;
    assert!(
        drops.is_empty(),
        "mining stone without a pickaxe must NOT drop cobblestone; got: {:?}",
        drops
    );

    // 2. Equip wood_pickaxe: stone breaks in ~23 ticks, drops cobblestone, wears 1 durability, and triggers 5-tick cooldown.
    assert!(srv.execute_command_direct("/give wood_pickaxe 1").ok);
    let pick_slot = srv
        .snapshot()
        .hotbar
        .iter()
        .position(|h| h.item_key.as_deref() == Some("wood_pickaxe"))
        .expect("wood_pickaxe in hotbar");
    client_tx.send(ClientPacket::Command(SimCommand::SelectHotbar {
        slot: pick_slot,
    }));
    client_tx.send(ClientPacket::Command(SimCommand::StartMining {
        x: 4,
        y: 5,
        z: 3,
        on_ground: true,
        eyes_underwater: false,
    }));
    let mut ticks_taken = 0u32;
    for _ in 0..40 {
        srv.tick(0.05);
        ticks_taken += 1;
        if srv.get_chunk(&dpos).unwrap().get(4, 5, 3) == 0 {
            break;
        }
    }
    assert_eq!(srv.get_chunk(&dpos).unwrap().get(4, 5, 3), 0);
    assert!(
        (20..=30).contains(&ticks_taken),
        "wood_pickaxe stone break expected ~23 ticks (+cooldown), took {ticks_taken}"
    );
    let after_pick = srv.snapshot();
    assert!(
        after_pick
            .dropped_items
            .iter()
            .any(|d| d.item_key == "cobblestone"),
        "wood_pickaxe should drop cobblestone from stone"
    );
    let pick_snap = &after_pick.hotbar[pick_slot];
    assert_eq!(pick_snap.durability, Some(58));
    assert_eq!(pick_snap.max_durability, Some(59));

    // 3. Airborne + underwater penalty slows dirt mining dramatically (0.2 * 0.2 = 0.04x).
    client_tx.send(ClientPacket::Command(SimCommand::StartMining {
        x: 5,
        y: 5,
        z: 3,
        on_ground: false,
        eyes_underwater: true,
    }));
    for _ in 0..5 {
        srv.tick(0.05);
    }
    // Still inside 5-tick cooldown immediately after breaking (4,5,3), so progress stays 0 during cooldown.
    assert!(srv.snapshot().mining.is_none());
    for _ in 0..10 {
        srv.tick(0.05);
    }
    let slow_prog = srv.snapshot().mining.map(|m| m.progress).unwrap_or(0.0);
    assert!(
        slow_prog > 0.0 && slow_prog < 0.1,
        "airborne+underwater mining should progress slowly, got {slow_prog}"
    );
}

#[test]
fn dropped_item_toss_merge_replace_and_death_drop_gamerule() {
    let dir = temp_dir("dropped_items_roundtrip");
    let reg = load_registry();

    // 1. Q tosses 1 item with 40-tick pickup delay, nearby toss merges, and save persists dropped items + keepInventory.
    {
        let (client_tx, server_tx) = LocalTransport::pair();
        let mut srv = IntegratedServer::new_with_storage(
            42,
            Arc::clone(&reg),
            dir.clone(),
            Box::new(server_tx),
        );
        let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
        let stone_id = reg.block_id("stone").unwrap();
        let water_id = reg.block_id("water").unwrap();
        for x in 0..16 {
            for z in 0..16 {
                chunk.set(x, 4, z, stone_id);
            }
        }
        chunk.set(6, 5, 6, water_id);
        chunk.set(7, 5, 6, stone_id);
        let dpos = DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(0, 0, 0));
        srv.insert_chunk_for_test(dpos.clone(), chunk);
        client_tx.send(ClientPacket::Command(SimCommand::SetPlayerPos {
            x: 2.5,
            y: 5.0,
            z: 2.5,
        }));
        srv.tick(0.05);

        // Replaceable check: placing planks into water succeeds; placing into existing stone is rejected.
        let planks_before = srv
            .snapshot()
            .inventory
            .iter()
            .find(|s| s.item_key == "planks")
            .unwrap()
            .count;
        client_tx.send(ClientPacket::Command(SimCommand::PlaceBlock {
            x: 6,
            y: 5,
            z: 6,
            item_key: "planks".to_string(),
        }));
        client_tx.send(ClientPacket::Command(SimCommand::PlaceBlock {
            x: 7,
            y: 5,
            z: 6,
            item_key: "planks".to_string(),
        }));
        srv.tick(0.05);
        assert_eq!(
            srv.get_chunk(&dpos).unwrap().get(6, 5, 6),
            reg.block_id("planks").unwrap()
        );
        assert_eq!(srv.get_chunk(&dpos).unwrap().get(7, 5, 6), stone_id);
        let planks_after = srv
            .snapshot()
            .inventory
            .iter()
            .find(|s| s.item_key == "planks")
            .unwrap()
            .count;
        assert_eq!(planks_after, planks_before - 1);

        // Toss two single cobblestone items in the same direction -> merge into 1 stack of count 2.
        let cobble_slot = srv
            .snapshot()
            .hotbar
            .iter()
            .position(|h| h.item_key.as_deref() == Some("cobblestone"))
            .expect("cobblestone in hotbar");
        client_tx.send(ClientPacket::Command(SimCommand::DropItem {
            slot: cobble_slot,
            whole_stack: false,
            dir: Some([1.0, 0.1, 0.0]),
        }));
        client_tx.send(ClientPacket::Command(SimCommand::DropItem {
            slot: cobble_slot,
            whole_stack: false,
            dir: Some([1.0, 0.1, 0.0]),
        }));
        for _ in 0..15 {
            srv.tick(0.05);
        }
        let merged_snap = srv.snapshot();
        let cobble_drops: Vec<_> = merged_snap
            .dropped_items
            .iter()
            .filter(|d| d.item_key == "cobblestone")
            .collect();
        assert_eq!(
            cobble_drops.len(),
            1,
            "nearby tossed cobblestone drops should merge: {cobble_drops:?}"
        );
        assert_eq!(cobble_drops[0].count, 2);

        // Toggle gamerule and save.
        assert!(!merged_snap.keep_inventory);
        assert!(
            srv.execute_command_direct("/gamerule keepInventory true")
                .ok
        );
        assert!(srv.snapshot().keep_inventory);
        assert!(srv.execute_command_direct("/save").ok);
        std::thread::sleep(Duration::from_millis(80));
    }

    // Reload and verify dropped_items and keep_inventory survived persistence.
    {
        let (_client_tx2, server_tx2) = LocalTransport::pair();
        let srv2 = IntegratedServer::new_with_storage(
            42,
            Arc::clone(&reg),
            dir.clone(),
            Box::new(server_tx2),
        );
        let snap2 = srv2.snapshot();
        assert!(snap2.keep_inventory);
        assert!(
            snap2
                .dropped_items
                .iter()
                .any(|d| d.item_key == "cobblestone" && d.count == 2),
            "persisted dropped items should reload from world_meta.json"
        );
    }
    let _ = std::fs::remove_dir_all(&dir);

    // 2. Default keepInventory=false drops inventory onto ground upon death.
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut srv = IntegratedServer::new(42, reg, Box::new(server_tx));
    assert!(!srv.snapshot().keep_inventory);
    srv.player_hp = 1.0;
    for _ in 0..20 {
        srv.tick(0.05);
        if srv.loaded_chunk_count() > 0 {
            break;
        }
    }
    let px = srv.player_pos[0];
    let py = srv.player_pos[1];
    let pz = srv.player_pos[2];
    client_tx.send(ClientPacket::Command(SimCommand::SummonEntity {
        entity_key: "stone_golem".to_string(),
        x: px + 0.4,
        y: py,
        z: pz,
    }));
    let mut died = false;
    for _ in 0..40 {
        srv.tick(0.05);
        let s = srv.snapshot();
        if s.recent_combat_events
            .iter()
            .any(|e| e.kind == "player_respawned")
        {
            died = true;
            assert!(
                s.inventory.is_empty(),
                "default keepInventory=false should empty inventory on death"
            );
            assert!(
                !s.dropped_items.is_empty(),
                "default keepInventory=false should spawn physical death drops"
            );
            break;
        }
    }
    assert!(died, "player should die and drop inventory");
}

#[test]
fn fall_damage_drowning_suffocation_and_legacy_hp_migration() {
    let reg = load_registry();
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut srv = IntegratedServer::new(42, Arc::clone(&reg), Box::new(server_tx));
    assert_eq!(srv.player_max_hp, 20.0);
    assert_eq!(srv.player_hp, 20.0);

    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    let stone_id = reg.block_id("stone").unwrap();
    let water_id = reg.block_id("water").unwrap();
    for x in 0..16 {
        for z in 0..16 {
            chunk.set(x, 2, z, stone_id);
        }
    }
    // Deep water tank at (6, 3..6, 6)
    for y in 3..=6 {
        chunk.set(6, y, 6, water_id);
    }
    // Solid head suffocation block at (10, 4, 10)
    chunk.set(10, 4, 10, stone_id);
    let dpos = DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(0, 0, 0));
    srv.insert_chunk_for_test(dpos, chunk);

    // Helper: simulate falling `blocks` meters smoothly and landing.
    let sim_fall = |client_tx: &voxel_core::LocalClientTransport,
                    srv: &mut IntegratedServer,
                    x: f32,
                    z: f32,
                    drop_h: f32,
                    in_water: bool| {
        let start_y = 3.0 + drop_h;
        assert!(
            srv.execute_command_direct(&format!("/tp {x} {start_y} {z}"))
                .ok
        );
        srv.tick(0.05);
        let steps = (drop_h.ceil() as i32).max(2);
        for s in 1..=steps {
            let y = start_y - drop_h * (s as f32 / steps as f32);
            let landed = s == steps;
            client_tx.send(ClientPacket::Command(SimCommand::SyncPlayerMotion {
                x,
                y,
                z,
                on_ground: landed,
                vel_y: if landed { 0.0 } else { -8.0 },
                in_water: landed && in_water,
                is_sprinting: false,
                is_flying: false,
            }));
            srv.tick(0.05);
        }
    };

    // Disable natural regen while isolating exact fall-damage numbers.
    srv.survival.hunger = 12;

    // 1. 3-block fall -> 0 damage.
    sim_fall(&client_tx, &mut srv, 3.5, 3.5, 3.0, false);
    assert_eq!(srv.player_hp, 20.0, "3-block fall must deal 0 damage");

    // 2. 10-block fall -> 7.0 damage (20 -> 13).
    sim_fall(&client_tx, &mut srv, 3.5, 3.5, 10.0, false);
    assert!(
        (srv.player_hp - 13.0).abs() < 0.01,
        "10-block fall expected HP=13.0, got {}",
        srv.player_hp
    );

    // 3. 15-block fall into water -> 0 damage.
    for _ in 0..12 {
        srv.tick(0.05);
    }
    let hp_before_water = srv.player_hp;
    sim_fall(&client_tx, &mut srv, 6.5, 6.5, 15.0, true);
    assert!(
        (srv.player_hp - hp_before_water).abs() < 0.01,
        "water landing must negate fall damage"
    );

    // 4. 23-block fall -> fatal (triggers respawn back to 20.0 HP).
    assert!(srv.execute_command_direct("/heal").ok);
    for _ in 0..12 {
        srv.tick(0.05);
    }
    sim_fall(&client_tx, &mut srv, 3.5, 3.5, 23.0, false);
    assert!(
        srv.snapshot()
            .recent_combat_events
            .iter()
            .any(|e| e.kind == "player_respawned"),
        "23-block fall should be fatal and respawn player"
    );
    assert_eq!(srv.player_hp, 20.0);

    // 5. Drowning: 300 ticks underwater drains air to 0, then 40 ticks deals 2.0 damage.
    assert!(srv.execute_command_direct("/tp 6.5 3.5 6.5").ok);
    srv.survival.hunger = 12; // disable natural regen while testing drowning
    for _ in 0..300 {
        srv.tick(0.05);
    }
    assert_eq!(srv.survival.air_ticks, 0);
    assert_eq!(srv.player_hp, 20.0);
    for _ in 0..40 {
        srv.tick(0.05);
    }
    assert!(
        (srv.player_hp - 18.0).abs() < 0.01,
        "expected 2.0 drown damage after 340 ticks underwater, got HP={}",
        srv.player_hp
    );
    // Resurfacing refills air rapidly (+4/tick).
    assert!(srv.execute_command_direct("/tp 3.5 3.0 3.5").ok);
    for _ in 0..25 {
        srv.tick(0.05);
    }
    assert_eq!(srv.survival.air_ticks, 100);

    // 6. Legacy 100-HP save migration -> 50.0/100.0 migrates cleanly to 10.0/20.0.
    let legacy_dir = temp_dir("legacy_hp_100");
    {
        let (_ctx, stx) = LocalTransport::pair();
        let srv_legacy = IntegratedServer::new_with_storage(
            42,
            Arc::clone(&reg),
            legacy_dir.clone(),
            Box::new(stx),
        );
        let mut meta = srv_legacy.build_world_meta_for_test();
        meta.player.hp = Some(50.0);
        voxel_schema::WorldMetaSave::write_atomic(&legacy_dir, &meta).unwrap();
    }
    {
        let (_ctx, stx) = LocalTransport::pair();
        let reloaded = IntegratedServer::new_with_storage(
            42,
            Arc::clone(&reg),
            legacy_dir.clone(),
            Box::new(stx),
        );
        assert!(
            (reloaded.player_hp - 10.0).abs() < 0.01,
            "legacy 50/100 HP should migrate to 10/20, got {}",
            reloaded.player_hp
        );
    }
    let _ = std::fs::remove_dir_all(&legacy_dir);
}

#[test]
fn hunger_exhaustion_eating_regen_and_starvation() {
    let reg = load_registry();
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut srv = IntegratedServer::new(42, reg, Box::new(server_tx));

    // 1. Sprinting exhaustion drains saturation then hunger; <= 6 disables sprinting.
    srv.survival.saturation = 1.0;
    srv.survival.hunger = 8;
    srv.survival.add_exhaustion(12.0); // -1 saturation, -2 hunger -> hunger = 6
    assert_eq!(srv.survival.saturation, 0.0);
    assert_eq!(srv.survival.hunger, 6);
    assert!(
        !srv.survival.can_sprint(),
        "hunger <= 6 must disable sprinting"
    );

    // 2. Hold-to-eat apple (32 ticks) restores +4 hunger (6 -> 10) and consumes 1 apple.
    let apple_slot = srv
        .snapshot()
        .hotbar
        .iter()
        .position(|h| h.item_key.as_deref() == Some("apple"))
        .expect("starter inventory should contain apple");
    let apples_before = srv.snapshot().hotbar[apple_slot].count;
    client_tx.send(ClientPacket::Command(SimCommand::StartEating {
        slot: apple_slot,
    }));
    for _ in 0..32 {
        srv.tick(0.05);
    }
    assert_eq!(srv.survival.hunger, 10);
    assert!(srv.survival.saturation > 2.0);
    assert_eq!(srv.snapshot().hotbar[apple_slot].count, apples_before - 1);
    assert!(srv.survival.can_sprint());

    // 3. Fast natural regen at hunger=20 & saturation>0 heals +1 HP every 10 ticks.
    srv.survival.hunger = 20;
    srv.survival.saturation = 5.0;
    srv.player_hp = 16.0;
    for _ in 0..10 {
        srv.tick(0.05);
    }
    assert!((srv.player_hp - 17.0).abs() < 0.01);

    // 4. Starvation at hunger=0 drains HP every 80 ticks but stops at 1.0 HP.
    srv.survival.hunger = 0;
    srv.survival.saturation = 0.0;
    srv.player_hp = 2.0;
    for _ in 0..200 {
        srv.tick(0.05);
    }
    assert!(
        (srv.player_hp - 1.0).abs() < 0.01,
        "starvation must stop at 1.0 HP, got {}",
        srv.player_hp
    );
}

#[test]
fn combat_cooldown_iframes_crits_knockback_and_creative_mode() {
    let reg = load_registry();
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut srv = IntegratedServer::new(42, Arc::clone(&reg), Box::new(server_tx));

    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    let stone_id = reg.block_id("stone").unwrap();
    for x in 0..16 {
        for z in 0..16 {
            chunk.set(x, 4, z, stone_id);
        }
    }
    chunk.set(4, 5, 4, stone_id);
    let dpos = DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(0, 0, 0));
    srv.insert_chunk_for_test(dpos.clone(), chunk);
    assert!(srv.execute_command_direct("/tp 2.5 5.0 2.5").ok);
    assert!(srv.execute_command_direct("/give stone_sword 1").ok);
    srv.tick(0.05);

    let sword_slot = srv
        .snapshot()
        .hotbar
        .iter()
        .position(|h| h.item_key.as_deref() == Some("stone_sword"))
        .expect("stone_sword in hotbar");
    client_tx.send(ClientPacket::Command(SimCommand::SelectHotbar {
        slot: sword_slot,
    }));
    // Charge sword fully (13 ticks).
    for _ in 0..14 {
        srv.tick(0.05);
    }

    // Summon stone_golem (40 HP) and strike with a falling critical hit -> 5.0 * 1.5 = 7.5 damage + knockback.
    client_tx.send(ClientPacket::Command(SimCommand::SummonEntity {
        entity_key: "stone_golem".to_string(),
        x: 5.5,
        y: 5.0,
        z: 2.5,
    }));
    srv.tick(0.05);
    let golem_x_before = srv
        .snapshot()
        .entities
        .iter()
        .find(|e| e.entity_key == "stone_golem")
        .unwrap()
        .x;

    client_tx.send(ClientPacket::Command(SimCommand::SyncPlayerMotion {
        x: 3.5,
        y: 5.6,
        z: 2.5,
        on_ground: false,
        vel_y: -3.2,
        in_water: false,
        is_sprinting: false,
        is_flying: false,
    }));
    client_tx.send(ClientPacket::Command(SimCommand::PlayerAttack {
        origin: [3.5, 6.0, 2.5],
        dir: [1.0, 0.0, 0.0],
        max_dist: 5.0,
    }));
    srv.tick(0.05);
    let after_crit = srv.snapshot();
    assert!(
        after_crit
            .recent_combat_events
            .iter()
            .any(|e| e.kind == "player_crit_entity"),
        "falling full-charge strike must emit player_crit_entity"
    );
    let golem_after_crit = after_crit
        .entities
        .iter()
        .find(|e| e.entity_key == "stone_golem")
        .unwrap();
    assert!(
        (golem_after_crit.hp - 32.5).abs() < 0.05,
        "crit stone_sword expected 40 - 7.5 = 32.5 HP, got {}",
        golem_after_crit.hp
    );
    assert!(
        golem_after_crit.x > golem_x_before + 0.1,
        "melee hit must knock mob backward (+X)"
    );

    // Immediate spam swing inside 10-tick i-frame window deals 0 extra damage.
    client_tx.send(ClientPacket::Command(SimCommand::PlayerAttack {
        origin: [
            golem_after_crit.x - 1.5,
            golem_after_crit.y + 0.8,
            golem_after_crit.z,
        ],
        dir: [1.0, 0.0, 0.0],
        max_dist: 5.0,
    }));
    srv.tick(0.05);
    let golem_after_iframe = srv
        .snapshot()
        .entities
        .iter()
        .find(|e| e.entity_key == "stone_golem")
        .unwrap()
        .hp;
    assert!(
        (golem_after_iframe - golem_after_crit.hp).abs() < 0.01,
        "entity hurt i-frame must block immediate lower-damage follow-up"
    );

    // Player hurt i-frame test: higher hit applies delta only; lower hit blocked.
    assert!(srv.execute_command_direct("/kill_mobs").ok);
    srv.survival.hurt_invuln_ticks = 0;
    srv.survival.last_hurt_damage = 0.0;
    srv.player_hp = 20.0;
    let d1 = srv.survival.apply_damage(&mut srv.player_hp, 4.0, false);
    let d2 = srv.survival.apply_damage(&mut srv.player_hp, 3.0, false);
    let d3 = srv.survival.apply_damage(&mut srv.player_hp, 7.0, false);
    assert_eq!(d1, 4.0);
    assert_eq!(d2, 0.0);
    assert_eq!(d3, 3.0);
    assert_eq!(srv.player_hp, 13.0);

    // Creative mode: damage immune, instant break with zero drop, infinite block placement.
    assert!(srv.execute_command_direct("/gamemode creative").ok);
    assert_eq!(srv.snapshot().game_mode, "creative");
    assert_eq!(
        srv.survival.apply_damage(&mut srv.player_hp, 10.0, false),
        0.0
    );
    client_tx.send(ClientPacket::Command(SimCommand::StartMining {
        x: 4,
        y: 5,
        z: 4,
        on_ground: true,
        eyes_underwater: false,
    }));
    srv.tick(0.05);
    assert_eq!(srv.get_chunk(&dpos).unwrap().get(4, 5, 4), 0);
    let drops = srv.snapshot().dropped_items;
    assert!(
        drops.is_empty(),
        "creative break must not spawn dropped items; got: {:?}",
        drops
    );
    let planks_before = srv
        .snapshot()
        .inventory
        .iter()
        .find(|s| s.item_key == "planks")
        .unwrap()
        .count;
    client_tx.send(ClientPacket::Command(SimCommand::PlaceBlock {
        x: 4,
        y: 5,
        z: 4,
        item_key: "planks".to_string(),
    }));
    srv.tick(0.05);
    assert_eq!(
        srv.get_chunk(&dpos).unwrap().get(4, 5, 4),
        reg.block_id("planks").unwrap()
    );
    let planks_after = srv
        .snapshot()
        .inventory
        .iter()
        .find(|s| s.item_key == "planks")
        .unwrap()
        .count;
    assert_eq!(
        planks_after, planks_before,
        "creative placement must not consume stack"
    );

    assert!(srv.execute_command_direct("/gamemode survival").ok);
    assert_eq!(srv.snapshot().game_mode, "survival");
}

#[test]
fn day_night_torch_water_flow_falling_sand_and_random_ticks() {
    use voxel_core::WorldVoxelPos;

    let reg = load_registry();
    let dir = temp_dir("phase3_world_sim");
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut srv =
        IntegratedServer::new_with_storage(42, Arc::clone(&reg), dir.clone(), Box::new(server_tx));

    let stone = reg.block_id("stone").unwrap();
    let grass = reg.block_id("grass").unwrap();
    let dirt = reg.block_id("dirt").unwrap();
    let leaves = reg.block_id("oak_leaves").unwrap();
    let sand = reg.block_id("sand").unwrap();
    let water = reg.block_id("water").unwrap();
    let torch = reg.block_id("torch").unwrap();

    // Build an isolated test arena across chunk (0, 0, 0) and (1, 0, 0).
    let mut c0 = ChunkData::new(ChunkPos::new(0, 0, 0));
    let mut c1 = ChunkData::new(ChunkPos::new(1, 0, 0));
    for z in 0..16 {
        for x in 0..16 {
            c0.set(x, 1, z, stone);
            c1.set(x, 1, z, stone);
        }
    }
    // Roofed chamber at x=1..5, z=1..5, y=6 (walls + roof) for torch light test
    for z in 1..=5 {
        for x in 1..=5 {
            c0.set(x, 6, z, stone);
            for y in 2..=5 {
                if x == 1 || x == 5 || z == 1 || z == 5 {
                    c0.set(x, y, z, stone);
                }
            }
        }
    }
    // Flat stone channel at y=10 for water flow test (x=2..15 in c0, x=0..6 in c1, z=10)
    for x in 1..16 {
        c0.set(x, 9, 10, stone);
        c0.set(x, 10, 9, stone);
        c0.set(x, 10, 11, stone);
    }
    for x in 0..8 {
        c1.set(x, 9, 10, stone);
        c1.set(x, 10, 9, stone);
        c1.set(x, 10, 11, stone);
    }
    c0.set(1, 10, 10, stone); // back wall behind source at (2, 10, 10)

    // Sand column at (12, 5, 3) resting on stone support at (12, 4, 3), floor at y=1
    c0.set(12, 4, 3, stone);
    c0.set(12, 5, 3, sand);

    // Random tick patches: exposed grass + dirt, covered grass, unsupported leaves
    c0.set(10, 2, 13, grass);
    c0.set(11, 2, 13, dirt);
    c0.set(13, 2, 13, grass);
    c0.set(13, 3, 13, stone); // opaque cover causes grass decay
    c0.set(14, 5, 14, leaves); // no oak_log within 4 blocks -> decays

    let d0 = DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(0, 0, 0));
    let d1 = DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(1, 0, 0));
    srv.insert_chunk_for_test(d0.clone(), c0);
    srv.insert_chunk_for_test(d1, c1);
    // Pre-insert adjacent +Z chunks so (14, 5, 14) leaf decay never waits on async GenPool.
    srv.insert_chunk_for_test(
        DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(0, 0, 1)),
        ChunkData::new(ChunkPos::new(0, 0, 1)),
    );
    srv.insert_chunk_for_test(
        DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(1, 0, 1)),
        ChunkData::new(ChunkPos::new(1, 0, 1)),
    );
    for cy in 1..=3 {
        srv.insert_chunk_for_test(
            DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(0, cy, 0)),
            ChunkData::new(ChunkPos::new(0, cy, 0)),
        );
        srv.insert_chunk_for_test(
            DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(1, cy, 0)),
            ChunkData::new(ChunkPos::new(1, cy, 0)),
        );
    }
    srv.player_pos = [8.5, 12.0, 8.5];
    srv.tick(0.05);
    while client_tx.try_recv().is_some() {}

    // 1. Day-night cycle & /time set|query
    assert!(srv.execute_command_direct("/time set night").ok);
    srv.tick(0.05);
    let snap_night = srv.snapshot();
    assert!(
        snap_night.daylight_factor < 0.25,
        "night daylight_factor should be < 0.25, got {}",
        snap_night.daylight_factor
    );
    let q_res = srv.execute_command_direct("/time query");
    assert!(q_res.ok && q_res.message.contains("24000"));

    // 2. Craft torch (1 coal + 1 stick -> 4 torch) and illuminate dark room at night
    assert!(srv.execute_command_direct("/give coal 1").ok);
    assert!(srv.execute_command_direct("/give stick 1").ok);
    client_tx.send(ClientPacket::Command(SimCommand::Craft {
        recipe_key: "craft_torch".to_string(),
    }));
    srv.tick(0.05);
    assert_eq!(
        srv.snapshot()
            .inventory
            .iter()
            .find(|s| s.item_key == "torch")
            .map(|s| s.count),
        Some(4)
    );
    assert_eq!(
        srv.effective_light_at(WorldVoxelPos::new(3, 2, 3)),
        0,
        "enclosed room must be pitch dark before placing torch"
    );
    while client_tx.try_recv().is_some() {}
    client_tx.send(ClientPacket::Command(SimCommand::PlaceBlock {
        x: 3,
        y: 2,
        z: 3,
        item_key: "torch".to_string(),
    }));
    srv.tick(0.05);
    assert_eq!(srv.read_block_at(WorldVoxelPos::new(3, 2, 3)), torch);
    assert_eq!(srv.effective_light_at(WorldVoxelPos::new(3, 2, 3)), 14);
    assert_eq!(srv.effective_light_at(WorldVoxelPos::new(4, 2, 3)), 13);
    let mut got_light_pkt = false;
    while let Some(pkt) = client_tx.try_recv() {
        if matches!(pkt, ServerPacket::ChunkLightUpdated { .. }) {
            got_light_pkt = true;
        }
    }
    assert!(got_light_pkt, "placing torch must emit ChunkLightUpdated");

    // Persist night time via /save and wait deterministically for atomic world_meta.json flush
    assert!(srv.execute_command_direct("/save").ok);
    let meta_path = dir.join(WORLD_META_FILE);
    let deadline = std::time::Instant::now() + Duration::from_secs(5);
    while !meta_path.is_file() && std::time::Instant::now() < deadline {
        std::thread::sleep(Duration::from_millis(5));
    }
    assert!(
        meta_path.is_file(),
        "timed out waiting for world_meta.json flush at {:?}",
        meta_path
    );
    srv.tick(0.05);
    {
        let (_c2, s2) = LocalTransport::pair();
        let srv2 =
            IntegratedServer::new_with_storage(42, Arc::clone(&reg), dir.clone(), Box::new(s2));
        assert!(
            srv2.day_time_ticks >= 13_000 && srv2.day_time_ticks < 14_000,
            "reloaded server must preserve day_time_ticks, got {}",
            srv2.day_time_ticks
        );
    }

    assert!(srv.execute_command_direct("/time set day").ok);
    srv.tick(0.05);
    assert!((srv.snapshot().daylight_factor - 1.0).abs() < 1e-4);

    // 3. Flowing water spreads exactly 7 blocks horizontally in channel and stops before 8th
    assert!(srv.execute_command_direct("/setblock 2 10 10 water").ok);
    for _ in 0..45 {
        srv.tick(0.05);
    }
    for dx in 0..=7 {
        assert_eq!(
            srv.read_block_at(WorldVoxelPos::new(2 + dx, 10, 10)),
            water,
            "water should flow to dx={dx}"
        );
    }
    assert_eq!(
        srv.read_block_at(WorldVoxelPos::new(10, 10, 10)),
        0,
        "water must stop after 7 blocks (dx=8 stays air)"
    );
    // Drop an item in the flowing channel and confirm water current pushes it downstream (+X)
    let drop_id = srv
        .dropped_items
        .spawn_with_velocity(
            DimensionId::overworld(),
            [4.5, 10.2, 10.5],
            [0.0, 0.0, 0.0],
            voxel_schema::ItemStack::new(voxel_schema::ResourceId::parse("dirt").unwrap(), 1),
            100,
        )
        .unwrap();
    for _ in 0..20 {
        srv.tick(0.05);
    }
    let pushed_x = srv
        .dropped_items
        .items
        .iter()
        .find(|i| i.id == drop_id)
        .unwrap()
        .pos[0];
    assert!(
        pushed_x > 4.9,
        "flowing water current should push dropped item downstream (+X), got x={pushed_x}"
    );

    // 4. Falling sand: breaking support turns sand into FallingBlockEntity and solidifies on floor
    client_tx.send(ClientPacket::Command(SimCommand::BreakBlock {
        x: 12,
        y: 4,
        z: 3,
    }));
    srv.tick(0.05);
    assert_eq!(srv.read_block_at(WorldVoxelPos::new(12, 5, 3)), 0);
    assert!(
        !srv.snapshot().falling_blocks.is_empty(),
        "unsupported sand must become a FallingBlockEntity"
    );
    for _ in 0..30 {
        srv.tick(0.05);
    }
    assert!(srv.snapshot().falling_blocks.is_empty());
    assert_eq!(
        srv.read_block_at(WorldVoxelPos::new(12, 2, 3)),
        sand,
        "falling sand must solidify at (12, 2, 3) atop stone floor"
    );

    // Sand falling onto a non-replaceable torch drops as a DroppedItem instead of overwriting torch
    assert!(srv.execute_command_direct("/setblock 10 2 3 torch").ok);
    let drops_before_torch_sand = srv.dropped_items.items.len();
    assert!(srv.execute_command_direct("/setblock 10 5 3 sand").ok);
    for _ in 0..30 {
        srv.tick(0.05);
    }
    assert_eq!(srv.read_block_at(WorldVoxelPos::new(10, 2, 3)), torch);
    assert!(
        srv.dropped_items.items.len() > drops_before_torch_sand,
        "sand landing on torch must drop as an item entity"
    );

    // 5. Random ticks: sunlit grass spreads to dirt, covered grass decays, unsupported leaves decay
    for _ in 0..24 {
        srv.run_random_ticks_for_test(2048);
    }
    assert_eq!(
        srv.read_block_at(WorldVoxelPos::new(11, 2, 13)),
        grass,
        "sunlit grass must spread to adjacent exposed dirt"
    );
    assert_eq!(
        srv.read_block_at(WorldVoxelPos::new(13, 2, 13)),
        dirt,
        "grass under solid stone cover must decay to dirt"
    );
    assert_eq!(
        srv.read_block_at(WorldVoxelPos::new(14, 5, 14)),
        0,
        "unsupported oak_leaves (>4 blocks from oak_log) must decay"
    );

    // 6. Oriented block placement stores facing metadata in ChunkData.state_meta
    assert!(srv.execute_command_direct("/give oak_log 2").ok);
    client_tx.send(ClientPacket::Command(SimCommand::PlaceBlockOriented {
        x: 7,
        y: 2,
        z: 7,
        item_key: "oak_log".to_string(),
        face_normal: [1, 0, 0],
    }));
    srv.tick(0.05);
    assert_eq!(srv.state_meta_at(WorldVoxelPos::new(7, 2, 7)), Some(2));

    let _ = std::fs::remove_dir_all(&dir);
}

#[test]
fn chopping_tree_trunk_decays_disconnected_leaves_quickly_and_respects_connectivity() {
    use voxel_core::{WorldVoxelPos, LEAF_PERSISTENT_BIT};

    let reg = load_registry();
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut srv = IntegratedServer::new(42, Arc::clone(&reg), Box::new(server_tx));

    let grass = reg.block_id("grass").unwrap();
    let log = reg.block_id("oak_log").unwrap();
    let leaves = reg.block_id("oak_leaves").unwrap();

    // Load a 3x3 chunk block around (0,0,0) so no neighbor chunk is unloaded.
    for cx in -1..=1 {
        for cy in -1..=1 {
            for cz in -1..=1 {
                let mut c = ChunkData::new(ChunkPos::new(cx, cy, cz));
                if cx == 0 && cy == 0 && cz == 0 {
                    for z in 0..16 {
                        for x in 0..16 {
                            c.set(x, 1, z, grass);
                        }
                    }
                    // Build a full oak tree centered at (6, 2..=5, 6) with 5x5x2 + 3x3 canopy.
                    for dy in 4..=6usize {
                        let r: i32 = if dy == 6 { 1 } else { 2 };
                        for dx in -r..=r {
                            for dz in -r..=r {
                                if dx.abs() == 2 && dz.abs() == 2 {
                                    continue;
                                }
                                c.set((6 + dx) as usize, dy, (6 + dz) as usize, leaves);
                            }
                        }
                    }
                    for dy in 2..=5usize {
                        c.set(6, dy, 6, log);
                    }
                    // Place an unrelated oak_log cabin pillar just 2 blocks away across an air gap
                    // (x=10, z=6 — only 2 blocks from edge leaf x=8, so air-jumping would falsely support it).
                    for dy in 2..=5usize {
                        c.set(10, dy, 6, log);
                    }
                    // Place a persistent (player-placed) decorative leaf hedge at (2, 2, 2).
                    c.set(2, 2, 2, leaves);
                    let pidx = ChunkData::voxel_index(2, 2, 2) as u16;
                    c.set_state_meta(pidx, LEAF_PERSISTENT_BIT);
                }
                srv.insert_chunk_for_test(
                    DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(cx, cy, cz)),
                    c,
                );
            }
        }
    }
    srv.player_pos = [6.5, 2.0, 4.5];
    srv.tick(0.05);

    let mut canopy_positions = Vec::new();
    for dy in 4..=6i32 {
        let r: i32 = if dy == 6 { 1 } else { 2 };
        for dx in -r..=r {
            for dz in -r..=r {
                if dx.abs() == 2 && dz.abs() == 2 {
                    continue;
                }
                if dx == 0 && dz == 0 && dy <= 5 {
                    continue; // trunk positions
                }
                canopy_positions.push(WorldVoxelPos::new(6 + dx, dy, 6 + dz));
            }
        }
    }
    assert!(canopy_positions.len() > 35);

    // 1. Chop bottom 3 logs (y=2, 3, 4); top log at y=5 still supports the entire canopy.
    for y in 2..=4 {
        client_tx.send(ClientPacket::Command(SimCommand::BreakBlock {
            x: 6,
            y,
            z: 6,
        }));
    }
    for _ in 0..80 {
        srv.tick(0.05);
    }
    let remaining_while_supported = canopy_positions
        .iter()
        .filter(|&&p| srv.read_block_at(p) == leaves)
        .count();
    assert_eq!(
        remaining_while_supported,
        canopy_positions.len(),
        "canopy must stay intact while final trunk log at y=5 still connects to leaves"
    );

    // 2. Chop final supporting log at y=5 -> entire canopy must decay cleanly within ~6 seconds
    // despite the nearby oak_log cabin wall across the 2-block air gap.
    client_tx.send(ClientPacket::Command(SimCommand::BreakBlock {
        x: 6,
        y: 5,
        z: 6,
    }));
    for _ in 0..130 {
        srv.tick(0.05);
    }
    let remaining_after_chop = canopy_positions
        .iter()
        .filter(|&&p| srv.read_block_at(p) == leaves)
        .count();
    assert_eq!(
        remaining_after_chop, 0,
        "all disconnected tree leaves must decay promptly after chopping last trunk log, {remaining_after_chop} remained"
    );

    // 3. Player-placed persistent leaf hedge must never decay.
    assert_eq!(
        srv.read_block_at(WorldVoxelPos::new(2, 2, 2)),
        leaves,
        "persistent player-placed leaf block must never decay"
    );
}

#[test]
fn weather_commands_cycle_skylight_and_save_roundtrip() {
    let reg = load_registry();
    let dir = temp_dir("weather_sim_test");
    let (_client_tx, server_tx) = LocalTransport::pair();
    let mut srv =
        IntegratedServer::new_with_storage(42, Arc::clone(&reg), dir.clone(), Box::new(server_tx));

    assert!(srv.execute_command_direct("/time set noon").ok);
    srv.tick(0.05);
    let clear_daylight = srv.snapshot().daylight_factor;
    assert_eq!(srv.snapshot().weather, "clear");
    assert!(clear_daylight > 0.9);

    // Switch to rain -> rain_strength ramps up and attenuates daylight.
    assert!(srv.execute_command_direct("/weather rain 15").ok);
    for _ in 0..90 {
        srv.tick(0.05);
    }
    let rain_snap = srv.snapshot();
    assert_eq!(rain_snap.weather, "rain");
    assert!(rain_snap.rain_strength > 0.95);
    assert!(
        rain_snap.daylight_factor < clear_daylight * 0.85,
        "rain must darken skylight: clear={clear_daylight} rain={}",
        rain_snap.daylight_factor
    );

    // Switch to thunder -> thunder_strength ramps up and eventually triggers lightning flash.
    assert!(srv.execute_command_direct("/weather thunder 30").ok);
    let mut saw_lightning = false;
    for _ in 0..160 {
        srv.tick(0.05);
        if srv.snapshot().lightning_flash > 0.5 {
            saw_lightning = true;
            break;
        }
    }
    assert!(
        saw_lightning,
        "thunderstorm must trigger at least one lightning flash"
    );
    assert!(
        srv.execute_command_direct("/gamerule doWeatherCycle false")
            .ok
    );
    assert!(!srv.snapshot().do_weather_cycle);

    // Persist weather state via /save and verify reload restores thunder + doWeatherCycle=false.
    assert!(srv.execute_command_direct("/save").ok);
    let meta_path = dir.join(WORLD_META_FILE);
    let deadline = std::time::Instant::now() + Duration::from_secs(5);
    while !meta_path.is_file() && std::time::Instant::now() < deadline {
        std::thread::sleep(Duration::from_millis(5));
    }
    assert!(meta_path.is_file());
    let (_c2, s2) = LocalTransport::pair();
    let srv2 = IntegratedServer::new_with_storage(42, Arc::clone(&reg), dir.clone(), Box::new(s2));
    assert_eq!(srv2.snapshot().weather, "thunder");
    assert!(!srv2.snapshot().do_weather_cycle);
    assert!(srv2.snapshot().rain_strength > 0.9);

    let _ = std::fs::remove_dir_all(&dir);
}
