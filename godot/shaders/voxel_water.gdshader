shader_type spatial;
// Stylized translucent water surface with Gerstner-lite vertex waves, depth-fade
// shallow/deep tint + shore foam, animated caustics, and Fresnel sky reflection.
render_mode blend_mix, depth_draw_never, cull_disabled, diffuse_burley, specular_schlick_ggx;

uniform sampler2DArray block_textures : source_color, filter_nearest, repeat_enable;
uniform sampler2D depth_texture : hint_depth_texture, filter_linear_mipmap;
uniform float daylight_factor : hint_range(0.05, 1.0) = 1.0;
uniform float min_alpha : hint_range(0.0, 1.0) = 0.52;
uniform float max_alpha : hint_range(0.0, 1.0) = 0.88;
uniform float wave_amplitude : hint_range(0.0, 0.3) = 0.055;
uniform float wave_speed : hint_range(0.0, 5.0) = 1.15;
uniform float caustics_strength : hint_range(0.0, 1.5) = 0.38;
uniform float foam_depth_fade : hint_range(0.05, 3.0) = 0.65;
uniform float fresnel_strength : hint_range(0.0, 1.5) = 0.58;
uniform vec3 tint_shallow : source_color = vec3(0.298, 0.749, 0.659);
uniform vec3 tint_deep : source_color = vec3(0.110, 0.369, 0.541);
uniform vec3 sky_reflect_color : source_color = vec3(0.72, 0.86, 0.98);
uniform float water_roughness : hint_range(0.02, 1.0) = 0.12;

varying vec2 v_meta;
varying vec3 v_world_pos;
varying float v_is_top;

float hash21(vec2 p) {
	p = fract(p * vec2(123.34, 456.21));
	p += dot(p, p + 45.32);
	return fract(p.x * p.y);
}

float noise2d(vec2 p) {
	vec2 i = floor(p);
	vec2 f = fract(p);
	f = f * f * (3.0 - 2.0 * f);
	float a = hash21(i);
	float b = hash21(i + vec2(1.0, 0.0));
	float c = hash21(i + vec2(0.0, 1.0));
	float d = hash21(i + vec2(1.0, 1.0));
	return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

float caustics_pattern(vec2 p, float t) {
	vec2 p1 = p * 1.15 + vec2(t * 0.28, -t * 0.21);
	vec2 p2 = p * 1.45 + vec2(-t * 0.22, t * 0.31);
	float n1 = noise2d(p1);
	float n2 = noise2d(p2);
	float ridge = 1.0 - abs(n1 - n2) * 2.1;
	return pow(clamp(ridge, 0.0, 1.0), 3.0);
}

void vertex() {
	v_meta = UV2;
	v_is_top = step(0.5, NORMAL.y);
	vec3 wpos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	if (v_is_top > 0.5 && wave_amplitude > 0.0005) {
		float t = TIME * wave_speed;
		float w1 = sin(wpos.x * 1.35 + wpos.z * 0.65 + t * 2.1);
		float w2 = cos(wpos.z * 1.55 - wpos.x * 0.75 + t * 1.7);
		float disp = (w1 * 0.6 + w2 * 0.4) * wave_amplitude;
		// Keep top surface recessed slightly so crest stays inside the voxel waterline.
		VERTEX.y += disp - wave_amplitude * 0.45;
	}
	v_world_pos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}

void fragment() {
	float t = TIME * max(wave_speed, 0.05);
	vec2 scroll_uv = fract(UV + vec2(t * 0.04, t * 0.025));
	vec4 tex = texture(block_textures, vec3(scroll_uv, round(v_meta.x)));
	if (tex.a < 0.02) {
		discard;
	}

	float ao = COLOR.r;
	float sky_l = COLOR.g * daylight_factor;
	float blk_l = COLOR.b;
	vec3 sky_rgb = vec3(pow(sky_l, 1.2));
	vec3 blk_rgb = vec3(1.0, 0.86, 0.64) * pow(blk_l, 1.15);
	vec3 light_rgb = max(vec3(0.11, 0.14, 0.20), max(sky_rgb, blk_rgb));

	// Reconstruct linear water depth against opaque seabed.
	float raw_depth = texture(depth_texture, SCREEN_UV).r;
	vec3 ndc = vec3(SCREEN_UV * 2.0 - 1.0, raw_depth);
	vec4 view_scene = INV_PROJECTION_MATRIX * vec4(ndc, 1.0);
	view_scene.xyz /= max(view_scene.w, 0.0001);
	float water_depth = max(0.0, VERTEX.z - view_scene.z);

	float depth_t = clamp(water_depth * 0.26, 0.0, 1.0);
	vec3 water_tint = mix(tint_shallow, tint_deep, depth_t);
	vec3 base_col = mix(tex.rgb, water_tint, 0.58) * light_rgb * ao;

	// Animated shallow-water caustics shimmer.
	if (caustics_strength > 0.005 && v_is_top > 0.5) {
		float caust = caustics_pattern(v_world_pos.xz, t);
		float shallow_mask = exp(-water_depth * 0.32);
		base_col += vec3(0.85, 0.96, 1.0) * caust * caustics_strength * shallow_mask * max(sky_l, 0.12);
	}

	// Stylized shore foam band where water meets blocks.
	float foam_mask = 0.0;
	if (foam_depth_fade > 0.05 && v_is_top > 0.5) {
		float edge = 1.0 - clamp(water_depth / foam_depth_fade, 0.0, 1.0);
		float fn = noise2d(floor(v_world_pos.xz * 6.0) * 0.45 + vec2(t * 0.45, -t * 0.35));
		foam_mask = smoothstep(0.45, 0.78, edge + fn * 0.32 - 0.15) * edge;
		base_col = mix(base_col, vec3(0.95, 0.97, 0.98) * max(light_rgb, vec3(0.28)), foam_mask * 0.82);
	}

	// Subtle animated ripple normal perturbation on top surface for specular glint & Fresnel.
	vec3 surf_normal = NORMAL;
	if (v_is_top > 0.5 && wave_amplitude > 0.001) {
		float rx = sin(v_world_pos.x * 2.8 + t * 2.5) * cos(v_world_pos.z * 2.2 - t * 1.9);
		float rz = cos(v_world_pos.z * 2.6 + t * 2.1) * sin(v_world_pos.x * 2.0 + t * 1.6);
		vec3 wn = normalize(vec3(rx * 0.12, 1.0, rz * 0.12));
		surf_normal = normalize((VIEW_MATRIX * vec4(wn, 0.0)).xyz);
		NORMAL = surf_normal;
	}

	// Fresnel sky reflection.
	float ndv = clamp(abs(dot(surf_normal, VIEW)), 0.0, 1.0);
	float fresnel = pow(1.0 - ndv, 3.6) * fresnel_strength;
	vec3 reflect_col = sky_reflect_color * max(daylight_factor, 0.18);
	ALBEDO = mix(base_col, reflect_col, clamp(fresnel * 0.65, 0.0, 0.72));

	float depth_alpha = mix(min_alpha, max_alpha, clamp(water_depth * 0.35 + fresnel * 0.35 + foam_mask * 0.45, 0.0, 1.0));
	ALPHA = clamp(depth_alpha, min_alpha, 0.96);
	ROUGHNESS = mix(water_roughness, 0.72, foam_mask);
	SPECULAR = 0.78;
}
