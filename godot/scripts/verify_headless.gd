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
	_cleanup_dir(save_dir)
	DirAccess.make_dir_recursive_absolute(save_dir)

	var main_scene := load("res://scenes/OurWorld.tscn") as PackedScene
	if main_scene == null:
		printerr("[HEADLESS_VERIFY] FAIL: Could not load res://scenes/OurWorld.tscn")
		_cleanup_dir(save_dir)
		quit(1)
		return

	var model_loader := preload("res://scripts/entities/entity_model_loader.gd")
	var hero_3d := model_loader.load_model("hero")
	if hero_3d == null:
		printerr("[HEADLESS_VERIFY] FAIL: EntityModelLoader.load_model('hero') returned null")
		_cleanup_dir(save_dir)
		quit(1)
		return
	if absf(model_loader.stride_for_height(1.8) - 1.08) >= 0.001 or absf(model_loader.stride_for_height(0.5) - 0.6) >= 0.001 or absf(model_loader.stride_for_height(3.5) - 1.6) >= 0.001:
		printerr("[HEADLESS_VERIFY] FAIL: stride_for_height clamp mismatch")
		hero_3d.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	if absf(model_loader.advance_walk_phase(0.0, 0.54, 1.8) - PI * 0.5) >= 0.001 or absf(model_loader.advance_walk_phase(0.25, 0.0, 1.8) - 0.25) >= 0.001:
		printerr("[HEADLESS_VERIFY] FAIL: advance_walk_phase mismatch")
		hero_3d.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	var leg_l := hero_3d.find_child("LegL", true, false) as Node3D
	var leg_r := hero_3d.find_child("LegR", true, false) as Node3D
	if leg_l == null or leg_r == null:
		printerr("[HEADLESS_VERIFY] FAIL: hero model missing LegL/LegR")
		hero_3d.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	var model_stride: float = model_loader.stride_for_model(hero_3d, 1.8, 0.72)
	if model_stride < 0.75 or model_stride > 1.0:
		printerr("[HEADLESS_VERIFY] FAIL: stride_for_model out of realistic range: %f" % model_stride)
		hero_3d.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	var arm_l := hero_3d.find_child("ArmL", true, false) as Node3D
	var arm_r := hero_3d.find_child("ArmR", true, false) as Node3D
	var torso_n := hero_3d.find_child("Torso", true, false) as Node3D
	var head_n := hero_3d.find_child("Head", true, false) as Node3D
	model_loader.animate_model(hero_3d, 0.5, true, false, false, PI * 0.5, 1.0)
	if absf(leg_l.rotation.x - 0.72) >= 0.02 or absf(leg_r.rotation.x + 0.72) >= 0.02 or (torso_n != null and absf(torso_n.rotation.y) < 0.03):
		printerr("[HEADLESS_VERIFY] FAIL: animate_model moving swing/torso twist mismatch leg_l=%f leg_r=%f torso_y=%f" % [leg_l.rotation.x, leg_r.rotation.x, torso_n.rotation.y if torso_n else 0.0])
		hero_3d.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	model_loader.animate_model(hero_3d, 0.5, false, false, false, PI * 0.5, 0.0)
	if absf(leg_l.rotation.x) >= 0.001 or absf(leg_r.rotation.x) >= 0.001 or (arm_l != null and arm_l.rotation.z <= 0.02):
		printerr("[HEADLESS_VERIFY] FAIL: animate_model idle pose mismatch leg_l=%f leg_r=%f arm_l.z=%f" % [leg_l.rotation.x, leg_r.rotation.x, arm_l.rotation.z if arm_l else 0.0])
		hero_3d.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	# Natural restrained Minecraft-style jump (no overhead Mario punch) + smooth blend_delta check.
	model_loader.animate_model(hero_3d, 0.5, false, false, false, 0.0, 0.0, "", true, 7.0)
	if arm_r == null or arm_l == null or arm_r.rotation.x <= -1.2 or leg_l.rotation.x >= -0.1 or leg_r.rotation.x <= 0.05:
		printerr("[HEADLESS_VERIFY] FAIL: animate_model natural jump pose mismatch arm_r=%f leg_l=%f leg_r=%f" % [
			arm_r.rotation.x if arm_r else 0.0,
			leg_l.rotation.x,
			leg_r.rotation.x,
		])
		hero_3d.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	var jump_leg_l := leg_l.rotation.x
	model_loader.animate_model(hero_3d, 0.5, false, false, false, 0.0, 0.0, "", false, 0.0, 0.016)
	if absf(leg_l.rotation.x) < 0.02 or absf(leg_l.rotation.x) >= absf(jump_leg_l):
		printerr("[HEADLESS_VERIFY] FAIL: animate_model blend_delta did not smoothly interpolate: prev=%f cur=%f" % [jump_leg_l, leg_l.rotation.x])
		hero_3d.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	# Sneak crouch + unified action swing + head look-at checks.
	model_loader.animate_model(hero_3d, 0.5, false, false, false, 0.0, 0.0, "", false, 0.0, 0.0, {
		"is_sneaking": true,
		"swing_progress": 0.25,
		"head_yaw": 0.45,
		"head_pitch": -0.20,
		"land_impact": 0.5,
	})
	if hero_3d.position.y >= -0.15 or (torso_n != null and torso_n.rotation.x < 0.35) or arm_r.rotation.x >= -1.0 or (head_n != null and absf(head_n.rotation.y - 0.45) > 0.02):
		printerr("[HEADLESS_VERIFY] FAIL: animate_model sneak/swing/head_aim mismatch root_y=%f torso_x=%f arm_r_x=%f head_y=%f" % [
			hero_3d.position.y,
			torso_n.rotation.x if torso_n else 0.0,
			arm_r.rotation.x,
			head_n.rotation.y if head_n else 0.0,
		])
		hero_3d.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	model_loader.animate_model(hero_3d, 0.5, false, false, false, 0.0, 0.0, "", false, 0.0)
	if (torso_n != null and (absf(torso_n.rotation.y) >= 0.001 or absf(torso_n.rotation.z) >= 0.001)):
		printerr("[HEADLESS_VERIFY] FAIL: animate_model grounded reset mismatch torso=%s" % str(torso_n.rotation))
		hero_3d.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	model_loader.animate_model(hero_3d, 0.25, true, false, false, 0.0, 1.0, "swim")
	if hero_3d.rotation.x <= 1.0 or (head_n != null and head_n.rotation.x >= -0.5) or hero_3d.position.z >= -0.3:
		printerr("[HEADLESS_VERIFY] FAIL: animate_model swim pose mismatch root_rx=%f head_rx=%f root_z=%f" % [hero_3d.rotation.x, head_n.rotation.x if head_n else 0.0, hero_3d.position.z])
		hero_3d.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	model_loader.animate_model(hero_3d, 0.25, false, false, false, 0.0, 0.0, "tread")
	if absf(hero_3d.rotation.x) >= 0.2 or arm_l.rotation.z <= 0.7 or absf(hero_3d.position.z) >= 0.001:
		printerr("[HEADLESS_VERIFY] FAIL: animate_model tread pose mismatch root_rx=%f arm_l_rz=%f root_z=%f" % [hero_3d.rotation.x, arm_l.rotation.z, hero_3d.position.z])
		hero_3d.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	model_loader.animate_model(hero_3d, 0.25, true, false, false, 0.0, 0.65, "wade", true, 5.4)
	if arm_r.rotation.x <= -1.5 or hero_3d.rotation != Vector3.ZERO:
		printerr("[HEADLESS_VERIFY] FAIL: animate_model wade hop must not trigger jump arm_r=%f root_rot=%s" % [arm_r.rotation.x, str(hero_3d.rotation)])
		hero_3d.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	model_loader.animate_model(hero_3d, 0.5, false, false, false, 0.0, 0.0, "", false, 0.0)
	if hero_3d.rotation != Vector3.ZERO or absf(hero_3d.position.z) >= 0.001 or absf(leg_l.rotation.z) >= 0.001:
		printerr("[HEADLESS_VERIFY] FAIL: animate_model post-water reset mismatch root_rot=%s root_z=%f leg_l_rz=%f" % [str(hero_3d.rotation), hero_3d.position.z, leg_l.rotation.z])
		hero_3d.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	hero_3d.queue_free()

	# Water depth classification tests (1-block shallow vs >=2-block deep)
	var player_ctrl := preload("res://scripts/player/player_controller.gd")
	if (
		player_ctrl.classify_water_mode(false, false, 0, 0.0) != "dry"
		or player_ctrl.classify_water_mode(true, false, 1, 1.0) != "shallow"
		or player_ctrl.classify_water_mode(true, false, 2, 1.15) != "deep"
		or player_ctrl.classify_water_mode(true, false, 2, 0.98) != "deep"
		or player_ctrl.classify_water_mode(true, false, 2, 0.50) != "shallow"
		or player_ctrl.classify_water_mode(false, true, 2, 1.60) != "deep"
	):
		printerr("[HEADLESS_VERIFY] FAIL: PlayerController.classify_water_mode mismatch")
		_cleanup_dir(save_dir)
		quit(1)
		return

	# Dual-mode AnimationPlayer test (synonym resolution, crossfade, hurt_flash, jump, swim, tread, wade, custom clip, duplicate independence)
	var sample_clips := PackedStringArray(["Standing", "Sprint", "Jump_Arc", "Swim_Cycle", "Tread_Water", "Sword_Slash", "HitReact", "wave"])
	if model_loader.resolve_clip_name(sample_clips, "idle") != "Standing" or model_loader.resolve_clip_name(sample_clips, "run") != "Sprint" or model_loader.resolve_clip_name(sample_clips, "swim") != "Swim_Cycle" or model_loader.resolve_clip_name(sample_clips, "tread") != "Tread_Water" or model_loader.resolve_clip_name(sample_clips, "attack") != "Sword_Slash" or model_loader.resolve_clip_name(sample_clips, "hurt") != "HitReact":
		printerr("[HEADLESS_VERIFY] FAIL: resolve_clip_name synonym mismatch")
		_cleanup_dir(save_dir)
		quit(1)
		return

	var anim_a := Node3D.new()
	var anim_mesh := MeshInstance3D.new()
	anim_a.add_child(anim_mesh)
	var anim_player := AnimationPlayer.new()
	anim_player.name = "AnimationPlayer"
	var anim_lib := AnimationLibrary.new()
	for cname in sample_clips:
		var a := Animation.new()
		a.length = 1.0
		anim_lib.add_animation(cname, a)
	anim_player.add_animation_library("", anim_lib)
	anim_a.add_child(anim_player)

	var anim_b := anim_a.duplicate() as Node3D
	var ap_b := anim_b.find_child("AnimationPlayer", true, false) as AnimationPlayer

	model_loader.animate_model(anim_a, 0.5, false, false, false)
	if String(anim_player.current_animation) != "Standing":
		printerr("[HEADLESS_VERIFY] FAIL: AnimationPlayer idle synonym mismatch got=%s" % String(anim_player.current_animation))
		anim_a.queue_free()
		anim_b.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	model_loader.animate_model(anim_b, 0.5, true, false, false)
	if String(ap_b.current_animation) != "Sprint" or String(anim_player.current_animation) != "Standing":
		printerr("[HEADLESS_VERIFY] FAIL: AnimationPlayer duplicate/walk->run fallback mismatch a=%s b=%s" % [String(anim_player.current_animation), String(ap_b.current_animation)])
		anim_a.queue_free()
		anim_b.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	model_loader.animate_model(anim_a, 0.5, false, true, false)
	if String(anim_player.current_animation) != "Sword_Slash":
		printerr("[HEADLESS_VERIFY] FAIL: AnimationPlayer attack synonym mismatch got=%s" % String(anim_player.current_animation))
		anim_a.queue_free()
		anim_b.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	model_loader.animate_model(anim_a, 0.5, false, false, true)
	if String(anim_player.current_animation) != "HitReact" or anim_mesh.material_override == null:
		printerr("[HEADLESS_VERIFY] FAIL: AnimationPlayer hurt_flash mismatch got=%s" % String(anim_player.current_animation))
		anim_a.queue_free()
		anim_b.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	model_loader.animate_model(anim_a, 0.6, false, false, false)
	if String(anim_player.current_animation) != "Standing" or anim_mesh.material_override != null:
		printerr("[HEADLESS_VERIFY] FAIL: AnimationPlayer hurt_flash clear mismatch got=%s" % String(anim_player.current_animation))
		anim_a.queue_free()
		anim_b.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	model_loader.animate_model(anim_a, 0.7, false, false, false, NAN, -1.0, "", true, 6.0)
	if String(anim_player.current_animation) != "Jump_Arc":
		printerr("[HEADLESS_VERIFY] FAIL: AnimationPlayer airborne jump mismatch got=%s" % String(anim_player.current_animation))
		anim_a.queue_free()
		anim_b.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	model_loader.animate_model(anim_a, 0.72, true, false, false, NAN, 1.0, "swim")
	if String(anim_player.current_animation) != "Swim_Cycle":
		printerr("[HEADLESS_VERIFY] FAIL: AnimationPlayer swim synonym mismatch got=%s" % String(anim_player.current_animation))
		anim_a.queue_free()
		anim_b.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	model_loader.animate_model(anim_a, 0.74, false, false, false, NAN, 0.0, "tread")
	if String(anim_player.current_animation) != "Tread_Water":
		printerr("[HEADLESS_VERIFY] FAIL: AnimationPlayer tread synonym mismatch got=%s" % String(anim_player.current_animation))
		anim_a.queue_free()
		anim_b.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	model_loader.animate_model(anim_a, 0.76, false, false, false, NAN, 0.0, "wade", true, 5.4)
	if String(anim_player.current_animation) != "Standing":
		printerr("[HEADLESS_VERIFY] FAIL: AnimationPlayer wade airborne must not play jump got=%s" % String(anim_player.current_animation))
		anim_a.queue_free()
		anim_b.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	model_loader.animate_model(anim_a, 0.8, false, false, false, NAN, -1.0, "wave")
	if String(anim_player.current_animation) != "wave":
		printerr("[HEADLESS_VERIFY] FAIL: AnimationPlayer custom clip override mismatch got=%s" % String(anim_player.current_animation))
		anim_a.queue_free()
		anim_b.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	anim_a.queue_free()
	anim_b.queue_free()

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

	# Water must be rendered on its own translucent surface/material (not mixed with opaque terrain)
	if not world_node.has_method("set_water_material") or not world_node.has_method("get_translucent_chunk_count"):
		printerr("[HEADLESS_VERIFY] FAIL: OurWorld missing set_water_material / get_translucent_chunk_count")
		_cleanup_dir(save_dir)
		quit(1)
		return
	if wc._water_material == null or wc._water_material.shader == null or not wc._water_material.shader.resource_path.ends_with("voxel_water.gdshader"):
		printerr("[HEADLESS_VERIFY] FAIL: WorldController did not build dedicated water material")
		_cleanup_dir(save_dir)
		quit(1)
		return

	# AudioManager E2E assertions on OurWorld.tscn (after _ready() has run)
	var audio_mgr := root_node.get_node_or_null("AudioManager")
	if audio_mgr == null:
		printerr("[HEADLESS_VERIFY] FAIL: Missing AudioManager in OurWorld.tscn")
		_cleanup_dir(save_dir)
		quit(1)
		return
	if audio_mgr.get_loaded_cues().size() < 8 or not audio_mgr.has_cue("block_break") or not audio_mgr.has_cue("ui_click") or not audio_mgr.has_cue("ambient_grove"):
		printerr("[HEADLESS_VERIFY] FAIL: AudioManager missing expected cues: %s" % str(audio_mgr.get_loaded_cues()))
		_cleanup_dir(save_dir)
		quit(1)
		return
	if not (audio_mgr.get_cue_stream("block_break") is AudioStreamRandomizer):
		printerr("[HEADLESS_VERIFY] FAIL: expected block_break to be wrapped in AudioStreamRandomizer")
		_cleanup_dir(save_dir)
		quit(1)
		return
	if not audio_mgr.play_sfx("ui_click") or not audio_mgr.play_sfx_3d("block_break", Vector3(1, 2, 3)) or not audio_mgr.play_ambient("ambient_grove"):
		printerr("[HEADLESS_VERIFY] FAIL: AudioManager play_sfx / play_sfx_3d / play_ambient failed")
		_cleanup_dir(save_dir)
		quit(1)
		return
	audio_mgr.stop_ambient()

	var audio_cfg_path := save_dir.path_join("audio_settings_test.json")
	audio_mgr.set_master_volume(0.6)
	audio_mgr.set_sfx_volume(0.5)
	audio_mgr.set_ambient_volume(0.4)
	if not audio_mgr.save_settings(audio_cfg_path):
		printerr("[HEADLESS_VERIFY] FAIL: AudioManager.save_settings failed")
		_cleanup_dir(save_dir)
		quit(1)
		return
	audio_mgr.set_muted(true)
	if audio_mgr.play_sfx("ui_click"):
		printerr("[HEADLESS_VERIFY] FAIL: muted AudioManager should suppress play_sfx")
		_cleanup_dir(save_dir)
		quit(1)
		return
	audio_mgr.set_master_volume(1.0)
	audio_mgr.set_muted(false)
	if not audio_mgr.load_settings(audio_cfg_path) or absf(audio_mgr.get_master_volume() - 0.6) > 0.01 or absf(audio_mgr.get_sfx_volume() - 0.5) > 0.01 or absf(audio_mgr.get_ambient_volume() - 0.4) > 0.01:
		printerr("[HEADLESS_VERIFY] FAIL: AudioManager.load_settings round-trip mismatch: %s" % str(audio_mgr.get_audio_settings()))
		_cleanup_dir(save_dir)
		quit(1)
		return
	audio_mgr.set_master_volume(1.0)
	audio_mgr.set_sfx_volume(1.0)
	audio_mgr.set_ambient_volume(1.0)

	# 3-tier sound binding resolution assertions (override -> material sound_group -> global fallback)
	var oak_break_cue: String = audio_mgr.resolve_block_cue("oak_log", "break")
	var beacon_place_cue: String = audio_mgr.resolve_block_cue("camp_beacon", "place")
	var fallback_break_cue: String = audio_mgr.resolve_block_cue("nonexistent_block", "break")
	var sword_hit_cue: String = audio_mgr.resolve_item_cue("stone_sword", "hit")
	var planks_place_cue: String = audio_mgr.resolve_item_cue("planks", "place")
	var golem_hurt_cue: String = audio_mgr.resolve_entity_cue("stone_golem", "hurt")
	if oak_break_cue != "wood_break" or beacon_place_cue != "beacon_chime" or fallback_break_cue != "block_break" or sword_hit_cue != "sword_stone_hit" or planks_place_cue != "wood_place" or golem_hurt_cue != "golem_hurt":
		printerr("[HEADLESS_VERIFY] FAIL: 3-tier audio resolution mismatch oak=%s beacon=%s fallback=%s sword=%s planks=%s golem=%s" % [
			oak_break_cue, beacon_place_cue, fallback_break_cue, sword_hit_cue, planks_place_cue, golem_hurt_cue
		])
		_cleanup_dir(save_dir)
		quit(1)
		return
	if not audio_mgr.play_block_sfx("oak_log", "break") or not audio_mgr.play_item_sfx("stone_sword", "hit") or not audio_mgr.play_entity_sfx("stone_golem", "hurt"):
		printerr("[HEADLESS_VERIFY] FAIL: play_block_sfx / play_item_sfx / play_entity_sfx returned false")
		_cleanup_dir(save_dir)
		quit(1)
		return

	# VisualEnvironmentController, Quality Tiers, Live Tuning Round-Trip, Hit Stop & BGM checks
	var venv: Node = wc.call("get_visual_env") if wc.has_method("get_visual_env") else null
	if venv == null:
		printerr("[HEADLESS_VERIFY] FAIL: WorldController missing VisualEnvironmentController")
		_cleanup_dir(save_dir)
		quit(1)
		return
	var base_vp: Dictionary = venv.call("get_profile")
	if str(base_vp.get("preset_name", "")) != "sunlit_cedar" or str(venv.call("get_effective_quality_tier")) != "medium":
		printerr("[HEADLESS_VERIFY] FAIL: Unexpected default visual_profile: %s" % str(base_vp))
		_cleanup_dir(save_dir)
		quit(1)
		return
	for tier in ["low", "high", "medium"]:
		venv.call("set_quality_tier", tier, false)
		if str(venv.call("get_effective_quality_tier")) != tier:
			printerr("[HEADLESS_VERIFY] FAIL: Quality tier switch failed for %s" % tier)
			_cleanup_dir(save_dir)
			quit(1)
			return
	var hud_node := root_node.get_node_or_null("HudLayer")
	var vtp: Variant = hud_node.call("get_visual_tuning_panel") if (hud_node != null and hud_node.has_method("get_visual_tuning_panel")) else null
	if vtp == null:
		printerr("[HEADLESS_VERIFY] FAIL: HudLayer missing VisualTuningPanel")
		_cleanup_dir(save_dir)
		quit(1)
		return
	vtp.call("bind_controller", venv)
	vtp.call("set_field", "post_process", "exposure", 1.16)
	var vp_save_path := save_dir.path_join("visual_profile_roundtrip.json")
	var vp_save_res: Dictionary = vtp.call("save_to_project", vp_save_path)
	if not bool(vp_save_res.get("ok", false)) or not FileAccess.file_exists(vp_save_path):
		printerr("[HEADLESS_VERIFY] FAIL: VisualTuningPanel save_to_project failed: %s" % str(vp_save_res))
		_cleanup_dir(save_dir)
		quit(1)
		return
	var vp_file := FileAccess.open(vp_save_path, FileAccess.READ)
	var vp_reparsed: Variant = JSON.parse_string(vp_file.get_as_text()) if vp_file != null else null
	if vp_file != null:
		vp_file.close()
	if typeof(vp_reparsed) != TYPE_DICTIONARY or absf(float(((vp_reparsed as Dictionary).get("post_process", {}) as Dictionary).get("exposure", 0.0)) - 1.16) > 0.001:
		printerr("[HEADLESS_VERIFY] FAIL: VisualTuningPanel saved JSON mismatch")
		_cleanup_dir(save_dir)
		quit(1)
		return

	# Unified Esc/F4 panel tab switching, draggable UI scale slider (80%-250%) & weather command checks
	vtp.call("set_ui_scale", 0.90, false)
	var small_font_sz: int = int(vtp.call("get_body_font_size"))
	vtp.call("set_ui_scale", 1.80, false)
	var large_font_sz: int = int(vtp.call("get_body_font_size"))
	vtp.call("set_floating_rect", Vector2(40.0, 40.0), Vector2(820.0, 620.0))
	var resized_sz: Vector2 = vtp.size
	if resized_sz.x < 400.0 or resized_sz.y < 340.0 or large_font_sz <= small_font_sz:
		printerr("[HEADLESS_VERIFY] FAIL: VisualTuningPanel scaling mismatch size=%s font %d->%d" % [str(resized_sz), small_font_sz, large_font_sz])
		_cleanup_dir(save_dir)
		quit(1)
		return
	vtp.call("set_active_tab", 0)
	if int(vtp.call("get_active_tab")) != 0:
		printerr("[HEADLESS_VERIFY] FAIL: Unified Esc/F4 panel failed to switch to game tab 0")
		_cleanup_dir(save_dir)
		quit(1)
		return
	vtp.call("set_active_tab", 1)
	if int(vtp.call("get_active_tab")) != 1:
		printerr("[HEADLESS_VERIFY] FAIL: Unified Esc/F4 panel failed to switch to visual tab 1")
		_cleanup_dir(save_dir)
		quit(1)
		return
	vtp.call("reset_floating_layout")
	var reset_sz: Vector2 = vtp.size
	if reset_sz.x < 400.0 or reset_sz.y < 340.0:
		printerr("[HEADLESS_VERIFY] FAIL: VisualTuningPanel reset_floating_layout size too small: %s" % str(reset_sz))
		_cleanup_dir(save_dir)
		quit(1)
		return
	var weather_res = JSON.parse_string(world_node.execute_command("/weather rain 20"))
	if typeof(weather_res) != TYPE_DICTIONARY or not bool(weather_res.get("ok", false)):
		printerr("[HEADLESS_VERIFY] FAIL: /weather rain 20 failed: %s" % str(weather_res))
		_cleanup_dir(save_dir)
		quit(1)
		return
	world_node.execute_command("/weather clear")
	var srv_before_spots: int = int(world_node.get_server_loaded_chunk_count())
	var grass_spots: PackedVector3Array = world_node.call("get_loaded_surface_spots", 0, 0, 20, "grass")
	var srv_after_spots: int = int(world_node.get_server_loaded_chunk_count())
	if grass_spots.is_empty() or srv_after_spots != srv_before_spots:
		printerr("[HEADLESS_VERIFY] FAIL: get_loaded_surface_spots count=%d srv_chunks %d->%d" % [grass_spots.size(), srv_before_spots, srv_after_spots])
		_cleanup_dir(save_dir)
		quit(1)
		return

	# Presentation-only Hit Stop must activate without altering Engine.time_scale
	if player.has_method("trigger_hit_stop"):
		player.call("trigger_hit_stop", 1.0)
		if not bool(player.call("is_hit_stop_active")) or absf(Engine.time_scale - 1.0) > 0.001:
			printerr("[HEADLESS_VERIFY] FAIL: Hit Stop check failed (active=%s time_scale=%s)" % [str(player.call("is_hit_stop_active")), str(Engine.time_scale)])
			_cleanup_dir(save_dir)
			quit(1)
			return

	# Volume-preserving Squash & Stretch + Secondary Motion spring check
	var feel_root := Node3D.new()
	var feel_cape := Node3D.new()
	feel_cape.name = "Cape"
	feel_root.add_child(feel_cape)
	model_loader.animate_model(feel_root, 0.2, true, false, false, 0.5, 1.0, "", false, 0.0, 0.03, {"jump_stretch": 1.0, "squash_stretch_strength": 1.0, "secondary_motion_strength": 1.0})
	if feel_root.scale.y <= 1.05 or feel_root.scale.x >= 0.99 or absf(feel_cape.rotation.x) < 0.001:
		printerr("[HEADLESS_VERIFY] FAIL: Squash & Stretch / Secondary Motion check failed scale=%s cape_rot=%s" % [str(feel_root.scale), str(feel_cape.rotation)])
		feel_root.queue_free()
		_cleanup_dir(save_dir)
		quit(1)
		return
	feel_root.queue_free()

	# BGM volume round-trip & world music state safety check
	audio_mgr.set_bgm_volume(0.45)
	if not audio_mgr.save_settings(audio_cfg_path) or not audio_mgr.load_settings(audio_cfg_path) or absf(audio_mgr.get_bgm_volume() - 0.45) > 0.01:
		printerr("[HEADLESS_VERIFY] FAIL: AudioManager bgm_volume round-trip mismatch")
		_cleanup_dir(save_dir)
		quit(1)
		return
	audio_mgr.update_world_music_state(0.2, false)
	audio_mgr.set_bgm_volume(0.75)

	var hud_initial := root_node.get_node_or_null("HudLayer")
	if hud_initial != null and hud_initial.has_method("open_menu") and hud_initial.has_method("close_all_modals"):
		hud_initial.open_menu()
		hud_initial.close_all_modals()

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

	for i in range(30):
		if player.hotbar_items.has("camp_beacon"):
			break
		await process_frame
	if not player.hotbar_items.has("camp_beacon") or player.hotbar_items.has("<null>"):
		printerr("[HEADLESS_VERIFY] FAIL: hotbar_items not synced cleanly: %s" % str(player.hotbar_items))
		_cleanup_dir(save_dir)
		quit(1)
		return

	var hit: Dictionary = world_node.raycast_voxel(6.5, 40.0, 8.5, 0.0, -1.0, 0.0, 60.0)
	if not hit.get("hit", false):
		printerr("[HEADLESS_VERIFY] FAIL: raycast_voxel did not hit solid ground")
		_cleanup_dir(save_dir)
		quit(1)
		return
	if str(hit.get("block_key", "")).is_empty() or not world_node.has_method("get_block_key_at") or str(world_node.get_block_key_at(int(hit.get("x", 6)), int(hit.get("y", 16)), int(hit.get("z", 8)))).is_empty():
		printerr("[HEADLESS_VERIFY] FAIL: raycast_voxel.block_key or get_block_key_at missing: %s" % str(hit))
		_cleanup_dir(save_dir)
		quit(1)
		return

	var hx := int(hit.get("x", 6))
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

	# M3 E2E: /summon stone_golem, /give stone_sword, player_attack -> cobblestone drop
	var cobble_before := _count_item(parsed_after, "cobblestone")
	var summon_golem = JSON.parse_string(world_node.execute_command("/summon stone_golem 3 20 3"))
	if typeof(summon_golem) != TYPE_DICTIONARY or not summon_golem.get("ok", false):
		printerr("[HEADLESS_VERIFY] FAIL: /summon stone_golem failed: %s" % str(summon_golem))
		_cleanup_dir(save_dir)
		quit(1)
		return
	for i in range(5):
		await process_frame

	var snap_golem = JSON.parse_string(world_node.get_snapshot_json())
	var golem_id: int = -1
	var golem_pos := Vector3(3.0, 20.0, 3.0)
	for ent in snap_golem.get("entities", []):
		if typeof(ent) == TYPE_DICTIONARY and str(ent.get("entity_key", "")) == "stone_golem":
			golem_id = int(ent.get("id", -1))
			golem_pos = Vector3(float(ent.get("x", 3.0)), float(ent.get("y", 20.0)), float(ent.get("z", 3.0)))
			break
	if golem_id < 0:
		printerr("[HEADLESS_VERIFY] FAIL: stone_golem not found in snapshot entities")
		_cleanup_dir(save_dir)
		quit(1)
		return

	var give_sword = JSON.parse_string(world_node.execute_command("/give stone_sword 1"))
	if typeof(give_sword) != TYPE_DICTIONARY or not give_sword.get("ok", false):
		printerr("[HEADLESS_VERIFY] FAIL: /give stone_sword 1 failed")
		_cleanup_dir(save_dir)
		quit(1)
		return
	for i in range(5):
		await process_frame

	var sword_slot: int = player.hotbar_items.find("stone_sword")
	if sword_slot >= 0:
		player.select_hotbar_slot(sword_slot)
	for _charge_i in range(14):
		world_node.step(0.05)

	# Move player near stone_golem and attack until defeated (respecting 1.6/s sword cooldown & i-frames)
	var p_pos: Vector3 = player.global_position
	var aim_dir := (golem_pos - p_pos).normalized()
	if aim_dir.length_squared() < 0.01:
		aim_dir = Vector3(0.0, 0.0, 1.0)
	var golem_defeated := false
	for attempt in range(16):
		var origin := Vector3(golem_pos.x - aim_dir.x * 1.5, golem_pos.y + 0.8, golem_pos.z - aim_dir.z * 1.5)
		var dir := (Vector3(golem_pos.x, golem_pos.y + 0.8, golem_pos.z) - origin).normalized()
		world_node.send_command_json(JSON.stringify({
			"type": "player_attack",
			"origin": [origin.x, origin.y, origin.z],
			"dir": [dir.x, dir.y, dir.z],
			"max_dist": 4.5,
		}))
		for _step_i in range(14):
			world_node.step(0.05)
		await process_frame
		var s_chk = JSON.parse_string(world_node.get_snapshot_json())
		var still_alive := false
		for ent in s_chk.get("entities", []):
			if typeof(ent) == TYPE_DICTIONARY and int(ent.get("id", -1)) == golem_id:
				still_alive = true
				golem_pos = Vector3(float(ent.get("x", golem_pos.x)), float(ent.get("y", golem_pos.y)), float(ent.get("z", golem_pos.z)))
				break
		if not still_alive:
			golem_defeated = true
			break

	if not golem_defeated:
		printerr("[HEADLESS_VERIFY] FAIL: stone_golem was not defeated")
		_cleanup_dir(save_dir)
		quit(1)
		return

	var snap_after_kill = JSON.parse_string(world_node.get_snapshot_json())
	var cobble_after := _count_item(snap_after_kill, "cobblestone")
	var drops_after_kill: Array = snap_after_kill.get("dropped_items", [])
	if cobble_after <= cobble_before:
		if drops_after_kill.is_empty() or wc.get_dropped_item_count() < 1:
			printerr("[HEADLESS_VERIFY] FAIL: expected stone_golem kill to spawn dropped items, got drops=%d visuals=%d" % [drops_after_kill.size(), wc.get_dropped_item_count()])
			_cleanup_dir(save_dir)
			quit(1)
			return
		var drop_target := Vector3(golem_pos.x, golem_pos.y, golem_pos.z)
		for d in drops_after_kill:
			if typeof(d) == TYPE_DICTIONARY and str(d.get("item_key", "")) == "cobblestone":
				drop_target = Vector3(float(d.get("x", golem_pos.x)), float(d.get("y", golem_pos.y)), float(d.get("z", golem_pos.z)))
				break
		player.teleport_to(drop_target)
		world_node.send_command_json(JSON.stringify({"type": "set_player_pos", "x": drop_target.x, "y": drop_target.y, "z": drop_target.z}))
		for step_i in range(20):
			world_node.step(0.05)
			await process_frame
		snap_after_kill = JSON.parse_string(world_node.get_snapshot_json())
		cobble_after = _count_item(snap_after_kill, "cobblestone")
	if cobble_after <= cobble_before:
		printerr("[HEADLESS_VERIFY] FAIL: expected cobblestone > %d after picking up stone_golem drop, got %d" % [cobble_before, cobble_after])
		_cleanup_dir(save_dir)
		quit(1)
		return

	# M3 E2E: village_elder interact_entity -> active_dialogue
	var elder_id: int = -1
	var elder_pos := Vector3(4.0, 19.0, 2.0)
	for ent in snap_after_kill.get("entities", []):
		if typeof(ent) == TYPE_DICTIONARY and str(ent.get("entity_key", "")) == "village_elder":
			elder_id = int(ent.get("id", -1))
			elder_pos = Vector3(float(ent.get("x", 4.0)), float(ent.get("y", 19.0)), float(ent.get("z", 2.0)))
			break
	if elder_id < 0:
		world_node.execute_command("/summon village_elder 5 20 5")
		for i in range(5):
			await process_frame
		var snap_elder = JSON.parse_string(world_node.get_snapshot_json())
		for ent in snap_elder.get("entities", []):
			if typeof(ent) == TYPE_DICTIONARY and str(ent.get("entity_key", "")) == "village_elder":
				elder_id = int(ent.get("id", -1))
				elder_pos = Vector3(float(ent.get("x", 5.0)), float(ent.get("y", 20.0)), float(ent.get("z", 5.0)))
				break
	if elder_id < 0:
		printerr("[HEADLESS_VERIFY] FAIL: village_elder not found")
		_cleanup_dir(save_dir)
		quit(1)
		return

	player.global_position = elder_pos
	world_node.send_command_json(JSON.stringify({"type": "set_player_pos", "x": elder_pos.x, "y": elder_pos.y, "z": elder_pos.z}))
	for i in range(3):
		await process_frame
	world_node.send_command_json(JSON.stringify({"type": "interact_entity", "entity_id": elder_id}))
	world_node.step(0.05)
	for i in range(5):
		await process_frame
	var snap_dlg = JSON.parse_string(world_node.get_snapshot_json())
	var dlg = snap_dlg.get("active_dialogue", null)
	if typeof(dlg) != TYPE_DICTIONARY or str(dlg.get("speaker", "")).is_empty() or dlg.get("lines", []).is_empty():
		printerr("[HEADLESS_VERIFY] FAIL: expected active_dialogue with speaker and lines, got %s" % str(dlg))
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
	player.global_position = Vector3(512.0, 24.0, 512.0)
	world_node.execute_command("/tp 512 24 512")
	for i in range(25):
		if i < 6:
			world_node.step(0.05)
		await process_frame

	var srv_chunks: int = world_node.get_server_loaded_chunk_count()
	var cli_chunks: int = world_node.get_chunk_count()
	if srv_chunks > 300 or cli_chunks > 300:
		var dbg_snap = JSON.parse_string(world_node.get_snapshot_json())
		printerr("[HEADLESS_VERIFY] FAIL: chunk unload did not converge srv=%d cli=%d ppos=%s tickets=%s beacons=%s" % [
			srv_chunks,
			cli_chunks,
			str(dbg_snap.get("player_pos", [])),
			str(dbg_snap.get("perf", {}).get("active_tickets", -1)),
			str(dbg_snap.get("beacons", []).size()),
		])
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
	if hud._player == null:
		printerr("[HEADLESS_VERIFY] FAIL: hud._player is null")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	if hud._hotbar_slots.size() != 9 or hud._hotbar_icons[0].texture == null:
		printerr("[HEADLESS_VERIFY] FAIL: hotbar did not render slots/textures")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return

	# C / Esc modal transitions
	var player2 := root_node2.get_node_or_null("PlayerRig")
	# Third-person <-> First-person shortcut toggle & custom keybind persistence checks
	var bindings_cls := preload("res://runtime/control_bindings.gd")
	bindings_cls.reset_toggle_camera_keycode(false)
	var fp_hand: Node3D = player2.call("get_first_person_hand") if player2.has_method("get_first_person_hand") else null
	if fp_hand == null or fp_hand.visible:
		printerr("[HEADLESS_VERIFY] FAIL: PlayerRig FirstPersonHandView should exist and stay hidden in third-person")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	if player2.is_first_person or hud._crosshair.visible or player2.wants_captured_mouse():
		printerr("[HEADLESS_VERIFY] FAIL: PlayerRig should start in third-person without crosshair or mouse capture")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	var cam_v_ev := InputEventKey.new()
	cam_v_ev.physical_keycode = KEY_V
	cam_v_ev.keycode = KEY_V
	cam_v_ev.pressed = true
	player2._unhandled_input(cam_v_ev)
	if not player2.is_first_person or absf(player2._pitch) > 0.01 or player2._spring_arm.spring_length > 0.001 or absf(player2._eye_height - 1.58) > 0.02 or player2._hero_model_holder.visible or player2._hero_sprite.visible or not hud._crosshair.visible or not player2.wants_captured_mouse() or not fp_hand.visible or player2._camera.near > 0.05:
		printerr("[HEADLESS_VERIFY] FAIL: V shortcut did not cleanly switch 3P->1P fp=%s pitch=%f arm=%f eye=%f cross=%s hand_vis=%s" % [
			str(player2.is_first_person), player2._pitch, player2._spring_arm.spring_length, player2._eye_height, str(hud._crosshair.visible), str(fp_hand.visible)
		])
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	# First-person hand bare + held items + swing animation verification
	var arm_pal: Dictionary = fp_hand.call("refresh_arm_palette", "hero")
	if not arm_pal.has("sleeve") or not arm_pal.has("cuff") or not arm_pal.has("skin"):
		printerr("[HEADLESS_VERIFY] FAIL: FirstPersonHandView.refresh_arm_palette missing keys: %s" % str(arm_pal))
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	fp_hand.call("set_held_item", "", false)
	if bool(fp_hand.call("has_held_item_visual")) or fp_hand.find_child("RightArm", true, false) == null:
		printerr("[HEADLESS_VERIFY] FAIL: FirstPersonHandView bare hand check failed")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	for test_item in ["camp_beacon", "stone_sword", "wood_pickaxe", "torch", "apple"]:
		fp_hand.call("set_held_item", test_item, false)
		if str(fp_hand.call("get_held_item_key")) != test_item or not bool(fp_hand.call("has_held_item_visual")):
			printerr("[HEADLESS_VERIFY] FAIL: FirstPersonHandView failed to build held visual for %s" % test_item)
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return
	var hand_pivot := fp_hand.find_child("SwingPivot", true, false) as Node3D
	fp_hand.call("update_view", 0.016, true, 1.0, 0.0, 0.0, false, false, 0.0, false, 0.0)
	var rest_rot := hand_pivot.rotation_degrees
	fp_hand.call("update_view", 0.016, true, 1.0, 0.0, 0.0, false, false, 0.4, false, 0.0)
	if hand_pivot.rotation_degrees.distance_to(rest_rot) < 5.0:
		printerr("[HEADLESS_VERIFY] FAIL: FirstPersonHandView swing_progress did not animate SwingPivot")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	player2._unhandled_input(cam_v_ev)
	if player2.is_first_person or hud._crosshair.visible or player2.wants_captured_mouse() or absf(player2._pitch - deg_to_rad(-38.0)) > 0.05 or fp_hand.visible:
		printerr("[HEADLESS_VERIFY] FAIL: V shortcut did not cleanly switch 1P->3P fp=%s pitch=%f hand_vis=%s" % [str(player2.is_first_person), player2._pitch, str(fp_hand.visible)])
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	# Custom shortcut rebinding (reject reserved Esc, rebind to F5, persist round-trip, reset to V)
	if bindings_cls.set_toggle_camera_keycode(KEY_ESCAPE, false):
		printerr("[HEADLESS_VERIFY] FAIL: ControlBindings should reject reserved KEY_ESCAPE")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	var vtp2: Variant = hud.call("get_visual_tuning_panel")
	if vtp2 == null or not bool(vtp2.call("apply_camera_shortcut_keycode", KEY_F5, false)):
		printerr("[HEADLESS_VERIFY] FAIL: VisualTuningPanel failed to rebind camera shortcut to F5")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	if not hud._camera_btn.text.contains("[F5]") or not hud._hint_label.text.contains("F5 视角"):
		printerr("[HEADLESS_VERIFY] FAIL: HUD did not reflect rebound F5 shortcut btn=%s hint=%s" % [hud._camera_btn.text, hud._hint_label.text])
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	# Old V key must no longer toggle after rebinding to F5
	player2._unhandled_input(cam_v_ev)
	if player2.is_first_person:
		printerr("[HEADLESS_VERIFY] FAIL: Old V key still toggled camera after rebinding to F5")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	var cam_f5_ev := InputEventKey.new()
	cam_f5_ev.physical_keycode = KEY_F5
	cam_f5_ev.keycode = KEY_F5
	cam_f5_ev.pressed = true
	player2._unhandled_input(cam_f5_ev)
	if not player2.is_first_person:
		printerr("[HEADLESS_VERIFY] FAIL: Rebound F5 shortcut did not switch to first-person")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	var bind_cfg_path := save_dir.path_join("control_bindings_roundtrip.json")
	if not bindings_cls.save_bindings(KEY_F5, bind_cfg_path):
		printerr("[HEADLESS_VERIFY] FAIL: ControlBindings.save_bindings failed")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	bindings_cls.reset_toggle_camera_keycode(false)
	if bindings_cls.load_bindings(bind_cfg_path, true) != KEY_F5:
		printerr("[HEADLESS_VERIFY] FAIL: ControlBindings.load_bindings did not restore KEY_F5")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	vtp2.call("reset_camera_shortcut", false)
	player2.set_first_person(false)
	if bindings_cls.get_toggle_camera_key_label() != "V" or not hud._camera_btn.text.contains("[V]"):
		printerr("[HEADLESS_VERIFY] FAIL: reset_camera_shortcut did not restore V")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return

	player2.craft_toggled.emit()
	if not hud._workbench_open:
		printerr("[HEADLESS_VERIFY] FAIL: craft_toggled did not open workbench")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	var esc_ev := InputEventKey.new()
	esc_ev.keycode = KEY_ESCAPE
	esc_ev.pressed = true
	hud._unhandled_input(esc_ev)
	if hud._workbench_open:
		printerr("[HEADLESS_VERIFY] FAIL: Esc did not close workbench")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	hud._unhandled_input(esc_ev)
	if not hud._menu_open:
		printerr("[HEADLESS_VERIFY] FAIL: Esc did not open menu when no modal open")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	hud._unhandled_input(esc_ev)
	if hud._menu_open:
		printerr("[HEADLESS_VERIFY] FAIL: Esc did not close menu")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return

	# Dialogue dismiss does not auto-reopen on next snapshot
	var dlg_snap := JSON.stringify({
		"active_dialogue": {"entity_id": 77, "speaker": "村长", "lines": ["欢迎来到阳光林地"]}
	})
	hud._on_snapshot_updated(dlg_snap)
	if not hud._dialogue_open:
		printerr("[HEADLESS_VERIFY] FAIL: dialogue did not open")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	hud._unhandled_input(esc_ev)
	if hud._dialogue_open:
		printerr("[HEADLESS_VERIFY] FAIL: Esc did not dismiss dialogue")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	hud._on_snapshot_updated(dlg_snap)
	if hud._dialogue_open:
		printerr("[HEADLESS_VERIFY] FAIL: dialogue auto-reopened after dismiss")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return

	# CombatEvent kind == "player_respawned" triggers teleport
	player2.global_position = Vector3(50.0, 30.0, 50.0)
	var respawn_snap := JSON.stringify({
		"player_pos": [12.0, 22.0, 14.0],
		"recent_combat_events": [{"kind": "player_respawned"}]
	})
	player2._on_snapshot_updated(respawn_snap)
	if player2.global_position.distance_to(Vector3(12.0, 22.0, 14.0)) > 0.1:
		printerr("[HEADLESS_VERIFY] FAIL: player_respawned did not teleport player: %s" % str(player2.global_position))
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return

	# Underwater tint signal wiring
	player2.underwater_changed.emit(true)
	await process_frame
	if not hud._is_underwater or hud._underwater_overlay == null or not hud._underwater_overlay.visible:
		printerr("[HEADLESS_VERIFY] FAIL: underwater_changed(true) did not activate HUD tint is_underwater=%s" % str(hud._is_underwater))
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	player2.underwater_changed.emit(false)
	if hud._is_underwater:
		printerr("[HEADLESS_VERIFY] FAIL: underwater_changed(false) did not clear HUD tint flag")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return

	hud.open_workbench()
	hud.open_menu()
	hud.open_licenses()
	if not hud._licenses_open or not hud._licenses_text.text.contains("Godot") or not hud._licenses_text.text.contains("MPL-2.0"):
		printerr("[HEADLESS_VERIFY] FAIL: licenses modal did not load Godot / MPL-2.0 notices")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	hud._show_licenses_tab("ai")
	if not hud._licenses_text.text.contains("audiocpp-stable-audio-3-sfx"):
		printerr("[HEADLESS_VERIFY] FAIL: licenses modal AI tab missing audiocpp-stable-audio-3-sfx disclosure")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	hud._unhandled_input(esc_ev)
	if hud._licenses_open:
		printerr("[HEADLESS_VERIFY] FAIL: Esc did not close licenses modal")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	hud.close_all_modals()

	# M2 RID rendering assertions
	if world_node2.has_method("get_chunk_node_count"):
		var c_count: int = world_node2.get_chunk_count()
		var cn_count: int = world_node2.get_chunk_node_count()
		var child_count: int = world_node2.get_child_count()
		if c_count <= 0 or cn_count != 0 or child_count != 0:
			printerr("[HEADLESS_VERIFY] FAIL: expected RID-only rendering (chunks=%d, chunk_nodes=%d, children=%d)" % [c_count, cn_count, child_count])
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return

	# M2 move_player_aabb assertion
	var fresh_hit: Dictionary = {}
	for i in range(180):
		fresh_hit = world_node2.raycast_voxel(8.5, 40.0, 8.5, 0.0, -1.0, 0.0, 60.0)
		if fresh_hit.get("hit", false):
			break
		await process_frame
	if not fresh_hit.get("hit", false):
		printerr("[HEADLESS_VERIFY] FAIL: world_node2.raycast_voxel(8.5, 40.0, 8.5) timed out")
		root_node2.queue_free()
		await process_frame
		_cleanup_dir(save_dir)
		quit(1)
		return
	var fresh_y: int = int(fresh_hit.get("y", 20))

	if world_node2.has_method("move_player_aabb"):
		var start_pos := Vector3(8.5, float(fresh_y) + 1.05, 8.5)
		var aabb_res: Dictionary = world_node2.move_player_aabb(start_pos, 0.7, 1.75, Vector3(0.0, -0.5, 0.0))
		if not bool(aabb_res.get("on_ground", false)):
			printerr("[HEADLESS_VERIFY] FAIL: move_player_aabb did not set on_ground=true on solid column: %s" % str(aabb_res))
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return
		var end_pos: Vector3 = aabb_res.get("pos", start_pos)
		if end_pos.y < float(fresh_y) + 0.99:
			printerr("[HEADLESS_VERIFY] FAIL: move_player_aabb fell through solid ground: %s (fresh_y=%d)" % [str(end_pos), fresh_y])
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return
		if not world_node2.has_method("can_place_item_at"):
			printerr("[HEADLESS_VERIFY] FAIL: world_node2 missing can_place_item_at")
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return
		var block_target := Vector3i(8, fresh_y + 1, 8)
		if world_node2.can_place_item_at(Vector3(7.80, float(fresh_y) + 1.35, 8.40), 0.7, 1.75, block_target, "planks"):
			printerr("[HEADLESS_VERIFY] FAIL: can_place_item_at should reject mid-jump overlapping block placement")
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return
		if not world_node2.can_place_item_at(Vector3(8.50, float(fresh_y) + 2.02, 8.50), 0.7, 1.75, block_target, "planks"):
			printerr("[HEADLESS_VERIFY] FAIL: can_place_item_at should allow placement once jump clears target voxel")
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return

	# M2 apply_brush_box / undo_edit / redo_edit assertions
	if world_node2.has_method("apply_brush_box") and world_node2.has_method("undo_edit") and world_node2.has_method("redo_edit"):
		var bx := 8
		var by := fresh_y + 1
		var bz := 8
		var placed_count: int = world_node2.apply_brush_box(Vector3i(bx, by, bz), Vector3i(bx, by, bz), "stone")
		if placed_count < 1:
			printerr("[HEADLESS_VERIFY] FAIL: apply_brush_box returned %d (< 1)" % placed_count)
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return
		await process_frame
		await process_frame
		var h_set: Dictionary = world_node2.raycast_voxel(8.5, 40.0, 8.5, 0.0, -1.0, 0.0, 60.0)
		if not h_set.get("hit", false) or int(h_set.get("y", -1)) != by:
			printerr("[HEADLESS_VERIFY] FAIL: apply_brush_box did not place stone at (%d,%d,%d): %s" % [bx, by, bz, str(h_set)])
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return
		var unstuck_res: Dictionary = world_node2.move_player_aabb(Vector3(7.80, float(by) + 0.35, 8.40), 0.7, 1.75, Vector3(0.0, -0.1, 0.0))
		var unstuck_pos: Vector3 = unstuck_res.get("pos", Vector3(7.80, float(by) + 0.35, 8.40))
		if unstuck_pos.x > 7.651 or unstuck_pos.y >= float(by) + 0.35:
			printerr("[HEADLESS_VERIFY] FAIL: move_player_aabb did not depenetrate player stuck in block: %s" % str(unstuck_res))
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return
		if not world_node2.has_method("move_player_aabb_ex"):
			printerr("[HEADLESS_VERIFY] FAIL: world_node2 missing move_player_aabb_ex")
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return
		var ledge_pos := Vector3(8.5, float(by) + 1.0, 8.5)
		for _step_i in range(20):
			var lres: Dictionary = world_node2.move_player_aabb_ex(ledge_pos, 0.7, 1.75, Vector3(-0.08, -0.05, 0.0), true)
			ledge_pos = lres.get("pos", ledge_pos)
		if ledge_pos.y < float(by) + 0.99 or ledge_pos.x < 7.649:
			printerr("[HEADLESS_VERIFY] FAIL: move_player_aabb_ex sneak ledge guard fell off block: %s (by=%d)" % [str(ledge_pos), by])
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return
		world_node2.undo_edit()
		await process_frame
		await process_frame
		var h_undo: Dictionary = world_node2.raycast_voxel(8.5, 40.0, 8.5, 0.0, -1.0, 0.0, 60.0)
		if not h_undo.get("hit", false) or int(h_undo.get("y", -1)) != fresh_y:
			printerr("[HEADLESS_VERIFY] FAIL: undo_edit did not restore fresh_y=%d: %s" % [fresh_y, str(h_undo)])
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return
		world_node2.redo_edit()
		await process_frame
		await process_frame
		var h_redo: Dictionary = world_node2.raycast_voxel(8.5, 40.0, 8.5, 0.0, -1.0, 0.0, 60.0)
		if not h_redo.get("hit", false) or int(h_redo.get("y", -1)) != by:
			printerr("[HEADLESS_VERIFY] FAIL: redo_edit did not restore stone at (%d,%d,%d): %s" % [bx, by, bz, str(h_redo)])
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return

		# Phase 1 MC mechanics E2E: step_player_kinematics, start/stop mining cracks, Q-drop, /gamerule keepInventory
		if not world_node2.has_method("step_player_kinematics"):
			printerr("[HEADLESS_VERIFY] FAIL: world_node2 missing step_player_kinematics")
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return
		var kpos := Vector3(8.5, float(by) + 1.0, 8.5)
		var kvel := Vector3.ZERO
		var kground := true
		var kpeak := kpos.y
		for kstep in range(70):
			var kres: Dictionary = world_node2.step_player_kinematics(kpos, kvel, Vector3.ZERO, 0.7, 1.75, 1.0 / 60.0, 4.32, kground, false, false, false, kstep == 0)
			kpos = kres.get("pos", kpos)
			kvel = kres.get("vel", kvel)
			kground = bool(kres.get("on_ground", false))
			kpeak = maxf(kpeak, kpos.y)
			if kstep > 2 and kground:
				break
		var kheight := kpeak - (float(by) + 1.0)
		if kheight < 1.20 or kheight > 1.30:
			printerr("[HEADLESS_VERIFY] FAIL: step_player_kinematics jump height expected ~1.25 m, got %f" % kheight)
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return

		world_node2.send_command_json(JSON.stringify({"type": "start_mining", "x": bx, "y": by, "z": bz, "on_ground": true, "eyes_underwater": false}))
		for _mstep in range(6):
			world_node2.step(0.05)
		var snap_mine = JSON.parse_string(world_node2.get_snapshot_json())
		var mine_info = snap_mine.get("mining", null)
		if typeof(mine_info) != TYPE_DICTIONARY or not bool(mine_info.get("active", false)) or float(mine_info.get("progress", 0.0)) <= 0.0:
			printerr("[HEADLESS_VERIFY] FAIL: start_mining did not report active mining progress: %s" % str(mine_info))
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return
		world_node2.send_command_json(JSON.stringify({"type": "stop_mining"}))
		world_node2.step(0.05)
		var snap_mine_stop = JSON.parse_string(world_node2.get_snapshot_json())
		if snap_mine_stop.get("mining", null) != null:
			printerr("[HEADLESS_VERIFY] FAIL: stop_mining did not clear mining state: %s" % str(snap_mine_stop.get("mining")))
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return

		var gr_on = JSON.parse_string(world_node2.execute_command("/gamerule keepInventory true"))
		var snap_gr_on = JSON.parse_string(world_node2.get_snapshot_json())
		var gr_off = JSON.parse_string(world_node2.execute_command("/gamerule keepInventory false"))
		var snap_gr_off = JSON.parse_string(world_node2.get_snapshot_json())
		if typeof(gr_on) != TYPE_DICTIONARY or not bool(gr_on.get("ok", false)) or not bool(snap_gr_on.get("keep_inventory", false)) or typeof(gr_off) != TYPE_DICTIONARY or not bool(gr_off.get("ok", false)) or bool(snap_gr_off.get("keep_inventory", true)):
			printerr("[HEADLESS_VERIFY] FAIL: /gamerule keepInventory toggle mismatch on=%s off=%s" % [str(gr_on), str(gr_off)])
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return

		var drops_before_q: int = snap_gr_off.get("dropped_items", []).size()
		var planks_before_q := _count_item(snap_gr_off, "planks")
		world_node2.send_command_json(JSON.stringify({"type": "drop_item", "slot": 0, "whole_stack": false, "dir": [1.0, 0.1, 0.0]}))
		world_node2.step(0.05)
		var snap_after_q = JSON.parse_string(world_node2.get_snapshot_json())
		if snap_after_q.get("dropped_items", []).size() <= drops_before_q:
			printerr("[HEADLESS_VERIFY] FAIL: drop_item did not spawn dropped item in snapshot")
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return
		var planks_after_q := _count_item(snap_after_q, "planks")
		if planks_after_q < planks_before_q:
			world_node2.execute_command("/give planks %d" % (planks_before_q - planks_after_q))

		# Phase 2 E2E: native 20 HP scale, 10-heart/10-hunger/10-bubble HUD, and /gamemode creative|survival
		var snap_p2 = JSON.parse_string(world_node2.get_snapshot_json())
		if absf(float(snap_p2.get("player_max_hp", 0.0)) - 20.0) > 0.01 or str(snap_p2.get("game_mode", "")) != "survival" or int(snap_p2.get("player_hunger", -1)) < 0:
			printerr("[HEADLESS_VERIFY] FAIL: Phase 2 20-HP survival snapshot mismatch: max_hp=%s mode=%s hunger=%s" % [str(snap_p2.get("player_max_hp")), str(snap_p2.get("game_mode")), str(snap_p2.get("player_hunger"))])
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return
		if hud._heart_fills.size() != 10 or hud._hunger_fills.size() != 10 or hud._air_fills.size() != 10:
			printerr("[HEADLESS_VERIFY] FAIL: HUD missing 10-heart/10-hunger/10-bubble vitals bars")
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return
		var gm_c = JSON.parse_string(world_node2.execute_command("/gamemode creative"))
		await process_frame
		hud._update_status_pill()
		var snap_gm_c = JSON.parse_string(world_node2.get_snapshot_json())
		if typeof(gm_c) != TYPE_DICTIONARY or not bool(gm_c.get("ok", false)) or str(snap_gm_c.get("game_mode", "")) != "creative" or not hud._mode_badge_label.visible or hud._vitals_row.visible:
			printerr("[HEADLESS_VERIFY] FAIL: /gamemode creative HUD/state mismatch: %s" % str(gm_c))
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return
		var gm_s = JSON.parse_string(world_node2.execute_command("/gamemode survival"))
		await process_frame
		hud._update_status_pill()
		var snap_gm_s = JSON.parse_string(world_node2.get_snapshot_json())
		if typeof(gm_s) != TYPE_DICTIONARY or not bool(gm_s.get("ok", false)) or str(snap_gm_s.get("game_mode", "")) != "survival" or hud._mode_badge_label.visible or not hud._vitals_row.visible:
			printerr("[HEADLESS_VERIFY] FAIL: /gamemode survival HUD/state mismatch: %s" % str(gm_s))
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return

		# Phase 3 E2E: /time set night|day daylight uniform sync, torch placement, get_water_flow_at
		var tm_night = JSON.parse_string(world_node2.execute_command("/time set night"))
		await process_frame
		var snap_night = JSON.parse_string(world_node2.get_snapshot_json())
		var mat_night_dl := float(wc2._terrain_material.get_shader_parameter("daylight_factor"))
		if typeof(tm_night) != TYPE_DICTIONARY or not bool(tm_night.get("ok", false)) or float(snap_night.get("daylight_factor", 1.0)) >= 0.25 or mat_night_dl >= 0.25:
			printerr("[HEADLESS_VERIFY] FAIL: /time set night did not dim daylight_factor: snap=%s shader=%f" % [str(snap_night.get("daylight_factor")), mat_night_dl])
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return
		var tm_day = JSON.parse_string(world_node2.execute_command("/time set day"))
		await process_frame
		var snap_day = JSON.parse_string(world_node2.get_snapshot_json())
		var mat_day_dl := float(wc2._terrain_material.get_shader_parameter("daylight_factor"))
		if typeof(tm_day) != TYPE_DICTIONARY or not bool(tm_day.get("ok", false)) or absf(float(snap_day.get("daylight_factor", 0.0)) - 1.0) > 0.02 or absf(mat_day_dl - 1.0) > 0.02:
			printerr("[HEADLESS_VERIFY] FAIL: /time set day did not restore daylight_factor=1.0: snap=%s shader=%f" % [str(snap_day.get("daylight_factor")), mat_day_dl])
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return
		if not world_node2.has_method("get_water_flow_at"):
			printerr("[HEADLESS_VERIFY] FAIL: world_node2 missing get_water_flow_at")
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return
		var _flow_probe: Vector3 = world_node2.get_water_flow_at(Vector3(8.5, float(by) + 1.0, 8.5))
		world_node2.execute_command("/give torch 2")
		world_node2.send_command_json(JSON.stringify({
			"type": "place_block_oriented",
			"x": bx,
			"y": by + 1,
			"z": bz,
			"item_key": "torch",
			"face_normal": [0, 1, 0]
		}))
		for _tstep in range(4):
			world_node2.step(0.05)
			await process_frame
		if str(world_node2.get_block_key_at(bx, by + 1, bz)) != "torch":
			printerr("[HEADLESS_VERIFY] FAIL: place_block_oriented torch failed, got=%s" % str(world_node2.get_block_key_at(bx, by + 1, bz)))
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return

	# M2 reload_project_hot assertion
	if world_node2.has_method("reload_project_hot"):
		if not bool(world_node2.reload_project_hot()):
			printerr("[HEADLESS_VERIFY] FAIL: reload_project_hot() returned false")
			root_node2.queue_free()
			await process_frame
			_cleanup_dir(save_dir)
			quit(1)
			return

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

	# M2 standalone runtime scene assertion
	var runtime_scene := load("res://runtime/main_runtime.tscn") as PackedScene
	if runtime_scene == null:
		printerr("[HEADLESS_VERIFY] FAIL: Could not load res://runtime/main_runtime.tscn")
		quit(1)
		return
	var rt_root := runtime_scene.instantiate()
	get_root().add_child(rt_root)
	var rt_bridge := rt_root.get_node_or_null("VoxelWorldBridge")
	if rt_bridge == null:
		printerr("[HEADLESS_VERIFY] FAIL: Missing VoxelWorldBridge in res://runtime/main_runtime.tscn")
		rt_root.queue_free()
		await process_frame
		quit(1)
		return
	var rt_chunks := 0
	for i in range(180):
		await process_frame
		rt_chunks = rt_bridge.get_chunk_count()
		if rt_chunks > 0:
			break
	if rt_chunks <= 0:
		printerr("[HEADLESS_VERIFY] FAIL: runtime scene generated 0 chunks")
		rt_root.queue_free()
		await process_frame
		quit(1)
		return
	if rt_bridge.has_method("get_chunk_node_count") and rt_bridge.get_chunk_node_count() != 0:
		printerr("[HEADLESS_VERIFY] FAIL: runtime scene has non-zero chunk nodes: %d" % rt_bridge.get_chunk_node_count())
		rt_root.queue_free()
		await process_frame
		quit(1)
		return
	var rt_audio := rt_root.get_node_or_null("AudioManager")
	if rt_audio == null or not rt_audio.has_cue("block_break") or not rt_audio.play_sfx("ui_click"):
		printerr("[HEADLESS_VERIFY] FAIL: runtime AudioManager missing or failed to play ui_click")
		rt_root.queue_free()
		await process_frame
		quit(1)
		return
	var rt_hud := rt_root.get_node_or_null("HudAndMenus")
	if rt_hud == null:
		printerr("[HEADLESS_VERIFY] FAIL: Missing HudAndMenus in main_runtime.tscn")
		rt_root.queue_free()
		await process_frame
		quit(1)
		return
	var rt_player := rt_root.get_node_or_null("RuntimePlayerController")
	var rt_hand: Node3D = rt_player.call("get_first_person_hand") if (rt_player != null and rt_player.has_method("get_first_person_hand")) else null
	if rt_player == null or rt_player.is_first_person or rt_hud._crosshair.visible or not rt_player._avatar_holder.visible or rt_hand == null or rt_hand.visible:
		printerr("[HEADLESS_VERIFY] FAIL: RuntimePlayerController should start in third-person with visible avatar and hidden crosshair/hand")
		rt_root.queue_free()
		await process_frame
		quit(1)
		return
	var rt_v_ev := InputEventKey.new()
	rt_v_ev.physical_keycode = KEY_V
	rt_v_ev.keycode = KEY_V
	rt_v_ev.pressed = true
	rt_player._unhandled_input(rt_v_ev)
	if not rt_player.is_first_person or absf(rt_player._pitch) > 0.01 or rt_player._spring_arm.spring_length > 0.001 or rt_player._avatar_holder.visible or not rt_hud._crosshair.visible or not rt_player.wants_captured_mouse() or not rt_hand.visible:
		printerr("[HEADLESS_VERIFY] FAIL: RuntimePlayerController V shortcut failed 3P->1P")
		rt_root.queue_free()
		await process_frame
		quit(1)
		return
	rt_player._unhandled_input(rt_v_ev)
	if rt_player.is_first_person or not rt_player._avatar_holder.visible or rt_hud._crosshair.visible or rt_player.wants_captured_mouse() or rt_hand.visible:
		printerr("[HEADLESS_VERIFY] FAIL: RuntimePlayerController V shortcut failed 1P->3P")
		rt_root.queue_free()
		await process_frame
		quit(1)
		return
	rt_hud.open_game_menu()
	if not rt_player._ui_blocking:
		printerr("[HEADLESS_VERIFY] FAIL: RuntimeHudAndMenus.open_game_menu did not block RuntimePlayerController")
		rt_root.queue_free()
		await process_frame
		quit(1)
		return
	rt_hud._close_all_modals()
	if rt_player._ui_blocking:
		printerr("[HEADLESS_VERIFY] FAIL: RuntimeHudAndMenus._close_all_modals did not unblock RuntimePlayerController")
		rt_root.queue_free()
		await process_frame
		quit(1)
		return
	rt_hud.open_licenses_modal()
	if not str(rt_hud.get_licenses_text()).contains("Godot"):
		printerr("[HEADLESS_VERIFY] FAIL: RuntimeHudAndMenus licenses text missing Godot")
		rt_root.queue_free()
		await process_frame
		quit(1)
		return
	rt_hud.close_licenses_modal()
	rt_root.queue_free()
	await process_frame

	print("[HEADLESS_VERIFY] PASS (chunks=%d, verts=%d, companions=%d, beacons=%d, saved_egr=%d, reloaded=ok)" % [chunks, verts, companions.size(), beacons.size(), saved_egr])
	quit(0)
