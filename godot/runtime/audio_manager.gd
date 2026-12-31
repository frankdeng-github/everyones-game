extends Node
class_name RuntimeAudioManager

const POOL_2D_SIZE: int = 8
const POOL_3D_SIZE: int = 8
const DEFAULT_MAX_DISTANCE: float = 32.0
const DEFAULT_SETTINGS_PATH: String = "user://audio_settings.json"

var _project_dir: String = ""
var _muted: bool = false
var _master_volume: float = 1.0
var _sfx_volume: float = 1.0
var _ambient_volume: float = 1.0
var _bgm_volume: float = 0.75
var _current_ambient_cue: String = ""
var _current_ambient_base_db: float = -12.0
var _current_bgm_cue: String = ""
var _current_bgm_base_db: float = -10.0
var _bgm_active_idx: int = 0
var _bgm_fade_elapsed: float = 0.0
var _bgm_fade_duration: float = 0.0
var _bgm_fading: bool = false
var _bgm_combat_hold_timer: float = 0.0
var _cues: Dictionary = {} # cue_name -> AudioStream
var _categories: Dictionary = {} # cue_name -> String
var _sound_groups: Dictionary = {} # group_key -> Dictionary
var _block_bindings: Dictionary = {} # block_key -> Dictionary
var _item_bindings: Dictionary = {} # item_key -> Dictionary
var _entity_bindings: Dictionary = {} # entity_key -> Dictionary
var _players_2d: Array[AudioStreamPlayer] = []
var _players_3d: Array[AudioStreamPlayer3D] = []
var _ambient_player: AudioStreamPlayer
var _rain_player: AudioStreamPlayer
var _thunder_player: AudioStreamPlayer
var _bgm_players: Array[AudioStreamPlayer] = []
var _next_2d_idx: int = 0
var _next_3d_idx: int = 0
var _rain_strength_audio: float = 0.0
var _rain_sheltered: bool = false

func _ready() -> void:
	_setup_pools()
	if DisplayServer.get_name() != "headless":
		load_settings()
	_project_dir = _resolve_project_dir()
	var bridge := get_node_or_null("../VoxelWorldBridge")
	if bridge == null:
		bridge = get_node_or_null("../OurWorld")
	if bridge != null and bridge.has_signal("project_reloaded"):
		bridge.connect("project_reloaded", Callable(self, "_on_project_reloaded"))
	reload_audio(_project_dir)
	if DisplayServer.get_name() != "headless":
		if has_cue("ambient_grove"):
			play_ambient("ambient_grove", -12.0)
		if has_cue("bgm_day_grove"):
			play_bgm("bgm_day_grove", -10.0, 1.2)

func _setup_pools() -> void:
	for i in range(POOL_2D_SIZE):
		var p := AudioStreamPlayer.new()
		p.name = "Sfx2D_%d" % i
		add_child(p)
		_players_2d.append(p)
	for i in range(POOL_3D_SIZE):
		var p3 := AudioStreamPlayer3D.new()
		p3.name = "Sfx3D_%d" % i
		p3.max_distance = DEFAULT_MAX_DISTANCE
		add_child(p3)
		_players_3d.append(p3)
	_ambient_player = AudioStreamPlayer.new()
	_ambient_player.name = "AmbientPlayer"
	add_child(_ambient_player)
	_rain_player = AudioStreamPlayer.new()
	_rain_player.name = "RainAmbientPlayer"
	_rain_player.stream = _build_procedural_rain_stream()
	add_child(_rain_player)
	_thunder_player = AudioStreamPlayer.new()
	_thunder_player.name = "ThunderSfxPlayer"
	_thunder_player.stream = _build_procedural_thunder_stream()
	add_child(_thunder_player)
	for b in range(2):
		var bp := AudioStreamPlayer.new()
		bp.name = "BgmPlayer_%d" % b
		add_child(bp)
		_bgm_players.append(bp)

func _resolve_project_dir() -> String:
	var args := OS.get_cmdline_args()
	for i in range(args.size() - 1):
		if args[i] == "--project" and not str(args[i + 1]).strip_edges().is_empty():
			return str(args[i + 1]).strip_edges()
	var env_proj := OS.get_environment("EVERYONES_GAME_PROJECT_DIR").strip_edges()
	if not env_proj.is_empty():
		return env_proj
	var exe_dir := OS.get_executable_path().get_base_dir()
	if not exe_dir.is_empty():
		var adj := exe_dir.path_join("game_data")
		if DirAccess.dir_exists_absolute(adj):
			return adj
	var res_game_data := ProjectSettings.globalize_path("res://game_data")
	if DirAccess.dir_exists_absolute(res_game_data):
		return res_game_data
	return ""

func _on_project_reloaded(_layers: PackedStringArray = PackedStringArray()) -> void:
	reload_audio(_project_dir)

func reload_audio(project_dir: String = "") -> int:
	if not project_dir.is_empty():
		_project_dir = project_dir
	_cues.clear()
	_categories.clear()

	var merged_entries: Dictionary = {}
	_collect_manifest_audio("res://..", merged_entries)
	if not _project_dir.is_empty():
		_collect_manifest_audio(_project_dir, merged_entries)

	var variant_groups: Dictionary = {} # base_name -> Array[Dictionary]
	for cue_name in merged_entries.keys():
		var entry: Dictionary = merged_entries[cue_name]
		var stream := _load_audio_stream(entry)
		if stream == null:
			continue
		var cat := str(entry.get("category", "sfx"))
		var is_loop := bool(entry.get("loop", false))
		_categories[cue_name] = cat
		if is_loop or cat == "ambient" or cat == "bgm":
			_cues[cue_name] = stream
		else:
			var rand := AudioStreamRandomizer.new()
			rand.add_stream(0, stream, 1.0)
			rand.random_pitch = 1.10
			rand.random_volume_offset_db = 1.5
			rand.playback_mode = AudioStreamRandomizer.PLAYBACK_RANDOM_NO_REPEATS
			_cues[cue_name] = rand

		var base_name := _strip_variant_suffix(cue_name)
		if base_name != cue_name:
			if not variant_groups.has(base_name):
				variant_groups[base_name] = []
			variant_groups[base_name].append({"stream": stream, "cat": cat})

	for base_name in variant_groups.keys():
		if _cues.has(base_name):
			continue
		var items: Array = variant_groups[base_name]
		var rand := AudioStreamRandomizer.new()
		for i in range(items.size()):
			rand.add_stream(i, items[i]["stream"], 1.0)
		rand.random_pitch = 1.10
		rand.random_volume_offset_db = 1.5
		rand.playback_mode = AudioStreamRandomizer.PLAYBACK_RANDOM_NO_REPEATS
		_cues[base_name] = rand
		_categories[base_name] = str(items[0]["cat"])

	_reload_sound_bindings()
	return _cues.size()

static func _short_key(raw_key: String) -> String:
	var trimmed := raw_key.strip_edges()
	var colon := trimmed.find(":")
	if colon >= 0 and colon + 1 < trimmed.length():
		return trimmed.substr(colon + 1)
	return trimmed

func _read_json_value(path: String) -> Variant:
	if not FileAccess.file_exists(path):
		return null
	var f := FileAccess.open(path, FileAccess.READ)
	if f == null:
		return null
	return JSON.parse_string(f.get_as_text())

func _merge_records_from_path(path: String, out_map: Dictionary) -> void:
	var parsed: Variant = _read_json_value(path)
	if typeof(parsed) == TYPE_ARRAY:
		var arr: Array = parsed
		for rec in arr:
			if typeof(rec) == TYPE_DICTIONARY:
				var d: Dictionary = rec
				var k := _short_key(str(d.get("key", "")))
				if not k.is_empty():
					out_map[k] = d
	elif typeof(parsed) == TYPE_DICTIONARY:
		var d2: Dictionary = parsed
		var k2 := _short_key(str(d2.get("key", "")))
		if not k2.is_empty():
			out_map[k2] = d2

func _merge_records_from_dir(dir_path: String, out_map: Dictionary) -> void:
	var abs_dir := ProjectSettings.globalize_path(dir_path)
	var dir := DirAccess.open(abs_dir)
	if dir == null:
		return
	var files: PackedStringArray = PackedStringArray()
	dir.list_dir_begin()
	var fname := dir.get_next()
	while fname != "":
		if not dir.current_is_dir() and fname.ends_with(".json"):
			files.append(fname)
		fname = dir.get_next()
	dir.list_dir_end()
	files.sort()
	for fn in files:
		_merge_records_from_path(abs_dir.path_join(fn), out_map)

func _reload_sound_bindings() -> void:
	_sound_groups.clear()
	_block_bindings.clear()
	_item_bindings.clear()
	_entity_bindings.clear()

	var base_data := ProjectSettings.globalize_path("res://../data")
	_merge_records_from_path(base_data.path_join("sound_groups.json"), _sound_groups)
	_merge_records_from_dir(base_data.path_join("sound_groups"), _sound_groups)
	_merge_records_from_path(base_data.path_join("blocks.json"), _block_bindings)
	_merge_records_from_dir(base_data.path_join("blocks"), _block_bindings)
	_merge_records_from_path(base_data.path_join("items.json"), _item_bindings)
	_merge_records_from_dir(base_data.path_join("items"), _item_bindings)
	_merge_records_from_path(base_data.path_join("entities.json"), _entity_bindings)
	_merge_records_from_dir(base_data.path_join("entities"), _entity_bindings)

	if not _project_dir.is_empty():
		var proj := ProjectSettings.globalize_path(_project_dir)
		_merge_records_from_path(proj.path_join("sound_groups.json"), _sound_groups)
		_merge_records_from_dir(proj.path_join("sound_groups"), _sound_groups)
		_merge_records_from_path(proj.path_join("blocks.json"), _block_bindings)
		_merge_records_from_dir(proj.path_join("blocks"), _block_bindings)
		_merge_records_from_path(proj.path_join("items.json"), _item_bindings)
		_merge_records_from_dir(proj.path_join("items"), _item_bindings)
		_merge_records_from_path(proj.path_join("entities.json"), _entity_bindings)
		_merge_records_from_dir(proj.path_join("entities"), _entity_bindings)

	# Normalize BlockComponent::Sounds if present in components[]
	for bk in _block_bindings.keys():
		var rec: Dictionary = _block_bindings[bk]
		var comps: Variant = rec.get("components", null)
		if typeof(comps) == TYPE_ARRAY:
			var arr: Array = comps
			for comp in arr:
				if typeof(comp) == TYPE_DICTIONARY and str(comp.get("type", "")) == "sounds":
					if not rec.has("sound_group") and comp.has("group"):
						rec["sound_group"] = comp.get("group")
					if not rec.has("sounds") and comp.has("overrides"):
						rec["sounds"] = comp.get("overrides")

func resolve_block_cue(block_key: String, action: String) -> String:
	var bk := _short_key(block_key)
	if not bk.is_empty() and _block_bindings.has(bk):
		var rec: Dictionary = _block_bindings[bk]
		var ov: Variant = rec.get("sounds", null)
		if typeof(ov) == TYPE_DICTIONARY:
			var ov_cue := str((ov as Dictionary).get(action, "")).strip_edges()
			if not ov_cue.is_empty() and _cues.has(ov_cue):
				return ov_cue
		var sg_key := _short_key(str(rec.get("sound_group", "")))
		if not sg_key.is_empty() and _sound_groups.has(sg_key):
			var sg: Dictionary = _sound_groups[sg_key]
			var sg_cue := str(sg.get(action, "")).strip_edges()
			if not sg_cue.is_empty() and _cues.has(sg_cue):
				return sg_cue
	if action == "place":
		return "block_place"
	if action == "step":
		return "player_footstep"
	if action == "interact":
		return "interact_chime"
	return "block_break"

func resolve_item_cue(item_key: String, action: String) -> String:
	var ik := _short_key(item_key)
	if not ik.is_empty() and _item_bindings.has(ik):
		var rec: Dictionary = _item_bindings[ik]
		var ov: Variant = rec.get("sounds", null)
		if typeof(ov) == TYPE_DICTIONARY:
			var ov_cue := str((ov as Dictionary).get(action, "")).strip_edges()
			if not ov_cue.is_empty() and _cues.has(ov_cue):
				return ov_cue
		if action == "place":
			var pb_val: Variant = rec.get("place_block", null)
			var pb := _short_key(str(pb_val)) if typeof(pb_val) == TYPE_STRING else ""
			if not pb.is_empty():
				return resolve_block_cue(pb, "place")
	elif action == "place" and not ik.is_empty():
		return resolve_block_cue(ik, "place")
	if action == "place":
		return "block_place"
	if action == "hit":
		return "combat_hit"
	return "ui_click"

func resolve_entity_cue(entity_key: String, action: String) -> String:
	var ek := _short_key(entity_key)
	if not ek.is_empty() and _entity_bindings.has(ek):
		var rec: Dictionary = _entity_bindings[ek]
		var ov: Variant = rec.get("sounds", null)
		if typeof(ov) == TYPE_DICTIONARY:
			var ov_cue := str((ov as Dictionary).get(action, "")).strip_edges()
			if not ov_cue.is_empty() and _cues.has(ov_cue):
				return ov_cue
	if action == "interact":
		return "interact_chime"
	if action == "hurt" and ek == "player" and _cues.has("player_hurt"):
		return "player_hurt"
	return "combat_hit"

func play_block_sfx(block_key: String, action: String, volume_db: float = 0.0) -> bool:
	return play_sfx(resolve_block_cue(block_key, action), volume_db)

func play_block_sfx_3d(block_key: String, action: String, world_pos: Vector3, volume_db: float = 0.0) -> bool:
	return play_sfx_3d(resolve_block_cue(block_key, action), world_pos, volume_db)

func play_item_sfx(item_key: String, action: String, volume_db: float = 0.0) -> bool:
	return play_sfx(resolve_item_cue(item_key, action), volume_db)

func play_item_sfx_3d(item_key: String, action: String, world_pos: Vector3, volume_db: float = 0.0) -> bool:
	return play_sfx_3d(resolve_item_cue(item_key, action), world_pos, volume_db)

func play_entity_sfx(entity_key: String, action: String, volume_db: float = 0.0) -> bool:
	return play_sfx(resolve_entity_cue(entity_key, action), volume_db)

func play_entity_sfx_3d(entity_key: String, action: String, world_pos: Vector3, volume_db: float = 0.0) -> bool:
	return play_sfx_3d(resolve_entity_cue(entity_key, action), world_pos, volume_db)

func _strip_variant_suffix(cue_name: String) -> String:
	var idx := cue_name.rfind("_")
	if idx <= 0 or idx >= cue_name.length() - 1:
		return cue_name
	var tail := cue_name.substr(idx + 1)
	if tail.is_valid_int():
		return cue_name.substr(0, idx)
	return cue_name

func _collect_manifest_audio(root_dir: String, out_entries: Dictionary) -> void:
	var manifest_path := root_dir.path_join("assets/manifest.json")
	if not FileAccess.file_exists(manifest_path):
		return
	var f := FileAccess.open(manifest_path, FileAccess.READ)
	if f == null:
		return
	var parsed = JSON.parse_string(f.get_as_text())
	if typeof(parsed) != TYPE_DICTIONARY:
		return
	var audio_arr = parsed.get("audio", [])
	if typeof(audio_arr) != TYPE_ARRAY:
		return
	for item in audio_arr:
		if typeof(item) != TYPE_DICTIONARY:
			continue
		var cue_name := str(item.get("name", "")).strip_edges()
		var rel_path := str(item.get("path", "")).strip_edges()
		if cue_name.is_empty() or rel_path.is_empty():
			continue
		var abs_path := ProjectSettings.globalize_path(root_dir.path_join(rel_path))
		if not FileAccess.file_exists(abs_path):
			continue
		var copy_item: Dictionary = item.duplicate(true)
		copy_item["_abs_path"] = abs_path
		out_entries[cue_name] = copy_item

func _load_audio_stream(entry: Dictionary) -> AudioStream:
	var abs_path := str(entry.get("_abs_path", ""))
	if abs_path.is_empty() or not FileAccess.file_exists(abs_path):
		return null
	var ext := abs_path.get_extension().to_lower()
	if ext == "ogg":
		var ogg := AudioStreamOggVorbis.load_from_file(abs_path)
		if ogg != null:
			ogg.loop = bool(entry.get("loop", false))
		return ogg
	if ext == "wav":
		var wav := AudioStreamWAV.load_from_file(abs_path)
		return wav
	return null

func has_cue(cue_name: String) -> bool:
	return _cues.has(cue_name)

func get_loaded_cues() -> PackedStringArray:
	var keys: PackedStringArray = PackedStringArray()
	for k in _cues.keys():
		keys.append(str(k))
	return keys

func get_cue_stream(cue_name: String) -> AudioStream:
	return _cues.get(cue_name, null)

func is_muted() -> bool:
	return _muted

func set_muted(muted: bool) -> void:
	_muted = muted
	_refresh_ambient_playback()
	_refresh_rain_playback()
	_refresh_bgm_playback()
	_persist_if_interactive()

func get_master_volume() -> float:
	return _master_volume

func set_master_volume(vol: float) -> void:
	_master_volume = clampf(vol, 0.0, 1.0)
	_refresh_ambient_playback()
	_refresh_rain_playback()
	_refresh_bgm_playback()
	_persist_if_interactive()

func get_sfx_volume() -> float:
	return _sfx_volume

func set_sfx_volume(vol: float) -> void:
	_sfx_volume = clampf(vol, 0.0, 1.0)
	_persist_if_interactive()

func get_ambient_volume() -> float:
	return _ambient_volume

func set_ambient_volume(vol: float) -> void:
	_ambient_volume = clampf(vol, 0.0, 1.0)
	_refresh_ambient_playback()
	_refresh_rain_playback()
	_persist_if_interactive()

func get_bgm_volume() -> float:
	return _bgm_volume

func set_bgm_volume(vol: float) -> void:
	_bgm_volume = clampf(vol, 0.0, 1.0)
	_refresh_bgm_playback()
	_persist_if_interactive()

func get_current_bgm_cue() -> String:
	return _current_bgm_cue

func get_audio_settings() -> Dictionary:
	return {
		"muted": _muted,
		"master_volume": _master_volume,
		"sfx_volume": _sfx_volume,
		"ambient_volume": _ambient_volume,
		"bgm_volume": _bgm_volume,
	}

func load_settings(path: String = DEFAULT_SETTINGS_PATH) -> bool:
	if not FileAccess.file_exists(path):
		return false
	var f := FileAccess.open(path, FileAccess.READ)
	if f == null:
		return false
	var parsed: Variant = JSON.parse_string(f.get_as_text())
	if typeof(parsed) != TYPE_DICTIONARY:
		return false
	var d: Dictionary = parsed
	_muted = bool(d.get("muted", _muted))
	_master_volume = clampf(float(d.get("master_volume", _master_volume)), 0.0, 1.0)
	_sfx_volume = clampf(float(d.get("sfx_volume", _sfx_volume)), 0.0, 1.0)
	_ambient_volume = clampf(float(d.get("ambient_volume", _ambient_volume)), 0.0, 1.0)
	_bgm_volume = clampf(float(d.get("bgm_volume", _bgm_volume)), 0.0, 1.0)
	_refresh_ambient_playback()
	_refresh_bgm_playback()
	return true

func save_settings(path: String = DEFAULT_SETTINGS_PATH) -> bool:
	var f := FileAccess.open(path, FileAccess.WRITE)
	if f == null:
		return false
	f.store_string(JSON.stringify(get_audio_settings(), "\t"))
	return true

func _persist_if_interactive() -> void:
	if DisplayServer.get_name() != "headless":
		save_settings()

func _refresh_ambient_playback() -> void:
	if _ambient_player == null:
		return
	var gain := _master_volume * _ambient_volume
	if _muted or gain <= 0.001:
		if _ambient_player.playing:
			_ambient_player.stop()
		return
	if _current_ambient_cue.is_empty() or not _cues.has(_current_ambient_cue):
		return
	_ambient_player.stream = _cues[_current_ambient_cue]
	_ambient_player.volume_db = _current_ambient_base_db + linear_to_db(gain)
	if not _ambient_player.playing and DisplayServer.get_name() != "headless":
		_ambient_player.play()

func play_sfx(cue_name: String, volume_db: float = 0.0, pitch_jitter: float = 0.10) -> bool:
	var gain := _master_volume * _sfx_volume
	if _muted or gain <= 0.001 or not _cues.has(cue_name) or _players_2d.is_empty():
		return false
	var player := _players_2d[_next_2d_idx % _players_2d.size()]
	_next_2d_idx += 1
	player.stream = _cues[cue_name]
	player.volume_db = volume_db + linear_to_db(gain)
	if pitch_jitter > 0.0 and not (player.stream is AudioStreamRandomizer):
		player.pitch_scale = randf_range(1.0 - pitch_jitter, 1.0 + pitch_jitter)
	else:
		player.pitch_scale = 1.0
	player.play()
	return true

func play_sfx_3d(cue_name: String, world_pos: Vector3, volume_db: float = 0.0, pitch_jitter: float = 0.10) -> bool:
	var gain := _master_volume * _sfx_volume
	if _muted or gain <= 0.001 or not _cues.has(cue_name) or _players_3d.is_empty():
		return false
	var player := _players_3d[_next_3d_idx % _players_3d.size()]
	_next_3d_idx += 1
	player.stream = _cues[cue_name]
	player.global_position = world_pos
	player.volume_db = volume_db + linear_to_db(gain)
	if pitch_jitter > 0.0 and not (player.stream is AudioStreamRandomizer):
		player.pitch_scale = randf_range(1.0 - pitch_jitter, 1.0 + pitch_jitter)
	else:
		player.pitch_scale = 1.0
	player.play()
	return true

func play_ambient(cue_name: String, volume_db: float = -12.0) -> bool:
	if not _cues.has(cue_name) or _ambient_player == null:
		return false
	_current_ambient_cue = cue_name
	_current_ambient_base_db = volume_db
	var gain := _master_volume * _ambient_volume
	if _muted or gain <= 0.001:
		_ambient_player.stop()
		return false
	_ambient_player.stream = _cues[cue_name]
	_ambient_player.volume_db = volume_db + linear_to_db(gain)
	_ambient_player.play()
	return true

func stop_ambient() -> void:
	_current_ambient_cue = ""
	if _ambient_player != null:
		_ambient_player.stop()

func _process(delta: float) -> void:
	if _bgm_combat_hold_timer > 0.0:
		_bgm_combat_hold_timer = maxf(0.0, _bgm_combat_hold_timer - delta)
	if not _bgm_fading or _bgm_players.size() < 2:
		return
	_bgm_fade_elapsed += delta
	var t := 1.0 if _bgm_fade_duration <= 0.01 else clampf(_bgm_fade_elapsed / _bgm_fade_duration, 0.0, 1.0)
	var active_p := _bgm_players[_bgm_active_idx]
	var prev_p := _bgm_players[1 - _bgm_active_idx]
	var gain := _master_volume * _bgm_volume
	var target_db := _current_bgm_base_db + linear_to_db(maxf(gain, 0.0001))
	active_p.volume_db = lerpf(-48.0, target_db, t)
	prev_p.volume_db = lerpf(target_db, -48.0, t)
	if t >= 1.0:
		_bgm_fading = false
		if prev_p.playing:
			prev_p.stop()

func _refresh_bgm_playback() -> void:
	if _bgm_players.is_empty():
		return
	var gain := _master_volume * _bgm_volume
	if _muted or gain <= 0.001:
		for bp in _bgm_players:
			if bp.playing:
				bp.stop()
		_bgm_fading = false
		return
	if _current_bgm_cue.is_empty() or not _cues.has(_current_bgm_cue):
		return
	var active_p := _bgm_players[_bgm_active_idx]
	active_p.stream = _cues[_current_bgm_cue]
	active_p.volume_db = _current_bgm_base_db + linear_to_db(gain)
	if not active_p.playing and DisplayServer.get_name() != "headless":
		active_p.play()

func play_bgm(cue_name: String, volume_db: float = -10.0, fade_sec: float = 1.6) -> bool:
	if not _cues.has(cue_name) or _bgm_players.size() < 2:
		return false
	if cue_name == _current_bgm_cue and _bgm_players[_bgm_active_idx].playing:
		return true
	_current_bgm_cue = cue_name
	_current_bgm_base_db = volume_db
	var gain := _master_volume * _bgm_volume
	if _muted or gain <= 0.001:
		for bp in _bgm_players:
			bp.stop()
		_bgm_fading = false
		return false
	var next_idx := 1 - _bgm_active_idx
	var next_p := _bgm_players[next_idx]
	var prev_p := _bgm_players[_bgm_active_idx]
	_bgm_active_idx = next_idx
	next_p.stream = _cues[cue_name]
	var target_db := volume_db + linear_to_db(gain)
	if DisplayServer.get_name() == "headless" or fade_sec <= 0.05 or not prev_p.playing:
		prev_p.stop()
		next_p.volume_db = target_db
		if DisplayServer.get_name() != "headless":
			next_p.play()
		_bgm_fading = false
		return true
	next_p.volume_db = -48.0
	next_p.play()
	_bgm_fade_elapsed = 0.0
	_bgm_fade_duration = fade_sec
	_bgm_fading = true
	return true

func stop_bgm() -> void:
	_current_bgm_cue = ""
	_bgm_fading = false
	for bp in _bgm_players:
		bp.stop()

func update_world_music_state(daylight: float, in_combat: bool) -> void:
	if in_combat:
		_bgm_combat_hold_timer = 10.0
	var desired := ""
	if _bgm_combat_hold_timer > 0.0 and has_cue("bgm_combat_tension"):
		desired = "bgm_combat_tension"
	elif daylight < 0.42 and has_cue("bgm_night_camp"):
		desired = "bgm_night_camp"
	elif has_cue("bgm_day_grove"):
		desired = "bgm_day_grove"
	if not desired.is_empty() and desired != _current_bgm_cue:
		play_bgm(desired, -10.0, 1.8)


func set_weather_audio(rain_strength: float, sheltered: bool) -> void:
	_rain_strength_audio = clampf(rain_strength, 0.0, 1.0)
	_rain_sheltered = sheltered
	_refresh_rain_playback()


func _refresh_rain_playback() -> void:
	if _rain_player == null or DisplayServer.get_name() == "headless":
		return
	var gain := _master_volume * _ambient_volume * _rain_strength_audio
	if _muted or gain <= 0.01:
		if _rain_player.playing:
			_rain_player.stop()
		return
	var shelter_db := -9.5 if _rain_sheltered else 0.0
	_rain_player.volume_db = -10.0 + shelter_db + linear_to_db(gain)
	_rain_player.pitch_scale = 0.78 if _rain_sheltered else 1.0
	if not _rain_player.playing:
		_rain_player.play()


func play_thunder() -> void:
	if _thunder_player == null or DisplayServer.get_name() == "headless":
		return
	var gain := _master_volume * _sfx_volume
	if _muted or gain <= 0.005:
		return
	_thunder_player.volume_db = -6.0 + linear_to_db(gain)
	_thunder_player.pitch_scale = randf_range(0.84, 1.08)
	_thunder_player.play()


static func _build_procedural_rain_stream() -> AudioStreamWAV:
	var sr := 16000
	var samples := sr * 2 # 2-second seamless filtered rain loop
	var data := PackedByteArray()
	data.resize(samples * 2)
	var rng := RandomNumberGenerator.new()
	rng.seed = 4099
	var lp1 := 0.0
	var lp2 := 0.0
	for i in range(samples):
		var white := rng.randf_range(-1.0, 1.0)
		# Soft pink-ish rainfall spectrum (warm drizzle + gentle hiss)
		lp1 = lp1 * 0.78 + white * 0.22
		lp2 = lp2 * 0.94 + lp1 * 0.06
		var sample := clampf((lp1 * 0.55 + lp2 * 0.85) * 0.65, -0.95, 0.95)
		var s16 := int(round(sample * 32767.0))
		data[i * 2] = s16 & 0xFF
		data[i * 2 + 1] = (s16 >> 8) & 0xFF
	var wav := AudioStreamWAV.new()
	wav.format = AudioStreamWAV.FORMAT_16_BITS
	wav.mix_rate = sr
	wav.stereo = false
	wav.loop_mode = AudioStreamWAV.LOOP_FORWARD
	wav.loop_begin = 0
	wav.loop_end = samples
	wav.data = data
	return wav


static func _build_procedural_thunder_stream() -> AudioStreamWAV:
	var sr := 16000
	var samples := int(sr * 2.2)
	var data := PackedByteArray()
	data.resize(samples * 2)
	var rng := RandomNumberGenerator.new()
	rng.seed = 8191
	var lp := 0.0
	for i in range(samples):
		var t := float(i) / float(samples)
		var env := pow(1.0 - t, 1.9) * minf(t * 28.0, 1.0)
		var rumble := 0.72 + 0.28 * sin(t * 34.0)
		var white := rng.randf_range(-1.0, 1.0)
		lp = lp * 0.94 + white * 0.06
		var crack := white * exp(-t * 18.0) * 0.35
		var sample := clampf((lp * 2.2 * rumble + crack) * env, -0.95, 0.95)
		var s16 := int(round(sample * 32767.0))
		data[i * 2] = s16 & 0xFF
		data[i * 2 + 1] = (s16 >> 8) & 0xFF
	var wav := AudioStreamWAV.new()
	wav.format = AudioStreamWAV.FORMAT_16_BITS
	wav.mix_rate = sr
	wav.stereo = false
	wav.data = data
	return wav
