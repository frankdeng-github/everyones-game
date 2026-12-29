extends SceneTree

const DEFAULT_SCENE: String = "res://scenes/OurWorld.tscn"


func _init() -> void:
	var raw_req: String = OS.get_environment("EG_MCP_HEADLESS_REQ")
	if raw_req.is_empty():
		_fail("missing_env_EG_MCP_HEADLESS_REQ")
		return

	var parsed: Variant = JSON.parse_string(raw_req)
	if typeof(parsed) != TYPE_DICTIONARY:
		_fail("invalid_json_request")
		return

	var req: Dictionary = parsed
	var op: String = str(req.get("op", ""))
	var scene_path: String = str(req.get("scene_path", DEFAULT_SCENE))
	if scene_path.is_empty():
		scene_path = DEFAULT_SCENE
	if not scene_path.begins_with("res://") or not scene_path.ends_with(".tscn") or scene_path.contains(".."):
		_fail("invalid_scene_path", {"scene": scene_path})
		return

	var args: Dictionary = req.get("args", {}) if typeof(req.get("args")) == TYPE_DICTIONARY else {}

	match op:
		"scene_tree":
			_op_scene_tree(scene_path)
		"add_node":
			_op_add_node(scene_path, args)
		"update_node":
			_op_update_node(scene_path, args)
		"delete_node":
			_op_delete_node(scene_path, args)
		"save_scene":
			_op_save_scene(scene_path)
		"errors":
			_op_errors(scene_path)
		_:
			_fail("unknown_op", {"op": op})


func _load_root(scene_path: String) -> Node:
	var packed: Resource = load(scene_path)
	if packed == null or not (packed is PackedScene):
		_fail("failed_to_load_scene", {"scene": scene_path})
		return null
	var root: Node = (packed as PackedScene).instantiate()
	if root == null:
		_fail("failed_to_instantiate", {"scene": scene_path})
		return null
	return root


func _save_root(root: Node, scene_path: String) -> bool:
	var packed: PackedScene = PackedScene.new()
	var pack_err: Error = packed.pack(root)
	if pack_err != OK:
		root.free()
		_fail("pack_failed", {"scene": scene_path, "code": pack_err})
		return false
	var save_err: Error = ResourceSaver.save(packed, scene_path)
	root.free()
	if save_err != OK:
		_fail("save_failed", {"scene": scene_path, "code": save_err})
		return false
	return true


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


func _serialize_node(node: Node, root: Node) -> Dictionary:
	var children: Array[Dictionary] = []
	for child: Node in node.get_children():
		children.append(_serialize_node(child, root))
	var script_res: Variant = node.get_script()
	var script_path: String = ""
	if script_res is Resource:
		script_path = (script_res as Resource).resource_path
	return {
		"name": node.name,
		"type": node.get_class(),
		"path": str(root.get_path_to(node)),
		"script": script_path,
		"children": children,
	}


func _op_scene_tree(scene_path: String) -> void:
	var root: Node = _load_root(scene_path)
	if root == null:
		return
	var tree: Dictionary = _serialize_node(root, root)
	root.free()
	_ok({"mode": "headless", "scene": scene_path, "tree": tree})


func _op_add_node(scene_path: String, args: Dictionary) -> void:
	var root: Node = _load_root(scene_path)
	if root == null:
		return
	var parent_path: String = str(args.get("parent_path", "."))
	var node_type: String = str(args.get("node_type", "Node"))
	var node_name: String = str(args.get("node_name", "NewNode"))
	var parent: Node = root if parent_path == "." or parent_path.is_empty() else root.get_node_or_null(parent_path)
	if parent == null:
		root.free()
		_fail("parent_not_found", {"parent_path": parent_path})
		return
	if not ClassDB.class_exists(node_type) or not ClassDB.can_instantiate(node_type):
		root.free()
		_fail("invalid_node_type", {"node_type": node_type})
		return
	var instance: Variant = ClassDB.instantiate(node_type)
	if not (instance is Node):
		root.free()
		_fail("not_a_node", {"node_type": node_type})
		return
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
	var rel_path: String = str(root.get_path_to(new_node))
	if not _save_root(root, scene_path):
		return
	_ok({"mode": "headless", "scene": scene_path, "path": rel_path, "saved": true})


func _op_update_node(scene_path: String, args: Dictionary) -> void:
	var root: Node = _load_root(scene_path)
	if root == null:
		return
	var node_path: String = str(args.get("node_path", ""))
	var props: Variant = args.get("properties", {})
	if typeof(props) != TYPE_DICTIONARY:
		root.free()
		_fail("invalid_properties")
		return
	var target: Node = root if node_path == "." else root.get_node_or_null(node_path)
	if target == null:
		root.free()
		_fail("node_not_found", {"node_path": node_path})
		return
	var updated: Array[String] = []
	for key: Variant in (props as Dictionary).keys():
		var prop_name: String = str(key)
		target.set(prop_name, _coerce_value(target, prop_name, (props as Dictionary)[key]))
		updated.append(prop_name)
	if not _save_root(root, scene_path):
		return
	_ok({"mode": "headless", "scene": scene_path, "updated": updated, "saved": true})


func _op_delete_node(scene_path: String, args: Dictionary) -> void:
	var root: Node = _load_root(scene_path)
	if root == null:
		return
	var node_path: String = str(args.get("node_path", ""))
	if node_path.is_empty() or node_path == ".":
		root.free()
		_fail("cannot_delete_root")
		return
	var target: Node = root.get_node_or_null(node_path)
	if target == null:
		root.free()
		_fail("node_not_found", {"node_path": node_path})
		return
	target.get_parent().remove_child(target)
	target.free()
	if not _save_root(root, scene_path):
		return
	_ok({"mode": "headless", "scene": scene_path, "deleted": node_path, "saved": true})


func _op_save_scene(scene_path: String) -> void:
	var root: Node = _load_root(scene_path)
	if root == null:
		return
	root.free()
	_ok({"mode": "headless", "scene": scene_path, "saved": true})


func _op_errors(scene_path: String) -> void:
	var root: Node = _load_root(scene_path)
	if root == null:
		return
	root.free()
	_ok({"mode": "headless", "scene": scene_path, "errors": []})


func _ok(payload: Dictionary) -> void:
	var out: Dictionary = {"ok": true}
	out.merge(payload, true)
	print(JSON.stringify(out))
	quit(0)


func _fail(err: String, extra: Dictionary = {}) -> void:
	var out: Dictionary = {"ok": false, "error": err}
	out.merge(extra, true)
	print(JSON.stringify(out))
	quit(1)
