use std::fs;
use std::path::PathBuf;
use std::time::{SystemTime, UNIX_EPOCH};

use voxel_schema::{
    export_all_schemas, BlockComponent, BlockDef, BlockTextures, ContainerLayoutDef,
    ContainerSlotDef, ProjectLoader, TriggerEdgeDef, TriggerGraphDef, TriggerNodeDef,
    TriggerNodeKind,
};

fn temp_dir(name: &str) -> PathBuf {
    let nanos = SystemTime::now()
        .duration_since(UNIX_EPOCH)
        .unwrap()
        .as_nanos();
    let dir = std::env::temp_dir().join(format!("eg_m0_{name}_{nanos}"));
    fs::create_dir_all(&dir).unwrap();
    dir
}

#[test]
fn block_component_bidirectional_normalization() {
    let mut legacy = BlockDef {
        id: 1,
        key: "stone".to_string(),
        name: "Stone".to_string(),
        solid: true,
        transparent: false,
        hardness: 1.5,
        light_emission: 0,
        textures: BlockTextures {
            top: "stone.png".to_string(),
            side: "stone.png".to_string(),
            bottom: "stone.png".to_string(),
        },
        drop_item: Some("cobblestone".to_string()),
        preferred_tool: None,
        requires_tool: false,
        min_harvest_tier: 0,
        slipperiness: 0.6,
        replaceable: false,
        gravity_fall: false,
        sound_group: None,
        sounds: None,
        components: vec![],
    };
    legacy.normalize_components();
    assert_eq!(legacy.components.len(), 2);
    assert!(matches!(
        legacy.components[0],
        BlockComponent::Solid { hardness, .. } if (hardness - 1.5).abs() < 1e-6
    ));
    assert!(matches!(
        &legacy.components[1],
        BlockComponent::LootDrop { item, count } if item == "cobblestone" && *count == 1
    ));

    let mut modern = BlockDef {
        id: 2,
        key: "glow_glass".to_string(),
        name: "Glow Glass".to_string(),
        solid: false,
        transparent: false,
        hardness: 0.0,
        light_emission: 0,
        textures: BlockTextures {
            top: "glass.png".to_string(),
            side: "glass.png".to_string(),
            bottom: "glass.png".to_string(),
        },
        drop_item: None,
        preferred_tool: None,
        requires_tool: false,
        min_harvest_tier: 0,
        slipperiness: 0.6,
        replaceable: false,
        gravity_fall: false,
        sound_group: None,
        sounds: None,
        components: vec![
            BlockComponent::Solid {
                hardness: 0.3,
                blast_resistance: 0.3,
            },
            BlockComponent::Transparent,
            BlockComponent::LightEmitter { level: 12 },
        ],
    };
    modern.normalize_components();
    assert!(modern.solid);
    assert!(modern.transparent);
    assert_eq!(modern.light_emission, 12);
    assert!((modern.hardness - 0.3).abs() < 1e-6);
}

#[test]
fn container_layout_and_trigger_graph_cycle_detection() {
    let layout = ContainerLayoutDef {
        id: "chest_27".to_string(),
        title: "Chest".to_string(),
        rows: 3,
        cols: 9,
        slots: vec![ContainerSlotDef {
            index: 0,
            label: "Input".to_string(),
            accept_tags: vec!["#everyones_game:ores".to_string()],
        }],
    };
    let json = serde_json::to_string(&layout).unwrap();
    let decoded: ContainerLayoutDef = serde_json::from_str(&json).unwrap();
    assert_eq!(decoded, layout);

    let mut graph = TriggerGraphDef {
        id: "test_graph".to_string(),
        description: String::new(),
        nodes: vec![
            TriggerNodeDef {
                id: "a".to_string(),
                kind: TriggerNodeKind::OnBlockInteract,
            },
            TriggerNodeDef {
                id: "b".to_string(),
                kind: TriggerNodeKind::ActionEmitToast {
                    message: "hi".to_string(),
                },
            },
        ],
        edges: vec![TriggerEdgeDef {
            from_node: "a".to_string(),
            from_port: "out".to_string(),
            to_node: "b".to_string(),
            to_port: "in".to_string(),
        }],
    };
    assert!(!graph.has_cycle());
    graph.edges.push(TriggerEdgeDef {
        from_node: "b".to_string(),
        from_port: "out".to_string(),
        to_node: "a".to_string(),
        to_port: "in".to_string(),
    });
    assert!(graph.has_cycle());
}

#[test]
fn export_all_schemas_contains_expected_keys() {
    let schemas = export_all_schemas();
    let obj = schemas.as_object().unwrap();
    for key in [
        "project",
        "block",
        "item",
        "recipe",
        "entity",
        "biome",
        "sound_group",
        "structure",
        "world_preset",
        "container_layout",
        "trigger_graph",
    ] {
        assert!(obj.contains_key(key), "missing schema key: {key}");
    }
}

#[test]
fn project_loader_loads_overlay_and_standalone() {
    let base_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../../data");
    let proj_dir = temp_dir("overlay");
    fs::write(
        proj_dir.join("project.json"),
        r#"{
            "schema_version": 3,
            "id": "test_overlay",
            "name": "Test Overlay",
            "extends_base_pack": true,
            "active_map": "sunlit_grove"
        }"#,
    )
    .unwrap();
    fs::create_dir_all(proj_dir.join("blocks")).unwrap();
    fs::write(
        proj_dir.join("blocks/custom_lamp.json"),
        r#"{
            "key": "custom_lamp",
            "name": "Custom Lamp",
            "textures": { "top": "stone.png", "side": "stone.png", "bottom": "stone.png" },
            "components": [
                { "type": "solid", "hardness": 1.0 },
                { "type": "light_emitter", "level": 15 }
            ]
        }"#,
    )
    .unwrap();

    let loaded = ProjectLoader::load(Some(&base_dir), &proj_dir).unwrap();
    assert_eq!(loaded.manifest.id, "test_overlay");
    assert!(loaded
        .registry
        .blocks
        .iter()
        .any(|b| b.key == "custom_lamp"));

    let _ = fs::remove_dir_all(&proj_dir);
}

#[test]
fn sound_groups_and_3_tier_sound_bindings_load_and_validate() {
    let base_dir = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../../data");
    let sample_proj = PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("../../../sample_project");

    let loaded = ProjectLoader::load(Some(&base_dir), &sample_proj).unwrap();
    for group_key in ["earth", "stone", "wood", "sand", "foliage", "water"] {
        assert!(
            loaded
                .registry
                .sound_groups
                .iter()
                .any(|g| g.key == group_key),
            "missing starter sound group: {group_key}"
        );
    }

    let oak_log = loaded
        .registry
        .blocks
        .iter()
        .find(|b| b.key == "oak_log")
        .expect("oak_log missing");
    assert_eq!(oak_log.sound_group.as_deref(), Some("wood"));

    let beacon = loaded
        .registry
        .blocks
        .iter()
        .find(|b| b.key == "camp_beacon")
        .expect("camp_beacon missing");
    assert_eq!(
        beacon.sounds.as_ref().and_then(|s| s.place_sfx.as_deref()),
        Some("beacon_chime")
    );

    let smelter = loaded
        .registry
        .blocks
        .iter()
        .find(|b| b.key == "smelter")
        .expect("smelter overlay missing");
    assert_eq!(smelter.sound_group.as_deref(), Some("stone"));
    assert_eq!(
        smelter
            .sounds
            .as_ref()
            .and_then(|s| s.interact_sfx.as_deref()),
        Some("smelter_open")
    );

    let stone_sword = loaded
        .registry
        .items
        .iter()
        .find(|i| i.key == "stone_sword")
        .expect("stone_sword missing");
    assert_eq!(
        stone_sword
            .sounds
            .as_ref()
            .and_then(|s| s.hit_sfx.as_deref()),
        Some("sword_stone_hit")
    );

    let golem = loaded
        .registry
        .entities
        .iter()
        .find(|e| e.key == "stone_golem")
        .expect("stone_golem missing");
    assert_eq!(
        golem.sounds.as_ref().and_then(|s| s.hurt_sfx.as_deref()),
        Some("golem_hurt")
    );

    // Reject unknown sound_group reference when sound_groups registry is non-empty
    let bad_proj = temp_dir("bad_sound_group");
    fs::write(
        bad_proj.join("project.json"),
        r#"{
            "schema_version": 3,
            "id": "bad_sg",
            "name": "Bad Sound Group",
            "extends_base_pack": true,
            "active_map": "sunlit_grove"
        }"#,
    )
    .unwrap();
    fs::create_dir_all(bad_proj.join("blocks")).unwrap();
    fs::write(
        bad_proj.join("blocks/mystery.json"),
        r#"{
            "key": "mystery",
            "name": "Mystery",
            "textures": { "top": "stone", "side": "stone", "bottom": "stone" },
            "sound_group": "nonexistent_material"
        }"#,
    )
    .unwrap();
    let err = ProjectLoader::load(Some(&base_dir), &bad_proj)
        .expect_err("expected unknown sound_group validation error");
    assert!(
        err.to_string().contains("nonexistent_material"),
        "unexpected error: {err}"
    );
    let _ = fs::remove_dir_all(&bad_proj);
}
