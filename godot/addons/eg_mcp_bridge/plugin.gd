@tool
extends EditorPlugin

const HOST: String = "127.0.0.1"
const PORT: int = 18085
const MAX_ERRORS: int = 100
const MAX_BUFFER_BYTES: int = 1048576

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
					if _buffers[idx].length() > MAX_BUFFER_BYTES:
						client.disconnect_from_host()
						_clients.remove_at(idx)
						_buffers.remove_at(idx)
						idx -= 1
						continue
					if not _drain_lines(idx):
						idx -= 1
						continue
		idx -= 1


func _drain_lines(client_idx: int) -> bool:
	var buf: String = _buffers[client_idx]
	while true:
		var nl: int = buf.find("\n")
		if nl < 0:
			break
		var line: String = buf.substr(0, nl).strip_edges()
		buf = buf.substr(nl + 1)
		if not line.is_empty():
			var parsed: Variant = JSON.parse_string(line)
			if typeof(parsed) != TYPE_DICTIONARY:
				_clients[client_idx].disconnect_from_host()
				_clients.remove_at(client_idx)
				_buffers.remove_at(client_idx)
				return false
			var resp: Dictionary = _handle_request(parsed as Dictionary)
			var out: String = JSON.stringify(resp) + "\n"
			_clients[client_idx].put_data(out.to_utf8_buffer())
	_buffers[client_idx] = buf
	return true


func _handle_request(req: Dictionary) -> Dictionary:
	var expected_token: String = OS.get_environment("EG_GODOT_BRIDGE_TOKEN")
	if not expected_token.is_empty() and str(req.get("token", "")) != expected_token:
		return {"ok": false, "error": "unauthorized"}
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
		"reload_project":
			return _op_reload_project(args)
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
	return {"ok": true, "tree": BridgeOps.serialize_node(root, root)}


func _op_add_node(args: Dictionary) -> Dictionary:
	var ei: EditorInterface = get_editor_interface()
	var root: Node = ei.get_edited_scene_root()
	if root == null:
		return {"ok": false, "error": "no_edited_scene"}
	return BridgeOps.add_node_to_root(root, args)


func _op_update_node(args: Dictionary) -> Dictionary:
	var ei: EditorInterface = get_editor_interface()
	var root: Node = ei.get_edited_scene_root()
	if root == null:
		return {"ok": false, "error": "no_edited_scene"}
	return BridgeOps.update_node_in_root(root, args)


func _op_delete_node(args: Dictionary) -> Dictionary:
	var ei: EditorInterface = get_editor_interface()
	var root: Node = ei.get_edited_scene_root()
	if root == null:
		return {"ok": false, "error": "no_edited_scene"}
	return BridgeOps.delete_node_from_root(root, args)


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


func _op_reload_project(args: Dictionary) -> Dictionary:
	var ei: EditorInterface = get_editor_interface()
	var fs: EditorFileSystem = ei.get_resource_filesystem()
	if fs != null:
		fs.scan()
	var root: Node = ei.get_edited_scene_root()
	return BridgeOps.reload_project_on_root(root, args)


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
