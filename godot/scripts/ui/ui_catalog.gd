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
	"wood_sword": "木剑",
	"stone_sword": "石剑",
	"slime_gel": "史莱姆凝胶",
	"goblin_fang": "哥布林尖牙",
	"air": "空气",
}

const RECIPE_TITLES: Dictionary = {
	"craft_planks": "雪松木板",
	"craft_camp_beacon": "营地灯塔",
	"craft_stone": "圆石",
	"craft_wood_sword": "木剑",
	"craft_stone_sword": "石剑",
}

static var _texture_cache: Dictionary = {}
static var _items_loaded: bool = false
static var _items_by_key: Dictionary = {}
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

static func get_item_texture(item_id: String) -> Texture2D:
	if _texture_cache.has(item_id):
		return _texture_cache[item_id]
	var candidates := [
		"res://../assets/icons/items/%s.png" % item_id,
		"assets/icons/items/%s.png" % item_id,
		"res://../assets/textures/blocks/%s.png" % item_id,
		"assets/textures/blocks/%s.png" % item_id,
	]
	for path in candidates:
		if FileAccess.file_exists(path):
			var img := Image.load_from_file(path)
			if img != null:
				var tex := ImageTexture.create_from_image(img)
				_texture_cache[item_id] = tex
				return tex
	_texture_cache[item_id] = null
	return null
