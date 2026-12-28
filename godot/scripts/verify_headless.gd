extends SceneTree

func _cleanup_dir(dir_path: String) -> void:
	var dir := DirAccess.open(dir_path)
	if dir == null:
		return
	dir.list_dir_begin()
	var fname := dir.get_next()
	while fname != "":
		var full := dir_path.path_join(fname)
		if dir.current_is_dir():
			_cleanup_dir(full)
		else:
			dir.remove(fname)
		fname = dir.get_next()
	dir.list_dir_end()
	DirAccess.remove_absolute(dir_path)

func _count_item(parsed: Dictionary, item_key: String) -> int:
	var inv: Array = parsed.get("inventory", [])
	for s in inv:
		if typeof(s) == TYPE_DICTIONARY and str(s.get("item_key", "")) == item_key:
			return int(s.get("count", 0))
	return 0

func _init() -> void:
	var tmp_base := OS.get_environment("TMPDIR")
	if tmp_base.is_empty():
		tmp_base = OS.get_cache_dir()
	var save_dir := tmp_base.path_join("everyones_game_headless_save_%d" % OS.get_process_id())
	DirAccess.make_dir_recursive_absolute(save_dir)

	var main_scene := load("res://scenes/OurWorld.tscn") as PackedScene
	if main_scene == null:
		printerr("[HEADLESS_VERIFY] FAIL: Could not load res://scenes/OurWorld.tscn")
		_cleanup_dir(save_dir)
		quit(1)
		return

	var root_node := main_scene.instantiate()
	var wc := root_node.get_node_or_null("WorldController")
	if wc != null:
		wc.save_dir = save_dir
	get_root().add_child(root_node)

	var world_node := root_node.get_node_or_null("OurWorld")
	var player := root_node.get_node_or_null("PlayerRig")
	if world_node == null or wc == null or player == null:
		printerr("[HEADLESS_VERIFY] FAIL: Missing OurWorld, WorldController, or PlayerRig")
		_cleanup_dir(save_dir)
		quit(1)
		return

	var chunks := 0
	var verts := 0
	for i in range(240):
		await process_frame
		chunks = world_node.get_chunk_count()
		verts = world_node.get_total_vertices()
		if chunks > 0 and verts > 0:
			break

	if chunks <= 0 or verts <= 0:
		printerr("[HEADLESS_VERIFY] FAIL: chunks=%d verts=%d" % [chunks, verts])
		_cleanup_dir(save_dir)
		quit(1)
		return

	# Assert active_map == "sunlit_grove" in data/workbench.json
	var wb_file := FileAccess.open("res://../data/workbench.json", FileAccess.READ)
	var wb_parsed = JSON.parse_string(wb_file.get_as_text()) if wb_file != null else null
	if typeof(wb_parsed) != TYPE_DICTIONARY or str(wb_parsed.get("active_map", "")) != "sunlit_grove":
		printerr("[HEADLESS_VERIFY] FAIL: expected active_map == sunlit_grove")
		_cleanup_dir(save_dir)
		quit(1)
		return

	# Verify starter_camp structure blocks exist near (-6, 19, -6)
	var camp_hit: Dictionary = {}
	for i in range(120):
		camp_hit = world_node.raycast_voxel(-5.5, 30.0, -5.5, 0.0, -1.0, 0.0, 20.0)
		if camp_hit.get("hit", false) and int(camp_hit.get("y", 0)) >= 19:
			break
		await process_frame
	if not camp_hit.get("hit", false) or int(camp_hit.get("y", 0)) < 19:
		printerr("[HEADLESS_VERIFY] FAIL: starter_camp blocks not found near (-6, 19, -6): %s" % str(camp_hit))
		_cleanup_dir(save_dir)
		quit(1)
		return

	# Verify /place_structure starter_camp 10 20 10 returns ok == true
	var place_res = JSON.parse_string(world_node.execute_command("/place_structure starter_camp 10 20 10"))
	if typeof(place_res) != TYPE_DICTIONARY or not place_res.get("ok", false):
		printerr("[HEADLESS_VERIFY] FAIL: /place_structure starter_camp 10 20 10 failed: %s" % str(place_res))
		_cleanup_dir(save_dir)
		quit(1)
		return

	if not player.hotbar_items.has("camp_beacon") or player.hotbar_items.has("<null>"):
		printerr("[HEADLESS_VERIFY] FAIL: hotbar_items not synced cleanly: %s" % str(player.hotbar_items))
		_cleanup_dir(save_dir)
		quit(1)
		return

	var hit: Dictionary = world_node.raycast_voxel(8.5, 40.0, 8.5, 0.0, -1.0, 0.0, 60.0)
	if not hit.get("hit", false):
		printerr("[HEADLESS_VERIFY] FAIL: raycast_voxel did not hit solid ground")
		_cleanup_dir(save_dir)
		quit(1)
		return

	var hx := int(hit.get("x", 8))
	var hy := int(hit.get("y", 16))
	var hz := int(hit.get("z", 8))
	world_node.send_command_json(JSON.stringify({"type": "break_block", "x": hx, "y": hy, "z": hz}))
	world_node.send_command_json(JSON.stringify({"type": "place_block", "x": hx, "y": hy + 1, "z": hz, "item_key": "camp_beacon"}))

	for i in range(20):
		await process_frame

	var parsed = JSON.parse_string(world_node.get_snapshot_json())
	if typeof(parsed) != TYPE_DICTIONARY:
		printerr("[HEADLESS_VERIFY] FAIL: Invalid snapshot JSON")
		_cleanup_dir(save_dir)
		quit(1)
		return

	var companions: Array = parsed.get("companions", [])
	var beacons: Array = parsed.get("beacons", [])
	if companions.size() < 1 or beacons.size() < 1 or wc.get_beacon_light_count() < 1:
		printerr("[HEADLESS_VERIFY] FAIL: companions=%d beacons=%d lights=%d" % [companions.size(), beacons.size(), wc.get_beacon_light_count()])
		_cleanup_dir(save_dir)
		quit(1)
		return

	var planks_before := _count_item(parsed, "planks")
	var give_res = JSON.parse_string(world_node.execute_command("/give everyones_game:planks 8"))
	if typeof(give_res) != TYPE_DICTIONARY or not give_res.get("ok", false):
		printerr("[HEADLESS_VERIFY] FAIL: /give command failed")
		_cleanup_dir(save_dir)
		quit(1)
		return

	var parsed_after = JSON.parse_string(world_node.get_snapshot_json())
	var planks_after := _count_item(parsed_after, "planks")
	if planks_after != planks_before + 8:
		printerr("[HEADLESS_VERIFY] FAIL: expected planks=%d, got %d" % [planks_before + 8, planks_after])
		_cleanup_dir(save_dir)
		quit(1)
		return

	var save_res = JSON.parse_string(world_node.execute_command("/save"))
	if typeof(save_res) != TYPE_DICTIONARY or not save_res.get("ok", false):
		printerr("[HEADLESS_VERIFY] FAIL: /save command failed")
		_cleanup_dir(save_dir)
		quit(1)
		return

	for i in range(20):
		await process_frame

	var regions_dir := save_dir.path_join("dimensions/everyones_game/overworld/regions")
	var saved_egr := 0
	var sdir := DirAccess.open(regions_dir)
	if sdir != null:
		sdir.list_dir_begin()
		var f := sdir.get_next()
		while f != "":
			if not sdir.current_is_dir() and f.ends_with(".egr"):
				saved_egr += 1
			f = sdir.get_next()
		sdir.list_dir_end()

	var has_meta := FileAccess.file_exists(save_dir.path_join("world_meta.json"))
	if saved_egr < 1 or not has_meta:
		printerr("[HEADLESS_VERIFY] FAIL: Expected >= 1 .egr and world_meta.json, got egr=%d meta=%s" % [saved_egr, str(has_meta)])
		_cleanup_dir(save_dir)
		quit(1)
		return

	# Verify ChunkTicketManager unload convergence on far teleport
	world_node.set_unload_grace_ticks(2)
	world_node.execute_command("/tp 512 24 512")
	for i in range(25):
		await process_frame

	var srv_chunks: int = world_node.get_server_loaded_chunk_count()
	var cli_chunks: int = world_node.get_chunk_count()
	if srv_chunks > 180 or cli_chunks > 180:
		printerr("[HEADLESS_VERIFY] FAIL: chunk unload did not converge srv=%d cli=%d" % [srv_chunks, cli_chunks])
		_cleanup_dir(save_dir)
		quit(1)
		return

	# Reload round-trip verification
	root_node.queue_free()
	await process_frame
	await process_frame

	var root_node2 := main_scene.instantiate()
	var wc2 := root_node2.get_node_or_null("WorldController")
	if wc2 != null:
		wc2.save_dir = save_dir
	get_root().add_child(root_node2)

	var world_node2 := root_node2.get_node_or_null("OurWorld")
	for i in range(20):
		await process_frame

	var hud := root_node2.get_node_or_null("HudLayer")
	if hud == null:
		printerr("[HEADLESS_VERIFY] FAIL: Missing HudLayer")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	if hud.is_debug_visible():
		printerr("[HEADLESS_VERIFY] FAIL: Debug overlay should be hidden by default")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	hud.open_workbench()
	hud.open_menu()
	hud.close_all_modals()

	var reloaded = JSON.parse_string(world_node2.get_snapshot_json())
	root_node2.queue_free()
	await process_frame
	_cleanup_dir(save_dir)

	if typeof(reloaded) != TYPE_DICTIONARY:
		printerr("[HEADLESS_VERIFY] FAIL: invalid reloaded snapshot")
		quit(1)
		return

	var r_comp: Array = reloaded.get("companions", [])
	var r_beacons: Array = reloaded.get("beacons", [])
	var r_planks := _count_item(reloaded, "planks")
	if r_comp.size() < 1 or r_beacons.size() < 1 or r_planks != planks_after:
		printerr("[HEADLESS_VERIFY] FAIL: reload mismatch comp=%d beacons=%d planks=%d/%d" % [r_comp.size(), r_beacons.size(), r_planks, planks_after])
		quit(1)
		return

	print("[HEADLESS_VERIFY] PASS (chunks=%d, verts=%d, companions=%d, beacons=%d, saved_egr=%d, reloaded=ok)" % [chunks, verts, companions.size(), beacons.size(), saved_egr])
	quit(0)
