extends Node3D
class_name FoliageInstancer

## GPU-instanced stylized grass tufts & wildflowers via MultiMeshInstance3D.
## Deterministically populated around the active player/camera from voxel surface queries.

const FoliageWindShader = preload("res://shaders/foliage_wind.gdshader")

const MAX_GRASS_INSTANCES: int = 1200
const MAX_FLOWER_INSTANCES: int = 240
const REBUILD_STEP_BLOCKS: int = 3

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
var _dirty: bool = true
var _is_headless: bool = false
var _cooldown: float = 0.0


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
	if eco.has("foliage_instancing_enabled") and eco["foliage_instancing_enabled"] != null:
		_enabled = bool(eco["foliage_instancing_enabled"])
	else:
		_enabled = (tier != "low")
	_density = clampf(float(eco.get("foliage_density", 0.55)), 0.0, 1.0)
	if tier == "high":
		_density = clampf(_density * 1.25, 0.0, 1.0)
	_draw_distance = clampf(float(eco.get("foliage_draw_distance", 28.0)), 6.0, 64.0)
	var wind := float(tmat.get("foliage_wind_strength", 0.045))
	var sss := float(tmat.get("foliage_sss_strength", 0.42))
	if _grass_mat != null:
		_grass_mat.set_shader_parameter("wind_strength", wind * 1.2)
		_grass_mat.set_shader_parameter("sss_strength", sss)
	if _flower_mat != null:
		_flower_mat.set_shader_parameter("wind_strength", wind * 1.35)
		_flower_mat.set_shader_parameter("sss_strength", sss * 0.9)
	if not _enabled:
		_clear_visible()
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
	_cooldown = maxf(0.0, _cooldown - delta)
	if _cooldown > 0.0 and not _dirty:
		return
	var cx := int(floor(_anchor_node.global_position.x))
	var cz := int(floor(_anchor_node.global_position.z))
	var cur := Vector2i(cx, cz)
	if not _dirty and abs(cur.x - _last_center.x) < REBUILD_STEP_BLOCKS and abs(cur.y - _last_center.y) < REBUILD_STEP_BLOCKS:
		return
	_last_center = cur
	_dirty = false
	_cooldown = 0.25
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
	if not _world_bridge.has_method("get_surface_height") or not _world_bridge.has_method("get_block_key_at"):
		return

	var gmm := _grass_mm_node.multimesh
	var fmm := _flower_mm_node.multimesh
	var radius := clampi(int(round(_draw_distance)), 6, 40)
	var grass_count := 0
	var flower_count := 0
	var g_threshold := clampf(_density * 0.42, 0.0, 0.65)
	var f_threshold := clampf(_density * 0.045, 0.0, 0.12)

	var grass_palette: Array[Color] = [
		Color(0.26, 0.52, 0.18),
		Color(0.32, 0.58, 0.21),
		Color(0.22, 0.46, 0.16),
		Color(0.37, 0.60, 0.23),
	]
	var flower_palette: Array[Color] = [
		Color(0.92, 0.72, 0.24), # Sunlit Amber
		Color(0.84, 0.38, 0.22), # Terracotta blossom
		Color(0.95, 0.91, 0.80), # Warm cream daisy
	]

	for dz in range(-radius, radius + 1):
		for dx in range(-radius, radius + 1):
			if dx * dx + dz * dz > radius * radius:
				continue
			var wx := center.x + dx
			var wz := center.y + dz
			var h := _hash_2d(wx, wz)
			if h > g_threshold:
				continue
			var sy := int(_world_bridge.call("get_surface_height", wx, wz))
			if sy <= 0:
				continue
			var ground_y := sy - 1
			var top_key := str(_world_bridge.call("get_block_key_at", wx, ground_y, wz))
			if top_key != "grass" and not top_key.ends_with(":grass"):
				ground_y = sy
				top_key = str(_world_bridge.call("get_block_key_at", wx, ground_y, wz))
			if top_key != "grass" and not top_key.ends_with(":grass"):
				continue
			var above_key := str(_world_bridge.call("get_block_key_at", wx, ground_y + 1, wz))
			if above_key != "air" and not above_key.ends_with(":air"):
				continue

			var h2 := _hash_2d(wx * 3 + 17, wz * 5 + 31)
			var ox := 0.22 + h2 * 0.56
			var oz := 0.22 + _hash_2d(wx * 7 + 11, wz * 3 + 29) * 0.56
			var yaw := h2 * TAU
			var sc := 0.78 + _hash_2d(wx + 97, wz - 41) * 0.45
			var xform := Transform3D(
				Basis(Vector3.UP, yaw).scaled(Vector3(sc, sc, sc)),
				Vector3(float(wx) + ox, float(ground_y + 1), float(wz) + oz)
			)

			if h < f_threshold and flower_count < MAX_FLOWER_INSTANCES:
				fmm.set_instance_transform(flower_count, xform)
				var fcol: Color = flower_palette[int(floor(h2 * 99.0)) % flower_palette.size()]
				fmm.set_instance_color(flower_count, fcol)
				flower_count += 1
			elif grass_count < MAX_GRASS_INSTANCES:
				gmm.set_instance_transform(grass_count, xform)
				var gcol: Color = grass_palette[int(floor(h2 * 97.0)) % grass_palette.size()]
				gmm.set_instance_color(grass_count, gcol)
				grass_count += 1
			if grass_count >= MAX_GRASS_INSTANCES and flower_count >= MAX_FLOWER_INSTANCES:
				break
		if grass_count >= MAX_GRASS_INSTANCES and flower_count >= MAX_FLOWER_INSTANCES:
			break

	gmm.visible_instance_count = grass_count
	fmm.visible_instance_count = flower_count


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
