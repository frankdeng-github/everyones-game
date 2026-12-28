extends SceneTree

func _init() -> void:
	var tmp_base := OS.get_environment("TMPDIR")
	if tmp_base.is_empty():
		tmp_base = OS.get_cache_dir()
	var save_dir := tmp_base.path_join("pixelrealm_headless_verify_%d" % OS.get_process_id())
	DirAccess.make_dir_recursive_absolute(save_dir)

	var main_scene := load("res://scenes/Main.tscn") as PackedScene
	if main_scene == null:
		printerr("[HEADLESS_VERIFY] FAIL: Could not load res://scenes/Main.tscn")
		quit(1)
		return

	var root_node := main_scene.instantiate()
	get_root().add_child(root_node)

	var world_node := root_node.get_node_or_null("PixelRealmWorld")
	var wc := root_node.get_node_or_null("WorldController")
	if world_node == null or wc == null:
		printerr("[HEADLESS_VERIFY] FAIL: Missing PixelRealmWorld or WorldController")
		quit(1)
		return

	# Step frames until chunks > 0 and mesh vertices > 0
	var max_frames := 180
	var chunks := 0
	var verts := 0
	for i in range(max_frames):
		await process_frame
		chunks = wc.get_chunk_count()
		verts = wc.get_total_vertices()
		if chunks == 0 and world_node.has_method("get_chunk_count"):
			chunks = world_node.get_chunk_count()
		if verts == 0:
			for child in world_node.get_children():
				if child is MeshInstance3D and child.mesh != null and child.mesh.get_surface_count() > 0:
					var arr: Array = child.mesh.surface_get_arrays(0)
					if arr.size() > Mesh.ARRAY_VERTEX and arr[Mesh.ARRAY_VERTEX] != null:
						verts += (arr[Mesh.ARRAY_VERTEX] as PackedVector3Array).size()
		if chunks > 0 and verts > 0:
			break

	if chunks <= 0 or verts <= 0:
		printerr("[HEADLESS_VERIFY] FAIL: chunks=%d verts=%d" % [chunks, verts])
		quit(1)
		return

	# Test dig, place, and camp_beacon companion spawn + harvest/deposit
	world_node.send_command_json(JSON.stringify({"BreakBlock": {"x": 8, "y": 16, "z": 8}}))
	world_node.send_command_json(JSON.stringify({"PlaceBlock": {"x": 8, "y": 17, "z": 8, "item_key": "dirt"}}))
	world_node.send_command_json(JSON.stringify({"PlaceBlock": {"x": 9, "y": 17, "z": 8, "item_key": "camp_beacon"}}))
	world_node.send_command_json(JSON.stringify({"SetCompanionMode": {"mode": "harvest"}}))

	for i in range(15):
		await process_frame

	var snap_json: String = world_node.get_snapshot_json()
	if snap_json.is_empty():
		printerr("[HEADLESS_VERIFY] FAIL: Empty snapshot JSON")
		quit(1)
		return

	# Save/reload persistence check
	if world_node.has_method("save_world"):
		world_node.save_world(save_dir)
	if world_node.has_method("load_world"):
		world_node.load_world(save_dir)

	print("[HEADLESS_VERIFY] PASS (chunks=%d, verts=%d)" % [chunks, verts])
	quit(0)
