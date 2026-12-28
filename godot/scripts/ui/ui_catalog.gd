class_name UiCatalog
extends RefCounted

## Friendly Simplified Chinese display names and texture lookup for blocks/items.
## Keeps internal snake_case IDs out of player-facing UI.

const ITEM_NAMES: Dictionary = {
	"grass": "草方块",
	"dirt": "泥土",
	"stone": "圆石",
	"wood": "雪松原木",
	"leaves": "树叶",
	"planks": "雪松木板",
	"sand": "细沙",
	"water": "清水",
	"brick": "红陶砖块",
	"glass": "透亮玻璃",
	"coal_ore": "煤矿石",
	"iron_ore": "铁矿石",
	"camp_beacon": "营地灯塔",
	"air": "空气",
}

const RECIPE_TITLES: Dictionary = {
	"craft_planks": "雪松木板",
	"craft_camp_beacon": "营地灯塔",
	"craft_stone": "圆石",
}

static var _texture_cache: Dictionary = {}

static func display_name(item_id: String) -> String:
	if ITEM_NAMES.has(item_id):
		return ITEM_NAMES[item_id]
	return item_id

static func recipe_title(recipe_id: String, output_item: String) -> String:
	if RECIPE_TITLES.has(recipe_id):
		return RECIPE_TITLES[recipe_id]
	return display_name(output_item)

static func get_item_texture(item_id: String) -> Texture2D:
	if _texture_cache.has(item_id):
		return _texture_cache[item_id]
	var candidates := [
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
