class_name InspectorPanel
extends VBoxContainer

const SchemaFormBuilderScript = preload("res://studio/inspector/schema_form_builder.gd")

var form_builder = SchemaFormBuilderScript.new()

var _ctx: Node = null
var _api: Node = null
var _current_sector: String = ""
var _current_entry_key: String = ""
var _schemas: Dictionary = {}

var _catalog_list: ItemList = null
var _form_container: ScrollContainer = null
var _save_btn: Button = null
var _ai_btn: Button = null


func _ready() -> void:
	_build_ui()


func setup(ctx: Node, api: Node) -> void:
	_ctx = ctx
	_api = api
	if _form_container == null:
		_build_ui()
	refresh_catalog()


func _project_dir() -> String:
	if _ctx == null:
		return ""
	var d: Variant = _ctx.get("active_project_dir")
	if d != null and not str(d).is_empty():
		return str(d)
	var p: Variant = _ctx.get("active_project_path")
	if p != null and not str(p).is_empty():
		return str(p)
	return ""


func refresh_catalog() -> void:
	if _catalog_list == null:
		return
	_catalog_list.clear()
	var proj_dir: String = _project_dir()
	if proj_dir.is_empty():
		return
	var data_dir: String = proj_dir.path_join("data")
	var dir := DirAccess.open(data_dir)
	if dir == null:
		return
	dir.list_dir_begin()
	var sector := dir.get_next()
	while not sector.is_empty():
		if dir.current_is_dir() and not sector.begins_with("."):
			var sub := DirAccess.open(data_dir.path_join(sector))
			if sub != null:
				sub.list_dir_begin()
				var fname := sub.get_next()
				while not fname.is_empty():
					if not sub.current_is_dir() and fname.ends_with(".json"):
						var entry_key := fname.get_basename()
						_catalog_list.add_item(sector + "/" + entry_key)
					fname = sub.get_next()
				sub.list_dir_end()
		sector = dir.get_next()
	dir.list_dir_end()


func load_entry(sector: String, entry_key: String) -> bool:
	if _project_dir().is_empty():
		return false
	var entry_path := _entry_file_path(sector, entry_key)
	if not FileAccess.file_exists(entry_path):
		return false
	var f := FileAccess.open(entry_path, FileAccess.READ)
	if f == null:
		return false
	var parsed: Variant = JSON.parse_string(f.get_as_text())
	f.close()
	if not (parsed is Dictionary):
		return false

	_current_sector = sector
	_current_entry_key = entry_key
	var form: Control = form_builder.build_form(_schemas, sector, parsed as Dictionary)
	if _form_container != null:
		for child in _form_container.get_children():
			child.queue_free()
		_form_container.add_child(form)
	return true


func save_current_entry() -> bool:
	if _project_dir().is_empty():
		return false
	if _current_sector.is_empty() or _current_entry_key.is_empty():
		return false
	var entry_path := _entry_file_path(_current_sector, _current_entry_key)
	var tmp_path := entry_path + ".tmp"
	var payload := JSON.stringify(form_builder.collect_value(), "\t")

	var f := FileAccess.open(tmp_path, FileAccess.WRITE)
	if f == null:
		return false
	f.store_string(payload)
	f.close()

	var err := DirAccess.rename_absolute(tmp_path, entry_path)
	if err != OK:
		return false
	_ctx.notify_project_mutated("inspector_save")
	return true


func _build_ui() -> void:
	if _catalog_list != null:
		return
	var toolbar := HBoxContainer.new()
	_save_btn = Button.new()
	_save_btn.text = "Save"
	_save_btn.pressed.connect(func() -> void:
		save_current_entry()
	)
	toolbar.add_child(_save_btn)

	_ai_btn = Button.new()
	_ai_btn.text = "让 AI 协助"
	_ai_btn.pressed.connect(func() -> void:
		if _ctx != null:
			_ctx.request_ai_help("inspector", {
				"sector": _current_sector,
				"entry_key": _current_entry_key,
				"data": form_builder.collect_value(),
			})
	)
	toolbar.add_child(_ai_btn)
	add_child(toolbar)

	_catalog_list = ItemList.new()
	_catalog_list.custom_minimum_size = Vector2(0, 140)
	_catalog_list.item_selected.connect(func(idx: int) -> void:
		var text := _catalog_list.get_item_text(idx)
		var parts := text.split("/", false, 1)
		if parts.size() == 2:
			load_entry(parts[0], parts[1])
	)
	add_child(_catalog_list)

	_form_container = ScrollContainer.new()
	_form_container.size_flags_vertical = Control.SIZE_EXPAND_FILL
	add_child(_form_container)


func _entry_file_path(sector: String, entry_key: String) -> String:
	return _project_dir().path_join("data").path_join(sector).path_join(entry_key + ".json")
