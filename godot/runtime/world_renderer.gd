extends Node3D
class_name RuntimeWorldRenderer

@export var world_bridge_path: NodePath = NodePath("../VoxelWorldBridge")
@export var terrain_shader: Shader = preload("res://shaders/voxel_terrain.gdshader")
@export var water_shader: Shader = preload("res://shaders/voxel_water.gdshader")
@export var default_preset: String = "sunlit_grove"
@export var save_dir: String = "user://saves/runtime"

var world_bridge: Node
var _terrain_material: ShaderMaterial
var _water_material: ShaderMaterial
var _project_dir: String = ""

func _ready() -> void:
	world_bridge = get_node_or_null(world_bridge_path)
	if world_bridge == null:
		world_bridge = get_node_or_null("../OurWorld")
	if world_bridge == null:
		push_warning("[RuntimeWorldRenderer] VoxelWorldBridge node not found")
		return

	_project_dir = _resolve_project_or_data_dir()
	if world_bridge.has_signal("project_reloaded"):
		world_bridge.connect("project_reloaded", Callable(self, "_on_project_reloaded"))
	if world_bridge.has_signal("snapshot_updated"):
		world_bridge.connect("snapshot_updated", Callable(self, "_on_snapshot_updated"))

	_init_world()
	_rebuild_terrain_material()

func _resolve_project_or_data_dir() -> String:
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

	return ProjectSettings.globalize_path("res://../data")

func _init_world() -> void:
	var abs_save := ""
	if not save_dir.is_empty() and DisplayServer.get_name() != "headless":
		abs_save = ProjectSettings.globalize_path(save_dir)
		DirAccess.make_dir_recursive_absolute(abs_save)

	var project_json := _project_dir.path_join("project.json")
	if FileAccess.file_exists(project_json) and world_bridge.has_method("init_project"):
		world_bridge.init_project(ProjectSettings.globalize_path("res://../data"), _project_dir, abs_save)
	elif world_bridge.has_method("init_world_with_preset"):
		world_bridge.init_world_with_preset(_project_dir, default_preset, abs_save)
	elif world_bridge.has_method("init_world"):
		world_bridge.init_world(_project_dir, 42)

func _on_project_reloaded(_layers: PackedStringArray = PackedStringArray()) -> void:
	_rebuild_terrain_material()

func _on_snapshot_updated(snapshot_json: String) -> void:
	var parsed = JSON.parse_string(snapshot_json)
	if typeof(parsed) != TYPE_DICTIONARY:
		return
	var daylight := clampf(float(parsed.get("daylight_factor", 1.0)), 0.05, 1.0)
	if _terrain_material != null:
		_terrain_material.set_shader_parameter("daylight_factor", daylight)
	if _water_material != null:
		_water_material.set_shader_parameter("daylight_factor", daylight)

func _rebuild_terrain_material() -> void:
	if _terrain_material == null:
		_terrain_material = ShaderMaterial.new()
		_terrain_material.shader = terrain_shader
	if _water_material == null:
		_water_material = ShaderMaterial.new()
		_water_material.shader = water_shader
	var tex_array := _build_texture_array()
	if tex_array != null:
		_terrain_material.set_shader_parameter("block_textures", tex_array)
		_water_material.set_shader_parameter("block_textures", tex_array)
	if world_bridge != null and world_bridge.has_method("set_chunk_material"):
		world_bridge.set_chunk_material(_terrain_material)
	if world_bridge != null and world_bridge.has_method("set_water_material"):
		world_bridge.set_water_material(_water_material)

func _build_texture_array() -> Texture2DArray:
	var images: Array[Image] = []
	var layers: PackedStringArray = PackedStringArray()
	if world_bridge != null and world_bridge.has_method("get_texture_layers"):
		layers = world_bridge.get_texture_layers()

	for layer in layers:
		var img: Image = null
		var proj_tex := _project_dir.path_join("assets/textures/blocks/" + layer + ".png")
		var res_tex := ProjectSettings.globalize_path("res://../assets/textures/blocks/" + layer + ".png")
		if FileAccess.file_exists(proj_tex):
			img = Image.load_from_file(proj_tex)
		elif FileAccess.file_exists(res_tex):
			img = Image.load_from_file(res_tex)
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
	if tex_array.create_from_images(images) != OK:
		return null
	return tex_array
