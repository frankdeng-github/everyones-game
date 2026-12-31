shader_type spatial;
// Stylized Voxel PBR opaque/cutout terrain surface.
// Preserves crisp 16x16 nearest-neighbor pixel edges while adding per-material
// roughness/metallic/specular LUT, analytical tangent-free pixel micro-normals,
// world-space micro-noise variation, and foliage wind sway + backlight SSS.
render_mode cull_back, diffuse_burley, specular_schlick_ggx;

uniform sampler2DArray block_textures : source_color, filter_nearest, repeat_enable;
uniform sampler2DArray block_normals : filter_nearest, repeat_enable;
uniform sampler2D material_lut : filter_nearest, repeat_disable;
uniform int material_lut_size = 1;
uniform float daylight_factor : hint_range(0.05, 1.0) = 1.0;
uniform float pbr_enabled : hint_range(0.0, 1.0) = 1.0;
uniform float micro_normal_strength : hint_range(0.0, 2.0) = 0.32;
uniform float world_noise_strength : hint_range(0.0, 0.35) = 0.075;
uniform float foliage_wind_strength : hint_range(0.0, 0.35) = 0.045;
uniform float foliage_sss_strength : hint_range(0.0, 1.5) = 0.42;

varying vec2 v_meta;
varying vec3 v_world_pos;
varying vec3 v_world_normal;
varying flat vec4 v_mat0;
varying flat vec4 v_mat1;

float hash21(vec2 p) {
	p = fract(p * vec2(123.34, 456.21));
	p += dot(p, p + 45.32);
	return fract(p.x * p.y);
}

float hash31(vec3 p) {
	p = fract(p * 0.1031);
	p += dot(p, p.yzx + 33.33);
	return fract((p.x + p.y) * p.z);
}

float value_noise_2d(vec2 p) {
	vec2 i = floor(p);
	vec2 f = fract(p);
	f = f * f * (3.0 - 2.0 * f);
	float a = hash21(i);
	float b = hash21(i + vec2(1.0, 0.0));
	float c = hash21(i + vec2(0.0, 1.0));
	float d = hash21(i + vec2(1.0, 1.0));
	return mix(mix(a, b, f.x), mix(c, d, f.x), f.y);
}

void vertex() {
	v_meta = UV2;
	vec3 wpos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	float lut_u = (round(UV2.x) + 0.5) / float(max(material_lut_size, 1));
	v_mat0 = texture(material_lut, vec2(lut_u, 0.25));
	v_mat1 = texture(material_lut, vec2(lut_u, 0.75));
	if (v_mat1.r > 0.5 && foliage_wind_strength > 0.0005) {
		float phase = TIME * 1.9 + wpos.x * 0.65 + wpos.z * 0.55 + wpos.y * 0.35;
		float gust = 0.65 + 0.35 * sin(TIME * 0.55 + (wpos.x + wpos.z) * 0.12);
		VERTEX.x += sin(phase) * foliage_wind_strength * gust;
		VERTEX.z += cos(phase * 0.85) * foliage_wind_strength * 0.8 * gust;
		VERTEX.y += sin(phase * 1.35) * foliage_wind_strength * 0.25;
	}
	v_world_pos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	v_world_normal = normalize((MODEL_MATRIX * vec4(NORMAL, 0.0)).xyz);
}

void fragment() {
	float layer = round(v_meta.x);
	vec2 uv_tile = fract(UV);
	vec4 tex = texture(block_textures, vec3(uv_tile, layer));
	vec4 mat0 = v_mat0;
	vec4 mat1 = v_mat1;

	float ao = COLOR.r;
	// Separate voxel sky occlusion (COLOR.g) from global day/night dimming so outdoor
	// surfaces stay readable in cool moonlight (not double-darkened to pitch-black),
	// while unlit caves (COLOR.g == 0) remain properly dark.
	float sky_occ = COLOR.g;
	float sky_l = sky_occ * mix(0.42, 1.0, daylight_factor);
	float blk_l = COLOR.b;
	vec3 sky_rgb = vec3(pow(sky_l, 1.15));
	vec3 blk_rgb = vec3(1.0, 0.86, 0.62) * pow(blk_l, 1.12);
	vec3 light_rgb = max(vec3(0.085, 0.095, 0.135), max(sky_rgb, blk_rgb));

	vec3 base_rgb = tex.rgb;
	float noise_scale = mat0.a * 3.0;
	if (world_noise_strength > 0.001 && noise_scale > 0.01) {
		// Lightweight macro 2D meadow wave + quantized block hash (5 hashes vs 16 for 2x 3D noise).
		vec2 xz_p = v_world_pos.xz + vec2(v_world_pos.y * 0.37, -v_world_pos.y * 0.29);
		float n_macro = value_noise_2d(xz_p * 0.22);
		float n_block = hash31(floor(v_world_pos + 0.001));
		float delta_n = ((n_macro * 0.70 + n_block * 0.30) - 0.5) * 2.0;
		float vary = 1.0 + delta_n * world_noise_strength * noise_scale;
		base_rgb *= clamp(vary, 0.82, 1.18);
	}

	ALBEDO = base_rgb * light_rgb * ao;
	ALPHA = tex.a;
	ALPHA_SCISSOR_THRESHOLD = 0.5;

	// Per-material stylized PBR response.
	ROUGHNESS = mix(0.88, clamp(mat0.r, 0.08, 1.0), pbr_enabled);
	METALLIC = clamp(mat0.g, 0.0, 1.0) * pbr_enabled;
	SPECULAR = mix(0.28, clamp(mat0.b, 0.0, 1.0), pbr_enabled);

	// Analytical orthonormal tangent basis for axis-aligned voxel faces (no vertex TANGENT required).
	if (pbr_enabled > 0.01 && micro_normal_strength > 0.005) {
		vec3 wn = normalize(v_world_normal);
		vec3 wt;
		vec3 wb;
		if (abs(wn.y) > 0.5) {
			wt = vec3(1.0, 0.0, 0.0);
			wb = vec3(0.0, 0.0, wn.y > 0.0 ? 1.0 : -1.0);
		} else if (abs(wn.x) > 0.5) {
			wt = vec3(0.0, 0.0, wn.x > 0.0 ? -1.0 : 1.0);
			wb = vec3(0.0, -1.0, 0.0);
		} else {
			wt = vec3(wn.z > 0.0 ? 1.0 : -1.0, 0.0, 0.0);
			wb = vec3(0.0, -1.0, 0.0);
		}
		vec3 nm = texture(block_normals, vec3(uv_tile, layer)).rgb * 2.0 - 1.0;
		vec3 perturbed_world = normalize(wn + (wt * nm.x + wb * nm.y) * micro_normal_strength * pbr_enabled);
		NORMAL = normalize((VIEW_MATRIX * vec4(perturbed_world, 0.0)).xyz);
	}

	// Foliage subsurface translucency (warm sunlit glow through leaves).
	if (mat1.g > 0.5 && foliage_sss_strength > 0.001) {
		BACKLIGHT = base_rgb * vec3(0.82, 1.0, 0.52) * foliage_sss_strength * max(sky_l, 0.12);
	}

	// Voxel block light (torches, beacons) casts warm bounce radiance at night and in caves
	// without triggering bloom, while emissive source blocks cross bloom_threshold for halos.
	vec3 emission_accum = vec3(0.0);
	if (blk_l > 0.01) {
		float shade_boost = clamp(1.0 - sky_occ * daylight_factor * 0.82, 0.15, 1.0);
		emission_accum += base_rgb * vec3(1.0, 0.74, 0.40) * pow(blk_l, 1.6) * ao * 0.85 * shade_boost;
	}
	if (v_meta.y > 0.5) {
		float emit_level = clamp(v_meta.y / 15.0, 0.0, 1.0);
		float emit_scale = mix(1.90, 3.60, emit_level);
		emission_accum = max(emission_accum, tex.rgb * vec3(1.10, 0.96, 0.80) * emit_scale);
	}
	if (dot(emission_accum, emission_accum) > 0.0001) {
		EMISSION = emission_accum;
	}
}
