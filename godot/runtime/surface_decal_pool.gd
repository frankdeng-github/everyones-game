extends Node3D
class_name SurfaceDecalPool

## Lightweight ring-buffer Decal pool for footprints (sand/dirt/grass) and impact dust marks.

const FOOTPRINT_BLOCKS: Array[String] = ["sand", "dirt", "grass"]

var _enabled: bool = false
var _max_decals: int = 48
var _entries: Array[Dictionary] = [] # {node: Decal, age: float, ttl: float}
var _next_idx: int = 0
var _footprint_tex: ImageTexture = null
var _impact_tex: ImageTexture = null
var _is_headless: bool = false


func _ready() -> void:
	_is_headless = DisplayServer.get_name().to_lower().contains("headless")
	_footprint_tex = _make_footprint_texture()
	_impact_tex = _make_impact_texture()


func setup(visual_env: Node = null) -> void:
	if visual_env != null:
		if visual_env.has_signal("profile_applied"):
			var cb := Callable(self, "apply_visual_profile")
			if not visual_env.is_connected("profile_applied", cb):
				visual_env.connect("profile_applied", cb)
		if visual_env.has_method("get_profile"):
			apply_visual_profile(visual_env.call("get_profile"))


func apply_visual_profile(profile: Dictionary) -> void:
	var eco: Dictionary = profile.get("ecology", {})
	var tier := str(profile.get("quality_tier", "medium")).to_lower()
	if eco.has("decals_enabled") and eco["decals_enabled"] != null:
		_enabled = bool(eco["decals_enabled"])
	else:
		_enabled = (tier == "high")
	_max_decals = clampi(int(eco.get("max_decals", 48)), 0, 256)
	if not _enabled:
		clear_all()


func clear_all() -> void:
	for e in _entries:
		var node = e.get("node", null)
		if node != null and is_instance_valid(node):
			node.visible = false
		e["age"] = float(e.get("ttl", 1.0))


func spawn_footprint(world_pos: Vector3, yaw: float, block_key: String, right_foot: bool = false) -> void:
	if not _enabled or _is_headless or _max_decals <= 0:
		return
	var short_key := block_key.get_slice(":", block_key.get_slice_count(":") - 1)
	if not (short_key in FOOTPRINT_BLOCKS):
		return
	var side := Vector3(cos(yaw), 0.0, -sin(yaw)) * (0.14 if right_foot else -0.14)
	_spawn_decal(
		world_pos + side + Vector3(0.0, 0.04, 0.0),
		Vector3(0.32, 0.30, 0.42),
		yaw,
		_footprint_tex,
		Color(0.24, 0.19, 0.13, 0.55),
		12.0
	)


func spawn_impact_mark(world_pos: Vector3, radius: float = 0.72) -> void:
	if not _enabled or _is_headless or _max_decals <= 0:
		return
	_spawn_decal(
		world_pos + Vector3(0.0, 0.05, 0.0),
		Vector3(radius, 0.45, radius),
		randf() * TAU,
		_impact_tex,
		Color(0.18, 0.14, 0.10, 0.62),
		9.0
	)


func get_active_decal_count() -> int:
	var c := 0
	for e in _entries:
		var node = e.get("node", null)
		if node != null and is_instance_valid(node) and node.visible:
			c += 1
	return c


func _spawn_decal(pos: Vector3, size_v: Vector3, yaw: float, tex: Texture2D, mod: Color, ttl: float) -> void:
	if _entries.size() < _max_decals:
		var d := Decal.new()
		d.upper_fade = 0.25
		d.lower_fade = 0.25
		add_child(d)
		_entries.append({"node": d, "age": 0.0, "ttl": ttl, "base_alpha": mod.a})
		_configure_decal(d, pos, size_v, yaw, tex, mod)
		return
	var idx := _next_idx % _entries.size()
	_next_idx += 1
	var entry: Dictionary = _entries[idx]
	entry["age"] = 0.0
	entry["ttl"] = ttl
	entry["base_alpha"] = mod.a
	_configure_decal(entry["node"] as Decal, pos, size_v, yaw, tex, mod)


func _configure_decal(d: Decal, pos: Vector3, size_v: Vector3, yaw: float, tex: Texture2D, mod: Color) -> void:
	d.global_position = pos
	d.rotation = Vector3(0.0, yaw, 0.0)
	d.size = size_v
	d.texture_albedo = tex
	d.modulate = mod
	d.visible = true


func _process(delta: float) -> void:
	if _entries.is_empty():
		return
	for e in _entries:
		var d := e.get("node", null) as Decal
		if d == null or not is_instance_valid(d) or not d.visible:
			continue
		var age := float(e["age"]) + delta
		var ttl := maxf(float(e["ttl"]), 0.1)
		e["age"] = age
		if age >= ttl:
			d.visible = false
		elif age > ttl * 0.65:
			var remain := 1.0 - ((age - ttl * 0.65) / (ttl * 0.35))
			var col := d.modulate
			col.a = float(e.get("base_alpha", 0.55)) * clampf(remain, 0.0, 1.0)
			d.modulate = col


static func _make_footprint_texture() -> ImageTexture:
	var img := Image.create(16, 16, false, Image.FORMAT_RGBA8)
	img.fill(Color(0, 0, 0, 0))
	for y in range(2, 14):
		for x in range(5, 11):
			if (y == 2 or y == 13) and (x == 5 or x == 10):
				continue
			if y == 9 and (x == 5 or x == 10):
				continue
			var a := 0.85 if (x > 5 and x < 10 and y > 2 and y < 13) else 0.45
			img.set_pixel(x, y, Color(1.0, 1.0, 1.0, a))
	return ImageTexture.create_from_image(img)


static func _make_impact_texture() -> ImageTexture:
	var img := Image.create(16, 16, false, Image.FORMAT_RGBA8)
	img.fill(Color(0, 0, 0, 0))
	var center := Vector2(7.5, 7.5)
	for y in range(16):
		for x in range(16):
			var d := Vector2(float(x), float(y)).distance_to(center) / 7.5
			if d <= 1.0:
				var a := clampf((1.0 - d) * 0.9, 0.0, 0.9)
				img.set_pixel(x, y, Color(1.0, 1.0, 1.0, a))
	return ImageTexture.create_from_image(img)
