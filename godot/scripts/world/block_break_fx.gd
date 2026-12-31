extends Node3D
class_name BlockBreakFx

const CrackShader = preload("res://shaders/block_crack.gdshader")
const UiCatalogScript = preload("res://scripts/ui/ui_catalog.gd")

const BLOCK_TINTS: Dictionary = {
	"grass": Color(0.42, 0.62, 0.28),
	"dirt": Color(0.48, 0.34, 0.22),
	"stone": Color(0.52, 0.53, 0.56),
	"cobblestone": Color(0.45, 0.45, 0.48),
	"oak_log": Color(0.44, 0.30, 0.18),
	"planks": Color(0.68, 0.52, 0.32),
	"oak_leaves": Color(0.24, 0.52, 0.20),
	"sand": Color(0.85, 0.78, 0.56),
	"coal_ore": Color(0.34, 0.35, 0.38),
	"camp_beacon": Color(0.88, 0.62, 0.26),
}

var _crack_mesh: MeshInstance3D
var _crack_mat: ShaderMaterial
var _chip_mesh: BoxMesh
var _active_bursts: Array[Dictionary] = []

func _ready() -> void:
	_crack_mesh = MeshInstance3D.new()
	_crack_mesh.name = "MiningCrackOverlay"
	var box := BoxMesh.new()
	box.size = Vector3(1.01, 1.01, 1.01)
	_crack_mat = ShaderMaterial.new()
	_crack_mat.shader = CrackShader
	_crack_mat.set_shader_parameter("crack_stage", -1)
	box.material = _crack_mat
	_crack_mesh.mesh = box
	_crack_mesh.visible = false
	add_child(_crack_mesh)

	_chip_mesh = BoxMesh.new()
	_chip_mesh.size = Vector3(0.11, 0.11, 0.11)

func set_mining_state(active: bool, voxel_pos: Vector3i, stage: int) -> void:
	if _crack_mesh == null or _crack_mat == null:
		return
	if not active:
		_crack_mesh.visible = false
		_crack_mat.set_shader_parameter("crack_stage", -1)
		return
	_crack_mesh.global_position = Vector3(float(voxel_pos.x) + 0.5, float(voxel_pos.y) + 0.5, float(voxel_pos.z) + 0.5)
	_crack_mat.set_shader_parameter("crack_stage", clampi(stage, 0, 9))
	_crack_mesh.visible = true

func _tint_for_block(block_key: String) -> Color:
	var short_key := block_key.get_slice(":", block_key.get_slice_count(":") - 1)
	if BLOCK_TINTS.has(short_key):
		return BLOCK_TINTS[short_key]
	return Color(0.6, 0.58, 0.55)

func emit_mine_chips(voxel_pos: Vector3i, block_key: String) -> void:
	_spawn_particles(Vector3(float(voxel_pos.x) + 0.5, float(voxel_pos.y) + 0.5, float(voxel_pos.z) + 0.5), block_key, 4, 2.2, 0.32)

func emit_break_burst(voxel_pos: Vector3i, block_key: String) -> void:
	_spawn_particles(Vector3(float(voxel_pos.x) + 0.5, float(voxel_pos.y) + 0.5, float(voxel_pos.z) + 0.5), block_key, 14, 3.6, 0.48)

func emit_crit_burst(world_pos: Vector3) -> void:
	_spawn_tinted_particles(world_pos + Vector3(0.0, 0.9, 0.0), Color(1.0, 0.86, 0.28), 16, 4.4, 0.45)

func _spawn_particles(world_pos: Vector3, block_key: String, amount: int, speed: float, lifetime: float) -> void:
	_spawn_tinted_particles(world_pos, _tint_for_block(block_key), amount, speed, lifetime)

func _spawn_tinted_particles(world_pos: Vector3, tint: Color, amount: int, speed: float, lifetime: float) -> void:
	if _active_bursts.size() >= 12:
		var oldest: Dictionary = _active_bursts.pop_front()
		var old_node = oldest.get("node", null)
		if old_node != null and is_instance_valid(old_node):
			old_node.queue_free()

	var p := CPUParticles3D.new()
	p.one_shot = true
	p.explosiveness = 0.92
	p.amount = amount
	p.lifetime = lifetime
	p.mesh = _chip_mesh
	p.emission_shape = CPUParticles3D.EMISSION_SHAPE_BOX
	p.emission_box_extents = Vector3(0.35, 0.35, 0.35)
	p.direction = Vector3(0.0, 1.0, 0.0)
	p.spread = 85.0
	p.initial_velocity_min = speed * 0.45
	p.initial_velocity_max = speed
	p.gravity = Vector3(0.0, -16.0, 0.0)
	p.scale_amount_min = 0.65
	p.scale_amount_max = 1.15

	var mat := StandardMaterial3D.new()
	mat.albedo_color = tint
	mat.roughness = 0.9
	p.material_override = mat

	add_child(p)
	p.global_position = world_pos
	p.emitting = true
	_active_bursts.append({"node": p, "ttl": lifetime + 0.2})

func _process(delta: float) -> void:
	var i := _active_bursts.size() - 1
	while i >= 0:
		_active_bursts[i]["ttl"] = float(_active_bursts[i]["ttl"]) - delta
		if float(_active_bursts[i]["ttl"]) <= 0.0:
			var node = _active_bursts[i].get("node", null)
			if node != null and is_instance_valid(node):
				node.queue_free()
			_active_bursts.remove_at(i)
		i -= 1
