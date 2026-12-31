shader_type spatial;
// Lightweight additive Fresnel rim highlight pass for entities/characters so silhouettes
// stay crisp in shadow and night scenes without washing out pixel-art albedo.
render_mode blend_add, depth_draw_never, cull_back, unshaded;

uniform float rim_strength : hint_range(0.0, 1.5) = 0.35;
uniform float rim_power : hint_range(1.0, 8.0) = 3.2;
uniform vec3 rim_color : source_color = vec3(1.0, 0.898, 0.722);

void fragment() {
	float ndv = clamp(dot(normalize(NORMAL), normalize(VIEW)), 0.0, 1.0);
	float fresnel = pow(1.0 - ndv, rim_power) * rim_strength;
	ALBEDO = rim_color * fresnel;
	ALPHA = clamp(fresnel, 0.0, 0.85);
}
