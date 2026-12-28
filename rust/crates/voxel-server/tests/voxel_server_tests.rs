use std::path::PathBuf;
use std::sync::Arc;
use std::time::Duration;

use voxel_data::{GameDataRegistry, RegionCoord, ResourceId, WORLD_META_FILE};
use voxel_protocol::{ClientPacket, ClientTransport, LocalTransport, ServerPacket, SimCommand};
use voxel_server::IntegratedServer;
use voxel_world::{ChunkData, ChunkPos, DimChunkPos, DimensionId};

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
