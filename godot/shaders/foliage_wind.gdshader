shader_type spatial;
// GPU-instanced stylized voxel grass & wildflowers with root-pinned vertex wind sway
// and warm sunlight backlight translucency.
render_mode cull_disabled, diffuse_burley, specular_schlick_ggx;

uniform float daylight_factor : hint_range(0.05, 1.0) = 1.0;
uniform float wind_strength : hint_range(0.0, 0.35) = 0.055;
uniform float sss_strength : hint_range(0.0, 1.5) = 0.45;

varying vec3 v_color;
varying float v_tip;

void vertex() {
	v_color = COLOR.rgb;
	// UV.y == 1.0 at ground root (pinned), 0.0 at blade tip (sways freely).
	v_tip = clamp(1.0 - UV.y, 0.0, 1.0);
	vec3 wpos = (MODEL_MATRIX * vec4(VERTEX, 1.0)).xyz;
	if (wind_strength > 0.0005) {
		float phase = TIME * 2.35 + wpos.x * 0.72 + wpos.z * 0.58;
		float gust = 0.65 + 0.35 * sin(TIME * 0.7 + (wpos.x - wpos.z) * 0.15);
		float bend = v_tip * v_tip * wind_strength * 2.2 * gust;
		VERTEX.x += sin(phase) * bend;
		VERTEX.z += cos(phase * 0.85) * bend * 0.75;
	}
}

void fragment() {
	// Stylized pixel-blade cutout using vertical taper so tufts read cleanly.
	float x_centered = abs(UV.x - 0.5) * 2.0;
	float blade_width = mix(0.92, 0.18, v_tip);
	// Two-blade cluster pattern across UV.x.
	float sub_blade = abs(fract(UV.x * 2.0) - 0.5) * 2.0;
	float mask = step(sub_blade, blade_width) * step(x_centered, 0.96);
	if (mask < 0.5) {
		discard;
	}
	float light = max(0.14, pow(daylight_factor, 1.15));
	float root_ao = mix(0.62, 1.08, v_tip);
	ALBEDO = v_color * light * root_ao;
	ROUGHNESS = 0.88;
	SPECULAR = 0.22;
	if (sss_strength > 0.001) {
		BACKLIGHT = v_color * vec3(0.88, 1.0, 0.52) * sss_strength * light * v_tip;
	}
}
