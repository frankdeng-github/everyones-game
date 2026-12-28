extends Node3D
class_name WorldController

signal world_ready
signal telemetry_updated(chunk_count: int, vertex_count: int, tick_count: int)

const CHUNK_SIZE: int = 16

@export var world_seed: int = 42
@export var data_dir: String = "res://../data"
@export var manifest_path: String = "res://../assets/manifest.json"
@export var terrain_shader: Shader = preload("res://shaders/voxel_terrain.gdshader")

const CompanionVisualScript = preload("res://scripts/companions/companion_visual.gd")

var world_node: Node
var _chunk_meshes: Dictionary = {} # Vector3i -> MeshInstance3D
var _beacon_lights: Dictionary = {} # Vector3i -> OmniLight3D
var _terrain_material: ShaderMaterial
var _companion: Node3D
var _tick_count: int = 0
var _total_vertices: int = 0

func _ready() -> void:
	_setup_material()
	_setup_world_node()
	_setup_companion()
	world_ready.emit()

func _setup_material() -> void:
	_terrain_material = ShaderMaterial.new()
	_terrain_material.shader = terrain_shader
	var tex_array := _build_texture_array()
	if tex_array != null:
		_terrain_material.set_shader_parameter("block_textures", tex_array)

func _build_texture_array() -> Texture2DArray:
	var images: Array[Image] = []
	var layer_paths: Array[String] = []

	if FileAccess.file_exists(manifest_path):
		var f := FileAccess.open(manifest_path, FileAccess.READ)
		if f != null:
			var parsed = JSON.parse_string(f.get_as_text())
			if typeof(parsed) == TYPE_DICTIONARY and parsed.has("textures"):
				for entry in parsed["textures"]:
					if typeof(entry) == TYPE_DICTIONARY and entry.has("path"):
						layer_paths.append("res://../" + str(entry["path"]))

	if layer_paths.is_empty() and world_node != null and world_node.has_method("get_texture_layers"):
		var layers: PackedStringArray = world_node.get_texture_layers()
		for l in layers:
			layer_paths.append("res://../assets/textures/blocks/" + l + ".png")

	for p in layer_paths:
		var img: Image = null
		if FileAccess.file_exists(p):
			img = Image.load_from_file(ProjectSettings.globalize_path(p))
		if img == null:
			img = Image.create(16, 16, false, Image.FORMAT_RGBA8)
			img.fill(Color(0.8, 0.2, 0.8, 1.0))
		if img.get_format() != Image.FORMAT_RGBA8:
			img.convert(Image.FORMAT_RGBA8)
		if img.get_width() != 16 or img.get_height() != 16:
			img.resize(16, 16, Image.INTERPOLATE_NEAREST)
		images.append(img)

	if images.is_empty():
		var fallback := Image.create(16, 16, false, Image.FORMAT_RGBA8)
		fallback.fill(Color(0.5, 0.5, 0.5, 1.0))
		images.append(fallback)

	var tex_array := Texture2DArray.new()
	var err := tex_array.create_from_images(images)
	if err != OK:
		# Graceful fallback in --headless Dummy renderer
		return null
	return tex_array

func _setup_world_node() -> void:
	world_node = get_node_or_null("../PixelRealmWorld")
	if world_node == null:
		return
	if world_node.has_signal("chunk_dirty"):
		world_node.connect("chunk_dirty", Callable(self, "_on_chunk_dirty"))
	if world_node.has_signal("snapshot_updated"):
		world_node.connect("snapshot_updated", Callable(self, "_on_snapshot_updated"))
	if world_node.has_signal("sim_error"):
		world_node.connect("sim_error", Callable(self, "_on_sim_error"))
	if world_node.has_method("set_chunk_material") and _terrain_material != null:
		world_node.set_chunk_material(_terrain_material)
	if world_node.has_method("init_world"):
		world_node.init_world(ProjectSettings.globalize_path(data_dir), world_seed)

func _setup_companion() -> void:
	_companion = CompanionVisualScript.new()
	_companion.name = "CompanionVisual"
	add_child(_companion)

func _process(_delta: float) -> void:
	if world_node != null:
		_tick_count += 1
		telemetry_updated.emit(get_chunk_count(), get_total_vertices(), _tick_count)

func _on_chunk_dirty(cx: int, cy: int, cz: int) -> void:
	if world_node == null or not world_node.has_method("get_chunk_mesh_dict"):
		return
	var key := Vector3i(cx, cy, cz)
	var mesh_dict: Dictionary = world_node.get_chunk_mesh_dict(cx, cy, cz)
	var positions: PackedVector3Array = mesh_dict.get("positions", PackedVector3Array())
	var indices: PackedInt32Array = mesh_dict.get("indices", PackedInt32Array())

	if positions.is_empty() or indices.is_empty():
		if _chunk_meshes.has(key):
			var old_mi: MeshInstance3D = _chunk_meshes[key]
			old_mi.queue_free()
			_chunk_meshes.erase(key)
		_recount_vertices()
		return

	var arrays := []
	arrays.resize(Mesh.ARRAY_MAX)
	arrays[Mesh.ARRAY_VERTEX] = positions
	arrays[Mesh.ARRAY_NORMAL] = mesh_dict.get("normals", PackedVector3Array())
	arrays[Mesh.ARRAY_TEX_UV] = mesh_dict.get("uvs", PackedVector2Array())
	arrays[Mesh.ARRAY_TEX_UV2] = mesh_dict.get("uv2s", PackedVector2Array())
	if mesh_dict.has("colors"):
		arrays[Mesh.ARRAY_COLOR] = mesh_dict["colors"]
	arrays[Mesh.ARRAY_INDEX] = indices

	var arr_mesh := ArrayMesh.new()
	arr_mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
	arr_mesh.surface_set_material(0, _terrain_material)

	var mi: MeshInstance3D
	if _chunk_meshes.has(key):
		mi = _chunk_meshes[key]
	else:
		mi = MeshInstance3D.new()
		mi.name = "Chunk_%d_%d_%d" % [cx, cy, cz]
		mi.position = Vector3(cx * CHUNK_SIZE, cy * CHUNK_SIZE, cz * CHUNK_SIZE)
		add_child(mi)
		_chunk_meshes[key] = mi
	mi.mesh = arr_mesh
	_recount_vertices()

func _recount_vertices() -> void:
	var total := 0
	for mi in _chunk_meshes.values():
		if mi.mesh != null and mi.mesh.get_surface_count() > 0:
			var arr: Array = mi.mesh.surface_get_arrays(0)
			if arr.size() > Mesh.ARRAY_VERTEX and arr[Mesh.ARRAY_VERTEX] != null:
				total += (arr[Mesh.ARRAY_VERTEX] as PackedVector3Array).size()
	_total_vertices = total

func _on_snapshot_updated(snapshot_json: String) -> void:
	var parsed = JSON.parse_string(snapshot_json)
	if typeof(parsed) != TYPE_DICTIONARY:
		return
	if parsed.has("companion") and typeof(parsed["companion"]) == TYPE_DICTIONARY:
		var c: Dictionary = parsed["companion"]
		var pos := Vector3(float(c.get("x", 0.0)), float(c.get("y", 0.0)), float(c.get("z", 0.0)))
		var mode := str(c.get("mode", "follow"))
		if _companion != null:
			_companion.apply_state(pos, mode)

	if parsed.has("beacons") and typeof(parsed["beacons"]) == TYPE_ARRAY:
		var active_keys: Dictionary = {}
		for b in parsed["beacons"]:
			if typeof(b) == TYPE_DICTIONARY:
				var bp := Vector3i(int(b.get("x", 0)), int(b.get("y", 0)), int(b.get("z", 0)))
				active_keys[bp] = true
				if not _beacon_lights.has(bp):
					var light := OmniLight3D.new()
					light.light_color = Color(1.0, 0.72, 0.32)
					light.light_energy = 2.4
					light.omni_range = 10.0
					light.position = Vector3(bp.x + 0.5, bp.y + 0.8, bp.z + 0.5)
					add_child(light)
					_beacon_lights[bp] = light
		for existing_key in _beacon_lights.keys():
			if not active_keys.has(existing_key):
				_beacon_lights[existing_key].queue_free()
				_beacon_lights.erase(existing_key)

func _on_sim_error(message: String) -> void:
	push_warning("[PixelRealmSim] " + message)

func get_chunk_count() -> int:
	if world_node != null and world_node.has_method("get_chunk_count"):
		return world_node.get_chunk_count()
	return _chunk_meshes.size()

func get_total_vertices() -> int:
	if world_node != null and world_node.has_method("get_total_vertices"):
		return world_node.get_total_vertices()
	return _total_vertices
