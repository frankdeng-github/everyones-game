extends SceneTree

const REQUIRED_SCHEMA_KEYS := [
	"project",
	"block",
	"item",
	"recipe",
	"entity",
	"biome",
	"structure",
	"world_preset",
	"container_layout",
	"trigger_graph",
]


func _fail(msg: String) -> void:
	printerr("[STUDIO_HEADLESS_VERIFY] FAIL: %s" % msg)
	quit(1)


func _assert(cond: bool, msg: String) -> void:
	if not cond:
		_fail(msg)


func _init() -> void:
	call_deferred("_run_checks")


func _run_checks() -> void:
	# 1. main_window.tscn loads cleanly
	var main_packed := load("res://studio/main_window.tscn") as PackedScene
	_assert(main_packed != null, "Failed to load res://studio/main_window.tscn")
	var main_win := main_packed.instantiate()
	_assert(main_win != null, "Failed to instantiate main_window.tscn")
	root.add_child(main_win)
	await process_frame

	# 2. VoxelWorldBridge.export_schemas_json() has all 10 schema keys
	_assert(ClassDB.class_exists("VoxelWorldBridge"), "VoxelWorldBridge GDExtension class missing")
	var bridge: Variant = ClassDB.instantiate("VoxelWorldBridge")
	_assert(bridge != null, "Failed to instantiate VoxelWorldBridge")
	var schemas_json_str: String = str(bridge.call("export_schemas_json"))
	if bridge is Node:
		(bridge as Node).queue_free()
	var schemas_parsed: Variant = JSON.parse_string(schemas_json_str)
	_assert(typeof(schemas_parsed) == TYPE_DICTIONARY, "export_schemas_json() did not return a JSON object")
	for key in REQUIRED_SCHEMA_KEYS:
		_assert(schemas_parsed.has(key), "Missing schema key: %s" % key)

	# 3. SchemaFormBuilder builds block form for sample_project/blocks/smelter.json
	var builder_script := load("res://studio/inspector/schema_form_builder.gd") as GDScript
	_assert(builder_script != null, "Failed to load schema_form_builder.gd")
	var builder: RefCounted = builder_script.new()

	var smelter_file := FileAccess.open("res://../sample_project/blocks/smelter.json", FileAccess.READ)
	_assert(smelter_file != null, "Failed to open sample_project/blocks/smelter.json")
	var smelter_data: Variant = JSON.parse_string(smelter_file.get_as_text())
	smelter_file.close()
	_assert(typeof(smelter_data) == TYPE_DICTIONARY, "smelter.json is not a JSON object")

	builder.call("build_form", schemas_parsed, "block", smelter_data)
	if builder.has_method("add_block_component"):
		builder.call("add_block_component", "transparent")
	if builder.has_method("set_field_value"):
		builder.call("set_field_value", "name", "SmelterMk2")
	var collected: Variant = builder.call("collect_value")
	_assert(typeof(collected) == TYPE_DICTIONARY, "collect_value() did not return a Dictionary")
	_assert((collected as Dictionary).get("name") == "SmelterMk2", "collect_value() name mismatch")
	var roundtrip: String = JSON.stringify(collected)
	_assert(not roundtrip.is_empty(), "collect_value() JSON roundtrip is empty")
	var reparsed: Variant = JSON.parse_string(roundtrip)
	_assert(typeof(reparsed) == TYPE_DICTIONARY, "collect_value() roundtrip is not valid JSON")

	# 4. ViewportPanel loads RID chunks (get_chunk_node_count() == 0) and executes brush/undo/redo
	var viewport_panel: Variant = main_win.get("viewport_panel")
	_assert(viewport_panel != null, "ViewportPanel not docked in main_window")
	var wb: Node = viewport_panel.call("get_world_bridge")
	_assert(wb != null, "ViewportPanel.get_world_bridge() returned null")
	var frames_waited: int = 0
	while int(wb.call("get_chunk_count")) <= 0 and frames_waited < 120:
		await process_frame
		frames_waited += 1
	_assert(int(wb.call("get_chunk_count")) > 0, "Expected at least 1 chunk loaded")
	_assert(int(wb.call("get_chunk_node_count")) == 0, "Expected 0 chunk SceneTree nodes (RID rendering)")
	wb.call("apply_brush_box", Vector3i(8, 22, 8), Vector3i(8, 22, 8), "stone")
	wb.call("undo_edit")
	wb.call("redo_edit")

	# 5. StudioApiClient.parse_sse_line + AiDockPanel.ask_ai_for_sector + apply_sse_event
	var api_path: String = "res://studio/studio_api_client.gd"
	if not ResourceLoader.exists(api_path):
		api_path = "res://studio/net/studio_api_client.gd"
	var api_script := load(api_path) as GDScript
	_assert(api_script != null, "Failed to load studio_api_client.gd")
	var parsed_sse: Variant = api_script.call("parse_sse_line", "data: {\"type\":\"status\",\"message\":\"ok\"}")
	_assert(typeof(parsed_sse) == TYPE_DICTIONARY and parsed_sse.get("type", "") == "status", "parse_sse_line failed")

	var ai_dock: Variant = main_win.get("ai_dock_panel")
	_assert(ai_dock != null, "AiDockPanel not docked in main_window")
	ai_dock.call("ask_ai_for_sector", "blocks", "smelter", "Add a glowing crystal block")
	_assert(not str(ai_dock.call("get_composer_text")).is_empty(), "AiDockPanel composer text should not be empty")
	ai_dock.call("apply_sse_event", {"type": "snapshot", "snapshot_id": "snap_test_1"})
	_assert(str(ai_dock.call("get_last_snapshot_id")) == "snap_test_1", "AiDockPanel last_snapshot_id mismatch")

	main_win.queue_free()
	await process_frame
	print("[STUDIO_HEADLESS_VERIFY] PASS")
	quit(0)
