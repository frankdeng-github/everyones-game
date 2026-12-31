shader_type sky;
// Stylized Minecraft-inspired voxel sky with crisp square Sun, 8-phase Moon,
// twinkling pixelated Starfield, smooth clear/rain/thunder sky grading, and lightning flashes.

uniform vec3 sky_top_color : source_color = vec3(0.24, 0.54, 0.86);
uniform vec3 sky_horizon_color : source_color = vec3(0.75, 0.85, 0.94);
uniform vec3 ground_horizon_color : source_color = vec3(0.58, 0.66, 0.74);
uniform vec3 ground_bottom_color : source_color = vec3(0.28, 0.25, 0.20);
uniform vec3 sun_dir = vec3(0.4, 0.75, 0.52);
uniform float daylight_factor : hint_range(0.05, 1.0) = 1.0;
uniform float rain_strength : hint_range(0.0, 1.0) = 0.0;
uniform float thunder_strength : hint_range(0.0, 1.0) = 0.0;
uniform float lightning_flash : hint_range(0.0, 1.0) = 0.0;
uniform float stars_enabled : hint_range(0.0, 1.0) = 1.0;
uniform float star_density : hint_range(0.0, 1.5) = 0.78;
uniform float moon_phases_enabled : hint_range(0.0, 1.0) = 1.0;
uniform int moon_phase = 0;

float hash21(vec2 p) {
	p = fract(p * vec2(234.34, 435.345));
	p += dot(p, p + 34.23);
	return fract(p.x * p.y);
}

vec2 project_disc(vec3 dir, vec3 center_dir, float half_size) {
	vec3 up_ref = abs(center_dir.y) > 0.95 ? vec3(1.0, 0.0, 0.0) : vec3(0.0, 1.0, 0.0);
	vec3 right = normalize(cross(up_ref, center_dir));
	vec3 up = normalize(cross(center_dir, right));
	float forward = dot(dir, center_dir);
	if (forward <= 0.1) {
		return vec2(99.0);
	}
	vec3 rel = dir / forward - center_dir;
	return vec2(dot(rel, right), dot(rel, up)) / half_size;
}

float moon_phase_mask(vec2 uv, int phase) {
	// uv in [-1, 1]^2; phase 0..7 matches Minecraft 8-day lunar cycle.
	int p = phase & 7;
	if (p == 0) {
		return 1.0; // Full moon
	}
	if (p == 4) {
		return 0.10; // New moon (subtle earthshine)
	}
	if (p == 1) {
		return uv.x < 0.45 ? 1.0 : 0.14; // Waning gibbous
	}
	if (p == 2) {
		return uv.x < 0.0 ? 1.0 : 0.14; // Last quarter
	}
	if (p == 3) {
		return uv.x < -0.45 ? 1.0 : 0.14; // Waning crescent
	}
	if (p == 5) {
		return uv.x > 0.45 ? 1.0 : 0.14; // Waxing crescent
	}
	if (p == 6) {
		return uv.x > 0.0 ? 1.0 : 0.14; // First quarter
	}
	return uv.x > -0.45 ? 1.0 : 0.14; // Waxing gibbous (7)
}

void sky() {
	vec3 d = normalize(EYEDIR);
	float y = d.y;

	// Base dome gradient (sky above horizon, soft ground reflection below).
	vec3 sky_col;
	if (y >= 0.0) {
		float curve = pow(clamp(y, 0.0, 1.0), 0.48);
		sky_col = mix(sky_horizon_color, sky_top_color, curve);
	} else {
		float gcurve = pow(clamp(-y, 0.0, 1.0), 0.52);
		sky_col = mix(ground_horizon_color, ground_bottom_color, gcurve);
	}

	vec3 sdir = normalize(sun_dir);
	vec3 mdir = -sdir;
	float weather_clear = clamp(1.0 - rain_strength * 0.88 - thunder_strength * 0.12, 0.0, 1.0);
	float night_vis = clamp((0.62 - daylight_factor) / 0.44, 0.0, 1.0);

	// 1. Pixelated twinkling Starfield at night (automatically veiled by rain/thunder clouds).
	if (y > 0.01 && stars_enabled > 0.5 && star_density > 0.01 && night_vis > 0.01 && weather_clear > 0.05) {
		// Hemisphere stereographic-like projection avoids polar pinch and keeps stars crisp & square.
		vec2 sky_uv = d.xz / (d.y + 0.35);
		vec2 grid_hi = floor(sky_uv * 92.0);
		vec2 cell_hi = fract(sky_uv * 92.0);
		float h_hi = hash21(grid_hi);
		float thresh_hi = clamp(0.991 - star_density * 0.011, 0.968, 0.998);
		float star = 0.0;
		if (h_hi > thresh_hi) {
			vec2 offset = vec2(hash21(grid_hi + 13.7), hash21(grid_hi + 41.3)) * 0.5 + 0.25;
			vec2 diff = abs(cell_hi - offset);
			float sq = step(max(diff.x, diff.y), 0.22);
			float twinkle = 0.68 + 0.32 * sin(TIME * (1.8 + fract(h_hi * 71.0) * 2.6) + h_hi * 62.8);
			float bright = mix(0.55, 1.15, fract(h_hi * 31.7));
			star = max(star, sq * twinkle * bright);
		}
		// Second coarser layer for bright landmark stars (subtle warm/cool tint).
		vec2 grid_lo = floor(sky_uv * 44.0 + vec2(17.1, 9.4));
		vec2 cell_lo = fract(sky_uv * 44.0 + vec2(17.1, 9.4));
		float h_lo = hash21(grid_lo);
		float thresh_lo = clamp(0.994 - star_density * 0.005, 0.980, 0.998);
		vec3 star_tint = vec3(0.94, 0.97, 1.0);
		if (h_lo > thresh_lo) {
			vec2 offset2 = vec2(hash21(grid_lo + 5.3), hash21(grid_lo + 29.1)) * 0.4 + 0.3;
			vec2 diff2 = abs(cell_lo - offset2);
			float sq2 = step(max(diff2.x, diff2.y), 0.17);
			float twinkle2 = 0.78 + 0.22 * sin(TIME * 1.4 + h_lo * 50.0);
			star = max(star, sq2 * twinkle2 * 1.35);
			star_tint = mix(vec3(1.0, 0.92, 0.78), vec3(0.82, 0.92, 1.0), fract(h_lo * 19.3));
		}
		float horizon_fade = smoothstep(0.02, 0.20, y);
		sky_col += star_tint * star * night_vis * weather_clear * horizon_fade * 1.15;
	}

	// 2. Square Minecraft-style Sun + warm sunlit halo.
	if (sdir.y > -0.18 && y > -0.08) {
		float sun_dot = max(dot(d, sdir), 0.0);
		float halo = pow(sun_dot, 18.0) * 0.42 + pow(sun_dot, 120.0) * 0.65;
		vec3 sun_halo_col = mix(vec3(1.0, 0.56, 0.26), vec3(1.0, 0.95, 0.80), clamp((sdir.y + 0.05) * 2.5, 0.0, 1.0));
		sky_col += sun_halo_col * halo * weather_clear * smoothstep(-0.08, 0.06, y);

		vec2 suv = project_disc(d, sdir, 0.072);
		float smax = max(abs(suv.x), abs(suv.y));
		if (smax < 1.0) {
			float core = smoothstep(1.0, 0.82, smax);
			vec3 sun_core = mix(vec3(1.0, 0.82, 0.46), vec3(1.0, 0.98, 0.88), core) * 2.2;
			sky_col = mix(sky_col, sun_core, core * weather_clear * smoothstep(-0.05, 0.03, y));
		}
	}

	// 3. Square Minecraft-style Moon with 8 lunar phases.
	if (mdir.y > -0.12 && y > -0.04 && weather_clear > 0.08) {
		float moon_dot = max(dot(d, mdir), 0.0);
		sky_col += vec3(0.55, 0.68, 0.95) * pow(moon_dot, 40.0) * 0.24 * night_vis * weather_clear;

		vec2 muv = project_disc(d, mdir, 0.058);
		float mmax = max(abs(muv.x), abs(muv.y));
		if (mmax < 1.0) {
			// Pixelate moon face onto an 8x8 voxel grid for crisp crater & phase texture.
			vec2 mpix = floor((muv * 0.5 + 0.5) * 8.0);
			float crater = 0.88 + hash21(mpix + vec2(3.0, 7.0)) * 0.16;
			float phase_lit = moon_phases_enabled > 0.5 ? moon_phase_mask(muv, moon_phase) : 1.0;
			vec3 moon_col = vec3(0.88, 0.93, 1.0) * crater * phase_lit * 1.45;
			float edge = smoothstep(1.0, 0.88, mmax);
			float moon_alpha = edge * max(night_vis, 0.18) * weather_clear * smoothstep(-0.03, 0.04, y);
			sky_col = mix(sky_col, moon_col, moon_alpha);
		}
	}

	// 4. Thunderstorm lightning sky flash.
	if (lightning_flash > 0.005 && y > -0.05) {
		float upper = smoothstep(-0.05, 0.45, y);
		sky_col += vec3(0.74, 0.84, 1.0) * lightning_flash * (0.45 + 0.65 * upper);
	}

	COLOR = sky_col;
}
