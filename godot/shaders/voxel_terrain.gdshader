shader_type spatial;
// Opaque terrain surface. Leaves use alpha-scissor cutout so this stays in the opaque
// pipeline and writes depth normally. Translucent liquids (water) live on a separate
// surface with voxel_water.gdshader, so they are always blended after this pass.
render_mode cull_back, diffuse_burley, specular_schlick_ggx;

uniform sampler2DArray block_textures : source_color, filter_nearest, repeat_enable;

varying vec2 v_meta;

void vertex() {
	v_meta = UV2;
}

void fragment() {
	vec4 tex = texture(block_textures, vec3(fract(UV), round(v_meta.x)));
	ALBEDO = tex.rgb * COLOR.rgb;
	ALPHA = tex.a;
	ALPHA_SCISSOR_THRESHOLD = 0.5;
	if (v_meta.y > 0.5) {
		EMISSION = tex.rgb * 0.45;
	}
}
