class_name BridgeOps
extends RefCounted

static func serialize_node(node: Node, root: Node, include_script: bool = false) -> Dictionary:
	var children: Array[Dictionary] = []
	for child: Node in node.get_children():
		children.append(serialize_node(child, root, include_script))
	var out: Dictionary = {
		"name": node.name,
		"type": node.get_class(),
		"path": str(root.get_path_to(node)),
		"children": children,
	}
	if include_script:
		var script_res: Variant = node.get_script()
		var script_path: String = ""
		if script_res is Resource:
			script_path = (script_res as Resource).resource_path
		out["script"] = script_path
	return out


static func is_valid_script_path(script_path: String) -> bool:
	if script_path.is_empty():
		return false
	if not script_path.begins_with("res://") or not script_path.ends_with(".gd") or script_path.contains(".."):
		return false
	return ResourceLoader.exists(script_path)


static func coerce_value(target: Object, prop_name: String, val: Variant) -> Variant:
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


static func add_node_to_root(root: Node, args: Dictionary) -> Dictionary:
	var parent_path: String = str(args.get("parent_path", "."))
	var node_type: String = str(args.get("node_type", "Node"))
	var node_name: String = str(args.get("node_name", "NewNode"))
	var parent: Node = root if parent_path == "." or parent_path.is_empty() else root.get_node_or_null(parent_path)
	if parent == null:
		return {"ok": false, "error": "parent_not_found", "parent_path": parent_path}
	if not ClassDB.class_exists(node_type) or not ClassDB.can_instantiate(node_type):
		return {"ok": false, "error": "invalid_node_type", "node_type": node_type}
	var script_path: String = str(args.get("script_path", ""))
	if not script_path.is_empty() and not is_valid_script_path(script_path):
		return {"ok": false, "error": "invalid_script_path", "script_path": script_path}
	var instance: Variant = ClassDB.instantiate(node_type)
	if not (instance is Node):
		return {"ok": false, "error": "not_a_node", "node_type": node_type}
	var new_node: Node = instance as Node
	new_node.name = node_name
	if not script_path.is_empty():
		var scr: Resource = load(script_path)
		if scr != null:
			new_node.set_script(scr)
	var props: Variant = args.get("properties", {})
	if typeof(props) == TYPE_DICTIONARY:
		for key: Variant in (props as Dictionary).keys():
			var prop_name: String = str(key)
			new_node.set(prop_name, coerce_value(new_node, prop_name, (props as Dictionary)[key]))
	parent.add_child(new_node)
	new_node.owner = root
	return {"ok": true, "path": str(root.get_path_to(new_node))}


static func update_node_in_root(root: Node, args: Dictionary) -> Dictionary:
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
		target.set(prop_name, coerce_value(target, prop_name, (props as Dictionary)[key]))
		updated.append(prop_name)
	return {"ok": true, "updated": updated}


static func delete_node_from_root(root: Node, args: Dictionary) -> Dictionary:
	var node_path: String = str(args.get("node_path", ""))
	if node_path.is_empty() or node_path == ".":
		return {"ok": false, "error": "cannot_delete_root"}
	var target: Node = root.get_node_or_null(node_path)
	if target == null:
		return {"ok": false, "error": "node_not_found", "node_path": node_path}
	target.get_parent().remove_child(target)
	target.queue_free()
	return {"ok": true, "deleted": node_path}


static func reload_project_on_root(root: Node, args: Dictionary) -> Dictionary:
	var project_path: String = str(args.get("project_path", ""))
	var reloaded_world: bool = false
	if root != null:
		var world: Node = null
		if root.has_method("init_project") or root.name == "OurWorld":
			world = root
		else:
			world = root.find_child("OurWorld", true, false)
		if world != null and world.has_method("init_project"):
			if not project_path.is_empty():
				world.call("init_project", project_path)
			reloaded_world = true
	return {
		"ok": true,
		"op": "reload_project",
		"project_path": project_path,
		"reloaded_world": reloaded_world,
	}
