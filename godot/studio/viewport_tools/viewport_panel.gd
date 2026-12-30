class_name ViewportPanel
extends VBoxContainer

const EditorCamera3DScript = preload("res://studio/viewport_tools/editor_camera.gd")
const BRUSH_MODES: Array[String] = ["box", "sphere", "replace", "select"]

var _ctx: Node = null
var _sub_viewport: SubViewport = null
var _world_bridge: Node = null
var _editor_bridge: Node = null
var _renderer: Node = null
var _camera: Camera3D = null
var _brush_mode: String = "box"


func _ready() -> void:
	_build_ui()


func setup(ctx: Node) -> void:
	_ctx = ctx
	if _sub_viewport == null:
		_build_ui()
	load_active_project()


func load_active_project() -> bool:
	if _sub_viewport == null:
		_build_ui()
	if _world_bridge == null and ClassDB.class_exists(&"VoxelWorldBridge") and ClassDB.can_instantiate(&"VoxelWorldBridge"):
		_world_bridge = ClassDB.instantiate(&"VoxelWorldBridge")
		_world_bridge.name = "VoxelWorldBridge"
		_sub_viewport.add_child(_world_bridge)
	if _editor_bridge == null and ClassDB.class_exists(&"EditorToolBridge") and ClassDB.can_instantiate(&"EditorToolBridge"):
		_editor_bridge = ClassDB.instantiate(&"EditorToolBridge")
		_editor_bridge.name = "EditorToolBridge"
		_sub_viewport.add_child(_editor_bridge)
	if _renderer == null:
		if ClassDB.class_exists(&"RuntimeWorldRenderer") and ClassDB.can_instantiate(&"RuntimeWorldRenderer"):
			_renderer = ClassDB.instantiate(&"RuntimeWorldRenderer")
		elif ResourceLoader.exists("res://runtime/world_renderer.gd"):
			var script := load("res://runtime/world_renderer.gd")
			if script != null:
				_renderer = script.new()
		if _renderer != null:
			_renderer.name = "RuntimeWorldRenderer"
			_sub_viewport.add_child(_renderer)
	if _world_bridge != null:
		var proj_path: String = str(_ctx.get("active_project_path")) if _ctx != null and _ctx.get("active_project_path") != null else ""
		var raw_base_pack = _ctx.get("base_pack_path") if _ctx != null else null
		var base_pack: String = str(raw_base_pack) if raw_base_pack != null and not str(raw_base_pack).is_empty() else ProjectSettings.globalize_path("res://../data")
		if not proj_path.is_empty() and _world_bridge.has_method("init_project"):
			_world_bridge.call("init_project", base_pack, proj_path, "")
		elif _world_bridge.has_method("init_world_with_preset"):
			_world_bridge.call("init_world_with_preset", base_pack, "flat", "")
	return _world_bridge != null or _ctx != null


func hot_reload() -> bool:
	if _world_bridge != null and _world_bridge.has_method("reload_project_hot"):
		_world_bridge.call("reload_project_hot")
		return true
	return load_active_project()


func get_world_bridge() -> Node:
	return _world_bridge


func get_editor_bridge() -> Node:
	return _editor_bridge


func set_brush_mode(mode: String) -> void:
	if mode in BRUSH_MODES:
		_brush_mode = mode
		if _editor_bridge != null and _editor_bridge.has_method("set_brush_mode"):
			_editor_bridge.call("set_brush_mode", mode)


func _build_ui() -> void:
	if _sub_viewport != null:
		return
	var toolbar := HBoxContainer.new()
	for mode in BRUSH_MODES:
		var btn := Button.new()
		btn.text = mode.capitalize()
		var m := mode
		btn.pressed.connect(func() -> void:
			set_brush_mode(m)
		)
		toolbar.add_child(btn)

	var undo_btn := Button.new()
	undo_btn.text = "Undo"
	undo_btn.pressed.connect(func() -> void:
		if _world_bridge != null and _world_bridge.has_method("undo_edit"):
			_world_bridge.call("undo_edit")
		elif _editor_bridge != null and _editor_bridge.has_method("undo_edit"):
			_editor_bridge.call("undo_edit")
	)
	toolbar.add_child(undo_btn)

	var redo_btn := Button.new()
	redo_btn.text = "Redo"
	redo_btn.pressed.connect(func() -> void:
		if _world_bridge != null and _world_bridge.has_method("redo_edit"):
			_world_bridge.call("redo_edit")
		elif _editor_bridge != null and _editor_bridge.has_method("redo_edit"):
			_editor_bridge.call("redo_edit")
	)
	toolbar.add_child(redo_btn)

	var export_btn := Button.new()
	export_btn.text = "Export Structure"
	export_btn.pressed.connect(func() -> void:
		if _world_bridge != null and _world_bridge.has_method("export_selection_structure_json"):
			_world_bridge.call("export_selection_structure_json")
		elif _editor_bridge != null and _editor_bridge.has_method("export_selection_structure_json"):
			_editor_bridge.call("export_selection_structure_json")
	)
	toolbar.add_child(export_btn)

	var ai_btn := Button.new()
	ai_btn.text = "让 AI 改造选区"
	ai_btn.pressed.connect(func() -> void:
		if _ctx != null:
			_ctx.request_ai_help("viewport", "selection", "brush=" + _brush_mode)
	)
	toolbar.add_child(ai_btn)
	add_child(toolbar)

	var container := SubViewportContainer.new()
	container.size_flags_vertical = Control.SIZE_EXPAND_FILL
	container.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	container.stretch = true
	add_child(container)

	_sub_viewport = SubViewport.new()
	_sub_viewport.name = "StudioSubViewport"
	container.add_child(_sub_viewport)

	_camera = EditorCamera3DScript.new()
	_camera.name = "EditorCamera3D"
	_camera.position = Vector3(0.0, 12.0, 18.0)
	_sub_viewport.add_child(_camera)
