class_name UiCatalog
extends RefCounted

## Friendly Simplified Chinese display names and texture lookup for blocks/items.
## Keeps internal snake_case IDs out of player-facing UI.

const ITEM_NAMES: Dictionary = {
	"grass": "草方块",
	"dirt": "泥土",
	"stone": "圆石",
	"cobblestone": "圆石",
	"wood": "雪松原木",
	"oak_log": "橡木原木",
	"leaves": "树叶",
	"planks": "雪松木板",
	"sand": "细沙",
	"water": "清水",
	"coal": "煤炭",
	"brick": "红陶砖块",
	"glass": "透亮玻璃",
	"coal_ore": "煤矿石",
	"iron_ore": "铁矿石",
	"camp_beacon": "营地灯塔",
	"torch": "火把",
	"stick": "木棍",
	"wood_pickaxe": "木镐",
	"wood_axe": "木斧",
	"wood_shovel": "木锹",
	"stone_pickaxe": "石镐",
	"stone_axe": "石斧",
	"stone_shovel": "石锹",
	"wood_sword": "木剑",
	"stone_sword": "石剑",
	"apple": "红苹果",
	"bread": "烤面包",
	"slime_gel": "史莱姆凝胶",
	"goblin_fang": "哥布林尖牙",
	"air": "空气",
}

const RECIPE_TITLES: Dictionary = {
	"craft_planks": "雪松木板",
	"craft_sticks": "木棍",
	"craft_wood_pickaxe": "木镐",
	"craft_wood_axe": "木斧",
	"craft_wood_shovel": "木锹",
	"craft_stone_pickaxe": "石镐",
	"craft_stone_axe": "石斧",
	"craft_stone_shovel": "石锹",
	"craft_camp_beacon": "营地灯塔",
	"craft_torch": "火把",
	"craft_stone": "圆石",
	"craft_wood_sword": "木剑",
	"craft_stone_sword": "石剑",
}

static var _texture_cache: Dictionary = {}
static var _items_loaded: bool = false
static var _items_by_key: Dictionary = {}
static var _blocks_loaded: bool = false
static var _blocks_by_key: Dictionary = {}
static var _recipes_loaded: bool = false
static var _recipes_list: Array = []

static func _ensure_items_loaded() -> void:
	if _items_loaded:
		return
	_items_loaded = true
	for path in ["res://../data/items.json", "data/items.json"]:
		if FileAccess.file_exists(path):
			var f := FileAccess.open(path, FileAccess.READ)
			if f != null:
				var parsed = JSON.parse_string(f.get_as_text())
				if typeof(parsed) == TYPE_ARRAY:
					for entry in parsed:
						if typeof(entry) == TYPE_DICTIONARY and entry.has("key"):
							_items_by_key[str(entry["key"])] = entry
				break

static func _ensure_recipes_loaded() -> void:
	if _recipes_loaded:
		return
	_recipes_loaded = true
	for path in ["res://../data/recipes.json", "data/recipes.json"]:
		if FileAccess.file_exists(path):
			var f := FileAccess.open(path, FileAccess.READ)
			if f != null:
				var parsed = JSON.parse_string(f.get_as_text())
				if typeof(parsed) == TYPE_ARRAY:
					_recipes_list = parsed
				break

static func get_item_meta(item_id: String) -> Dictionary:
	_ensure_items_loaded()
	return _items_by_key.get(item_id, {})

static func get_attack_damage(item_id: String) -> float:
	var meta := get_item_meta(item_id)
	return float(meta.get("attack_damage", 0.0))

static func get_item_kind(item_id: String) -> String:
	var meta := get_item_meta(item_id)
	return str(meta.get("kind", ""))

static func get_food_hunger(item_id: String) -> int:
	var meta := get_item_meta(item_id)
	return int(meta.get("food_hunger", 0))

static func get_recipes() -> Array:
	_ensure_recipes_loaded()
	return _recipes_list

static func display_name(item_id: String) -> String:
	if ITEM_NAMES.has(item_id):
		return ITEM_NAMES[item_id]
	var meta := get_item_meta(item_id)
	if meta.has("name"):
		return str(meta["name"])
	return item_id

static func recipe_title(recipe_id: String, output_item: String) -> String:
	if RECIPE_TITLES.has(recipe_id):
		return RECIPE_TITLES[recipe_id]
	return display_name(output_item)

static func _ensure_blocks_loaded() -> void:
	if _blocks_loaded:
		return
	_blocks_loaded = true
	for path in ["res://../data/blocks.json", "data/blocks.json"]:
		if FileAccess.file_exists(path):
			var f := FileAccess.open(path, FileAccess.READ)
			if f != null:
				var parsed = JSON.parse_string(f.get_as_text())
				if typeof(parsed) == TYPE_ARRAY:
					for entry in parsed:
						if typeof(entry) == TYPE_DICTIONARY and entry.has("key"):
							_blocks_by_key[str(entry["key"])] = entry
				break
	var env_proj := OS.get_environment("EVERYONES_GAME_PROJECT_DIR").strip_edges()
	if not env_proj.is_empty():
		var proj_blocks_dir := env_proj.path_join("blocks")
		var dir := DirAccess.open(proj_blocks_dir)
		if dir != null:
			dir.list_dir_begin()
			var fname := dir.get_next()
			while fname != "":
				if not dir.current_is_dir() and fname.ends_with(".json"):
					var bf := FileAccess.open(proj_blocks_dir.path_join(fname), FileAccess.READ)
					if bf != null:
						var parsed = JSON.parse_string(bf.get_as_text())
						if typeof(parsed) == TYPE_DICTIONARY and parsed.has("key"):
							var rk := str(parsed["key"])
							_blocks_by_key[rk] = parsed
							var sk := rk.get_slice(":", rk.get_slice_count(":") - 1)
							if not sk.is_empty():
								_blocks_by_key[sk] = parsed
				fname = dir.get_next()
			dir.list_dir_end()

static func get_item_texture(item_id: String) -> Texture2D:
	if item_id.is_empty():
		return null
	var env_proj := OS.get_environment("EVERYONES_GAME_PROJECT_DIR").strip_edges()
	var cache_key := env_proj + "|" + item_id
	if _texture_cache.has(cache_key):
		return _texture_cache[cache_key]
	var candidates: Array[String] = []
	if not env_proj.is_empty():
		candidates.append(env_proj.path_join("assets/icons/items/%s.png" % item_id))
	candidates.append("res://../assets/icons/items/%s.png" % item_id)
	candidates.append("assets/icons/items/%s.png" % item_id)
	_ensure_blocks_loaded()
	if _blocks_by_key.has(item_id):
		var block_meta: Dictionary = _blocks_by_key[item_id]
		var textures = block_meta.get("textures", {})
		if typeof(textures) == TYPE_DICTIONARY:
			for face in ["top", "side"]:
				var tex_name := str(textures.get(face, ""))
				if not tex_name.is_empty():
					if not env_proj.is_empty():
						candidates.append(env_proj.path_join("assets/textures/blocks/%s.png" % tex_name))
					candidates.append("res://../assets/textures/blocks/%s.png" % tex_name)
					candidates.append("assets/textures/blocks/%s.png" % tex_name)
	if not env_proj.is_empty():
		candidates.append(env_proj.path_join("assets/textures/blocks/%s.png" % item_id))
	candidates.append("res://../assets/textures/blocks/%s.png" % item_id)
	candidates.append("assets/textures/blocks/%s.png" % item_id)
	for path in candidates:
		if FileAccess.file_exists(path):
			var img := Image.load_from_file(path)
			if img != null:
				var tex := ImageTexture.create_from_image(img)
				_texture_cache[cache_key] = tex
				return tex
	_texture_cache[cache_key] = null
	return null
