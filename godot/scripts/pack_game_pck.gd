extends SceneTree

func _init() -> void:
	var src_dir: String = OS.get_environment("EG_PCK_SRC_DIR").strip_edges()
	var out_path: String = OS.get_environment("EG_PCK_OUT_PATH").strip_edges()

	if src_dir.is_empty() or out_path.is_empty():
		printerr("[pack_game_pck] EG_PCK_SRC_DIR and EG_PCK_OUT_PATH must be set")
		quit(1)
		return

	if not DirAccess.dir_exists_absolute(src_dir):
		printerr("[pack_game_pck] Source directory does not exist: %s" % src_dir)
		quit(1)
		return

	var packer := PCKPacker.new()
	var err := packer.pck_start(out_path)
	if err != OK:
		printerr("[pack_game_pck] pck_start failed (%d): %s" % [err, out_path])
		quit(1)
		return

	var count := _add_dir_recursive(packer, src_dir, "")
	if count < 0:
		quit(1)
		return

	err = packer.flush(true)
	if err != OK:
		printerr("[pack_game_pck] flush failed (%d)" % err)
		quit(1)
		return

	print("[pack_game_pck] Packed %d files into %s" % [count, out_path])
	quit(0)


func _add_dir_recursive(packer: PCKPacker, base_dir: String, rel_prefix: String) -> int:
	var current_dir := base_dir if rel_prefix.is_empty() else base_dir.path_join(rel_prefix)
	var da := DirAccess.open(current_dir)
	if da == null:
		printerr("[pack_game_pck] Cannot open dir: %s" % current_dir)
		return -1

	var total := 0
	da.list_dir_begin()
	var entry := da.get_next()
	while not entry.is_empty():
		if entry == "." or entry == "..":
			entry = da.get_next()
			continue
		var rel_path := entry if rel_prefix.is_empty() else rel_prefix.path_join(entry)
		var abs_path := base_dir.path_join(rel_path)
		if da.current_is_dir():
			var sub := _add_dir_recursive(packer, base_dir, rel_path)
			if sub < 0:
				da.list_dir_end()
				return -1
			total += sub
		else:
			var pck_path := "res://game_data/" + rel_path.replace("\\", "/")
			var err := packer.add_file(pck_path, abs_path)
			if err != OK:
				printerr("[pack_game_pck] add_file failed (%d): %s" % [err, pck_path])
				da.list_dir_end()
				return -1
			total += 1
		entry = da.get_next()
	da.list_dir_end()
	return total
