class_name StudioTheme
extends RefCounted

const COLOR_SURFACE := Color("#F4EFE6")
const COLOR_DARK_CEDAR := Color("#2B241D")
const COLOR_SLOT := Color("#3B3127")
const COLOR_TERRACOTTA := Color("#C85A32")
const COLOR_SAGE := Color("#5B7A5E")
const COLOR_AMBER := Color("#D49B38")
const COLOR_TEXT_DARK := Color("#261F18")
const COLOR_TEXT_LIGHT := Color("#F7F3EB")
const COLOR_BORDER := Color("#6B5B4B")


static func make_panel_style(bg: Color, border: Color = Color("#6B5B4B"), radius: int = 8) -> StyleBoxFlat:
	var sb := StyleBoxFlat.new()
	sb.bg_color = bg
	sb.border_color = border
	sb.set_border_width_all(1)
	sb.set_corner_radius_all(radius)
	sb.content_margin_left = 10
	sb.content_margin_right = 10
	sb.content_margin_top = 8
	sb.content_margin_bottom = 8
	return sb


static func build_theme() -> Theme:
	var t := Theme.new()
	t.set_color("font_color", "Label", COLOR_TEXT_LIGHT)
	t.set_color("font_color", "Button", COLOR_TEXT_LIGHT)
	t.set_color("font_color", "LineEdit", COLOR_TEXT_LIGHT)
	t.set_color("font_color", "TextEdit", COLOR_TEXT_LIGHT)
	t.set_color("default_color", "RichTextLabel", COLOR_TEXT_LIGHT)

	var panel_sb := make_panel_style(COLOR_DARK_CEDAR, COLOR_BORDER, 8)
	t.set_stylebox("panel", "PanelContainer", panel_sb)
	t.set_stylebox("panel", "Panel", panel_sb)

	var btn_normal := make_panel_style(COLOR_SLOT, COLOR_BORDER, 6)
	var btn_hover := make_panel_style(COLOR_TERRACOTTA.darkened(0.15), COLOR_TERRACOTTA, 6)
	var btn_pressed := make_panel_style(COLOR_TERRACOTTA, COLOR_TEXT_LIGHT, 6)
	t.set_stylebox("normal", "Button", btn_normal)
	t.set_stylebox("hover", "Button", btn_hover)
	t.set_stylebox("pressed", "Button", btn_pressed)

	var input_sb := make_panel_style(COLOR_SLOT, COLOR_BORDER, 6)
	t.set_stylebox("normal", "LineEdit", input_sb)
	t.set_stylebox("normal", "TextEdit", input_sb)
	return t
