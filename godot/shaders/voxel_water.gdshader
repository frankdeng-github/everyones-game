shader_type spatial;
// Translucent liquid surface (water). Drawn in the transparent pass after all opaque
// terrain, so the seabed, underwater faces and submerged bodies are tinted consistently.
// cull_disabled keeps the surface visible from below while swimming underwater.
render_mode blend_mix, depth_draw_never, cull_disabled, diffuse_burley, specular_schlick_ggx;

uniform sampler2DArray block_textures : source_color, filter_nearest, repeat_enable;
uniform float daylight_factor : hint_range(0.05, 1.0) = 1.0;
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
	float ao = COLOR.r;
	float sky_l = COLOR.g * daylight_factor;
	float blk_l = COLOR.b;
	vec3 sky_rgb = vec3(pow(sky_l, 1.25));
	vec3 blk_rgb = vec3(1.0, 0.88, 0.68) * pow(blk_l, 1.15);
	vec3 light_rgb = max(vec3(0.11, 0.13, 0.19), max(sky_rgb, blk_rgb));
	ALBEDO = tex.rgb * light_rgb * ao;
	ALPHA = clamp(tex.a, min_alpha, max_alpha);
	ROUGHNESS = 0.18;
	SPECULAR = 0.6;
}
