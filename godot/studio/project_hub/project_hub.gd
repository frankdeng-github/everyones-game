class_name ProjectHubPanel
extends PanelContainer

const StudioContextScript = preload("res://studio/studio_context.gd")
const StudioApiClientScript = preload("res://studio/studio_api_client.gd")

var _ctx: StudioContextScript = null
var _api: StudioApiClientScript = null
var _status_label: Label = null
var _path_input: LineEdit = null
var _project_list: ItemList = null
var _projects_cache: Array = []


func _ready() -> void:
	_build_ui()


func _build_ui() -> void:
	var root := VBoxContainer.new()
	root.add_theme_constant_override("separation", 8)
	add_child(root)

	var header := Label.new()
	header.text = "Project Hub"
	root.add_child(header)

	var open_row := HBoxContainer.new()
	open_row.add_theme_constant_override("separation", 6)
	root.add_child(open_row)

	_path_input = LineEdit.new()
	_path_input.placeholder_text = "Absolute project path..."
	_path_input.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	open_row.add_child(_path_input)

	var open_btn := Button.new()
	open_btn.text = "Open"
	open_btn.pressed.connect(func() -> void:
		open_local_project_path(_path_input.text.strip_edges())
	)
	open_row.add_child(open_btn)

	var refresh_btn := Button.new()
	refresh_btn.text = "Refresh"
	refresh_btn.pressed.connect(refresh_projects)
	open_row.add_child(refresh_btn)

	_project_list = ItemList.new()
	_project_list.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_project_list.item_activated.connect(func(idx: int) -> void:
		if idx >= 0 and idx < _projects_cache.size():
			var rec: Dictionary = _projects_cache[idx]
			var p := str(rec.get("path", ""))
			if not p.is_empty():
				open_local_project_path(p)
	)
	root.add_child(_project_list)

	_status_label = Label.new()
	_status_label.text = "Idle"
	root.add_child(_status_label)


func setup(ctx: StudioContextScript, api: StudioApiClientScript) -> void:
	_ctx = ctx
	_api = api
	refresh_projects()


func refresh_projects() -> void:
	if _api == null:
		return
	_set_status("Loading projects...")
	_api.list_projects(func(ok: bool, _status: int, data: Variant) -> void:
		if not ok:
			_set_status("Offline or server unavailable")
			return
		var items: Array = []
		if data is Dictionary and data.get("projects", null) is Array:
			items = data["projects"]
		elif data is Array:
			items = data
		_projects_cache = items
		if _project_list != null:
			_project_list.clear()
			for rec in _projects_cache:
				if rec is Dictionary:
					var title := str(rec.get("name", rec.get("id", "Project")))
					var p := str(rec.get("path", ""))
					_project_list.add_item("%s (%s)" % [title, p])
		_set_status("Loaded %d project(s)" % _projects_cache.size())
	)


func open_local_project_path(abs_path: String) -> bool:
	if abs_path.is_empty():
		return false
	var manifest_path := abs_path.path_join("project.json")
	var manifest_dict: Dictionary = {}
	if FileAccess.file_exists(manifest_path):
		var f := FileAccess.open(manifest_path, FileAccess.READ)
		if f != null:
			var parsed: Variant = JSON.parse_string(f.get_as_text())
			f.close()
			if parsed is Dictionary:
				manifest_dict = parsed
	if _ctx != null and not manifest_dict.is_empty():
		var local_record := {
			"id": str(manifest_dict.get("id", abs_path.get_file())),
			"name": str(manifest_dict.get("name", abs_path.get_file())),
			"path": abs_path,
		}
		_ctx.set_active_project(local_record, manifest_dict)
		_set_status("Opened local: " + str(local_record["name"]))

	if _api != null:
		_api.open_project(abs_path, func(ok: bool, _status: int, data: Variant) -> void:
			if ok and data is Dictionary and _ctx != null:
				var rec: Dictionary = data.get("project", data)
				var man: Dictionary = data.get("manifest", manifest_dict)
				_ctx.set_active_project(rec, man)
				_set_status("Synced with server: " + str(rec.get("name", abs_path.get_file())))
		)
	return not manifest_dict.is_empty()


func _set_status(msg: String) -> void:
	if _status_label != null:
		_status_label.text = msg
