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
var _current_ambient_cue: String = ""
var _current_ambient_base_db: float = -12.0
var _cues: Dictionary = {} # cue_name -> AudioStream
var _categories: Dictionary = {} # cue_name -> String
var _players_2d: Array[AudioStreamPlayer] = []
var _players_3d: Array[AudioStreamPlayer3D] = []
var _ambient_player: AudioStreamPlayer
var _next_2d_idx: int = 0
var _next_3d_idx: int = 0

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
	if DisplayServer.get_name() != "headless" and has_cue("ambient_grove"):
		play_ambient("ambient_grove", -12.0)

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
		if is_loop or cat == "ambient":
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

	return _cues.size()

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
	_persist_if_interactive()

func get_master_volume() -> float:
	return _master_volume

func set_master_volume(vol: float) -> void:
	_master_volume = clampf(vol, 0.0, 1.0)
	_refresh_ambient_playback()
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
	_persist_if_interactive()

func get_audio_settings() -> Dictionary:
	return {
		"muted": _muted,
		"master_volume": _master_volume,
		"sfx_volume": _sfx_volume,
		"ambient_volume": _ambient_volume,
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
	_refresh_ambient_playback()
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
