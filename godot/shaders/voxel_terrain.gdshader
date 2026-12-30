shader_type spatial;
render_mode blend_mix, depth_draw_opaque, cull_back, diffuse_burley, specular_schlick_ggx;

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
