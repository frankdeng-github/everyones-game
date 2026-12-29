@tool
extends EditorPlugin

const HOST: String = "127.0.0.1"
const PORT: int = 18085
const MAX_ERRORS: int = 100

var _server: TCPServer = null
var _clients: Array[StreamPeerTCP] = []
var _buffers: Array[String] = []
var _error_log: Array[String] = []


func _enter_tree() -> void:
	_server = TCPServer.new()
	var err: Error = _server.listen(PORT, HOST)
	if err != OK:
		_record_error("Failed to listen on %s:%d (err=%d)" % [HOST, PORT, err])
		_server = null
		return
	set_process(true)


func _exit_tree() -> void:
	set_process(false)
	for client: StreamPeerTCP in _clients:
		client.disconnect_from_host()
	_clients.clear()
	_buffers.clear()
	if _server != null:
		_server.stop()
		_server = null


func _process(_delta: float) -> void:
	if _server == null:
		return
	while _server.is_connection_available():
		var peer: StreamPeerTCP = _server.take_connection()
		if peer != null:
			peer.set_no_delay(true)
			_clients.append(peer)
			_buffers.append("")

	var idx: int = _clients.size() - 1
	while idx >= 0:
		var client: StreamPeerTCP = _clients[idx]
		client.poll()
		var status: StreamPeerTCP.Status = client.get_status()
		if status == StreamPeerTCP.STATUS_NONE or status == StreamPeerTCP.STATUS_ERROR:
			_clients.remove_at(idx)
			_buffers.remove_at(idx)
			idx -= 1
			continue
		if status == StreamPeerTCP.STATUS_CONNECTED:
			var avail: int = client.get_available_bytes()
			if avail > 0:
				var data: Array = client.get_data(avail)
				if data[0] == OK:
					var chunk: PackedByteArray = data[1]
					_buffers[idx] += chunk.get_string_from_utf8()
					_drain_lines(idx)
		idx -= 1


func _drain_lines(client_idx: int) -> void:
	var buf: String = _buffers[client_idx]
	while true:
		var nl: int = buf.find("\n")
		if nl < 0:
			break
		var line: String = buf.substr(0, nl).strip_edges()
		buf = buf.substr(nl + 1)
		if not line.is_empty():
			var resp: Dictionary = _handle_line(line)
			var out: String = JSON.stringify(resp) + "\n"
			_clients[client_idx].put_data(out.to_utf8_buffer())
	_buffers[client_idx] = buf


func _handle_line(line: String) -> Dictionary:
	var parsed: Variant = JSON.parse_string(line)
	if typeof(parsed) != TYPE_DICTIONARY:
		return {"ok": false, "error": "invalid_json"}
	var req: Dictionary = parsed
	var op: String = str(req.get("op", ""))
	var args: Dictionary = req.get("args", {}) if typeof(req.get("args")) == TYPE_DICTIONARY else {}

	match op:
		"status":
			return _op_status()
		"scene_tree":
			return _op_scene_tree()
		"add_node":
			return _op_add_node(args)
		"update_node":
			return _op_update_node(args)
		"delete_node":
			return _op_delete_node(args)
		"save_scene":
			return _op_save_scene()
		"reimport":
			return _op_reimport(args)
		"screenshot":
			return _op_screenshot(args)
		"errors":
			return {"ok": true, "errors": _error_log.duplicate()}
		_:
			return {"ok": false, "error": "unknown_op", "op": op}


func _op_status() -> Dictionary:
	var ei: EditorInterface = get_editor_interface()
	var root: Node = ei.get_edited_scene_root()
	var scene_path: String = root.scene_file_path if root != null else ""
	return {
		"ok": true,
		"host": HOST,
		"port": PORT,
		"edited_scene": scene_path,
		"error_count": _error_log.size(),
	}


func _op_scene_tree() -> Dictionary:
	var ei: EditorInterface = get_editor_interface()
	var root: Node = ei.get_edited_scene_root()
	if root == null:
		return {"ok": false, "error": "no_edited_scene"}
	return {"ok": true, "tree": _serialize_node(root, root)}


func _serialize_node(node: Node, root: Node) -> Dictionary:
	var children: Array[Dictionary] = []
	for child: Node in node.get_children():
		children.append(_serialize_node(child, root))
	return {
		"name": node.name,
		"type": node.get_class(),
		"path": str(root.get_path_to(node)),
		"children": children,
	}


func _coerce_value(target: Object, prop_name: String, val: Variant) -> Variant:
	var cur: Variant = target.get(prop_name)
	var cur_type: int = typeof(cur)
	if cur_type == TYPE_VECTOR3:
		if typeof(val) == TYPE_ARRAY and (val as Array).size() >= 3:
			var arr: Array = val
			return Vector3(float(arr[0]), float(arr[1]), float(arr[2]))
		if typeof(val) == TYPE_DICTIONARY:
			var d: Dictionary = val
			return Vector3(float(d.get("x", 0.0)), float(d.get("y", 0.0)), float(d.get("z", 0.0)))
	elif cur_type == TYPE_VECTOR2:
		if typeof(val) == TYPE_ARRAY and (val as Array).size() >= 2:
			var arr2: Array = val
			return Vector2(float(arr2[0]), float(arr2[1]))
		if typeof(val) == TYPE_DICTIONARY:
			var d2: Dictionary = val
			return Vector2(float(d2.get("x", 0.0)), float(d2.get("y", 0.0)))
	elif cur_type == TYPE_COLOR:
		if typeof(val) == TYPE_ARRAY and (val as Array).size() >= 3:
			var ac: Array = val
			var a: float = float(ac[3]) if ac.size() >= 4 else 1.0
			return Color(float(ac[0]), float(ac[1]), float(ac[2]), a)
		if typeof(val) == TYPE_DICTIONARY:
			var dc: Dictionary = val
			return Color(float(dc.get("r", 0.0)), float(dc.get("g", 0.0)), float(dc.get("b", 0.0)), float(dc.get("a", 1.0)))
		if typeof(val) == TYPE_STRING:
			return Color.html(str(val))
	return val


func _op_add_node(args: Dictionary) -> Dictionary:
	var ei: EditorInterface = get_editor_interface()
	var root: Node = ei.get_edited_scene_root()
	if root == null:
		return {"ok": false, "error": "no_edited_scene"}
	var parent_path: String = str(args.get("parent_path", "."))
	var node_type: String = str(args.get("node_type", "Node"))
	var node_name: String = str(args.get("node_name", "NewNode"))
	var parent: Node = root if parent_path == "." or parent_path.is_empty() else root.get_node_or_null(parent_path)
	if parent == null:
		return {"ok": false, "error": "parent_not_found", "parent_path": parent_path}
	if not ClassDB.class_exists(node_type) or not ClassDB.can_instantiate(node_type):
		return {"ok": false, "error": "invalid_node_type", "node_type": node_type}
	var instance: Variant = ClassDB.instantiate(node_type)
	if not (instance is Node):
		return {"ok": false, "error": "not_a_node", "node_type": node_type}
	var new_node: Node = instance as Node
	new_node.name = node_name
	var script_path: String = str(args.get("script_path", ""))
	if not script_path.is_empty():
		var scr: Resource = load(script_path)
		if scr != null:
			new_node.set_script(scr)
	var props: Variant = args.get("properties", {})
	if typeof(props) == TYPE_DICTIONARY:
		for key: Variant in (props as Dictionary).keys():
			var prop_name: String = str(key)
			new_node.set(prop_name, _coerce_value(new_node, prop_name, (props as Dictionary)[key]))
	parent.add_child(new_node)
	new_node.owner = root
	return {"ok": true, "path": str(root.get_path_to(new_node))}


func _op_update_node(args: Dictionary) -> Dictionary:
	var ei: EditorInterface = get_editor_interface()
	var root: Node = ei.get_edited_scene_root()
	if root == null:
		return {"ok": false, "error": "no_edited_scene"}
	var node_path: String = str(args.get("node_path", ""))
	var props: Variant = args.get("properties", {})
	if typeof(props) != TYPE_DICTIONARY:
		return {"ok": false, "error": "invalid_properties"}
	var target: Node = root if node_path == "." else root.get_node_or_null(node_path)
	if target == null:
		return {"ok": false, "error": "node_not_found", "node_path": node_path}
	var updated: Array[String] = []
	for key: Variant in (props as Dictionary).keys():
		var prop_name: String = str(key)
		target.set(prop_name, _coerce_value(target, prop_name, (props as Dictionary)[key]))
		updated.append(prop_name)
	return {"ok": true, "updated": updated}


func _op_delete_node(args: Dictionary) -> Dictionary:
	var ei: EditorInterface = get_editor_interface()
	var root: Node = ei.get_edited_scene_root()
	if root == null:
		return {"ok": false, "error": "no_edited_scene"}
	var node_path: String = str(args.get("node_path", ""))
	if node_path.is_empty() or node_path == ".":
		return {"ok": false, "error": "cannot_delete_root"}
	var target: Node = root.get_node_or_null(node_path)
	if target == null:
		return {"ok": false, "error": "node_not_found", "node_path": node_path}
	target.get_parent().remove_child(target)
	target.queue_free()
	return {"ok": true, "deleted": node_path}


func _op_save_scene() -> Dictionary:
	var ei: EditorInterface = get_editor_interface()
	var err: Error = ei.save_scene()
	if err != OK:
		_record_error("save_scene failed: %d" % err)
		return {"ok": false, "error": "save_failed", "code": err}
	return {"ok": true}


func _op_reimport(args: Dictionary) -> Dictionary:
	var ei: EditorInterface = get_editor_interface()
	var fs: EditorFileSystem = ei.get_resource_filesystem()
	var paths: Variant = args.get("paths", [])
	if typeof(paths) == TYPE_ARRAY and not (paths as Array).is_empty():
		var packed: PackedStringArray = PackedStringArray()
		for p: Variant in (paths as Array):
			packed.append(str(p))
		fs.reimport_files(packed)
		return {"ok": true, "reimported": packed.size()}
	fs.scan()
	return {"ok": true, "scanned": true}


func _op_screenshot(args: Dictionary) -> Dictionary:
	var filename: String = str(args.get("filename", "editor_capture.png")).get_file()
	if filename.is_empty():
		filename = "editor_capture.png"
	var out_dir: String = ProjectSettings.globalize_path("res://../outputs/godot-captures")
	DirAccess.make_dir_recursive_absolute(out_dir)
	var out_path: String = out_dir.path_join(filename)
	var ei: EditorInterface = get_editor_interface()
	var viewport: Viewport = ei.get_editor_viewport_3d(0)
	if viewport == null:
		return {"ok": false, "error": "no_3d_viewport"}
	var tex: Texture2D = viewport.get_texture()
	if tex == null:
		return {"ok": false, "error": "no_viewport_texture"}
	var img: Image = tex.get_image()
	if img == null:
		return {"ok": false, "error": "no_image"}
	var err: Error = img.save_png(out_path)
	if err != OK:
		_record_error("screenshot save_png failed: %d" % err)
		return {"ok": false, "error": "save_png_failed", "code": err}
	return {"ok": true, "path": out_path}


func _record_error(msg: String) -> void:
	_error_log.append(msg)
	if _error_log.size() > MAX_ERRORS:
		_error_log.pop_front()
