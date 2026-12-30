shader_type spatial;
// depth_prepass_alpha: writing ALPHA puts the material in Godot's transparent pipeline,
// where depth_draw_opaque writes no depth and chunks stop occluding each other.
// The prepass writes depth for opaque pixels; water (alpha < 1) stays translucent.
render_mode blend_mix, depth_prepass_alpha, cull_back, diffuse_burley, specular_schlick_ggx;

uniform sampler2DArray block_textures : source_color, filter_nearest, repeat_enable;

varying vec2 v_meta;

void vertex() {
	v_meta = UV2;
}

void fragment() {
	vec4 tex = texture(block_textures, vec3(fract(UV), round(v_meta.x)));
	if (tex.a < 0.05) {
		discard;
	}
	ALBEDO = tex.rgb * COLOR.rgb;
	ALPHA = tex.a;
	if (v_meta.y > 0.5) {
		EMISSION = tex.rgb * 0.45;
	}
}
