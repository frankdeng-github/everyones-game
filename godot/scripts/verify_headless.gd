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

	var max_frames := 240
	var chunks := 0
	var verts := 0
	for i in range(max_frames):
		await process_frame
		if world_node.has_method("get_chunk_count"):
			chunks = world_node.get_chunk_count()
		if world_node.has_method("get_total_vertices"):
			verts = world_node.get_total_vertices()
		if chunks > 0 and verts > 0:
			break

	if chunks <= 0 or verts <= 0:
		printerr("[HEADLESS_VERIFY] FAIL: chunks=%d verts=%d" % [chunks, verts])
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

	var snap_json: String = world_node.get_snapshot_json()
	var parsed = JSON.parse_string(snap_json)
	if typeof(parsed) != TYPE_DICTIONARY:
		printerr("[HEADLESS_VERIFY] FAIL: Invalid snapshot JSON")
		_cleanup_dir(save_dir)
		quit(1)
		return

	var companions: Array = parsed.get("companions", [])
	if companions.size() < 1:
		printerr("[HEADLESS_VERIFY] FAIL: Expected >= 1 companion after camp_beacon, got %d" % companions.size())
		_cleanup_dir(save_dir)
		quit(1)
		return

	if not world_node.save_all_dirty():
		printerr("[HEADLESS_VERIFY] FAIL: save_all_dirty() returned false")
		_cleanup_dir(save_dir)
		quit(1)
		return

	for i in range(15):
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
	_cleanup_dir(save_dir)

	if saved_egr < 1 or not has_meta:
		printerr("[HEADLESS_VERIFY] FAIL: Expected >= 1 .egr and world_meta.json, got egr=%d meta=%s" % [saved_egr, str(has_meta)])
		quit(1)
		return

	print("[HEADLESS_VERIFY] PASS (chunks=%d, verts=%d, companions=%d, saved_egr=%d)" % [chunks, verts, companions.size(), saved_egr])
	quit(0)
