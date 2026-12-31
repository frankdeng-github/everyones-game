shader_type spatial;
// GPU-instanced pixel-art voxel grass tufts & wildflowers with root-pinned vertex
// wind sway, proper sRGB-to-linear instance color conversion, and warm backlight SSS.
render_mode cull_disabled, diffuse_burley, specular_schlick_ggx;

uniform float daylight_factor : hint_range(0.05, 1.0) = 1.0;
uniform float wind_strength : hint_range(0.0, 0.35) = 0.055;
uniform float sss_strength : hint_range(0.0, 1.5) = 0.45;
uniform bool is_flower = false;

varying vec3 v_color;
varying float v_tip;

void vertex() {
	v_color = max(COLOR.rgb, vec3(0.01));
	// UV.y == 1.0 at ground root (pinned), 0.0 at blade tip (sways freely).
	v_tip = clamp(1.0 - UV.y, 0.0, 1.0);
	vec3 wpos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	if (wind_strength > 0.0005) {
		float phase = TIME * 2.35 + wpos.x * 0.72 + wpos.z * 0.58;
		float gust = 0.65 + 0.35 * sin(TIME * 0.7 + (wpos.x - wpos.z) * 0.15);
		float bend = v_tip * v_tip * wind_strength * 2.0 * gust;
		VERTEX.x += sin(phase) * bend;
		VERTEX.z += cos(phase * 0.85) * bend * 0.75;
	}
}

void fragment() {
	// Crisp 10x10 pixel-art grid silhouette matching 16x16 voxel block art.
	ivec2 px = ivec2(floor(clamp(UV, vec2(0.0), vec2(0.999)) * 10.0));
	int gx = px.x;
	int gy = 9 - px.y; // 0 = ground root, 9 = top tip

	bool visible_px = false;
	bool blossom_px = false;
	if (is_flower) {
		// Pixel stem + clustered 3x3 blossom head
		bool stem = (gx == 4 || gx == 5) && gy <= 6;
		bool leaf = ((gx == 3 && gy == 2) || (gx == 6 && gy == 3));
		bool petal = (gx >= 3 && gx <= 6 && gy >= 6 && gy <= 8) || ((gx == 4 || gx == 5) && gy == 9);
		visible_px = stem || leaf || petal;
		blossom_px = petal;
	} else {
		// Three uneven voxel grass blades fanning gently outward
		bool b_left = (gx == 1 && gy >= 2 && gy <= 6) || (gx == 2 && gy <= 5);
		bool b_mid = (gx == 4 && gy <= 8) || (gx == 5 && gy <= 7);
		bool b_right = (gx == 7 && gy <= 5) || (gx == 8 && gy >= 2 && gy <= 6);
		bool b_base = (gx >= 2 && gx <= 7 && gy <= 1);
		visible_px = b_left || b_mid || b_right || b_base;
	}
	if (!visible_px) {
		discard;
	}

	// Match terrain sky-occlusion curve so tufts stay readable under night OmniLights (torches/beacons).
	float light = mix(0.42, 1.0, daylight_factor);
	float root_ao = mix(0.76, 1.04, float(gy) / 9.0);
	vec3 base_col = v_color;
	if (is_flower && !blossom_px) {
		base_col = vec3(0.28, 0.54, 0.20);
	}
	ALBEDO = base_col * light * root_ao;
	ROUGHNESS = 0.90;
	SPECULAR = 0.18;
	if (sss_strength > 0.001) {
		BACKLIGHT = base_col * vec3(0.85, 1.0, 0.50) * sss_strength * 0.45 * light * v_tip;
	}
}
