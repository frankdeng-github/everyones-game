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
	"visual_profile",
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

	# 4b. ViewportPanel embeds VisualTuningPanel bound to VisualEnvironmentController
	var vtp: Variant = viewport_panel.call("get_visual_tuning_panel")
	_assert(vtp != null, "ViewportPanel missing docked VisualTuningPanel")
	_assert(bool(viewport_panel.call("toggle_visual_tuning")), "ViewportPanel.toggle_visual_tuning should open panel")
	vtp.call("set_field", "water", "caustics_strength", 0.64)
	var vtp_prof: Dictionary = vtp.call("get_working_profile")
	_assert(absf(float((vtp_prof.get("water", {}) as Dictionary).get("caustics_strength", 0.0)) - 0.64) < 0.001, "VisualTuningPanel set_field did not update working profile")
	_assert(not bool(viewport_panel.call("toggle_visual_tuning")), "ViewportPanel.toggle_visual_tuning should close panel")

	# 5. StudioApiClient.parse_sse_line + AiDockPanel.ask_ai_for_sector + apply_sse_event
	var api_path: String = "res://studio/studio_api_client.gd"
	if not ResourceLoader.exists(api_path):
		api_path = "res://studio/net/studio_api_client.gd"
	var api_script := load(api_path) as GDScript
	_assert(api_script != null, "Failed to load studio_api_client.gd")
	var parsed_sse: Variant = api_script.call("parse_sse_line", "data: {\"type\":\"status\",\"message\":\"ok\"}")
	_assert(typeof(parsed_sse) == TYPE_DICTIONARY and parsed_sse.get("type", "") == "status", "parse_sse_line failed")
	_assert(str(api_script.call("build_abort_path", "proj_1")) == "/api/v1/projects/proj_1/ai/chat/abort", "build_abort_path mismatch")
	_assert(str(api_script.call("build_export_templates_path")) == "/api/v1/projects/export/templates", "build_export_templates_path mismatch")
	_assert(str(api_script.call("build_workspace_cards_path", "proj_1")) == "/api/v1/projects/proj_1/workspace/cards", "build_workspace_cards_path mismatch")
	_assert(str(api_script.call("build_workspace_gaps_path", "proj_1")) == "/api/v1/projects/proj_1/workspace/gaps", "build_workspace_gaps_path mismatch")
	_assert(str(api_script.call("build_file_activity_path", "proj_1", "sess_1")) == "/api/v1/projects/proj_1/files/activity?session_id=sess_1", "build_file_activity_path mismatch")
	_assert(str(api_script.call("build_handoff_path", "proj_1", "sess_1")) == "/api/v1/projects/proj_1/ai/sessions/sess_1/handoff", "build_handoff_path mismatch")

	var ai_dock: Variant = main_win.get("ai_dock_panel")
	_assert(ai_dock != null, "AiDockPanel not docked in main_window")
	ai_dock.call("ask_ai_for_sector", "blocks", "smelter", "Add a glowing crystal block")
	_assert(str(ai_dock.call("get_active_sector")) == "blocks", "AiDockPanel active_sector mismatch")
	_assert(not str(ai_dock.call("get_composer_text")).is_empty(), "AiDockPanel composer text should not be empty")
	ai_dock.call("apply_sse_event", {"type": "snapshot", "snapshot_id": "snap_test_1"})
	_assert(str(ai_dock.call("get_last_snapshot_id")) == "snap_test_1", "AiDockPanel last_snapshot_id mismatch")
	ai_dock.call("apply_sse_event", {"type": "text_delta", "text": "hello "})
	ai_dock.call("apply_sse_event", {"type": "file_activity", "path": "blocks/smelter.json", "op": "write"})
	var recent_files: Array = ai_dock.call("get_recent_file_activity")
	_assert(recent_files.size() == 1 and str((recent_files[0] as Dictionary).get("tag", "")) == "[W]", "AiDockPanel file_activity mismatch")
	ai_dock.call("apply_sse_event", {"type": "file_activity", "entries": [{"path": "scripts/smelter_tick.rhai", "mode": "read"}]})
	var recent_files_2: Array = ai_dock.call("get_recent_file_activity")
	_assert(recent_files_2.size() == 2 and str((recent_files_2[1] as Dictionary).get("tag", "")) == "[R]", "AiDockPanel entries file_activity mismatch")
	_assert(not bool(ai_dock.call("is_handoff_recommended")), "handoff_recommended should default to false")
	ai_dock.call("apply_sse_event", {"type": "handoff_recommended"})
	_assert(bool(ai_dock.call("is_handoff_recommended")), "handoff_recommended should be true after event")
	_assert(str(ai_dock.call("get_web_cards_url")).ends_with("#cards"), "get_web_cards_url should end with #cards")
	ai_dock.call("apply_workspace_gaps", {"gaps": [{"id": "g1"}], "next_steps": [{"suggested_prompt": "Implement F1"}]})
	_assert(int(ai_dock.call("get_gap_count")) == 1, "AiDockPanel gap_count mismatch")
	_assert(str(ai_dock.call("get_top_suggested_prompt")) == "Implement F1", "AiDockPanel top_suggested_prompt mismatch")

	# 6. GraphEditorPanel loads smelter_interact.json, adds action_emit_toast, connects, and round-trips
	var graph_panel: Variant = main_win.get("graph_editor_panel")
	_assert(graph_panel != null, "GraphEditorPanel not docked in main_window")
	var graph_file := FileAccess.open("res://../sample_project/graphs/smelter_interact.json", FileAccess.READ)
	_assert(graph_file != null, "Failed to open sample_project/graphs/smelter_interact.json")
	var graph_data: Variant = JSON.parse_string(graph_file.get_as_text())
	graph_file.close()
	_assert(typeof(graph_data) == TYPE_DICTIONARY, "smelter_interact.json is not a JSON object")
	_assert(bool(graph_panel.call("load_trigger_graph", graph_data)), "load_trigger_graph failed")
	_assert(bool(graph_panel.call("add_trigger_node", "toast_1", "action_emit_toast", {"message": "Smelting!"})), "add_trigger_node failed")
	_assert(bool(graph_panel.call("connect_trigger_nodes", "open", "toast_1")), "connect_trigger_nodes failed")
	var exported_graph: Variant = graph_panel.call("export_trigger_graph")
	_assert(typeof(exported_graph) == TYPE_DICTIONARY, "export_trigger_graph did not return Dictionary")
	var exported_json: String = JSON.stringify(exported_graph)

	# 7. VoxelWorldBridge.validate_rhai_script & validate_trigger_graph_json
	var rhai_ok_res: Variant = JSON.parse_string(str(wb.call("validate_rhai_script", "let x = 1; x + 2")))
	_assert(typeof(rhai_ok_res) == TYPE_DICTIONARY and bool((rhai_ok_res as Dictionary).get("ok", false)), "validate_rhai_script should accept valid script")
	var rhai_err_res: Variant = JSON.parse_string(str(wb.call("validate_rhai_script", "let x = (")))
	_assert(typeof(rhai_err_res) == TYPE_DICTIONARY and not bool((rhai_err_res as Dictionary).get("ok", true)), "validate_rhai_script should reject syntax error")

	var graph_ok_res: Variant = JSON.parse_string(str(wb.call("validate_trigger_graph_json", exported_json)))
	_assert(typeof(graph_ok_res) == TYPE_DICTIONARY and bool((graph_ok_res as Dictionary).get("ok", false)), "validate_trigger_graph_json should accept exported graph")
	var cyclic_graph := {
		"id": "cyclic_test",
		"nodes": [
			{"id": "a", "kind": {"type": "on_block_interact"}},
			{"id": "b", "kind": {"type": "action_emit_toast", "message": "loop"}}
		],
		"edges": [
			{"from_node": "a", "to_node": "b"},
			{"from_node": "b", "to_node": "a"}
		]
	}
	var graph_cyc_res: Variant = JSON.parse_string(str(wb.call("validate_trigger_graph_json", JSON.stringify(cyclic_graph))))
	_assert(typeof(graph_cyc_res) == TYPE_DICTIONARY and not bool((graph_cyc_res as Dictionary).get("ok", true)), "validate_trigger_graph_json should reject cyclic graph")

	# 8. RuntimeHudAndMenus.open_container_from_schema builds exact 3 dynamic slots for smelter_3slot
	var hud_script := load("res://runtime/hud_and_menus.gd") as GDScript
	_assert(hud_script != null, "Failed to load res://runtime/hud_and_menus.gd")
	var hud: Node = hud_script.new()
	root.add_child(hud)
	await process_frame
	var smelter_container_file := FileAccess.open("res://../sample_project/containers/smelter_3slot.json", FileAccess.READ)
	_assert(smelter_container_file != null, "Failed to open sample_project/containers/smelter_3slot.json")
	var smelter_container_json: String = smelter_container_file.get_as_text()
	smelter_container_file.close()
	_assert(bool(hud.call("open_container_from_schema", smelter_container_json)), "open_container_from_schema failed")
	var grid: GridContainer = hud.get("_container_grid") as GridContainer
	_assert(grid != null and grid.get_child_count() == 3, "Expected exact 3 dynamic slots for smelter_3slot")
	hud.queue_free()

	# 9. StudioExportDialog.build_export_payload() produces valid game_data and pck payloads
	var export_dialog_script := load("res://studio/export_dialog/export_dialog.gd") as GDScript
	_assert(export_dialog_script != null, "Failed to load res://studio/export_dialog/export_dialog.gd")
	var export_dlg: AcceptDialog = export_dialog_script.new() as AcceptDialog
	_assert(export_dlg != null, "Failed to instantiate StudioExportDialog")
	main_win.add_child(export_dlg)
	export_dlg.call("setup", main_win.get("studio_ctx"), main_win.get("api_client"))
	export_dlg.call("set_export_mode", "game_data")
	export_dlg.call("set_platform", "linux-x86_64")
	export_dlg.call("set_output_dir", "outputs/export_gd")
	export_dlg.call("set_smoke_test", true)
	var gd_payload: Variant = export_dlg.call("build_export_payload")
	_assert(typeof(gd_payload) == TYPE_DICTIONARY, "game_data payload is not Dictionary")
	_assert((gd_payload as Dictionary).get("mode") == "game_data", "game_data mode mismatch")
	_assert((gd_payload as Dictionary).get("platform") == "linux-x86_64", "game_data platform mismatch")
	_assert(bool((gd_payload as Dictionary).get("smoke_test", false)), "game_data smoke_test mismatch")
	export_dlg.call("set_export_mode", "pck")
	export_dlg.call("set_platform", "windows-x86_64")
	export_dlg.call("set_output_dir", "outputs/export_pck")
	export_dlg.call("set_smoke_test", false)
	var pck_payload: Variant = export_dlg.call("build_export_payload")
	_assert(typeof(pck_payload) == TYPE_DICTIONARY, "pck payload is not Dictionary")
	_assert((pck_payload as Dictionary).get("mode") == "pck", "pck mode mismatch")
	_assert((pck_payload as Dictionary).get("platform") == "windows-x86_64", "pck platform mismatch")
	_assert(not bool((pck_payload as Dictionary).get("smoke_test", true)), "pck smoke_test mismatch")
	export_dlg.queue_free()

	main_win.queue_free()
	await process_frame
	print("[STUDIO_HEADLESS_VERIFY] PASS")
	quit(0)
