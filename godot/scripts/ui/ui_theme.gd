class_name UiTheme
extends RefCounted

## Sunlit Cedar & Terracotta Fieldcraft theme tokens & StyleBox builders.

const BG_SURFACE := Color(0.957, 0.937, 0.902, 0.94)        # #F4EFE6
const BG_HUD_PILL := Color(0.169, 0.141, 0.114, 0.84)       # #2B241D
const BG_SLOT := Color(0.231, 0.192, 0.153, 0.92)           # #3B3127
const BG_SLOT_HOVER := Color(0.302, 0.251, 0.200, 0.95)     # #4D4033
const BG_CARD := Color(0.980, 0.969, 0.949, 0.96)           # #FAF7F2

const ACCENT_TERRACOTTA := Color(0.784, 0.353, 0.196, 1.0)  # #C85A32
const ACCENT_TERRACOTTA_HOVER := Color(0.843, 0.412, 0.247, 1.0)
const ACCENT_SAGE := Color(0.357, 0.478, 0.369, 1.0)        # #5B7A5E
const ACCENT_AMBER := Color(0.831, 0.608, 0.220, 1.0)       # #D49B38

const TEXT_LIGHT := Color(0.969, 0.953, 0.922, 1.0)         # #F7F3EB
const TEXT_DARK := Color(0.149, 0.122, 0.094, 1.0)          # #261F18
const TEXT_MUTED := Color(0.541, 0.494, 0.439, 1.0)         # #8A7E70
const BORDER_SUBTLE := Color(0.420, 0.357, 0.294, 0.75)     # #6B5B4B

static var _cjk_font: SystemFont = null

static func get_ui_font() -> SystemFont:
	if _cjk_font == null:
		_cjk_font = SystemFont.new()
		_cjk_font.font_names = PackedStringArray(["Noto Sans CJK SC", "WenQuanYi Micro Hei", "Inter", "sans-serif"])
	return _cjk_font

static func build_theme() -> Theme:
	var theme := Theme.new()
	theme.default_font = get_ui_font()
	theme.default_font_size = 14
	return theme

static func make_panel_style(bg: Color, radius: int = 8, border_color: Color = BORDER_SUBTLE, border_width: int = 1) -> StyleBoxFlat:
	var sb := StyleBoxFlat.new()
	sb.bg_color = bg
	sb.set_corner_radius_all(radius)
	sb.border_color = border_color
	sb.set_border_width_all(border_width)
	return sb

static func make_button_style(bg: Color, radius: int = 6) -> StyleBoxFlat:
	var sb := StyleBoxFlat.new()
	sb.bg_color = bg
	sb.set_corner_radius_all(radius)
	sb.content_margin_left = 12
	sb.content_margin_right = 12
	sb.content_margin_top = 6
	sb.content_margin_bottom = 6
	return sb
