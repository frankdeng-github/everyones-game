extends Node3D
class_name FoliageInstancer

## GPU-instanced stylized grass tufts & wildflowers via MultiMeshInstance3D.
## Deterministically populated around the active player/camera from voxel surface queries.

const FoliageWindShader = preload("res://shaders/foliage_wind.gdshader")

const MAX_GRASS_INSTANCES: int = 1200
const MAX_FLOWER_INSTANCES: int = 240
const REBUILD_STEP_BLOCKS: int = 5
const REBUILD_COOLDOWN_SEC: float = 0.35
const FALLBACK_SCAN_BUDGET_USEC: int = 850

const GRASS_PALETTE: Array[Color] = [
	Color(0.26, 0.52, 0.18),
	Color(0.32, 0.58, 0.21),
	Color(0.22, 0.46, 0.16),
	Color(0.37, 0.60, 0.23),
]
const FLOWER_PALETTE: Array[Color] = [
	Color(0.92, 0.72, 0.24), # Sunlit Amber
	Color(0.84, 0.38, 0.22), # Terracotta blossom
	Color(0.95, 0.91, 0.80), # Warm cream daisy
]

var _world_bridge: Node = null
var _anchor_node: Node3D = null
var _grass_mm_node: MultiMeshInstance3D = null
var _flower_mm_node: MultiMeshInstance3D = null
var _grass_mat: ShaderMaterial = null
var _flower_mat: ShaderMaterial = null
var _enabled: bool = true
var _density: float = 0.55
var _draw_distance: float = 28.0
var _last_center: Vector2i = Vector2i(999999, 999999)
var _last_chunk_count: int = -1
var _dirty: bool = true
var _is_headless: bool = false
var _cooldown: float = 0.0
var _last_wind: float = -1.0
var _last_sss: float = -1.0
var _profile_initialized: bool = false

# Time-sliced fallback scan state (only used when world_bridge lacks get_loaded_surface_spots).
var _fb_active: bool = false
var _fb_center: Vector2i = Vector2i.ZERO
var _fb_radius: int = 28
var _fb_dz: int = 0
var _fb_dx: int = 0
var _fb_grass_xforms: Array[Transform3D] = []
var _fb_grass_colors: Array[Color] = []
var _fb_flower_xforms: Array[Transform3D] = []
var _fb_flower_colors: Array[Color] = []


func _ready() -> void:
	_is_headless = DisplayServer.get_name().to_lower().contains("headless")
	_build_multimeshes()


func setup(world_bridge: Node, anchor_node: Node3D, visual_env: Node = null) -> void:
	_world_bridge = world_bridge
	_anchor_node = anchor_node
	if visual_env != null:
		if visual_env.has_signal("profile_applied"):
			var cb := Callable(self, "apply_visual_profile")
			if not visual_env.is_connected("profile_applied", cb):
				visual_env.connect("profile_applied", cb)
		if visual_env.has_method("get_profile"):
			apply_visual_profile(visual_env.call("get_profile"))
	_dirty = true


func apply_visual_profile(profile: Dictionary) -> void:
	var eco: Dictionary = profile.get("ecology", {})
	var tmat: Dictionary = profile.get("terrain_material", {})
	var tier := str(profile.get("quality_tier", "medium")).to_lower()
	var new_enabled: bool
	if eco.has("foliage_instancing_enabled") and eco["foliage_instancing_enabled"] != null:
		new_enabled = bool(eco["foliage_instancing_enabled"])
	else:
		new_enabled = (tier != "low")
	var new_density := clampf(float(eco.get("foliage_density", 0.55)), 0.0, 1.0)
	if tier == "high":
		new_density = clampf(new_density * 1.25, 0.0, 1.0)
	var new_draw_distance := clampf(float(eco.get("foliage_draw_distance", 28.0)), 6.0, 64.0)

	var wind := float(tmat.get("foliage_wind_strength", 0.045))
	var sss := float(tmat.get("foliage_sss_strength", 0.42))
	if absf(wind - _last_wind) > 0.0001:
		_last_wind = wind
		if _grass_mat != null:
			_grass_mat.set_shader_parameter("wind_strength", wind * 1.2)
		if _flower_mat != null:
			_flower_mat.set_shader_parameter("wind_strength", wind * 1.35)
	if absf(sss - _last_sss) > 0.0001:
		_last_sss = sss
		if _grass_mat != null:
			_grass_mat.set_shader_parameter("sss_strength", sss)
		if _flower_mat != null:
			_flower_mat.set_shader_parameter("sss_strength", sss * 0.9)

	var geometry_changed := (
		not _profile_initialized
		or new_enabled != _enabled
		or absf(new_density - _density) > 0.0005
		or absf(new_draw_distance - _draw_distance) > 0.05
	)
	_profile_initialized = true
	_enabled = new_enabled
	_density = new_density
	_draw_distance = new_draw_distance
	if not _enabled:
		_fb_active = false
		_clear_visible()
	elif geometry_changed:
		_dirty = true


func update_daylight(daylight: float) -> void:
	var d := clampf(daylight, 0.05, 1.0)
	if _grass_mat != null:
		_grass_mat.set_shader_parameter("daylight_factor", d)
	if _flower_mat != null:
		_flower_mat.set_shader_parameter("daylight_factor", d)


func mark_dirty() -> void:
	_dirty = true


func get_active_instance_count() -> int:
	var total := 0
	if _grass_mm_node != null and _grass_mm_node.multimesh != null:
		total += _grass_mm_node.multimesh.visible_instance_count
	if _flower_mm_node != null and _flower_mm_node.multimesh != null:
		total += _flower_mm_node.multimesh.visible_instance_count
	return total


func _process(delta: float) -> void:
	if not _enabled or _world_bridge == null or _anchor_node == null:
		return
	if _fb_active:
		_step_fallback_scan()
	_cooldown = maxf(0.0, _cooldown - delta)
	if _cooldown > 0.0 and not _dirty:
		return
	var cx := int(floor(_anchor_node.global_position.x))
	var cz := int(floor(_anchor_node.global_position.z))
	var cur := Vector2i(cx, cz)
	var chunk_cnt := int(_world_bridge.call("get_chunk_count")) if _world_bridge.has_method("get_chunk_count") else _last_chunk_count
	var chunks_grew := (chunk_cnt != _last_chunk_count and _last_chunk_count >= 0 and chunk_cnt > 0)
	var moved: bool = absi(cur.x - _last_center.x) >= REBUILD_STEP_BLOCKS or absi(cur.y - _last_center.y) >= REBUILD_STEP_BLOCKS
	if not _dirty and not moved and not chunks_grew:
		return
	_last_center = cur
	_last_chunk_count = chunk_cnt
	_dirty = false
	_cooldown = REBUILD_COOLDOWN_SEC
	_rebuild_around(cur)


func _clear_visible() -> void:
	if _grass_mm_node != null and _grass_mm_node.multimesh != null:
		_grass_mm_node.multimesh.visible_instance_count = 0
	if _flower_mm_node != null and _flower_mm_node.multimesh != null:
		_flower_mm_node.multimesh.visible_instance_count = 0


func _build_multimeshes() -> void:
	var quad_mesh := _make_crossed_tuft_mesh(0.58, 0.36)
	var flower_mesh := _make_crossed_tuft_mesh(0.42, 0.38)

	_grass_mat = ShaderMaterial.new()
	_grass_mat.shader = FoliageWindShader
	_grass_mat.set_shader_parameter("is_flower", false)
	_flower_mat = ShaderMaterial.new()
	_flower_mat.shader = FoliageWindShader
	_flower_mat.set_shader_parameter("is_flower", true)

	_grass_mm_node = MultiMeshInstance3D.new()
	_grass_mm_node.name = "GrassTuftMultiMesh"
	var gmm := MultiMesh.new()
	gmm.transform_format = MultiMesh.TRANSFORM_3D
	gmm.use_colors = true
	gmm.mesh = quad_mesh
	gmm.instance_count = MAX_GRASS_INSTANCES
	gmm.visible_instance_count = 0
	_grass_mm_node.multimesh = gmm
	_grass_mm_node.material_override = _grass_mat
	_grass_mm_node.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	add_child(_grass_mm_node)

	_flower_mm_node = MultiMeshInstance3D.new()
	_flower_mm_node.name = "WildflowerMultiMesh"
	var fmm := MultiMesh.new()
	fmm.transform_format = MultiMesh.TRANSFORM_3D
	fmm.use_colors = true
	fmm.mesh = flower_mesh
	fmm.instance_count = MAX_FLOWER_INSTANCES
	fmm.visible_instance_count = 0
	_flower_mm_node.multimesh = fmm
	_flower_mm_node.material_override = _flower_mat
	_flower_mm_node.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	add_child(_flower_mm_node)


func _rebuild_around(center: Vector2i) -> void:
	if _grass_mm_node == null or _flower_mm_node == null or _world_bridge == null:
		return
	var radius := clampi(int(round(_draw_distance)), 6, 40)

	# Fast read-only Rust path: queries already-loaded client chunks in one GDExtension call
	# without ever generating unloaded server chunks or polling transport per column.
	if _world_bridge.has_method("get_loaded_surface_spots"):
		_fb_active = false
		var spots: PackedVector3Array = _world_bridge.call("get_loaded_surface_spots", center.x, center.y, radius, "grass")
		_populate_from_spots(spots)
		return

	if not _world_bridge.has_method("get_surface_height") or not _world_bridge.has_method("get_block_key_at"):
		return
	# Fallback path (time-sliced across frames so main thread never hitches).
	_fb_active = true
	_fb_center = center
	_fb_radius = radius
	_fb_dz = -radius
	_fb_dx = -radius
	_fb_grass_xforms.clear()
	_fb_grass_colors.clear()
	_fb_flower_xforms.clear()
	_fb_flower_colors.clear()
	_step_fallback_scan()


func _populate_from_spots(spots: PackedVector3Array) -> void:
	var gmm := _grass_mm_node.multimesh
	var fmm := _flower_mm_node.multimesh
	var grass_count := 0
	var flower_count := 0
	var g_threshold := clampf(_density * 0.42, 0.0, 0.65)
	var f_threshold := clampf(_density * 0.045, 0.0, 0.12)
	var g_pal_size := GRASS_PALETTE.size()
	var f_pal_size := FLOWER_PALETTE.size()

	for spot in spots:
		var wx := int(spot.x)
		var wz := int(spot.z)
		var h := _hash_2d(wx, wz)
		if h > g_threshold:
			continue
		var h2 := _hash_2d(wx * 3 + 17, wz * 5 + 31)
		var ox := 0.22 + h2 * 0.56
		var oz := 0.22 + _hash_2d(wx * 7 + 11, wz * 3 + 29) * 0.56
		var yaw := h2 * TAU
		var sc := 0.78 + _hash_2d(wx + 97, wz - 41) * 0.45
		var xform := Transform3D(
			Basis(Vector3.UP, yaw).scaled(Vector3(sc, sc, sc)),
			Vector3(spot.x + ox, spot.y, spot.z + oz)
		)
		if h < f_threshold and flower_count < MAX_FLOWER_INSTANCES:
			fmm.set_instance_transform(flower_count, xform)
			fmm.set_instance_color(flower_count, FLOWER_PALETTE[int(floor(h2 * 99.0)) % f_pal_size])
			flower_count += 1
		elif grass_count < MAX_GRASS_INSTANCES:
			gmm.set_instance_transform(grass_count, xform)
			gmm.set_instance_color(grass_count, GRASS_PALETTE[int(floor(h2 * 97.0)) % g_pal_size])
			grass_count += 1
		if grass_count >= MAX_GRASS_INSTANCES and flower_count >= MAX_FLOWER_INSTANCES:
			break

	gmm.visible_instance_count = grass_count
	fmm.visible_instance_count = flower_count


func _step_fallback_scan() -> void:
	var start_us := Time.get_ticks_usec()
	var g_threshold := clampf(_density * 0.42, 0.0, 0.65)
	var f_threshold := clampf(_density * 0.045, 0.0, 0.12)
	var r2 := _fb_radius * _fb_radius
	var checked := 0

	while _fb_dz <= _fb_radius:
		while _fb_dx <= _fb_radius:
			var dx := _fb_dx
			var dz := _fb_dz
			_fb_dx += 1
			if dx * dx + dz * dz > r2:
				continue
			var wx := _fb_center.x + dx
			var wz := _fb_center.y + dz
			var h := _hash_2d(wx, wz)
			if h > g_threshold:
				continue
			checked += 1
			var sy := int(_world_bridge.call("get_surface_height", wx, wz))
			if sy > 0:
				var ground_y := sy - 1
				var top_key := str(_world_bridge.call("get_block_key_at", wx, ground_y, wz))
				if top_key == "grass" or top_key.ends_with(":grass"):
					var above_key := str(_world_bridge.call("get_block_key_at", wx, ground_y + 1, wz))
					if above_key == "air" or above_key.ends_with(":air"):
						var h2 := _hash_2d(wx * 3 + 17, wz * 5 + 31)
						var ox := 0.22 + h2 * 0.56
						var oz := 0.22 + _hash_2d(wx * 7 + 11, wz * 3 + 29) * 0.56
						var yaw := h2 * TAU
						var sc := 0.78 + _hash_2d(wx + 97, wz - 41) * 0.45
						var xform := Transform3D(
							Basis(Vector3.UP, yaw).scaled(Vector3(sc, sc, sc)),
							Vector3(float(wx) + ox, float(ground_y + 1), float(wz) + oz)
						)
						if h < f_threshold and _fb_flower_xforms.size() < MAX_FLOWER_INSTANCES:
							_fb_flower_xforms.append(xform)
							_fb_flower_colors.append(FLOWER_PALETTE[int(floor(h2 * 99.0)) % FLOWER_PALETTE.size()])
						elif _fb_grass_xforms.size() < MAX_GRASS_INSTANCES:
							_fb_grass_xforms.append(xform)
							_fb_grass_colors.append(GRASS_PALETTE[int(floor(h2 * 97.0)) % GRASS_PALETTE.size()])
			if _fb_grass_xforms.size() >= MAX_GRASS_INSTANCES and _fb_flower_xforms.size() >= MAX_FLOWER_INSTANCES:
				_commit_fallback_scan()
				return
			if (checked & 7) == 0 and (Time.get_ticks_usec() - start_us) >= FALLBACK_SCAN_BUDGET_USEC:
				return
		_fb_dz += 1
		_fb_dx = -_fb_radius

	_commit_fallback_scan()


func _commit_fallback_scan() -> void:
	_fb_active = false
	var gmm := _grass_mm_node.multimesh
	var fmm := _flower_mm_node.multimesh
	for i in range(_fb_grass_xforms.size()):
		gmm.set_instance_transform(i, _fb_grass_xforms[i])
		gmm.set_instance_color(i, _fb_grass_colors[i])
	gmm.visible_instance_count = _fb_grass_xforms.size()
	for i in range(_fb_flower_xforms.size()):
		fmm.set_instance_transform(i, _fb_flower_xforms[i])
		fmm.set_instance_color(i, _fb_flower_colors[i])
	fmm.visible_instance_count = _fb_flower_xforms.size()


static func _hash_2d(x: int, z: int) -> float:
	var n := (x * 374761393 + z * 668265263) ^ ((x * 1274126177) >> 3)
	n = (n ^ (n >> 13)) * 1274126177
	n = n ^ (n >> 16)
	return float(n & 0xFFFF) / 65535.0


static func _make_crossed_tuft_mesh(width: float, height: float) -> ArrayMesh:
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var hw := width * 0.5
	var quads := [
		[Vector3(-hw, 0.0, -hw * 0.25), Vector3(hw, 0.0, hw * 0.25)],
		[Vector3(-hw * 0.25, 0.0, hw), Vector3(hw * 0.25, 0.0, -hw)],
	]
	for q in quads:
		var a: Vector3 = q[0]
		var b: Vector3 = q[1]
		var a_top := Vector3(a.x, height, a.z)
		var b_top := Vector3(b.x, height, b.z)
		st.set_normal(Vector3.UP)
		st.set_uv(Vector2(0.0, 1.0)); st.add_vertex(a)
		st.set_uv(Vector2(1.0, 1.0)); st.add_vertex(b)
		st.set_uv(Vector2(1.0, 0.0)); st.add_vertex(b_top)

		st.set_uv(Vector2(0.0, 1.0)); st.add_vertex(a)
		st.set_uv(Vector2(1.0, 0.0)); st.add_vertex(b_top)
		st.set_uv(Vector2(0.0, 0.0)); st.add_vertex(a_top)
	return st.commit()
