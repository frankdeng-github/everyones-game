extends SceneTree

## Automated Vulkan Forward+ GPU screenshot verification script for visual_profile.json calibration.
## Runs res://scenes/OurWorld.tscn on a real GPU viewport and captures a consistent comparison matrix:
##   - Daytime meadow/camp: Bypass vs Medium vs High
##   - Shoreline water cove (waves, caustics, shore foam, Fresnel): Bypass vs Medium vs High
##   - Nighttime camp beacon / torches / fireflies / Fresnel rim: Bypass vs Medium vs High

const DEFAULT_OUT_REL := "res://../outputs/visual-polish-20261231"


func _resolve_out_dir() -> String:
	var env_dir := OS.get_environment("VISUAL_VERIFY_OUT_DIR").strip_edges()
	if not env_dir.is_empty():
		return env_dir
	return ProjectSettings.globalize_path(DEFAULT_OUT_REL)


func _wait_frames(count: int, step_world: Node = null, step_dt: float = 0.05) -> void:
	for _i in range(count):
		if step_world != null and step_world.has_method("step"):
			step_world.step(step_dt)
		await RenderingServer.frame_post_draw


func _clear_toast(hud: Node) -> void:
	if hud == null:
		return
	var toast = hud.get("_toast_panel")
	if toast is Control:
		(toast as Control).visible = false
	hud.set("_toast_timer", 0.0)


func _save_shot(out_dir: String, prefix: String, filename: String, hud: Node) -> bool:
	_clear_toast(hud)
	await RenderingServer.frame_post_draw
	var img := get_root().get_texture().get_image()
	if img == null or img.is_empty():
		printerr("[VISUAL_VERIFY] FAIL: empty viewport image for %s" % filename)
		return false
	var path := out_dir.path_join(prefix + filename)
	var err := img.save_png(path)
	if err != OK:
		printerr("[VISUAL_VERIFY] FAIL: save_png failed (%d) -> %s" % [err, path])
		return false
	print("[VISUAL_VERIFY] Saved %s (%dx%d)" % [path, img.get_width(), img.get_height()])
	return true


func _place_camera(cam: Camera3D, eye: Vector3, target: Vector3) -> void:
	cam.global_position = eye
	cam.look_at(target, Vector3.UP)


func _sculpt_shoreline_cove(world_node: Node, base_y: int) -> Vector3:
	# Carve an open, sunlit terraced shoreline cove on the flat western meadow edge
	# (x=-28..-12, z=-16..0), keeping a clean buffer from the starter camp at (-6, -6).
	var cx := -20
	var cz := -8
	# Clear overhead air cleanly so sunlight and open sky frame the shoreline cove.
	world_node.apply_brush_box(Vector3i(cx - 10, base_y + 1, cz - 10), Vector3i(cx + 8, base_y + 18, cz + 8), "air")
	# Flat grass meadow surround at base_y, with a broad sandy shoreline collar.
	world_node.apply_brush_box(Vector3i(cx - 9, base_y - 4, cz - 9), Vector3i(cx + 8, base_y, cz + 8), "grass")
	world_node.apply_brush_box(Vector3i(cx - 7, base_y - 4, cz - 7), Vector3i(cx + 6, base_y, cz + 6), "sand")
	# Natural rocky shoreline outcrops (stone, cobblestone, coal_ore) on the far bank.
	world_node.apply_brush_box(Vector3i(cx - 6, base_y, cz - 6), Vector3i(cx - 4, base_y + 1, cz - 4), "stone")
	world_node.apply_brush_box(Vector3i(cx - 6, base_y + 1, cz - 5), Vector3i(cx - 5, base_y + 2, cz - 4), "cobblestone")
	world_node.apply_brush_box(Vector3i(cx - 4, base_y + 1, cz - 5), Vector3i(cx - 4, base_y + 1, cz - 5), "coal_ore")
	world_node.apply_brush_box(Vector3i(cx + 3, base_y, cz - 6), Vector3i(cx + 5, base_y + 1, cz - 5), "stone")
	# Plant a small stylized oak sapling/tree on the sunlit far shore to frame the horizon.
	world_node.apply_brush_box(Vector3i(cx - 7, base_y + 1, cz + 4), Vector3i(cx - 7, base_y + 4, cz + 4), "oak_log")
	world_node.apply_brush_box(Vector3i(cx - 9, base_y + 4, cz + 2), Vector3i(cx - 5, base_y + 6, cz + 6), "oak_leaves")
	# Outer shallow sand shelf (1 block deep: water at base_y, sand floor at base_y - 1).
	world_node.apply_brush_box(Vector3i(cx - 5, base_y, cz - 5), Vector3i(cx + 4, base_y, cz + 4), "water")
	# Mid terrace (2 blocks deep: water at base_y - 1..base_y).
	world_node.apply_brush_box(Vector3i(cx - 4, base_y - 1, cz - 3), Vector3i(cx + 3, base_y, cz + 3), "water")
	# Deep basin center (4 blocks deep: stone bed at base_y - 4, water at base_y - 3..base_y).
	world_node.apply_brush_box(Vector3i(cx - 2, base_y - 4, cz - 2), Vector3i(cx + 1, base_y - 4, cz + 1), "stone")
	world_node.apply_brush_box(Vector3i(cx - 2, base_y - 3, cz - 2), Vector3i(cx + 1, base_y, cz + 1), "water")
	# Small stepping-stone islet breaking the water surface to showcase wrap-around foam.
	world_node.apply_brush_box(Vector3i(cx + 1, base_y - 1, cz - 2), Vector3i(cx + 2, base_y, cz - 2), "stone")
	return Vector3(float(cx) + 0.5, float(base_y) + 0.9, float(cz) + 0.5)


func _setup_camp_accents(world_node: Node, camp_x: int, camp_y: int, camp_z: int) -> void:
	# Place exposed material samples (stone, cobblestone, coal_ore) as a low camp hearth
	# flush on the meadow surface (camp_y = top grass block), plus torches & a real camp_beacon.
	world_node.apply_brush_box(Vector3i(camp_x + 4, camp_y + 1, camp_z - 1), Vector3i(camp_x + 5, camp_y + 1, camp_z + 1), "cobblestone")
	world_node.apply_brush_box(Vector3i(camp_x + 5, camp_y + 1, camp_z - 1), Vector3i(camp_x + 5, camp_y + 2, camp_z - 1), "stone")
	world_node.apply_brush_box(Vector3i(camp_x + 5, camp_y + 2, camp_z), Vector3i(camp_x + 5, camp_y + 2, camp_z), "coal_ore")
	# Flanking torches around the starter camp courtyard for warm nighttime voxel light + bloom.
	world_node.execute_command("/setblock %d %d %d torch" % [camp_x + 3, camp_y + 1, camp_z + 2])
	world_node.execute_command("/setblock %d %d %d torch" % [camp_x + 3, camp_y + 1, camp_z - 2])
	world_node.execute_command("/setblock %d %d %d torch" % [camp_x + 5, camp_y + 3, camp_z - 1])
	# Place a real camp_beacon on an oak post via place_block command so OmniLight3D & companion register.
	world_node.execute_command("/setblock %d %d %d oak_log" % [camp_x + 4, camp_y + 2, camp_z + 1])
	world_node.execute_command("/give camp_beacon 2")
	world_node.send_command_json(JSON.stringify({
		"type": "place_block",
		"x": camp_x + 4,
		"y": camp_y + 3,
		"z": camp_z + 1,
		"item_key": "camp_beacon",
	}))


func _apply_mode(visual_env: Node, mode: String, foliage: Node3D) -> void:
	if mode == "bypass":
		visual_env.call("set_quality_tier", "medium", false)
		visual_env.call("set_bypass_polish", true)
	else:
		visual_env.call("set_bypass_polish", false)
		visual_env.call("set_quality_tier", mode, false)
	if foliage != null and foliage.has_method("mark_dirty"):
		foliage.call("mark_dirty")


func _place_hero(player: Node3D, pos: Vector3, yaw_deg: float) -> void:
	player.global_position = pos
	player.rotation.y = deg_to_rad(yaw_deg)
	var hero_holder := player.get_node_or_null("HeroModelHolder") as Node3D
	if hero_holder != null:
		hero_holder.position = Vector3.ZERO
		hero_holder.rotation.y = PI
		hero_holder.visible = true
	var hero_sprite := player.get_node_or_null("HeroSprite") as Node3D
	if hero_sprite != null:
		hero_sprite.visible = false


func _init() -> void:
	var out_dir := _resolve_out_dir()
	var prefix := OS.get_environment("VISUAL_VERIFY_PREFIX").strip_edges()
	DirAccess.make_dir_recursive_absolute(out_dir)

	var adapter := RenderingServer.get_video_adapter_name()
	var display := DisplayServer.get_name()
	print("[VISUAL_VERIFY] Display=%s Adapter=%s OutDir=%s Prefix=%s" % [display, adapter, out_dir, prefix])
	if display.to_lower().contains("headless"):
		printerr("[VISUAL_VERIFY] FAIL: Refusing to capture on headless Dummy renderer; run on real Vulkan Forward+ display.")
		quit(1)
		return

	var win := get_root()
	win.size = Vector2i(1280, 720)

	var packed := load("res://scenes/OurWorld.tscn") as PackedScene
	if packed == null:
		printerr("[VISUAL_VERIFY] FAIL: Could not load res://scenes/OurWorld.tscn")
		quit(1)
		return

	var world_root := packed.instantiate()
	var wc := world_root.get_node_or_null("WorldController")
	if wc != null:
		wc.set("use_storage", false)
		wc.set("map_preset", "sunlit_grove")
	get_root().add_child(world_root)

	var world_node := world_root.get_node_or_null("OurWorld")
	var player := world_root.get_node_or_null("PlayerRig") as Node3D
	var cursor := world_root.get_node_or_null("VoxelCursor") as Node3D
	var hud := world_root.get_node_or_null("HudLayer")
	if world_node == null or wc == null or player == null:
		printerr("[VISUAL_VERIFY] FAIL: Missing core nodes in OurWorld.tscn")
		quit(1)
		return

	# Wait for chunks to generate and upload to GPU.
	var chunks := 0
	for _i in range(240):
		world_node.step(0.05)
		await RenderingServer.frame_post_draw
		chunks = int(world_node.get_chunk_count())
		if chunks >= 25:
			break
	print("[VISUAL_VERIFY] Loaded chunks=%d verts=%d" % [chunks, int(world_node.get_total_vertices())])
	if chunks <= 0:
		printerr("[VISUAL_VERIFY] FAIL: 0 chunks generated")
		quit(1)
		return

	# Freeze PlayerRig motion/interpolation so the 3D Hero stays crisply placed in frame.
	player.set_process(false)
	player.set_physics_process(false)
	player.set_process_input(false)
	player.set_process_unhandled_input(false)
	if cursor != null:
		cursor.visible = false

	# get_surface_height returns first air block above solid surface, so top grass block is surface_y - 1.
	var camp_x := -6
	var camp_z := -6
	var air_y := int(world_node.get_surface_height(0, 0))
	var base_y := (air_y - 1) if air_y >= 5 else 18
	print("[VISUAL_VERIFY] Camp plateau grass_y=%d (air_y=%d)" % [base_y, air_y])

	# Build camp material accents, torches, real beacon + open terraced shoreline cove.
	_setup_camp_accents(world_node, camp_x, base_y, camp_z)
	var cove_center := _sculpt_shoreline_cove(world_node, base_y)
	_place_hero(player, Vector3(0.6, float(base_y) + 1.0, -2.0), 42.0)

	# Wait for edited chunks, voxel lighting, OmniLight3D beacon, & water meshes to upload cleanly.
	await _wait_frames(36, world_node, 0.05)
	print("[VISUAL_VERIFY] Post-sculpt chunks=%d translucent_chunks=%d beacons=%d" % [
		int(world_node.get_chunk_count()),
		int(world_node.get_translucent_chunk_count()),
		int(wc.call("get_beacon_light_count")),
	])

	var visual_env: Node = wc.call("get_visual_env")
	var foliage: Node3D = wc.call("get_foliage_instancer")
	if visual_env == null:
		printerr("[VISUAL_VERIFY] FAIL: VisualEnvironmentController missing")
		quit(1)
		return

	# Dedicated deterministic capture camera.
	var cam := Camera3D.new()
	cam.name = "VisualVerifyCamera"
	cam.fov = 66.0
	cam.near = 0.1
	cam.far = 260.0
	world_root.add_child(cam)
	cam.current = true

	var ok := true

	# =========================================================================
	# 1. DAYTIME MEADOW / CAMP (Bypass vs Medium vs High)
	# =========================================================================
	world_node.execute_command("/time set 2800")
	await _wait_frames(18, world_node, 0.05)
	_place_camera(
		cam,
		Vector3(7.4, float(base_y) + 5.0, 6.8),
		Vector3(-2.4, float(base_y) + 2.1, -3.8)
	)
	for mode in ["bypass", "medium", "high"]:
		_apply_mode(visual_env, mode, foliage)
		await _wait_frames(24, world_node, 0.05)
		ok = (await _save_shot(out_dir, prefix, "01_day_camp_%s.png" % mode, hud)) and ok

	# =========================================================================
	# 2. SHORELINE WATER VIEW (Waves, Caustics, Shore Foam, Fresnel)
	# =========================================================================
	world_node.execute_command("/time set 3200")
	_place_camera(
		cam,
		Vector3(cove_center.x + 6.8, float(base_y) + 3.4, cove_center.z + 7.2),
		Vector3(cove_center.x - 1.6, float(base_y) + 0.2, cove_center.z - 1.8)
	)
	for mode in ["bypass", "medium", "high"]:
		_apply_mode(visual_env, mode, foliage)
		await _wait_frames(28, world_node, 0.05)
		ok = (await _save_shot(out_dir, prefix, "02_shoreline_water_%s.png" % mode, hud)) and ok

	# =========================================================================
	# 3. NIGHTTIME CAMP BEACON / TORCHES / FIREFLIES / FRESNEL RIM
	# =========================================================================
	world_node.execute_command("/time set midnight")
	# Place the 3D Hero cleanly in the warm camp courtyard (clear of the village elder & hotbar).
	_place_hero(player, Vector3(-0.6, float(base_y) + 1.0, -2.6), 36.0)
	_place_camera(
		cam,
		Vector3(1.8, float(base_y) + 3.2, 4.8),
		Vector3(-2.8, float(base_y) + 2.0, -4.4)
	)
	# Wait real wall-clock time so CampFireflies GPUParticles3D emit & drift visibly across the courtyard.
	_apply_mode(visual_env, "medium", foliage)
	await create_timer(2.2).timeout
	await _wait_frames(24, world_node, 0.05)
	for mode in ["bypass", "medium", "high"]:
		_apply_mode(visual_env, mode, foliage)
		await _wait_frames(28, world_node, 0.05)
		ok = (await _save_shot(out_dir, prefix, "03_night_camp_%s.png" % mode, hud)) and ok

	print("[VISUAL_VERIFY] DONE ok=%s foliage_instances=%d" % [
		str(ok),
		int(foliage.call("get_active_instance_count")) if foliage != null and foliage.has_method("get_active_instance_count") else 0,
	])
	world_root.queue_free()
	await process_frame
	await process_frame
	quit(0 if ok else 1)
