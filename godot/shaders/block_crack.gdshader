shader_type spatial;
render_mode blend_mix, depth_draw_never, cull_back, unshaded;

uniform int crack_stage = 0;

float hash21(vec2 p) {
	p = fract(p * vec2(123.34, 456.21));
	p += dot(p, p + 45.32);
	return fract(p.x * p.y);
}

void fragment() {
	if (crack_stage < 0) {
		discard;
	}
	vec2 grid = floor(fract(UV) * 16.0);
	vec2 centered = (grid + 0.5) / 16.0 - vec2(0.5);
	float dist = length(centered);
	float angle = atan(centered.y, centered.x);
	float branch = abs(sin(angle * 3.0 + floor(dist * 6.0) * 0.7));
	float jitter = hash21(grid + vec2(float(crack_stage) * 0.13, 1.7));
	float radius_limit = 0.08 + float(crack_stage + 1) * 0.068;
	float line_width = 0.14 + float(crack_stage) * 0.025;
	float crack_mask = step(dist, radius_limit) * step(branch, line_width) * step(0.18, jitter);
	float core_mask = step(dist, 0.04 + float(crack_stage) * 0.018) * step(0.35, jitter);
	float mask = max(crack_mask, core_mask);
	if (mask < 0.5) {
		discard;
	}
	ALBEDO = vec3(0.06, 0.05, 0.04);
	ALPHA = clamp(0.45 + float(crack_stage) * 0.05, 0.45, 0.90);
}
