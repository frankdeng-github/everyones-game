shader_type spatial;
// Translucent liquid surface (water). Drawn in the transparent pass after all opaque
// terrain, so the seabed, underwater faces and submerged bodies are tinted consistently.
// cull_disabled keeps the surface visible from below while swimming underwater.
render_mode blend_mix, depth_draw_never, cull_disabled, diffuse_burley, specular_schlick_ggx;

uniform sampler2DArray block_textures : source_color, filter_nearest, repeat_enable;
uniform float min_alpha : hint_range(0.0, 1.0) = 0.55;
uniform float max_alpha : hint_range(0.0, 1.0) = 0.82;

varying vec2 v_meta;

void vertex() {
	v_meta = UV2;
}

void fragment() {
	vec4 tex = texture(block_textures, vec3(fract(UV), round(v_meta.x)));
	if (tex.a < 0.02) {
		discard;
	}
	ALBEDO = tex.rgb * COLOR.rgb;
	ALPHA = clamp(tex.a, min_alpha, max_alpha);
	ROUGHNESS = 0.18;
	SPECULAR = 0.6;
}
