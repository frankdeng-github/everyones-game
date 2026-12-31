package workbench

import (
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"strings"
)

func deepMergeMap(base, patch map[string]any) map[string]any {
	out := make(map[string]any, len(base)+len(patch))
	for k, v := range base {
		if m, ok := v.(map[string]any); ok {
			out[k] = deepMergeMap(m, nil)
		} else {
			out[k] = v
		}
	}
	for k, v := range patch {
		if pm, ok := v.(map[string]any); ok {
			if bm, bok := out[k].(map[string]any); bok {
				out[k] = deepMergeMap(bm, pm)
				continue
			}
			out[k] = deepMergeMap(pm, nil)
			continue
		}
		out[k] = v
	}
	return out
}

func defaultVisualProfileMap() map[string]any {
	return map[string]any{
		"schema_version": float64(1),
		"preset_name":    "sunlit_cedar",
		"quality_tier":   "medium",
		"lighting": map[string]any{
			"sky_mode":                 "procedural",
			"sun_energy_day":           1.40,
			"sun_energy_night":         0.28,
			"shadow_softness":          1.6,
			"ambient_sky_contribution": 0.58,
			"day_tint":                 "#FFF6E3",
			"dusk_tint":                "#FF9A5A",
			"night_tint":               "#8DB0EE",
		},
		"post_process": map[string]any{
			"tonemap_mode":           "agx",
			"exposure":               1.06,
			"white_point":            2.4,
			"contrast":               1.10,
			"saturation":             1.12,
			"brightness":             1.0,
			"color_temperature":      0.10,
			"bloom_enabled":          true,
			"bloom_intensity":        0.85,
			"bloom_threshold":        0.95,
			"ssao_radius":            0.85,
			"ssao_intensity":         1.65,
			"volumetric_fog_density": 0.0028,
			"distance_fog_density":   0.0018,
		},
		"terrain_material": map[string]any{
			"pbr_enabled":           true,
			"micro_normal_strength": 0.36,
			"world_noise_strength":  0.075,
			"foliage_wind_strength": 0.045,
			"foliage_sss_strength":  0.45,
		},
		"water": map[string]any{
			"wave_amplitude":    0.055,
			"wave_speed":        1.15,
			"caustics_strength": 0.48,
			"foam_depth_fade":   0.95,
			"fresnel_strength":  0.52,
			"tint_shallow":      "#4CBFA8",
			"tint_deep":         "#1C5E8A",
			"roughness":         0.10,
		},
		"ecology": map[string]any{
			"foliage_density":       0.55,
			"foliage_draw_distance": 28.0,
			"fireflies_night_only":  true,
			"max_decals":            float64(48),
		},
		"character_and_feel": map[string]any{
			"fresnel_rim_enabled":       true,
			"fresnel_rim_strength":      0.48,
			"fresnel_rim_color":         "#FFE5B8",
			"hit_stop_ms":               48.0,
			"screen_shake_strength":     0.14,
			"squash_stretch_strength":   0.75,
			"secondary_motion_strength": 0.65,
			"camera_damping":            14.0,
			"dof_in_dialogue_enabled":   true,
			"dof_blur_amount":           0.08,
		},
		"weather": map[string]any{
			"enabled":             true,
			"default_weather":     "clear",
			"auto_cycle_enabled":  true,
			"clear_duration_sec":  float64(600),
			"rain_duration_sec":   float64(240),
			"thunder_chance":      0.25,
			"clouds_enabled":      true,
			"cloud_height":        68.0,
			"cloud_coverage":      0.48,
			"cloud_speed":         0.55,
			"stars_enabled":       true,
			"star_density":        0.78,
			"moon_phases_enabled": true,
			"rain_intensity":      1.0,
			"wet_ground_enabled":  true,
			"wet_ground_gloss":    0.82,
			"lightning_enabled":   true,
		},
	}
}

func readJSONObjectFile(path string) (map[string]any, bool, error) {
	raw, err := os.ReadFile(path)
	if err != nil {
		if os.IsNotExist(err) {
			return nil, false, nil
		}
		return nil, false, err
	}
	var m map[string]any
	if err := json.Unmarshal(raw, &m); err != nil {
		return nil, false, err
	}
	return m, true, nil
}

func checkFloatRange(m map[string]any, field string, minV, maxV float64) error {
	val, exists := m[field]
	if !exists || val == nil {
		return nil
	}
	f, ok := val.(float64)
	if !ok || f < minV || f > maxV {
		return fmt.Errorf("%s (%v) must be within [%.2f, %.2f]", field, val, minV, maxV)
	}
	return nil
}

func validateVisualProfileMap(doc map[string]any) error {
	if qt, ok := doc["quality_tier"].(string); ok {
		switch strings.ToLower(strings.TrimSpace(qt)) {
		case "low", "medium", "high":
		default:
			return fmt.Errorf("invalid quality_tier: %q", qt)
		}
	}
	if post, ok := doc["post_process"].(map[string]any); ok {
		if err := checkFloatRange(post, "exposure", 0.2, 4.0); err != nil {
			return err
		}
		if err := checkFloatRange(post, "contrast", 0.5, 2.0); err != nil {
			return err
		}
		if err := checkFloatRange(post, "saturation", 0.0, 2.5); err != nil {
			return err
		}
		if err := checkFloatRange(post, "color_temperature", -1.0, 1.0); err != nil {
			return err
		}
		if err := checkFloatRange(post, "bloom_intensity", 0.0, 3.0); err != nil {
			return err
		}
		if err := checkFloatRange(post, "distance_fog_density", 0.0, 0.1); err != nil {
			return err
		}
	}
	if w, ok := doc["weather"].(map[string]any); ok {
		if dw, ok2 := w["default_weather"].(string); ok2 {
			switch strings.ToLower(strings.TrimSpace(dw)) {
			case "clear", "rain", "thunder":
			default:
				return fmt.Errorf("invalid weather.default_weather: %q (use clear|rain|thunder)", dw)
			}
		}
		if err := checkFloatRange(w, "clear_duration_sec", 10, 86400); err != nil {
			return err
		}
		if err := checkFloatRange(w, "rain_duration_sec", 10, 86400); err != nil {
			return err
		}
		if err := checkFloatRange(w, "thunder_chance", 0.0, 1.0); err != nil {
			return err
		}
		if err := checkFloatRange(w, "cloud_height", 24.0, 256.0); err != nil {
			return err
		}
		if err := checkFloatRange(w, "cloud_coverage", 0.0, 1.0); err != nil {
			return err
		}
		if err := checkFloatRange(w, "cloud_speed", 0.0, 5.0); err != nil {
			return err
		}
		if err := checkFloatRange(w, "star_density", 0.0, 1.5); err != nil {
			return err
		}
		if err := checkFloatRange(w, "rain_intensity", 0.0, 2.0); err != nil {
			return err
		}
		if err := checkFloatRange(w, "wet_ground_gloss", 0.0, 1.0); err != nil {
			return err
		}
	}
	return nil
}

func (s *Service) handleGetVisualProfile(w http.ResponseWriter, r *http.Request) {
	targetRoot, isRepo, ok := s.resolveRequestTargetRoot(w, r, "", false)
	if !ok {
		return
	}
	merged := defaultVisualProfileMap()
	basePath := filepath.Join(s.root, "data", "visual_profile.json")
	if baseDoc, exists, err := readJSONObjectFile(basePath); err != nil {
		writeError(w, http.StatusInternalServerError, "visual_profile_read_error", err.Error())
		return
	} else if exists {
		merged = deepMergeMap(merged, baseDoc)
	}

	targetPath := basePath
	hasProjectOverride := false
	if !isRepo {
		targetPath = filepath.Join(targetRoot, "visual_profile.json")
		if projDoc, exists, err := readJSONObjectFile(targetPath); err != nil {
			writeError(w, http.StatusInternalServerError, "visual_profile_read_error", err.Error())
			return
		} else if exists {
			merged = deepMergeMap(merged, projDoc)
			hasProjectOverride = true
		}
	}

	writeJSON(w, http.StatusOK, map[string]any{
		"ok":                   true,
		"profile":              merged,
		"path":                 targetPath,
		"is_repo_root":         isRepo,
		"has_project_override": hasProjectOverride,
	})
}

func (s *Service) handlePutVisualProfile(w http.ResponseWriter, r *http.Request) {
	var req struct {
		ProjectID string         `json:"project_id"`
		Profile   map[string]any `json:"profile"`
	}
	if err := json.NewDecoder(http.MaxBytesReader(w, r.Body, 1<<20)).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "invalid_json", err.Error())
		return
	}
	if req.Profile == nil {
		writeError(w, http.StatusBadRequest, "missing_profile", "profile object is required")
		return
	}
	targetRoot, isRepo, ok := s.resolveRequestTargetRoot(w, r, req.ProjectID, true)
	if !ok {
		return
	}
	if err := validateVisualProfileMap(req.Profile); err != nil {
		writeError(w, http.StatusBadRequest, "invalid_visual_profile", err.Error())
		return
	}

	merged := defaultVisualProfileMap()
	basePath := filepath.Join(s.root, "data", "visual_profile.json")
	if baseDoc, exists, err := readJSONObjectFile(basePath); err == nil && exists {
		merged = deepMergeMap(merged, baseDoc)
	}
	targetPath := basePath
	if !isRepo {
		targetPath = filepath.Join(targetRoot, "visual_profile.json")
		if projDoc, exists, err := readJSONObjectFile(targetPath); err == nil && exists {
			merged = deepMergeMap(merged, projDoc)
		}
	}
	merged = deepMergeMap(merged, req.Profile)
	merged["schema_version"] = float64(1)
	if err := validateVisualProfileMap(merged); err != nil {
		writeError(w, http.StatusBadRequest, "invalid_visual_profile", err.Error())
		return
	}

	if err := writeAtomicJSON(targetPath, merged); err != nil {
		writeError(w, http.StatusInternalServerError, "visual_profile_write_error", err.Error())
		return
	}

	writeJSON(w, http.StatusOK, map[string]any{
		"ok":           true,
		"path":         targetPath,
		"is_repo_root": isRepo,
		"profile":      merged,
	})
}
