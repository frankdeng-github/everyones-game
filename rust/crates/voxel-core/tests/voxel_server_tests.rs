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
    chunk.set(2, 5, 2, reg.block_id("stone").unwrap());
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

    let snap = srv.snapshot();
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
        client_tx.send(ClientPacket::Command(SimCommand::PlaceBlock {
            x: 3,
            y: 7,
            z: 4,
            item_key: "cobblestone".to_string(),
        }));
        srv.tick(0.05);
        let save_res = srv.execute_command_direct("/save");
        assert!(save_res.ok);
        std::thread::sleep(Duration::from_millis(100));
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
        for _ in 0..20 {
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
    for _ in 0..15 {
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
    }
    assert!(killed, "stone_golem should be killed");
    assert!(saw_loot_event, "stone_golem should emit loot_drop event");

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
    {
        let (client_tx, server_tx) = LocalTransport::pair();
        let mut srv =
            IntegratedServer::new_with_storage(42, reg.clone(), dir.clone(), Box::new(server_tx));
        srv.player_hp = 55.0;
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
        client_tx.send(ClientPacket::Command(SimCommand::RunCommand {
            line: "/save".to_string(),
        }));
        srv.tick(0.05);
    }

    let (_client_tx2, server_tx2) = LocalTransport::pair();
    let srv2 = IntegratedServer::new_with_storage(42, reg, dir.clone(), Box::new(server_tx2));
    let snap = srv2.snapshot();
    assert!(
        (snap.player_hp - 55.0).abs() < 0.01,
        "player_hp should be restored"
    );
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
    for _ in 0..40 {
        srv.tick(0.05);
    }

    let mut loaded_ys = std::collections::HashSet::new();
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
