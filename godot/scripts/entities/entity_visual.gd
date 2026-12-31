extends Node3D
class_name EntityVisual

const ModelLoader = preload("res://scripts/entities/entity_model_loader.gd")

static var _texture_cache: Dictionary = {}

@export var bob_speed: float = 4.0
@export var bob_amplitude: float = 0.05

var _sprite: Sprite3D
var _model_holder: Node3D
var _model_root: Node3D
var _label: Label3D
var _base_pos: Vector3 = Vector3.ZERO
var _render_pos: Vector3 = Vector3.ZERO
var _has_snapshot: bool = false
var _walk_phase: float = 0.0
var _move_weight: float = 0.0
var _move_hold_timer: float = 0.0
var _target_yaw: float = 0.0
var _has_yaw: bool = false
var _time: float = 0.0
var _is_moving: bool = false
var _is_attacking: bool = false
var _hurt_flash: bool = false
var _height: float = 1.6
var _current_sprite_key: String = ""
var _current_model_key: String = ""
var _current_visual_type: String = "sprite_2d"

func _ready() -> void:
	_sprite = Sprite3D.new()
	_sprite.billboard = BaseMaterial3D.BILLBOARD_FIXED_Y
	_sprite.texture_filter = BaseMaterial3D.TEXTURE_FILTER_NEAREST
	_sprite.pixel_size = 0.05
	add_child(_sprite)

	_model_holder = Node3D.new()
	_model_holder.name = "ModelHolder"
	_model_holder.visible = false
	add_child(_model_holder)

	_label = Label3D.new()
	_label.billboard = BaseMaterial3D.BILLBOARD_ENABLED
	_label.font_size = 22
	_label.outline_size = 5
	_label.modulate = Color(1.0, 1.0, 1.0, 1.0)
	add_child(_label)

static func _get_cached_texture(sprite_key: String, category: String) -> Texture2D:
	var env_proj := OS.get_environment("EVERYONES_GAME_PROJECT_DIR").strip_edges()
	var base_key := sprite_key if not sprite_key.is_empty() else ("_fallback_" + category)
	var cache_key := env_proj + "|" + base_key
	if _texture_cache.has(cache_key):
		return _texture_cache[cache_key]

	var img: Image = null
	if not sprite_key.is_empty():
		if not env_proj.is_empty():
			var proj_tex := env_proj.path_join("assets/sprites/%s.png" % sprite_key)
			if FileAccess.file_exists(proj_tex):
				img = Image.load_from_file(proj_tex)
		if img == null:
			var tex_path := ProjectSettings.globalize_path("res://../assets/sprites/%s.png" % sprite_key)
			if FileAccess.file_exists(tex_path):
				img = Image.load_from_file(tex_path)

	if img == null:
		img = Image.create(16, 24, false, Image.FORMAT_RGBA8)
		var fallback_color := Color(0.75, 0.75, 0.75, 1.0)
		match category:
			"monster":
				fallback_color = Color(0.9, 0.25, 0.25, 1.0)
			"creature":
				fallback_color = Color(0.35, 0.85, 0.45, 1.0)
			"npc":
				fallback_color = Color(0.35, 0.65, 0.95, 1.0)
			"companion":
				fallback_color = Color(0.35, 0.85, 0.95, 1.0)
		img.fill(fallback_color)

	var tex := ImageTexture.create_from_image(img)
	_texture_cache[cache_key] = tex
	return tex

func apply_snapshot(data: Dictionary) -> void:
	var pos := Vector3(float(data.get("x", 0.0)), float(data.get("y", 0.0)), float(data.get("z", 0.0)))
	if not _has_snapshot:
		_has_snapshot = true
		_base_pos = pos
		_render_pos = pos
		global_position = pos
		_is_moving = false
		_move_weight = 0.0
		_move_hold_timer = 0.0
	else:
		var snap_horiz := Vector2(pos.x - _base_pos.x, pos.z - _base_pos.z).length()
		if pos.distance_to(_base_pos) > 4.0:
			_render_pos = pos
			global_position = pos
			_move_weight = 0.0
			_move_hold_timer = 0.0
		elif snap_horiz > 0.005:
			_move_hold_timer = 0.16
		_base_pos = pos

	_height = max(0.4, float(data.get("height", 1.6)))
	var sprite_key := str(data.get("sprite", ""))
	var model_key := str(data.get("model", ""))
	var visual_type := str(data.get("visual_type", "sprite_2d"))
	var category := str(data.get("category", ""))
	var wants_3d := visual_type == "voxel_model" or visual_type == "model_3d"

	if wants_3d and not model_key.is_empty():
		if model_key != _current_model_key or visual_type != _current_visual_type or _model_root == null:
			_current_model_key = model_key
			_current_visual_type = visual_type
			if _model_root != null:
				_model_root.queue_free()
				_model_root = null
			_model_root = ModelLoader.load_model(model_key)
			if _model_root != null:
				_model_holder.add_child(_model_root)
		if _model_root != null:
			_model_holder.visible = true
			_sprite.visible = false
			var next_yaw := float(data.get("yaw", 0.0))
			if not _has_yaw:
				_has_yaw = true
				_target_yaw = next_yaw
				_model_holder.rotation.y = next_yaw
			else:
				_target_yaw = next_yaw
		else:
			_model_holder.visible = false
			_sprite.visible = true
	else:
		_current_visual_type = visual_type
		_model_holder.visible = false
		_sprite.visible = true

	if _sprite.visible and (sprite_key != _current_sprite_key or _sprite.texture == null):
		_current_sprite_key = sprite_key
		var tex := _get_cached_texture(sprite_key, category)
		_sprite.texture = tex
		var tex_h := float(tex.get_height()) if tex != null and tex.get_height() > 0 else 24.0
		_sprite.pixel_size = _height / tex_h
		_sprite.position.y = _height * 0.5

	var hurt_ticks := int(data.get("hurt_flash_ticks", 0))
	_hurt_flash = hurt_ticks > 0
	_is_attacking = str(data.get("state", "")) == "attack"
	if _hurt_flash:
		_sprite.modulate = Color(1.0, 0.25, 0.25, 1.0)
	else:
		_sprite.modulate = Color.WHITE

	var hp := float(data.get("hp", 0.0))
	var max_hp := float(data.get("max_hp", 0.0))
	var faction := str(data.get("faction", ""))
	var display_name := str(data.get("name", data.get("key", "")))
	var show_hp := (max_hp > 0.0 and hp < max_hp) or category == "monster" or faction == "hostile"

	_label.position.y = _height + 0.35
	if show_hp and max_hp > 0.0:
		_label.text = "%s\n%d/%d" % [display_name, int(ceil(hp)), int(ceil(max_hp))]
		_label.visible = true
	elif not display_name.is_empty():
		_label.text = display_name
		_label.visible = true
	else:
		_label.visible = false

func _process(delta: float) -> void:
	_time += delta
	var prev_render := _render_pos
	if not _has_snapshot:
		_render_pos = _base_pos
	else:
		_render_pos = _render_pos.lerp(_base_pos, clampf(delta * 16.0, 0.0, 1.0))
	var horiz_dist := Vector2(_render_pos.x - prev_render.x, _render_pos.z - prev_render.z).length()
	if horiz_dist > 2.5:
		horiz_dist = 0.0
	if _move_hold_timer > 0.0:
		_move_hold_timer = maxf(0.0, _move_hold_timer - delta)
	var moving_now := horiz_dist > 0.0005 or _move_hold_timer > 0.0
	_is_moving = moving_now
	if horiz_dist > 0.0005:
		_walk_phase = ModelLoader.advance_walk_phase_for_model(_walk_phase, horiz_dist, _model_root, _height)
	_move_weight = move_toward(_move_weight, 1.0 if moving_now else 0.0, delta * 10.0)

	if _model_root != null and _model_holder.visible:
		global_position = _render_pos
		_model_holder.rotation.y = lerp_angle(_model_holder.rotation.y, _target_yaw, 1.0 - exp(-12.0 * delta))
		ModelLoader.animate_model(
			_model_root,
			_time,
			_move_weight > 0.01,
			_is_attacking,
			_hurt_flash,
			_walk_phase,
			_move_weight,
			"",
			false,
			0.0,
			delta
		)
		return
	var bob: float = lerpf(
		sin(_time * bob_speed * 0.6) * bob_amplitude * 0.4,
		absf(sin(_walk_phase)) * bob_amplitude,
		_move_weight
	)
	global_position = _render_pos + Vector3(0.0, bob, 0.0)
