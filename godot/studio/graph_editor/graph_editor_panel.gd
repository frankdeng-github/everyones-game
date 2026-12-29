extends VBoxContainer
class_name GraphEditorPanel

var _studio_ctx: Node = null
var _api_client: Node = null
var _graph_id: String = "untitled_graph"
var _script_name: String = "untitled.rhai"

var _graph_edit: GraphEdit = null
var _code_edit: CodeEdit = null
var _status_label: Label = null

var _nodes_by_id: Dictionary = {}
var _node_data: Dictionary = {}
var _edges: Array[Dictionary] = []
var _auto_node_counter: int = 0


func _ready() -> void:
	_build_ui()


func setup(ctx: Node, api: Node) -> void:
	_studio_ctx = ctx
	_api_client = api


func _build_ui() -> void:
	if _graph_edit != null:
		return

	var toolbar := HBoxContainer.new()
	add_child(toolbar)

	var btn_event := Button.new()
	btn_event.text = "+ Event"
	btn_event.pressed.connect(func() -> void:
		_auto_node_counter += 1
		add_trigger_node("event_%d" % _auto_node_counter, "on_block_interact", {})
	)
	toolbar.add_child(btn_event)

	var btn_cond := Button.new()
	btn_cond.text = "+ Condition"
	btn_cond.pressed.connect(func() -> void:
		_auto_node_counter += 1
		add_trigger_node("cond_%d" % _auto_node_counter, "cond_has_item", {"item_id": "iron_ore", "count": 1})
	)
	toolbar.add_child(btn_cond)

	var btn_action := Button.new()
	btn_action.text = "+ Action"
	btn_action.pressed.connect(func() -> void:
		_auto_node_counter += 1
		add_trigger_node("action_%d" % _auto_node_counter, "action_emit_toast", {"message": "Triggered"})
	)
	toolbar.add_child(btn_action)

	var btn_validate := Button.new()
	btn_validate.text = "校验"
	btn_validate.pressed.connect(_on_validate_pressed)
	toolbar.add_child(btn_validate)

	var btn_save := Button.new()
	btn_save.text = "保存并热重载"
	btn_save.pressed.connect(_on_save_and_reload_pressed)
	toolbar.add_child(btn_save)

	var btn_ai := Button.new()
	btn_ai.text = "让 AI 生成触发器/脚本"
	btn_ai.pressed.connect(_on_ai_generate_pressed)
	toolbar.add_child(btn_ai)

	_status_label = Label.new()
	_status_label.text = "Graph & Rhai Ready"
	_status_label.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_status_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	toolbar.add_child(_status_label)

	var split := HSplitContainer.new()
	split.size_flags_vertical = Control.SIZE_EXPAND_FILL
	split.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	add_child(split)

	_graph_edit = GraphEdit.new()
	_graph_edit.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_graph_edit.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_graph_edit.right_disconnects = true
	_graph_edit.connection_request.connect(_on_connection_request)
	_graph_edit.disconnection_request.connect(_on_disconnection_request)
	split.add_child(_graph_edit)

	var script_box := VBoxContainer.new()
	script_box.custom_minimum_size = Vector2(320, 0)
	script_box.size_flags_vertical = Control.SIZE_EXPAND_FILL
	split.add_child(script_box)

	var script_header := Label.new()
	script_header.text = "Rhai Script Editor"
	script_box.add_child(script_header)

	_code_edit = CodeEdit.new()
	_code_edit.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_code_edit.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_code_edit.gutters_draw_line_numbers = true
	script_box.add_child(_code_edit)


func load_trigger_graph(graph_dict: Dictionary) -> bool:
	_build_ui()
	_clear_graph()
	if graph_dict.is_empty():
		return false
	_graph_id = str(graph_dict.get("id", "untitled_graph"))

	var nodes_val: Variant = graph_dict.get("nodes", [])
	if typeof(nodes_val) == TYPE_ARRAY:
		var nodes_arr: Array = nodes_val
		for entry_val in nodes_arr:
			if typeof(entry_val) != TYPE_DICTIONARY:
				continue
			var entry: Dictionary = entry_val
			var node_id: String = str(entry.get("id", ""))
			var kind_val: Variant = entry.get("kind", {})
			var kind: Dictionary = kind_val if typeof(kind_val) == TYPE_DICTIONARY else {}
			var node_type: String = str(kind.get("type", ""))
			var params: Dictionary = kind.duplicate(true)
			params.erase("type")
			if not node_id.is_empty() and not node_type.is_empty():
				add_trigger_node(node_id, node_type, params)

	var edges_val: Variant = graph_dict.get("edges", [])
	if typeof(edges_val) == TYPE_ARRAY:
		var edges_arr: Array = edges_val
		for edge_val in edges_arr:
			if typeof(edge_val) != TYPE_DICTIONARY:
				continue
			var edge: Dictionary = edge_val
			var from_id: String = str(edge.get("from_node", ""))
			var to_id: String = str(edge.get("to_node", ""))
			if not from_id.is_empty() and not to_id.is_empty():
				connect_trigger_nodes(from_id, to_id)

	return true


func export_trigger_graph() -> Dictionary:
	var nodes_out: Array[Dictionary] = []
	for node_id_val in _node_data.keys():
		var node_id: String = str(node_id_val)
		var info: Dictionary = _node_data[node_id]
		var kind: Dictionary = {"type": str(info.get("type", ""))}
		var params_val: Variant = info.get("params", {})
		if typeof(params_val) == TYPE_DICTIONARY:
			var params: Dictionary = params_val
			for k in params.keys():
				kind[k] = params[k]
		nodes_out.append({
			"id": node_id,
			"kind": kind,
		})

	var edges_out: Array[Dictionary] = []
	for edge in _edges:
		edges_out.append({
			"from_node": str(edge.get("from_node", "")),
			"to_node": str(edge.get("to_node", "")),
		})

	return {
		"id": _graph_id,
		"nodes": nodes_out,
		"edges": edges_out,
	}


func add_trigger_node(node_id: String, node_type: String, params: Dictionary = {}) -> bool:
	_build_ui()
	if node_id.is_empty() or node_type.is_empty() or _nodes_by_id.has(node_id):
		return false

	var gnode := GraphNode.new()
	gnode.name = node_id
	gnode.title = "%s (%s)" % [node_id, node_type]
	var idx: int = _nodes_by_id.size()
	gnode.position_offset = Vector2(40 + (idx % 4) * 240, 40 + int(idx / 4) * 160)

	var body := Label.new()
	body.text = JSON.stringify(params) if not params.is_empty() else node_type
	gnode.add_child(body)
	gnode.set_slot(0, true, 0, Color(0.4, 0.8, 1.0), true, 0, Color(0.4, 1.0, 0.6))

	_graph_edit.add_child(gnode)
	_nodes_by_id[node_id] = gnode
	_node_data[node_id] = {
		"type": node_type,
		"params": params.duplicate(true),
	}
	return true


func connect_trigger_nodes(from_id: String, to_id: String) -> bool:
	_build_ui()
	if not _nodes_by_id.has(from_id) or not _nodes_by_id.has(to_id):
		return false
	for edge in _edges:
		if str(edge.get("from_node", "")) == from_id and str(edge.get("to_node", "")) == to_id:
			return true
	_graph_edit.connect_node(StringName(from_id), 0, StringName(to_id), 0)
	_edges.append({
		"from_node": from_id,
		"to_node": to_id,
	})
	return true


func load_rhai_script(script_name: String, src: String) -> void:
	_build_ui()
	_script_name = script_name
	if _code_edit != null:
		_code_edit.text = src


func get_rhai_script_source() -> String:
	if _code_edit == null:
		return ""
	return _code_edit.text


func _clear_graph() -> void:
	if _graph_edit != null:
		_graph_edit.clear_connections()
		for node_id in _nodes_by_id.keys():
			var gnode: GraphNode = _nodes_by_id[node_id]
			if is_instance_valid(gnode):
				gnode.queue_free()
	_nodes_by_id.clear()
	_node_data.clear()
	_edges.clear()


func _on_connection_request(from_node: StringName, _from_port: int, to_node: StringName, _to_port: int) -> void:
	connect_trigger_nodes(str(from_node), str(to_node))


func _on_disconnection_request(from_node: StringName, from_port: int, to_node: StringName, to_port: int) -> void:
	if _graph_edit != null:
		_graph_edit.disconnect_node(from_node, from_port, to_node, to_port)
	var from_str: String = str(from_node)
	var to_str: String = str(to_node)
	for i in range(_edges.size() - 1, -1, -1):
		if str(_edges[i].get("from_node", "")) == from_str and str(_edges[i].get("to_node", "")) == to_str:
			_edges.remove_at(i)


func _on_validate_pressed() -> void:
	if not ClassDB.class_exists("VoxelWorldBridge"):
		_set_status("VoxelWorldBridge unavailable")
		return
	var bridge: Variant = ClassDB.instantiate("VoxelWorldBridge")
	if bridge == null:
		_set_status("Failed to instantiate VoxelWorldBridge")
		return
	var graph_json: String = JSON.stringify(export_trigger_graph())
	var graph_res_str: String = str(bridge.call("validate_trigger_graph_json", graph_json))
	var rhai_res_str: String = str(bridge.call("validate_rhai_script", get_rhai_script_source()))
	if bridge is Node:
		(bridge as Node).queue_free()
	var g_res: Variant = JSON.parse_string(graph_res_str)
	var r_res: Variant = JSON.parse_string(rhai_res_str)
	var g_ok: bool = typeof(g_res) == TYPE_DICTIONARY and bool((g_res as Dictionary).get("ok", false))
	var r_ok: bool = typeof(r_res) == TYPE_DICTIONARY and bool((r_res as Dictionary).get("ok", false))
	_set_status("Graph: %s | Rhai: %s" % ["OK" if g_ok else "ERR", "OK" if r_ok else "ERR"])


func _on_save_and_reload_pressed() -> void:
	if _studio_ctx != null:
		var proj_path: String = str(_studio_ctx.get("active_project_path"))
		if not proj_path.is_empty():
			var graph_path: String = proj_path.path_join("graphs").path_join("%s.json" % _graph_id)
			var f := FileAccess.open(graph_path, FileAccess.WRITE)
			if f != null:
				f.store_string(JSON.stringify(export_trigger_graph(), "  "))
				f.close()
			if not _script_name.is_empty():
				var script_path: String = proj_path.path_join("scripts").path_join(_script_name)
				var sf := FileAccess.open(script_path, FileAccess.WRITE)
				if sf != null:
					sf.store_string(get_rhai_script_source())
					sf.close()
		if _studio_ctx.has_signal("project_mutated"):
			_studio_ctx.emit_signal("project_mutated")
	_set_status("Saved & Reloaded")


func _on_ai_generate_pressed() -> void:
	if _studio_ctx != null and _studio_ctx.has_signal("ai_context_requested"):
		_studio_ctx.emit_signal(
			"ai_context_requested",
			"graphs",
			_graph_id,
			"Generate or update trigger graph and Rhai script for %s" % _graph_id
		)
	_set_status("AI Prompt Sent")


func _set_status(msg: String) -> void:
	if _status_label != null:
		_status_label.text = msg
