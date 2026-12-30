class_name SchemaFormBuilder
extends RefCounted

const BLOCK_COMPONENT_TYPES: Array[String] = [
	"solid",
	"transparent",
	"light_emitter",
	"loot_drop",
	"container",
	"interactable",
	"tickable",
	"sounds",
]

var _all_schemas: Dictionary = {}
var _schema_key: String = ""
var _data: Dictionary = {}
var _root: VBoxContainer = null
var _fields_box: VBoxContainer = null
var _components_box: VBoxContainer = null
var _field_controls: Dictionary = {}
var _components: Array[Dictionary] = []


func build_form(all_schemas: Dictionary, schema_key: String, initial_data: Dictionary) -> Control:
	_all_schemas = all_schemas.duplicate(true)
	_schema_key = schema_key
	_data = initial_data.duplicate(true)
	_field_controls.clear()
	_components.clear()

	_root = VBoxContainer.new()
	_root.name = "SchemaFormRoot"
	_root.size_flags_horizontal = Control.SIZE_EXPAND_FILL

	_fields_box = VBoxContainer.new()
	_fields_box.name = "FieldsBox"
	_root.add_child(_fields_box)

	var schema: Dictionary = _all_schemas.get(schema_key, {})
	var properties: Dictionary = schema.get("properties", {})
	if properties.is_empty():
		for key in _data.keys():
			if key == "components":
				continue
			_add_field_row(str(key), {}, _data[key])
	else:
		for prop_name in properties.keys():
			if prop_name == "components":
				continue
			var prop_schema: Dictionary = properties[prop_name] if properties[prop_name] is Dictionary else {}
			var default_val: Variant = _data.get(prop_name, prop_schema.get("default", ""))
			_add_field_row(str(prop_name), prop_schema, default_val)

	if _data.has("components") or properties.has("components") or schema_key.to_lower().contains("block"):
		var comp_header := HBoxContainer.new()
		var comp_label := Label.new()
		comp_label.text = "Block Components"
		comp_header.add_child(comp_label)

		var add_select := OptionButton.new()
		add_select.name = "AddComponentSelect"
		for comp_type in BLOCK_COMPONENT_TYPES:
			add_select.add_item(comp_type)
		comp_header.add_child(add_select)

		var add_btn := Button.new()
		add_btn.text = "+ Component"
		add_btn.pressed.connect(func() -> void:
			var idx := add_select.selected
			if idx >= 0 and idx < BLOCK_COMPONENT_TYPES.size():
				add_block_component(BLOCK_COMPONENT_TYPES[idx])
		)
		comp_header.add_child(add_btn)
		_root.add_child(comp_header)

		_components_box = VBoxContainer.new()
		_components_box.name = "ComponentsBox"
		_root.add_child(_components_box)

		var initial_comps: Variant = _data.get("components", [])
		if initial_comps is Array:
			for comp in initial_comps:
				if comp is Dictionary:
					var ctype := str(comp.get("type", comp.get("component_type", "")))
					if ctype in BLOCK_COMPONENT_TYPES:
						_append_component_card(comp.duplicate(true))

	return _root


func collect_value() -> Dictionary:
	var result: Dictionary = _data.duplicate(true)
	for field_name in _field_controls.keys():
		var ctrl: Control = _field_controls[field_name]
		if ctrl is CheckBox:
			result[field_name] = (ctrl as CheckBox).button_pressed
		elif ctrl is SpinBox:
			result[field_name] = (ctrl as SpinBox).value
		elif ctrl is LineEdit:
			result[field_name] = (ctrl as LineEdit).text
		elif ctrl is TextEdit:
			result[field_name] = (ctrl as TextEdit).text
	if _components_box != null:
		result["components"] = _components.duplicate(true)
	return result


func add_block_component(comp_type: String) -> bool:
	if not (comp_type in BLOCK_COMPONENT_TYPES):
		return false
	var card_data: Dictionary = _default_component_data(comp_type)
	_append_component_card(card_data)
	return true


func remove_block_component(index: int) -> bool:
	if index < 0 or index >= _components.size():
		return false
	_components.remove_at(index)
	_rebuild_component_cards()
	return true


func set_field_value(field_name: String, value: Variant) -> bool:
	_data[field_name] = value
	if not _field_controls.has(field_name):
		return false
	var ctrl: Control = _field_controls[field_name]
	if ctrl is CheckBox:
		(ctrl as CheckBox).button_pressed = bool(value)
		return true
	if ctrl is SpinBox:
		(ctrl as SpinBox).value = float(value)
		return true
	if ctrl is LineEdit:
		(ctrl as LineEdit).text = str(value)
		return true
	if ctrl is TextEdit:
		(ctrl as TextEdit).text = str(value)
		return true
	return false


func _add_field_row(field_name: String, prop_schema: Dictionary, value: Variant) -> void:
	var row := HBoxContainer.new()
	row.name = "Row_" + field_name

	var label := Label.new()
	label.text = field_name
	label.custom_minimum_size = Vector2(140, 0)
	row.add_child(label)

	var ptype := str(prop_schema.get("type", ""))
	if ptype.is_empty():
		if value is bool:
			ptype = "boolean"
		elif value is int or value is float:
			ptype = "number"
		else:
			ptype = "string"

	var ctrl: Control
	if ptype == "boolean":
		var cb := CheckBox.new()
		cb.button_pressed = bool(value)
		ctrl = cb
	elif ptype == "integer" or ptype == "number":
		var sb := SpinBox.new()
		sb.step = 1.0 if ptype == "integer" else 0.1
		sb.allow_greater = true
		sb.allow_lesser = true
		sb.value = float(value) if (value is int or value is float) else 0.0
		ctrl = sb
	else:
		var le := LineEdit.new()
		le.text = str(value) if value != null else ""
		le.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		ctrl = le

	ctrl.name = "Field_" + field_name
	row.add_child(ctrl)
	_fields_box.add_child(row)
	_field_controls[field_name] = ctrl


func _default_component_data(comp_type: String) -> Dictionary:
	match comp_type:
		"light_emitter":
			return {"type": "light_emitter", "level": 12}
		"loot_drop":
			return {"type": "loot_drop", "table": "default"}
		"container":
			return {"type": "container", "slots": 9}
		"interactable":
			return {"type": "interactable", "action": "use"}
		"tickable":
			return {"type": "tickable", "interval": 20}
		_:
			return {"type": comp_type}


func _append_component_card(card_data: Dictionary) -> void:
	_components.append(card_data)
	_rebuild_component_cards()


func _rebuild_component_cards() -> void:
	if _components_box == null:
		return
	for child in _components_box.get_children():
		child.queue_free()
	for i in range(_components.size()):
		var comp := _components[i]
		var card := HBoxContainer.new()
		card.name = "ComponentCard_" + str(i)
		var lbl := Label.new()
		lbl.text = str(comp.get("type", "unknown"))
		lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		card.add_child(lbl)

		var rm_btn := Button.new()
		rm_btn.text = "Remove"
		var idx := i
		rm_btn.pressed.connect(func() -> void:
			remove_block_component(idx)
		)
		card.add_child(rm_btn)
		_components_box.add_child(card)
