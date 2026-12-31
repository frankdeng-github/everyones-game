extends Node3D
class_name VoxelCloudLayer

## Minecraft-style 3D thick blocky voxel clouds rendered with a seamless face-culled ArrayMesh.
## Adjacent cloud cells share no internal walls, eliminating overlapping alpha seams while
## preserving crisp Minecraft top/side/underside shading and smooth wind drift.

const CELL_SIZE: float = 12.0
const CLOUD_THICKNESS: float = 3.6
const GRID_HALF: int = 13 # 27x27 grid -> 324x324 blocks cloud deck

const CLOUD_SHADER_CODE := """
shader_type spatial;
render_mode unshaded, blend_mix, cull_back, depth_draw_opaque;

uniform vec3 cloud_color : source_color = vec3(0.98, 0.97, 0.95);
uniform float cloud_opacity : hint_range(0.0, 1.0) = 0.88;
uniform float fade_radius = 148.0;
uniform vec2 anchor_xz = vec2(0.0, 0.0);

varying vec3 v_world_pos;
varying vec3 v_world_normal;

void vertex() {
	v_world_pos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	v_world_normal = normalize((MODEL_MATRIX * vec4(NORMAL, 0.0)).xyz);
}

void fragment() {
	// Crisp Minecraft directional face shading (bright top, soft sides, cool underside).
	float shade = 0.86;
	if (v_world_normal.y > 0.5) {
		shade = 1.00;
	} else if (v_world_normal.y < -0.5) {
		shade = 0.74;
	} else if (abs(v_world_normal.x) > 0.5) {
		shade = 0.91;
	}
	float dist = length(v_world_pos.xz - anchor_xz);
	float edge_fade = 1.0 - smoothstep(fade_radius * 0.65, fade_radius, dist);
	ALBEDO = cloud_color * shade;
	ALPHA = cloud_opacity * edge_fade;
}
"""

var _anchor: Node3D = null
var _mesh_node: MeshInstance3D = null
var _mat: ShaderMaterial = null
var _enabled: bool = true
var _cloud_height: float = 68.0
var _cloud_coverage: float = 0.48
var _cloud_speed: float = 0.55
var _daylight: float = 1.0
var _day_ticks: int = 1000
var _rain_strength: float = 0.0
var _thunder_strength: float = 0.0
var _lightning_flash: float = 0.0
var _scroll_x: float = 0.0
var _last_grid_center: Vector2i = Vector2i(999999, 999999)
var _last_effective_cov: float = -1.0
var _active_cell_count: int = 0
var _is_headless: bool = false
var _bypass: bool = false


func _ready() -> void:
	_is_headless = DisplayServer.get_name().to_lower().contains("headless")
	_build_cloud_node()


func setup(anchor: Node3D, visual_env: Node = null) -> void:
	_anchor = anchor
	if visual_env != null:
		if visual_env.has_signal("profile_applied"):
			var cb := Callable(self, "apply_visual_profile")
			if not visual_env.is_connected("profile_applied", cb):
				visual_env.connect("profile_applied", cb)
		if visual_env.has_method("get_profile"):
			apply_visual_profile(visual_env.call("get_profile"))


func apply_visual_profile(profile: Dictionary) -> void:
	var wcfg: Dictionary = profile.get("weather", {})
	var tier := str(profile.get("quality_tier", "medium")).to_lower()
	_enabled = bool(wcfg.get("clouds_enabled", true)) and tier != "low"
	_cloud_height = clampf(float(wcfg.get("cloud_height", 68.0)), 24.0, 256.0)
	_cloud_coverage = clampf(float(wcfg.get("cloud_coverage", 0.48)), 0.0, 1.0)
	_cloud_speed = clampf(float(wcfg.get("cloud_speed", 0.55)), 0.0, 5.0)
	_sync_visibility()
	_rebuild_grid(true)
	_update_color()


func set_bypass_polish(bypass: bool) -> void:
	_bypass = bypass
	_sync_visibility()


func update_state(day_ticks: int, daylight: float, rain_strength: float, thunder_strength: float, lightning_flash: float) -> void:
	_day_ticks = day_ticks
	_daylight = clampf(daylight, 0.05, 1.0)
	_rain_strength = clampf(rain_strength, 0.0, 1.0)
	_thunder_strength = clampf(thunder_strength, 0.0, 1.0)
	_lightning_flash = clampf(lightning_flash, 0.0, 1.0)
	_update_color()
	var base_cov := clampf(_cloud_coverage * 0.72, 0.0, 0.78)
	var eff_cov := clampf(base_cov + _rain_strength * 0.36 + _thunder_strength * 0.14, 0.0, 0.92)
	if absf(eff_cov - _last_effective_cov) >= 0.05:
		_rebuild_grid(false)


func get_active_cloud_cells() -> int:
	if _mesh_node == null or not _mesh_node.visible:
		return 0
	return _active_cell_count


func _process(delta: float) -> void:
	if _is_headless or not _enabled or _bypass or _mesh_node == null:
		return
	var speed_mult := 1.0 + _rain_strength * 0.75 + _thunder_strength * 0.65
	_scroll_x += delta * _cloud_speed * 2.2 * speed_mult
	var ax := _anchor.global_position.x if (_anchor != null and is_instance_valid(_anchor)) else 0.0
	var az := _anchor.global_position.z if (_anchor != null and is_instance_valid(_anchor)) else 0.0
	var sample_x := ax + _scroll_x
	var gx := int(floor(sample_x / CELL_SIZE))
	var gz := int(floor(az / CELL_SIZE))
	_mesh_node.position = Vector3(float(gx) * CELL_SIZE - _scroll_x, _cloud_height, float(gz) * CELL_SIZE)
	if _mat != null:
		_mat.set_shader_parameter("anchor_xz", Vector2(ax, az))
	var cur_grid := Vector2i(gx, gz)
	if cur_grid != _last_grid_center:
		_last_grid_center = cur_grid
		_rebuild_grid(false)


func _sync_visibility() -> void:
	if _mesh_node != null:
		_mesh_node.visible = _enabled and not _bypass and not _is_headless and _cloud_coverage > 0.01


func _build_cloud_node() -> void:
	var shader := Shader.new()
	shader.code = CLOUD_SHADER_CODE
	_mat = ShaderMaterial.new()
	_mat.shader = shader
	_mat.set_shader_parameter("fade_radius", float(GRID_HALF) * CELL_SIZE * 0.96)

	_mesh_node = MeshInstance3D.new()
	_mesh_node.name = "VoxelCloudsMesh"
	_mesh_node.material_override = _mat
	_mesh_node.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	_mesh_node.extra_cull_margin = float(GRID_HALF) * CELL_SIZE
	add_child(_mesh_node)
	_sync_visibility()


static func _add_quad(st: SurfaceTool, normal: Vector3, a: Vector3, b: Vector3, c: Vector3, d: Vector3) -> void:
	st.set_normal(normal)
	st.add_vertex(a)
	st.add_vertex(b)
	st.add_vertex(c)
	st.add_vertex(a)
	st.add_vertex(c)
	st.add_vertex(d)


func _rebuild_grid(_force: bool) -> void:
	if _mesh_node == null or _is_headless:
		return
	# Keep clear skies airy with distinct fluffy cloud islands; thicken into overcast in rain/thunder.
	var base_cov := clampf(_cloud_coverage * 0.72, 0.0, 0.78)
	var eff_cov := clampf(base_cov + _rain_strength * 0.36 + _thunder_strength * 0.14, 0.0, 0.92)
	_last_effective_cov = eff_cov
	if eff_cov <= 0.01:
		_active_cell_count = 0
		_mesh_node.mesh = null
		return

	var gx0 := _last_grid_center.x if _last_grid_center.x < 999990 else 0
	var gz0 := _last_grid_center.y if _last_grid_center.y < 999990 else 0
	var threshold := 1.0 - eff_cov
	var side := GRID_HALF * 2 + 1
	var occupied: PackedByteArray = PackedByteArray()
	occupied.resize(side * side)
	var count := 0
	for iz in range(side):
		var dz := iz - GRID_HALF
		var wz := gz0 + dz
		for ix in range(side):
			var dx := ix - GRID_HALF
			var wx := gx0 + dx
			if _cloud_noise(float(wx) * 0.27, float(wz) * 0.27) >= threshold:
				occupied[iz * side + ix] = 1
				count += 1
	_active_cell_count = count
	if count == 0:
		_mesh_node.mesh = null
		return

	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var hy := CLOUD_THICKNESS * 0.5
	for iz in range(side):
		var dz := iz - GRID_HALF
		var z0 := float(dz) * CELL_SIZE
		var z1 := z0 + CELL_SIZE
		for ix in range(side):
			if occupied[iz * side + ix] == 0:
				continue
			var dx := ix - GRID_HALF
			var x0 := float(dx) * CELL_SIZE
			var x1 := x0 + CELL_SIZE

			# Top (+Y) & Bottom (-Y)
			_add_quad(st, Vector3.UP, Vector3(x0, hy, z0), Vector3(x1, hy, z0), Vector3(x1, hy, z1), Vector3(x0, hy, z1))
			_add_quad(st, Vector3.DOWN, Vector3(x0, -hy, z1), Vector3(x1, -hy, z1), Vector3(x1, -hy, z0), Vector3(x0, -hy, z0))

			# Exposed perimeter side walls ONLY (zero internal overlapping seams!)
			if ix == 0 or occupied[iz * side + (ix - 1)] == 0:
				_add_quad(st, Vector3.LEFT, Vector3(x0, -hy, z0), Vector3(x0, hy, z0), Vector3(x0, hy, z1), Vector3(x0, -hy, z1))
			if ix == side - 1 or occupied[iz * side + (ix + 1)] == 0:
				_add_quad(st, Vector3.RIGHT, Vector3(x1, -hy, z1), Vector3(x1, hy, z1), Vector3(x1, hy, z0), Vector3(x1, -hy, z0))
			if iz == 0 or occupied[(iz - 1) * side + ix] == 0:
				_add_quad(st, Vector3.FORWARD, Vector3(x1, -hy, z0), Vector3(x1, hy, z0), Vector3(x0, hy, z0), Vector3(x0, -hy, z0))
			if iz == side - 1 or occupied[(iz + 1) * side + ix] == 0:
				_add_quad(st, Vector3.BACK, Vector3(x0, -hy, z1), Vector3(x0, hy, z1), Vector3(x1, hy, z1), Vector3(x1, -hy, z1))

	_mesh_node.mesh = st.commit()


func _update_color() -> void:
	if _mat == null:
		return
	var day_frac := fmod(float(_day_ticks), 24000.0) / 24000.0
	var t_day := clampf((_daylight - 0.16) / 0.84, 0.0, 1.0)
	var dusk := clampf(1.0 - absf(day_frac - 0.5) * 10.0, 0.0, 1.0) + clampf(1.0 - minf(day_frac, 1.0 - day_frac) * 10.0, 0.0, 1.0)
	dusk = clampf(dusk, 0.0, 1.0)
	var clear_col := Color(0.18, 0.22, 0.34).lerp(Color(0.99, 0.98, 0.95), t_day).lerp(Color(1.0, 0.72, 0.52), dusk * 0.58 * (1.0 - _rain_strength))
	var rain_col := Color(0.14, 0.17, 0.24).lerp(Color(0.54, 0.59, 0.65), t_day)
	var thunder_col := Color(0.09, 0.11, 0.16).lerp(Color(0.32, 0.36, 0.43), t_day)
	var col := clear_col.lerp(rain_col, _rain_strength).lerp(thunder_col, _thunder_strength * 0.85)
	if _lightning_flash > 0.01:
		col = col.lerp(Color(0.92, 0.96, 1.0), _lightning_flash * 0.65)
	_mat.set_shader_parameter("cloud_color", col)
	_mat.set_shader_parameter("cloud_opacity", lerpf(0.86, 0.96, _rain_strength))


static func _hash2(ix: int, iz: int) -> float:
	var n := (ix * 374761393 + iz * 668265263) ^ ((ix * 1274126177) >> 3)
	n = (n ^ (n >> 13)) * 1274126177
	n = n ^ (n >> 16)
	return float(n & 0xFFFF) / 65535.0


static func _cloud_noise(x: float, z: float) -> float:
	var ix := int(floor(x))
	var iz := int(floor(z))
	var fx := x - float(ix)
	var fz := z - float(iz)
	var sx := fx * fx * (3.0 - 2.0 * fx)
	var sz := fz * fz * (3.0 - 2.0 * fz)
	var a := _hash2(ix, iz)
	var b := _hash2(ix + 1, iz)
	var c := _hash2(ix, iz + 1)
	var d := _hash2(ix + 1, iz + 1)
	var low := lerpf(lerpf(a, b, sx), lerpf(c, d, sx), sz)
	var ix2 := int(floor(x * 2.1 + 13.0))
	var iz2 := int(floor(z * 2.1 - 7.0))
	var hi := _hash2(ix2, iz2)
	return clampf(low * 0.80 + hi * 0.20, 0.0, 1.0)
