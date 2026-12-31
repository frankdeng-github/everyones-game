shader_type spatial;
// Opaque terrain surface. Leaves use alpha-scissor cutout so this stays in the opaque
// pipeline and writes depth normally. Translucent liquids (water) live on a separate
// surface with voxel_water.gdshader, so they are always blended after this pass.
render_mode cull_back, diffuse_burley, specular_schlick_ggx;

uniform sampler2DArray block_textures : source_color, filter_nearest, repeat_enable;
uniform float daylight_factor : hint_range(0.05, 1.0) = 1.0;

varying vec2 v_meta;

void vertex() {
	v_meta = UV2;
}

void fragment() {
	vec4 tex = texture(block_textures, vec3(fract(UV), round(v_meta.x)));
	float ao = COLOR.r;
	float sky_l = COLOR.g * daylight_factor;
	float blk_l = COLOR.b;
	vec3 sky_rgb = vec3(pow(sky_l, 1.25));
	vec3 blk_rgb = vec3(1.0, 0.88, 0.68) * pow(blk_l, 1.15);
	vec3 light_rgb = max(vec3(0.09, 0.10, 0.14), max(sky_rgb, blk_rgb));
	ALBEDO = tex.rgb * light_rgb * ao;
	ALPHA = tex.a;
	ALPHA_SCISSOR_THRESHOLD = 0.5;
	if (v_meta.y > 0.5) {
		EMISSION = tex.rgb * (0.45 + 0.35 * (v_meta.y / 15.0));
	}
}
