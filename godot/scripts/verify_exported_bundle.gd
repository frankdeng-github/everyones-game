extends SceneTree

func _init() -> void:
	call_deferred("_run_verify")


func _run_verify() -> void:
	if DirAccess.dir_exists_absolute("res://studio"):
		printerr("[verify_exported_bundle] FAIL: res://studio must not exist in exported bundle")
		quit(1)
		return

	var scene_res := load("res://runtime/main_runtime.tscn")
	if scene_res == null or not (scene_res is PackedScene):
		printerr("[verify_exported_bundle] FAIL: cannot load res://runtime/main_runtime.tscn")
		quit(1)
		return

	var instance: Node = (scene_res as PackedScene).instantiate()
	root.add_child(instance)

	var bridge := instance.get_node_or_null("VoxelWorldBridge")
	if bridge == null:
		printerr("[verify_exported_bundle] FAIL: VoxelWorldBridge node not found")
		quit(1)
		return
	print("[verify_exported_bundle] bridge class=%s has_get_chunk_count=%s" % [bridge.get_class(), bridge.has_method("get_chunk_count")])

	var chunk_count: int = 0
	for _i in range(60):
		await process_frame
		if bridge.has_method("get_chunk_count"):
			chunk_count = bridge.get_chunk_count()
		if chunk_count > 0:
			break

	if chunk_count == 0:
		var proj_arg := ""
		var args := OS.get_cmdline_user_args()
		if args.is_empty():
			args = OS.get_cmdline_args()
		for i in range(args.size() - 1):
			if args[i] == "--project":
				proj_arg = str(args[i + 1]).strip_edges()
				break
		if proj_arg.is_empty():
			proj_arg = OS.get_environment("EVERYONES_GAME_PROJECT_DIR").strip_edges()
		if proj_arg.is_empty():
			if DirAccess.dir_exists_absolute("res://game_data"):
				var tmp_gd := OS.get_user_data_dir().path_join("_smoke_game_data")
				_copy_res_dir("res://game_data", tmp_gd)
				proj_arg = tmp_gd
			else:
				proj_arg = ProjectSettings.globalize_path("res://game_data")
		if bridge.has_method("init_project"):
			bridge.init_project(proj_arg, proj_arg, "")
		elif bridge.has_method("init_world_with_preset"):
			bridge.init_world_with_preset(proj_arg, "sunlit_grove", "")
		for _i in range(60):
			await process_frame
			if bridge.has_method("get_chunk_count"):
				chunk_count = bridge.get_chunk_count()
			if chunk_count > 0:
				break

	var chunk_node_count: int = bridge.get_chunk_node_count() if bridge.has_method("get_chunk_node_count") else -1

	if chunk_count <= 0:
		printerr("[verify_exported_bundle] FAIL: expected > 0 RID chunks, got %d" % chunk_count)
		quit(1)
		return

	if chunk_node_count != 0:
		printerr("[verify_exported_bundle] FAIL: expected get_chunk_node_count() == 0, got %d" % chunk_node_count)
		quit(1)
		return

	print("[verify_exported_bundle] PASS: chunks=%d, chunk_nodes=%d, studio_absent=true" % [chunk_count, chunk_node_count])
	quit(0)


func _copy_res_dir(res_src: String, os_dst: String) -> void:
	DirAccess.make_dir_recursive_absolute(os_dst)
	var da := DirAccess.open(res_src)
	if da == null:
		return
	da.list_dir_begin()
	var entry := da.get_next()
	while not entry.is_empty():
		if entry != "." and entry != "..":
			var src_path := res_src.path_join(entry)
			var dst_path := os_dst.path_join(entry)
			if da.current_is_dir():
				_copy_res_dir(src_path, dst_path)
			else:
				var f_in := FileAccess.open(src_path, FileAccess.READ)
				if f_in != null:
					var bytes := f_in.get_buffer(f_in.get_length())
					f_in.close()
					var f_out := FileAccess.open(dst_path, FileAccess.WRITE)
					if f_out != null:
						f_out.store_buffer(bytes)
						f_out.close()
		entry = da.get_next()
	da.list_dir_end()
