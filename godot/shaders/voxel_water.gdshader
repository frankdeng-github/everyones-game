shader_type spatial;
// Stylized translucent water surface with seamless waterline heave, multi-octave
// animated wave normals, true depth-fade shallow/deep tint + scalloped shore foam,
// animated shallow caustics, and Fresnel sky reflection.
render_mode blend_mix, depth_draw_never, cull_disabled, diffuse_burley, specular_schlick_ggx;

uniform sampler2DArray block_textures : source_color, filter_nearest, repeat_enable;
uniform sampler2D depth_texture : hint_depth_texture, filter_linear_mipmap;
uniform float daylight_factor : hint_range(0.05, 1.0) = 1.0;
uniform float min_alpha : hint_range(0.0, 1.0) = 0.54;
uniform float max_alpha : hint_range(0.0, 1.0) = 0.90;
uniform float wave_amplitude : hint_range(0.0, 0.3) = 0.055;
uniform float wave_speed : hint_range(0.0, 5.0) = 1.15;
uniform float caustics_strength : hint_range(0.0, 1.5) = 0.48;
uniform float foam_depth_fade : hint_range(0.05, 3.0) = 0.85;
uniform float fresnel_strength : hint_range(0.0, 1.5) = 0.52;
uniform vec3 tint_shallow : source_color = vec3(0.298, 0.749, 0.659);
uniform vec3 tint_deep : source_color = vec3(0.110, 0.369, 0.541);
uniform vec3 sky_reflect_color : source_color = vec3(0.72, 0.86, 0.98);
uniform float water_roughness : hint_range(0.02, 1.0) = 0.10;
uniform float rain_strength : hint_range(0.0, 1.0) = 0.0;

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
	vec2 p2 = p * 1.48 + vec2(-t * 0.24, t * 0.31);
	float n1 = noise2d(p1);
	float n2 = noise2d(p2);
	float ridge = 1.0 - abs(n1 - n2) * 2.25;
	return pow(clamp(ridge, 0.0, 1.0), 2.6);
}

float wave_height(vec2 xz, float t) {
	float w1 = sin(xz.x * 1.45 + xz.y * 0.65 + t * 2.05) * 0.48;
	float w2 = cos(xz.y * 1.65 - xz.x * 0.80 + t * 1.65) * 0.34;
	float w3 = sin((xz.x - xz.y) * 2.6 - t * 2.45) * 0.18;
	return w1 + w2 + w3;
}

void vertex() {
	v_meta = UV2;
	v_is_top = step(0.5, NORMAL.y);
	if (v_is_top > 0.5 && wave_amplitude > 0.0005) {
		// Use a spatially uniform gentle tide heave + waterline recess in vertex space so
		// greedy-meshed water quads across chunk boundaries never tear at T-junctions.
		// High-frequency waves & ripples are evaluated per-pixel in fragment().
		float t = TIME * wave_speed;
		float heave = sin(t * 1.45) * min(wave_amplitude * 0.35, 0.025);
		float recess = min(wave_amplitude * 0.95, 0.065);
		VERTEX.y += heave - recess;
	}
	v_world_pos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
}

void fragment() {
	float t = TIME * max(wave_speed, 0.05);
	vec2 scroll_uv = fract(UV + vec2(t * 0.035, t * 0.022));
	vec4 tex = texture(block_textures, vec3(scroll_uv, round(v_meta.x)));
	if (tex.a < 0.02) {
		discard;
	}

	float ao = COLOR.r;
	float sky_l = COLOR.g * mix(0.55, 1.0, daylight_factor);
	float blk_l = COLOR.b;
	vec3 sky_rgb = vec3(pow(sky_l, 1.15));
	vec3 blk_rgb = vec3(1.0, 0.86, 0.64) * pow(blk_l, 1.15);
	vec3 light_rgb = max(vec3(0.14, 0.18, 0.26), max(sky_rgb, blk_rgb));

	// Reconstruct both ray-space and vertical world-space water depth against opaque seabed.
	float raw_depth = texture(depth_texture, SCREEN_UV).r;
	vec3 ndc = vec3(SCREEN_UV * 2.0 - 1.0, raw_depth);
	vec4 view_scene = INV_PROJECTION_MATRIX * vec4(ndc, 1.0);
	view_scene.xyz /= max(view_scene.w, 0.00001);
	float ray_depth = max(0.0, VERTEX.z - view_scene.z);
	vec3 world_scene = (INV_VIEW_MATRIX * vec4(view_scene.xyz, 1.0)).xyz;
	float vert_depth = max(0.0, v_world_pos.y - world_scene.y);
	// Combine vertical depth (view-angle invariant) with ray contact distance against shore walls.
	float shore_depth = min(ray_depth, max(vert_depth * 1.10, ray_depth * 0.35));
	float color_depth = mix(vert_depth, ray_depth, 0.22);

	// Rich shallow turquoise -> deep cerulean gradient with subtle 16x16 voxel water grain.
	float depth_t = clamp((color_depth - 0.18) / 2.85, 0.0, 1.0);
	vec3 water_tint = mix(tint_shallow, tint_deep, smoothstep(0.0, 1.0, depth_t));
	float tex_luma = clamp(dot(tex.rgb, vec3(0.299, 0.587, 0.114)) * 1.35, 0.78, 1.15);
	vec3 base_col = mix(water_tint * tex_luma, tex.rgb * 0.92, 0.18) * light_rgb * ao;

	// Animated shallow-water caustics shimmer over sandy/rocky shallows.
	if (caustics_strength > 0.005 && v_is_top > 0.5) {
		float caust = caustics_pattern(v_world_pos.xz, t);
		float shallow_mask = exp(-color_depth * 0.42) * smoothstep(0.08, 0.45, color_depth);
		base_col += vec3(0.84, 0.98, 1.0) * caust * caustics_strength * shallow_mask * max(daylight_factor, 0.16);
	}

	// Per-pixel multi-octave wave normal perturbation for realistic specular glints & Fresnel.
	vec3 surf_normal = NORMAL;
	float w_crest = 0.0;
	if (v_is_top > 0.5 && wave_amplitude > 0.001) {
		float eps = 0.14;
		float h0 = wave_height(v_world_pos.xz, t);
		float hx = wave_height(v_world_pos.xz + vec2(eps, 0.0), t);
		float hz = wave_height(v_world_pos.xz + vec2(0.0, eps), t);
		float slope_scale = clamp(wave_amplitude * 3.8, 0.05, 0.36);
		vec3 wn = normalize(vec3(-(hx - h0) / eps * slope_scale, 1.0, -(hz - h0) / eps * slope_scale));
		surf_normal = normalize((VIEW_MATRIX * vec4(wn, 0.0)).xyz);
		NORMAL = surf_normal;
		w_crest = smoothstep(0.55, 0.95, h0);
	}

	// Fresnel sky reflection (kept clear of heavy whiteout so shallow turquoise still reads).
	float ndv = clamp(abs(dot(surf_normal, VIEW)), 0.0, 1.0);
	float fresnel = pow(1.0 - ndv, 3.8) * fresnel_strength;
	vec3 reflect_col = mix(sky_reflect_color, vec3(0.55, 0.78, 0.96), 0.28) * max(daylight_factor, 0.22);
	vec3 shaded_water = mix(base_col, reflect_col, clamp(fresnel * 0.58, 0.0, 0.64));
	// Subtle sunlit wave crest glint.
	shaded_water += vec3(0.88, 0.96, 1.0) * w_crest * wave_amplitude * 1.15 * max(daylight_factor, 0.15);

	// Stylized scalloped shore foam band applied AFTER Fresnel so froth stays crisp & matte.
	float foam_mask = 0.0;
	if (foam_depth_fade > 0.05 && v_is_top > 0.5) {
		float edge = 1.0 - clamp(shore_depth / foam_depth_fade, 0.0, 1.0);
		float fn = noise2d(floor(v_world_pos.xz * 7.0) * 0.44 + vec2(t * 0.42, -t * 0.32));
		// Organic pixel-scalloped foam collar hugging shore walls and rock islets.
		float collar = smoothstep(0.42, 0.76, edge + (fn - 0.5) * 0.42) * smoothstep(0.12, 0.48, edge);
		// Delicate broken lapping foam ripples across shallow 1-block banks (visible on both near & far shores).
		float shallow_shelf = 1.0 - clamp(vert_depth / max(foam_depth_fade * 1.28, 0.25), 0.0, 1.0);
		float lap_wave = sin(color_depth * 8.5 - t * 2.6 + fn * 3.0) * 0.5 + 0.5;
		float lap_band = smoothstep(0.68, 0.90, lap_wave * (0.65 + fn * 0.55)) * smoothstep(0.05, 0.35, shallow_shelf);
		foam_mask = clamp(max(collar * 0.88, lap_band * 0.58), 0.0, 1.0);
		vec3 foam_col = vec3(0.95, 0.98, 0.99) * max(light_rgb, vec3(0.34));
		shaded_water = mix(shaded_water, foam_col, foam_mask * 0.82);
	}

	// Concentric raindrop impact rings across open water surfaces during rainfall.
	if (rain_strength > 0.02 && v_is_top > 0.5) {
		float sky_open = smoothstep(0.55, 0.90, COLOR.g);
		vec2 wcell = floor(v_world_pos.xz * 1.45);
		vec2 wuv = fract(v_world_pos.xz * 1.45) - 0.5;
		float wseed = hash21(wcell + vec2(3.7, 9.1));
		float wphase = fract(TIME * 1.55 + wseed * 6.283);
		float wring = 1.0 - smoothstep(0.0, 0.055, abs(length(wuv) - wphase * 0.45));
		float r_amt = wring * (1.0 - wphase) * rain_strength * sky_open;
		shaded_water += vec3(0.68, 0.82, 0.92) * r_amt * 0.45 * max(daylight_factor, 0.25);
	}

	ALBEDO = shaded_water;

	float depth_alpha = mix(min_alpha, max_alpha, clamp(color_depth * 0.32 + fresnel * 0.28 + foam_mask * 0.55, 0.0, 1.0));
	ALPHA = clamp(depth_alpha, min_alpha, 0.96);
	ROUGHNESS = mix(water_roughness, 0.78, foam_mask);
	SPECULAR = mix(0.84, 0.25, foam_mask);
}
