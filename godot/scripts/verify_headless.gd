extends SceneTree

func _init() -> void:
	var main_scene := load("res://scenes/Main.tscn") as PackedScene
	if main_scene == null:
		printerr("[HEADLESS_VERIFY] FAIL: Could not load res://scenes/Main.tscn")
		quit(1)
		return

	var root_node := main_scene.instantiate()
	get_root().add_child(root_node)

	var world_node := root_node.get_node_or_null("PixelRealmWorld")
	if world_node == null:
		printerr("[HEADLESS_VERIFY] FAIL: Missing PixelRealmWorld")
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
		quit(1)
		return

	var hit: Dictionary = world_node.raycast_voxel(8.5, 40.0, 8.5, 0.0, -1.0, 0.0, 60.0)
	if not hit.get("hit", false):
		printerr("[HEADLESS_VERIFY] FAIL: raycast_voxel did not hit solid ground")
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
		quit(1)
		return

	var companions: Array = parsed.get("companions", [])
	if companions.size() < 1:
		printerr("[HEADLESS_VERIFY] FAIL: Expected >= 1 companion after camp_beacon, got %d" % companions.size())
		quit(1)
		return

	print("[HEADLESS_VERIFY] PASS (chunks=%d, verts=%d, companions=%d)" % [chunks, verts, companions.size()])
	quit(0)
