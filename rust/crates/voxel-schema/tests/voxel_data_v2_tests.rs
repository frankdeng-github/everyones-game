use std::collections::{HashMap, HashSet};
use std::fs;
use std::path::PathBuf;

use serde_json::json;
use voxel_schema::tags::resolve_kind;
use voxel_schema::{
    BeaconSaveState, ChunkBinaryCodec, ChunkPayloadV2, CompanionSaveState, DataComponentMap,
    DataComponentValue, DataError, DataFixer, EntitySaveState, GameDataRegistry, ItemStack,
    PlayerSaveState, RegionCoord, RegionStore, ResourceId, StorageError, TagKind, WorldMetaSave,
    CHUNK_VOLUME, CURRENT_SAVE_SCHEMA_VERSION,
};

fn repo_data_dir() -> PathBuf {
    PathBuf::from(env!("CARGO_MANIFEST_DIR"))
        .join("../../..")
        .join("data")
}

fn temp_test_dir(name: &str) -> PathBuf {
    let dir = std::env::temp_dir().join(format!(
        "everyones_game_vdata_{}_{}_{}",
        name,
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos()
    ));
    let _ = fs::remove_dir_all(&dir);
    fs::create_dir_all(&dir).expect("create temp dir");
    dir
}

#[test]
fn resource_id_parse_validate_and_serde() {
    let short = ResourceId::parse("oak_log").unwrap();
    assert_eq!(short.as_str(), "everyones_game:oak_log");
    assert_eq!(short.namespace(), "everyones_game");
    assert_eq!(short.path(), "oak_log");
    assert_eq!(short.short_key(), "oak_log");

    let custom = ResourceId::parse("my_pack:blocks/copper_ore").unwrap();
    assert_eq!(custom.namespace(), "my_pack");
    assert_eq!(custom.path(), "blocks/copper_ore");
    assert_eq!(custom.short_key(), "my_pack:blocks/copper_ore");

    let tag = ResourceId::parse_tag("#everyones_game:logs").unwrap();
    assert_eq!(tag.as_str(), "everyones_game:logs");

    let json = serde_json::to_string(&short).unwrap();
    assert_eq!(json, "\"everyones_game:oak_log\"");
    let de: ResourceId = serde_json::from_str("\"oak_log\"").unwrap();
    assert_eq!(de, short);

    assert!(ResourceId::parse("").is_err());
    assert!(ResourceId::parse("InvalidUpper").is_err());
    assert!(ResourceId::parse("ns:../escape").is_err());
    assert!(ResourceId::parse("a:b:c").is_err());
}

#[test]
fn components_and_item_stack_equality() {
    let log_id = ResourceId::parse("oak_log").unwrap();
    let comp_key = ResourceId::parse("everyones_game:custom_name").unwrap();

    let s1 = ItemStack::new(log_id.clone(), 4);
    let s2 = ItemStack::new(log_id.clone(), 8);
    assert!(s1.can_stack_with(&s2));

    let json_plain = serde_json::to_string(&s1).unwrap();
    assert!(!json_plain.contains("components"));

    let s3 = s1.clone().with_component(
        comp_key.clone(),
        DataComponentValue::Text("Ancient Log".to_string()),
    );
    assert!(!s1.can_stack_with(&s3));
    let mut s4 = ItemStack::new(log_id, 1);
    s4.components.insert(
        comp_key,
        DataComponentValue::Text("Ancient Log".to_string()),
    );
    assert!(s3.can_stack_with(&s4));
    assert_eq!(DataComponentMap::new().len(), 0);
}

#[test]
fn tags_resolve_nested_and_reject_cycles() {
    let reg = GameDataRegistry::load_from_dir(&repo_data_dir()).unwrap();
    let fuel_tag = ResourceId::parse("everyones_game:fuel").unwrap();
    let coal = ResourceId::parse("coal").unwrap();
    let oak_log = ResourceId::parse("oak_log").unwrap();

    assert!(reg.tags.contains(TagKind::Item, &fuel_tag, &coal));
    assert!(reg.tags.contains(TagKind::Item, &fuel_tag, &oak_log));

    let mut cyclic = HashMap::new();
    let a = ResourceId::parse("test:a").unwrap();
    let b = ResourceId::parse("test:b").unwrap();
    cyclic.insert(a.clone(), vec!["#test:b".to_string()]);
    cyclic.insert(b.clone(), vec!["#test:a".to_string()]);

    let err = resolve_kind(TagKind::Item, &cyclic, &HashSet::new()).unwrap_err();
    assert!(matches!(err, DataError::CyclicTag { .. }));
}

#[test]
fn datapack_overlay_merges_and_preserves_block_ids() {
    let root = temp_test_dir("datapack");
    let pack = root.join("pack1");
    fs::create_dir_all(pack.join("tags")).unwrap();

    fs::write(
        pack.join("pack.json"),
        serde_json::to_string_pretty(&json!({
            "id": "modpack:extra",
            "name": "Extra Pack",
            "format_version": 1
        }))
        .unwrap(),
    )
    .unwrap();

    fs::write(
        pack.join("blocks.json"),
        serde_json::to_string_pretty(&json!([
            {
                "id": 999,
                "key": "dirt",
                "name": "Rich Dirt",
                "solid": true,
                "transparent": false,
                "hardness": 0.4,
                "light_emission": 0,
                "textures": { "top": "dirt", "side": "dirt", "bottom": "dirt" },
                "drop_item": "dirt"
            },
            {
                "id": 999,
                "key": "modpack:moss_stone",
                "name": "Moss Stone",
                "solid": true,
                "transparent": false,
                "hardness": 1.6,
                "light_emission": 0,
                "textures": { "top": "stone", "side": "stone", "bottom": "stone" },
                "drop_item": "cobblestone"
            }
        ]))
        .unwrap(),
    )
    .unwrap();

    fs::write(
        pack.join("recipes.json"),
        serde_json::to_string_pretty(&json!([
            {
                "key": "modpack:craft_planks_from_tag",
                "name": "Planks from Any Log",
                "inputs": [{ "item": "#everyones_game:logs", "count": 1 }],
                "output": { "item": "planks", "count": 4 }
            }
        ]))
        .unwrap(),
    )
    .unwrap();

    let reg = GameDataRegistry::load_with_packs(&repo_data_dir(), &[pack]).unwrap();
    assert_eq!(reg.block_id("dirt"), Some(2));
    assert_eq!(reg.block(2).unwrap().name, "Rich Dirt");
    assert_eq!(reg.block_id("modpack:moss_stone"), Some(13));

    let tag_recipe = reg.recipe_by_id("modpack:craft_planks_from_tag").unwrap();
    assert!(reg.ingredient_matches(&tag_recipe.inputs[0], "oak_log"));
    assert!(reg.ingredient_matches(&tag_recipe.inputs[0], "everyones_game:oak_log"));
    assert!(!reg.ingredient_matches(&tag_recipe.inputs[0], "stone"));

    let _ = fs::remove_dir_all(&root);
}

#[test]
fn region_store_and_chunk_v2_roundtrip_and_crc() {
    let root = temp_test_dir("region");
    let reg = GameDataRegistry::load_from_dir(&repo_data_dir()).unwrap();
    let store = RegionStore::new(&root);
    let dim = ResourceId::parse("everyones_game:overworld").unwrap();

    let (rc1, s1) = RegionCoord::from_chunk(-1, -1, -1);
    assert_eq!(
        rc1,
        RegionCoord {
            rx: -1,
            ry: -1,
            rz: -1
        }
    );
    assert_eq!(s1, 255);

    let mut v1 = vec![0u16; CHUNK_VOLUME];
    v1[0] = reg.block_id("grass").unwrap();
    v1[100] = reg.block_id("camp_beacon").unwrap();

    let mut v2 = vec![reg.block_id("stone").unwrap(); CHUNK_VOLUME];
    v2[4095] = reg.block_id("coal_ore").unwrap();

    let p1 = ChunkPayloadV2::encode_from_ids(&v1, &reg, Some(&[0xAB, 0xCD]), None).unwrap();
    let p2 = ChunkPayloadV2::encode_from_ids(&v2, &reg, None, Some(&[1, 2, 3])).unwrap();

    store
        .write_chunks_batch(&dim, &[(-1, -1, -1, p1), (0, 0, 0, p2)])
        .unwrap();

    let got1 = store.read_chunk(&dim, -1, -1, -1).unwrap().unwrap();
    let dec1 = ChunkPayloadV2::decode_to_ids(&got1, &reg).unwrap();
    assert_eq!(dec1.voxels, v1);
    assert_eq!(dec1.light, Some(vec![0xAB, 0xCD]));
    assert_eq!(dec1.state_meta, None);

    let got2 = store.read_chunk(&dim, 0, 0, 0).unwrap().unwrap();
    let dec2 = ChunkPayloadV2::decode_to_ids(&got2, &reg).unwrap();
    assert_eq!(dec2.voxels, v2);
    assert_eq!(dec2.light, None);
    assert_eq!(dec2.state_meta, Some(vec![1, 2, 3]));

    assert!(store.read_chunk(&dim, 2, 0, 2).unwrap().is_none());

    // Corrupt region payload byte and ensure CRC32 catches it
    let rpath = store.region_path(&dim, 0, 0, 0);
    let mut raw = fs::read(&rpath).unwrap();
    let last = raw.len() - 1;
    raw[last] ^= 0xFF;
    fs::write(&rpath, raw).unwrap();
    let err = store.read_chunk(&dim, 0, 0, 0).unwrap_err();
    assert!(matches!(err, StorageError::CrcMismatch { .. }));

    let _ = fs::remove_dir_all(&root);
}

#[test]
fn world_meta_and_data_fixer_migrations() {
    let root = temp_test_dir("fixer");
    let reg = GameDataRegistry::load_from_dir(&repo_data_dir()).unwrap();
    let dim = ResourceId::parse("everyones_game:overworld").unwrap();

    let meta = WorldMetaSave {
        schema_version: CURRENT_SAVE_SCHEMA_VERSION,
        seed: 42,
        tick_count: 1200,
        default_dimension: dim.clone(),
        map_preset: Some("sunlit_grove".to_string()),
        player: PlayerSaveState {
            dimension: dim.clone(),
            position: [1.5, 22.0, -3.5],
            selected_hotbar: 2,
            inventory: vec![ItemStack::new(ResourceId::parse("planks").unwrap(), 16)],
            hp: Some(17.0),
            hunger: 20,
            saturation: 5.0,
            exhaustion: 0.0,
            air_ticks: 300,
            game_mode: voxel_schema::GameMode::Survival,
        },
        companions: vec![CompanionSaveState {
            id: 1,
            entity_id: ResourceId::parse("pixel_companion").unwrap(),
            dimension: dim.clone(),
            position: [2.0, 22.0, -2.0],
            home_beacon: [0, 21, 0],
            mode: "gather".to_string(),
            carried: None,
        }],
        entities: vec![EntitySaveState {
            id: 10,
            entity_key: "village_elder".to_string(),
            dimension: dim.clone(),
            position: [4.0, 19.0, 2.0],
            hp: 120.0,
            marker_id: Some("elder_1".to_string()),
            home_pos: [4.0, 19.0, 2.0],
        }],
        beacons: vec![BeaconSaveState {
            dimension: dim.clone(),
            pos: [0, 21, 0],
        }],
        camp_stockpile: vec![ItemStack::new(ResourceId::parse("oak_log").unwrap(), 5)],
        dropped_items: vec![],
        keep_inventory: false,
        day_time_ticks: 1000,
        weather: "clear".to_string(),
        weather_remaining_ticks: 0,
        do_weather_cycle: true,
    };
    WorldMetaSave::write_atomic(&root, &meta).unwrap();
    let loaded = DataFixer::load_world_meta(&root).unwrap().unwrap();
    assert_eq!(loaded, meta);

    // Legacy v1 JSON migration
    let v1_json = json!({
        "schema_version": 1,
        "seed": 7,
        "tick_count": 10,
        "player": {
            "position": [0.0, 20.0, 0.0],
            "selected_hotbar": 0,
            "inventory": [{ "item_key": "dirt", "count": 8 }]
        },
        "companions": [{
            "id": 1,
            "position": [1.0, 20.0, 1.0],
            "home_beacon": [0, 20, 0],
            "mode": "idle"
        }]
    });
    let migrated = DataFixer::migrate_world_meta(v1_json).unwrap();
    assert_eq!(migrated.schema_version, CURRENT_SAVE_SCHEMA_VERSION);
    assert_eq!(migrated.map_preset, None);
    assert_eq!(
        migrated.player.inventory[0].item.as_str(),
        "everyones_game:dirt"
    );

    // Future schema rejected
    let future_err = DataFixer::migrate_world_meta(json!({ "schema_version": 99 })).unwrap_err();
    assert!(matches!(
        future_err,
        StorageError::UnsupportedSchemaVersion(99)
    ));

    // Legacy .egmc fallback
    let mut legacy_voxels = vec![0u16; CHUNK_VOLUME];
    legacy_voxels[12] = reg.block_id("cobblestone").unwrap();
    ChunkBinaryCodec::write_atomic(&root.join("chunk_0_0_0.egmc"), &legacy_voxels).unwrap();

    let store = RegionStore::new(&root);
    let fallback = DataFixer::load_chunk_with_legacy_fallback(&store, &dim, 0, 0, 0, &reg)
        .unwrap()
        .unwrap();
    assert_eq!(fallback.voxels, legacy_voxels);

    let _ = fs::remove_dir_all(&root);
}

#[test]
fn m1_backward_compat_and_cross_ref_validation() {
    let reg = GameDataRegistry::load_from_dir(&repo_data_dir()).unwrap();
    assert_eq!(reg.entities.len(), 6);
    assert_eq!(reg.structures.len(), 2);
    assert_eq!(reg.maps.len(), 2);
    let goblin = reg.entity_by_id("forest_goblin").unwrap();
    assert_eq!(goblin.resolved_sprite(), "goblin");
    assert!(reg.active_map_preset().is_some());

    // Minimal legacy entity JSON without M1 fields must still deserialize
    let minimal_entity: voxel_schema::EntityDef = serde_json::from_value(json!({
        "key": "player",
        "name": "Hero",
        "max_hp": 100.0,
        "move_speed": 6.0,
        "width": 0.6,
        "height": 1.8
    }))
    .unwrap();
    assert_eq!(minimal_entity.resolved_sprite(), "hero");
    assert_eq!(
        minimal_entity.visual_type,
        voxel_schema::EntityVisualType::Sprite2d
    );
    assert_eq!(minimal_entity.resolved_model(), "hero");

    // 3D entity JSON with voxel_model / model_3d, model, and art_prompt must roundtrip
    let model_entity: voxel_schema::EntityDef = serde_json::from_value(json!({
        "key": "voxel_knight",
        "name": "Voxel Knight",
        "max_hp": 120.0,
        "move_speed": 5.5,
        "width": 0.6,
        "height": 1.8,
        "visual_type": "voxel_model",
        "sprite": "hero",
        "model": "knight_3d",
        "art_prompt": "blocky voxel knight with silver armor"
    }))
    .unwrap();
    assert_eq!(
        model_entity.visual_type,
        voxel_schema::EntityVisualType::VoxelModel
    );
    assert!(model_entity.visual_type.is_3d());
    assert_eq!(model_entity.resolved_model(), "knight_3d");
    assert_eq!(
        model_entity.art_prompt.as_deref(),
        Some("blocky voxel knight with silver armor")
    );
    let roundtrip: voxel_schema::EntityDef =
        serde_json::from_str(&serde_json::to_string(&model_entity).unwrap()).unwrap();
    assert_eq!(roundtrip.model, model_entity.model);
    assert_eq!(roundtrip.art_prompt, model_entity.art_prompt);
}
