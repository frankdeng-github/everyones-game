extends SceneTree

const TARGET_SCENE: String = "res://scenes/OurWorld.tscn"


func _init() -> void:
	var packed: Resource = load(TARGET_SCENE)
	if packed == null or not (packed is PackedScene):
		print(JSON.stringify({"ok": false, "error": "failed_to_load_scene", "scene": TARGET_SCENE}))
		quit(1)
		return
	var root: Node = (packed as PackedScene).instantiate()
	if root == null:
		print(JSON.stringify({"ok": false, "error": "failed_to_instantiate", "scene": TARGET_SCENE}))
		quit(1)
		return
	var tree: Dictionary = _serialize_node(root, root)
	root.free()
	print(JSON.stringify({"ok": true, "scene": TARGET_SCENE, "tree": tree}))
	quit(0)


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
