package workbench

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"mime"
	"mime/multipart"
	"net"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"time"
)

var (
	validAudioCueIDRe    = regexp.MustCompile(`^[a-z0-9_]+$`)
	validAudioFilenameRe = regexp.MustCompile(`^[a-z0-9_]+\.(ogg|wav)$`)
)

const (
	defaultMirliEndpoint = "http://127.0.0.1:17494"
	defaultMirliModel    = "audiocpp-stable-audio-3-sfx"
	maxAudioUploadBytes  = 16 << 20 // 16 MiB
)

type audioSpecDef struct {
	ID       string  `json:"id"`
	Title    string  `json:"title,omitempty"`
	Category string  `json:"category"`
	Layer    string  `json:"layer"`
	Duration float64 `json:"duration"`
	Loop     bool    `json:"loop"`
	Prompt   string  `json:"prompt"`
}

var builtinAudioSpecs = []audioSpecDef{
	{
		ID:       "block_break",
		Title:    "方块挖掘破碎",
		Category: "sfx",
		Layer:    "hybrid",
		Duration: 0.45,
		Loop:     false,
		Prompt:   "crisp voxel stone and earth block breaking impact, clean transient, dry studio foley",
	},
	{
		ID:       "block_place",
		Title:    "方块放置落定",
		Category: "sfx",
		Layer:    "hybrid",
		Duration: 0.30,
		Loop:     false,
		Prompt:   "solid wooden and stone block thud placement, tight dry foley",
	},
	{
		ID:       "player_jump",
		Title:    "角色起跳",
		Category: "sfx",
		Layer:    "transient",
		Duration: 0.25,
		Loop:     false,
		Prompt:   "lightweight stylized game character jump whoosh with soft boot push",
	},
	{
		ID:       "player_footstep",
		Title:    "草地泥土脚步",
		Category: "sfx",
		Layer:    "hybrid",
		Duration: 0.22,
		Loop:     false,
		Prompt:   "single soft grass and dirt footstep crunch, short dry foley",
	},
	{
		ID:       "combat_hit",
		Title:    "近战攻击命中",
		Category: "sfx",
		Layer:    "hybrid",
		Duration: 0.40,
		Loop:     false,
		Prompt:   "punchy melee sword impact hit on stone golem, crisp attack, short tail",
	},
	{
		ID:       "ui_click",
		Title:    "界面木质点击",
		Category: "ui",
		Layer:    "transient",
		Duration: 0.12,
		Loop:     false,
		Prompt:   "clean tactile wooden UI button click, minimal, crisp",
	},
	{
		ID:       "interact_chime",
		Title:    "村民对话木琴音",
		Category: "ui",
		Layer:    "hybrid",
		Duration: 0.55,
		Loop:     false,
		Prompt:   "warm gentle marimba chime for interacting with a friendly village NPC",
	},
	{
		ID:       "ambient_grove",
		Title:    "阳光林地环境风声",
		Category: "ambient",
		Layer:    "ai",
		Duration: 6.0,
		Loop:     true,
		Prompt:   "peaceful sunlit forest grove breeze and distant gentle leaves rustling, seamless ambient bed",
	},
	{ID: "earth_break", Title: "草土 · 破碎", Category: "sfx", Layer: "hybrid", Duration: 0.36, Loop: false, Prompt: "soft grassy turf and damp soil crumble break, natural earth foley"},
	{ID: "earth_place", Title: "草土 · 放置", Category: "sfx", Layer: "hybrid", Duration: 0.24, Loop: false, Prompt: "compact dirt and grass sod placement thump, dry foley"},
	{ID: "earth_step", Title: "草土 · 脚步", Category: "sfx", Layer: "hybrid", Duration: 0.18, Loop: false, Prompt: "light boot step on soft meadow grass and soil"},
	{ID: "stone_break", Title: "岩石 · 破碎", Category: "sfx", Layer: "hybrid", Duration: 0.42, Loop: false, Prompt: "sharp rock fracture and mineral debris clatter, dry stone break foley"},
	{ID: "stone_place", Title: "岩石 · 放置", Category: "sfx", Layer: "hybrid", Duration: 0.26, Loop: false, Prompt: "heavy solid stone block clack placement, crisp masonry impact"},
	{ID: "stone_step", Title: "岩石 · 脚步", Category: "sfx", Layer: "transient", Duration: 0.16, Loop: false, Prompt: "crisp boot heel tap on hard stone slab"},
	{ID: "wood_break", Title: "木质 · 破碎", Category: "sfx", Layer: "hybrid", Duration: 0.38, Loop: false, Prompt: "hollow cedar timber split and dry wood crack, warm woody foley"},
	{ID: "wood_place", Title: "木质 · 放置", Category: "sfx", Layer: "transient", Duration: 0.24, Loop: false, Prompt: "warm hollow wooden plank knock placement, crisp carpentry thud"},
	{ID: "wood_step", Title: "木质 · 脚步", Category: "sfx", Layer: "transient", Duration: 0.16, Loop: false, Prompt: "hollow wooden floorboard footstep knock"},
	{ID: "sand_break", Title: "沙砾 · 破碎", Category: "sfx", Layer: "hybrid", Duration: 0.34, Loop: false, Prompt: "dry fine sand digging and granular pour, soft beach foley"},
	{ID: "sand_place", Title: "沙砾 · 放置", Category: "sfx", Layer: "hybrid", Duration: 0.22, Loop: false, Prompt: "soft dry sand block pat and grain settle"},
	{ID: "sand_step", Title: "沙砾 · 脚步", Category: "sfx", Layer: "hybrid", Duration: 0.18, Loop: false, Prompt: "soft dry beach sand footstep grain crunch"},
	{ID: "foliage_break", Title: "枝叶 · 破碎", Category: "sfx", Layer: "hybrid", Duration: 0.34, Loop: false, Prompt: "crisp leafy twig snap and foliage rustle"},
	{ID: "foliage_place", Title: "枝叶 · 放置", Category: "sfx", Layer: "hybrid", Duration: 0.24, Loop: false, Prompt: "soft leafy hedge placement rustle"},
	{ID: "foliage_step", Title: "枝叶 · 脚步", Category: "sfx", Layer: "hybrid", Duration: 0.18, Loop: false, Prompt: "light step brushing through dry leaves and brush"},
	{ID: "water_splash", Title: "水体 · 水花", Category: "sfx", Layer: "hybrid", Duration: 0.42, Loop: false, Prompt: "clear spring water splash and gentle bubbles"},
	{ID: "water_step", Title: "水体 · 涉水脚步", Category: "sfx", Layer: "hybrid", Duration: 0.24, Loop: false, Prompt: "shallow stream wading footstep splash"},
	{ID: "beacon_chime", Title: "营地信标共鸣", Category: "sfx", Layer: "transient", Duration: 0.65, Loop: false, Prompt: "warm sunlit amber camp beacon harmonic chime resonance"},
	{ID: "smelter_open", Title: "熔炉开启炉火", Category: "sfx", Layer: "hybrid", Duration: 0.42, Loop: false, Prompt: "cast iron furnace latch clink with warm hearth ember puff"},
	{ID: "sword_wood_hit", Title: "木剑挥击命中", Category: "sfx", Layer: "transient", Duration: 0.28, Loop: false, Prompt: "brisk wooden practice sword whoosh and hollow timber whack"},
	{ID: "sword_stone_hit", Title: "石剑重斩命中", Category: "sfx", Layer: "hybrid", Duration: 0.34, Loop: false, Prompt: "heavy stone blade slash and crisp flint impact strike"},
	{ID: "player_hurt", Title: "主角受击", Category: "sfx", Layer: "transient", Duration: 0.24, Loop: false, Prompt: "short punchy body hit impact thud"},
	{ID: "slime_hurt", Title: "史莱姆 · 受击", Category: "sfx", Layer: "transient", Duration: 0.30, Loop: false, Prompt: "squishy gelatinous slime bounce and bubble pop"},
	{ID: "slime_attack", Title: "史莱姆 · 攻击", Category: "sfx", Layer: "transient", Duration: 0.28, Loop: false, Prompt: "wet elastic slime spring lunge boing"},
	{ID: "goblin_hurt", Title: "哥布林 · 受击", Category: "sfx", Layer: "hybrid", Duration: 0.28, Loop: false, Prompt: "short sharp goblin flinch impact and leather rattle"},
	{ID: "goblin_attack", Title: "哥布林 · 攻击", Category: "sfx", Layer: "hybrid", Duration: 0.26, Loop: false, Prompt: "fast feral dagger swipe and sharp snap"},
	{ID: "golem_hurt", Title: "石魔 · 受击", Category: "sfx", Layer: "hybrid", Duration: 0.45, Loop: false, Prompt: "deep resonant stone golem boulder impact and rock chip"},
	{ID: "golem_attack", Title: "石魔 · 攻击", Category: "sfx", Layer: "hybrid", Duration: 0.50, Loop: false, Prompt: "massive stone golem fist ground slam rumble"},
}

func configuredMirliURL() string {
	if v := strings.TrimSpace(os.Getenv("EG_MIRLI_URL")); v != "" {
		return v
	}
	if v := strings.TrimSpace(os.Getenv("MIRLI_URL")); v != "" {
		return v
	}
	return defaultMirliEndpoint
}

func validateMirliURL(raw string) (string, error) {
	cfgURL := configuredMirliURL()
	candidate := strings.TrimSpace(raw)
	if candidate == "" {
		candidate = cfgURL
	}
	u, err := url.Parse(candidate)
	if err != nil || (u.Scheme != "http" && u.Scheme != "https") || u.Host == "" || u.User != nil {
		return "", fmt.Errorf("mirli_url must be a valid http(s) URL without userinfo")
	}
	host := strings.ToLower(u.Hostname())
	allowedHost := ""
	if cu, err := url.Parse(cfgURL); err == nil {
		allowedHost = strings.ToLower(cu.Hostname())
	}
	isLoopback := host == "localhost" || (net.ParseIP(host) != nil && net.ParseIP(host).IsLoopback())
	if !isLoopback && (allowedHost == "" || host != allowedHost) {
		return "", fmt.Errorf("mirli_url host must be loopback (127.0.0.1 / localhost) or match EG_MIRLI_URL")
	}
	return strings.TrimRight(u.String(), "/"), nil
}

func probeMirliHealth(mirliURL string) map[string]any {
	client := &http.Client{Timeout: 1500 * time.Millisecond}
	req, err := http.NewRequest(http.MethodGet, mirliURL+"/api/health", nil)
	if err != nil {
		return map[string]any{"reachable": false, "url": mirliURL, "error": err.Error()}
	}
	req.Header.Set("Accept", "application/json")
	if tok := strings.TrimSpace(os.Getenv("MIRLI_API_TOKEN")); tok != "" {
		req.Header.Set("Authorization", "Bearer "+tok)
	} else if tok := strings.TrimSpace(os.Getenv("SOUNDBOX_API_TOKEN")); tok != "" {
		req.Header.Set("Authorization", "Bearer "+tok)
	}
	resp, err := client.Do(req)
	if err != nil {
		return map[string]any{"reachable": false, "url": mirliURL, "error": err.Error()}
	}
	defer resp.Body.Close()
	body, _ := io.ReadAll(io.LimitReader(resp.Body, 16*1024))
	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return map[string]any{
			"reachable": false,
			"url":       mirliURL,
			"error":     fmt.Sprintf("HTTP %d", resp.StatusCode),
		}
	}
	var health any
	_ = json.Unmarshal(body, &health)
	return map[string]any{"reachable": true, "url": mirliURL, "health": health}
}

type manifestAudioEntry struct {
	Name        string  `json:"name"`
	Path        string  `json:"path"`
	Format      string  `json:"format,omitempty"`
	Category    string  `json:"category,omitempty"`
	Loop        bool    `json:"loop"`
	Source      string  `json:"source,omitempty"`
	DurationSec float64 `json:"duration_sec,omitempty"`
	PeakDB      float64 `json:"peak_db,omitempty"`
	RmsDB       float64 `json:"rms_db,omitempty"`
	Model       string  `json:"model,omitempty"`
	Prompt      string  `json:"prompt,omitempty"`
}

func readManifestAudioMap(rootDir string) map[string]manifestAudioEntry {
	out := make(map[string]manifestAudioEntry)
	raw, err := os.ReadFile(filepath.Join(rootDir, "assets", "manifest.json"))
	if err != nil {
		return out
	}
	var doc struct {
		Audio []manifestAudioEntry `json:"audio"`
	}
	if json.Unmarshal(raw, &doc) != nil {
		return out
	}
	for _, item := range doc.Audio {
		name := strings.TrimSpace(item.Name)
		if name != "" {
			out[name] = item
		}
	}
	return out
}

func loadCustomAudioSpecsFromDir(rootDir string, into map[string]audioSpecDef, order *[]string) {
	mergeRecord := func(rec map[string]any) {
		id := strings.TrimSpace(anyString(rec["id"]))
		if id == "" {
			id = strings.TrimSpace(anyString(rec["key"]))
		}
		if id == "" {
			id = strings.TrimSpace(anyString(rec["name"]))
		}
		if !validAudioCueIDRe.MatchString(id) {
			return
		}
		cur, exists := into[id]
		if !exists {
			cur = audioSpecDef{
				ID:       id,
				Category: "sfx",
				Layer:    "hybrid",
				Duration: 0.45,
				Loop:     false,
				Prompt:   "game sound effect " + strings.ReplaceAll(id, "_", " "),
			}
			*order = append(*order, id)
		}
		if t := strings.TrimSpace(anyString(rec["title"])); t != "" {
			cur.Title = t
		}
		if c := strings.TrimSpace(anyString(rec["category"])); c != "" {
			cur.Category = c
		}
		if l := strings.TrimSpace(anyString(rec["layer"])); l != "" {
			cur.Layer = l
		}
		if p := strings.TrimSpace(anyString(rec["prompt"])); p != "" {
			cur.Prompt = p
		}
		if d, ok := rec["duration"].(float64); ok && d > 0 {
			cur.Duration = d
		}
		if lp, ok := rec["loop"].(bool); ok {
			cur.Loop = lp
		}
		into[id] = cur
	}

	readSpecFile := func(p string) {
		raw, err := os.ReadFile(p)
		if err != nil {
			return
		}
		var single map[string]any
		if json.Unmarshal(raw, &single) == nil && len(single) > 0 {
			mergeRecord(single)
			return
		}
		var list []map[string]any
		if json.Unmarshal(raw, &list) == nil {
			for _, rec := range list {
				mergeRecord(rec)
			}
		}
	}

	readSpecFile(filepath.Join(rootDir, "data", "audio.json"))
	entries, err := os.ReadDir(filepath.Join(rootDir, "audio"))
	if err == nil {
		names := make([]string, 0, len(entries))
		for _, e := range entries {
			if !e.IsDir() && strings.HasSuffix(e.Name(), ".json") {
				names = append(names, e.Name())
			}
		}
		sort.Strings(names)
		for _, n := range names {
			readSpecFile(filepath.Join(rootDir, "audio", n))
		}
	}
}

func anyString(v any) string {
	s, _ := v.(string)
	return s
}

func (s *Service) handleAudioAsset(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, false) {
		return
	}
	file := strings.TrimSpace(r.PathValue("file"))
	if !validAudioFilenameRe.MatchString(file) {
		writeError(w, http.StatusBadRequest, "bad_asset_name", "invalid audio filename")
		return
	}

	var candidates []string
	pid := strings.TrimSpace(r.URL.Query().Get("project_id"))
	if pid != "" && pid != "__repo__" {
		if s.projectResolver == nil {
			http.NotFound(w, r)
			return
		}
		projPath, ok := s.projectResolver(pid)
		if !ok || strings.TrimSpace(projPath) == "" {
			http.NotFound(w, r)
			return
		}
		candidates = append(candidates, filepath.Join(projPath, "assets", "audio", file))
	}
	candidates = append(candidates, filepath.Join(s.root, "assets", "audio", file))

	var target string
	var info os.FileInfo
	for _, c := range candidates {
		if st, err := os.Stat(c); err == nil && !st.IsDir() {
			target = c
			info = st
			break
		}
	}
	if target == "" {
		http.NotFound(w, r)
		return
	}
	data, err := os.ReadFile(target)
	if err != nil {
		http.NotFound(w, r)
		return
	}
	if strings.HasSuffix(file, ".wav") {
		w.Header().Set("Content-Type", "audio/wav")
	} else {
		w.Header().Set("Content-Type", "audio/ogg")
	}
	w.Header().Set("Cache-Control", "no-store")
	http.ServeContent(w, r, file, info.ModTime(), bytes.NewReader(data))
}

func (s *Service) handleAudioCatalog(w http.ResponseWriter, r *http.Request) {
	pid := strings.TrimSpace(r.URL.Query().Get("project_id"))
	targetRoot, isRepo, ok := s.resolvePromptTargetRoot(w, r, pid, false)
	if !ok {
		return
	}
	mirliURL, err := validateMirliURL(r.URL.Query().Get("mirli_url"))
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_mirli_url", err.Error())
		return
	}

	specsByID := make(map[string]audioSpecDef, len(builtinAudioSpecs)+4)
	order := make([]string, 0, len(builtinAudioSpecs)+4)
	for _, sp := range builtinAudioSpecs {
		specsByID[sp.ID] = sp
		order = append(order, sp.ID)
	}
	loadCustomAudioSpecsFromDir(s.root, specsByID, &order)
	if !isRepo {
		loadCustomAudioSpecsFromDir(targetRoot, specsByID, &order)
	}

	baseManifest := readManifestAudioMap(s.root)
	var projManifest map[string]manifestAudioEntry
	if !isRepo {
		projManifest = readManifestAudioMap(targetRoot)
	}

	// Include any manifest-only audio entries not in specs
	addManifestKeys := func(m map[string]manifestAudioEntry) {
		keys := make([]string, 0, len(m))
		for k := range m {
			keys = append(keys, k)
		}
		sort.Strings(keys)
		for _, k := range keys {
			if !validAudioCueIDRe.MatchString(k) {
				continue
			}
			if _, exists := specsByID[k]; !exists {
				entry := m[k]
				cat := entry.Category
				if cat == "" {
					cat = "sfx"
				}
				dur := entry.DurationSec
				if dur <= 0 {
					dur = 0.45
				}
				prompt := entry.Prompt
				if prompt == "" {
					prompt = "game sound effect " + strings.ReplaceAll(k, "_", " ")
				}
				specsByID[k] = audioSpecDef{
					ID:       k,
					Category: cat,
					Layer:    "hybrid",
					Duration: dur,
					Loop:     entry.Loop,
					Prompt:   prompt,
				}
				order = append(order, k)
			}
		}
	}
	addManifestKeys(baseManifest)
	if !isRepo {
		addManifestKeys(projManifest)
	}

	projPathForBindings := ""
	if !isRepo {
		projPathForBindings = targetRoot
	}
	soundGroups := s.loadMergedSoundGroups(projPathForBindings)
	reverseBindings := s.computeAudioReverseBindings(projPathForBindings, soundGroups)

	items := make([]map[string]any, 0, len(order))
	presentCount := 0
	missingCount := 0

	for _, id := range order {
		spec := specsByID[id]
		var chosenEntry manifestAudioEntry
		var hasEntry bool
		scope := "missing"
		var resolvedFile string
		var modMillis int64

		if !isRepo {
			if pe, ok := projManifest[id]; ok && strings.TrimSpace(pe.Path) != "" {
				cand := filepath.Join(targetRoot, filepath.FromSlash(pe.Path))
				if st, err := os.Stat(cand); err == nil && !st.IsDir() {
					chosenEntry = pe
					hasEntry = true
					scope = "project"
					resolvedFile = filepath.Base(cand)
					modMillis = st.ModTime().UnixMilli()
				}
			}
		}
		if scope == "missing" {
			if be, ok := baseManifest[id]; ok && strings.TrimSpace(be.Path) != "" {
				cand := filepath.Join(s.root, filepath.FromSlash(be.Path))
				if st, err := os.Stat(cand); err == nil && !st.IsDir() {
					chosenEntry = be
					hasEntry = true
					scope = "base"
					resolvedFile = filepath.Base(cand)
					modMillis = st.ModTime().UnixMilli()
				}
			}
		}

		exists := scope != "missing" && validAudioFilenameRe.MatchString(resolvedFile)
		audioURL := ""
		if exists {
			presentCount++
			q := url.Values{}
			if !isRepo && pid != "" {
				q.Set("project_id", pid)
			}
			q.Set("v", fmt.Sprintf("%d", modMillis))
			audioURL = "/assets/audio/" + resolvedFile + "?" + q.Encode()
		} else {
			missingCount++
		}

		prompt := spec.Prompt
		if hasEntry && strings.TrimSpace(chosenEntry.Prompt) != "" {
			prompt = chosenEntry.Prompt
		}
		category := spec.Category
		if hasEntry && strings.TrimSpace(chosenEntry.Category) != "" {
			category = chosenEntry.Category
		}
		loop := spec.Loop
		if hasEntry {
			loop = chosenEntry.Loop
		}
		title := spec.Title
		if title == "" {
			title = id
		}

		item := map[string]any{
			"id":           id,
			"title":        title,
			"category":     category,
			"layer":        spec.Layer,
			"loop":         loop,
			"duration":     spec.Duration,
			"prompt":       prompt,
			"exists":       exists,
			"scope":        scope,
			"audio_url":    audioURL,
			"source":       chosenEntry.Source,
			"format":       chosenEntry.Format,
			"duration_sec": chosenEntry.DurationSec,
			"peak_db":      chosenEntry.PeakDB,
			"rms_db":       chosenEntry.RmsDB,
			"model":        chosenEntry.Model,
			"bound_to":     reverseBindings[id],
		}
		items = append(items, item)
	}

	_, ffmpegErr := exec.LookPath("ffmpeg")
	writeJSON(w, http.StatusOK, map[string]any{
		"ok":            true,
		"project_id":    pid,
		"is_repo":       isRepo,
		"mirli":         probeMirliHealth(mirliURL),
		"default_model": defaultMirliModel,
		"ffmpeg":        ffmpegErr == nil,
		"godot_bridge":  probeGodotBridge(),
		"sound_groups":  soundGroups,
		"total":         len(items),
		"present_count": presentCount,
		"missing_count": missingCount,
		"items":         items,
	})
}

func (s *Service) saveCustomAudioSpec(targetRoot string, spec audioSpecDef) error {
	audioDir := filepath.Join(targetRoot, "audio")
	if err := os.MkdirAll(audioDir, 0o755); err != nil {
		return err
	}
	return writeAtomicJSON(filepath.Join(audioDir, spec.ID+".json"), spec)
}

func (s *Service) runAudioBridge(w http.ResponseWriter, r *http.Request, timeout time.Duration, args ...string) {
	scriptPath := filepath.Join(s.root, "tools", "assets", "audio_bridge.py")
	if info, err := os.Stat(scriptPath); err != nil || info.IsDir() {
		writeError(w, http.StatusServiceUnavailable, "audio_bridge_unavailable", "tools/assets/audio_bridge.py not found")
		return
	}
	_ = http.NewResponseController(w).SetWriteDeadline(time.Now().Add(timeout + 10*time.Second))
	ctx, cancel := context.WithTimeout(r.Context(), timeout)
	defer cancel()

	cmdArgs := append([]string{scriptPath}, args...)
	cmd := exec.CommandContext(ctx, "python3", cmdArgs...)
	cmd.Dir = s.root
	out, err := cmd.CombinedOutput()
	if err != nil {
		if ctx.Err() == context.DeadlineExceeded {
			writeError(w, http.StatusGatewayTimeout, "audio_bridge_timeout", fmt.Sprintf("audio_bridge timed out after %s", timeout))
			return
		}
		errMsg := strings.TrimSpace(string(out))
		var parsed struct {
			Error string `json:"error"`
		}
		if json.Unmarshal(bytes.TrimSpace(out), &parsed) == nil && strings.TrimSpace(parsed.Error) != "" {
			errMsg = strings.TrimSpace(parsed.Error)
		}
		writeError(w, http.StatusBadGateway, "audio_bridge_failed", errMsg)
		return
	}
	var parsed any
	if json.Unmarshal(out, &parsed) == nil {
		writeJSON(w, http.StatusOK, parsed)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"ok":     true,
		"output": strings.TrimSpace(string(out)),
	})
}

func (s *Service) handleAudioGenerate(w http.ResponseWriter, r *http.Request) {
	var req struct {
		ProjectID          string   `json:"project_id"`
		AssetID            string   `json:"asset_id"`
		Title              string   `json:"title"`
		Prompt             string   `json:"prompt"`
		Category           string   `json:"category"`
		Duration           *float64 `json:"duration"`
		Loop               *bool    `json:"loop"`
		Provider           string   `json:"provider"`
		FallbackProcedural bool     `json:"fallback_procedural"`
		MirliURL           string   `json:"mirli_url"`
		Model              string   `json:"model"`
		Variation          int64    `json:"variation"`
	}
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	if req.Variation < 0 || req.Variation > 2147483647 {
		writeError(w, http.StatusBadRequest, "invalid_variation", "variation must be between 0 and 2147483647")
		return
	}
	assetID := strings.TrimSpace(req.AssetID)
	if !validAudioCueIDRe.MatchString(assetID) {
		writeError(w, http.StatusBadRequest, "invalid_asset_id", "asset_id must match ^[a-z0-9_]+$")
		return
	}
	category := strings.TrimSpace(req.Category)
	if category != "" && category != "sfx" && category != "ui" && category != "ambient" {
		writeError(w, http.StatusBadRequest, "invalid_category", "category must be sfx, ui, or ambient")
		return
	}
	provider := strings.TrimSpace(req.Provider)
	if provider == "" {
		provider = "auto"
	}
	if provider != "auto" && provider != "procedural" && provider != "hybrid" && provider != "mirli" {
		writeError(w, http.StatusBadRequest, "invalid_provider", "provider must be auto, procedural, hybrid, or mirli")
		return
	}
	if req.Duration != nil && (*req.Duration <= 0.05 || *req.Duration > 30.0) {
		writeError(w, http.StatusBadRequest, "invalid_duration", "duration must be between 0.05 and 30 seconds")
		return
	}
	mirliURL, err := validateMirliURL(req.MirliURL)
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_mirli_url", err.Error())
		return
	}
	targetRoot, isRepo, ok := s.resolvePromptTargetRoot(w, r, req.ProjectID, true)
	if !ok {
		return
	}

	// Persist custom cue metadata when adding a new cue in project mode (or repo mode).
	isBuiltin := false
	for _, b := range builtinAudioSpecs {
		if b.ID == assetID {
			isBuiltin = true
			break
		}
	}
	if !isBuiltin || (!isRepo && (strings.TrimSpace(req.Prompt) != "" || strings.TrimSpace(req.Title) != "")) {
		cat := category
		if cat == "" {
			cat = "sfx"
		}
		dur := 0.45
		if req.Duration != nil {
			dur = *req.Duration
		}
		lp := cat == "ambient"
		if req.Loop != nil {
			lp = *req.Loop
		}
		prompt := strings.TrimSpace(req.Prompt)
		if prompt == "" {
			prompt = "game sound effect " + strings.ReplaceAll(assetID, "_", " ")
		}
		_ = s.saveCustomAudioSpec(targetRoot, audioSpecDef{
			ID:       assetID,
			Title:    strings.TrimSpace(req.Title),
			Category: cat,
			Layer:    "hybrid",
			Duration: dur,
			Loop:     lp,
			Prompt:   prompt,
		})
	}

	args := []string{
		"generate",
		"--root", targetRoot,
		"--mirli-url", mirliURL,
		"--asset-id", assetID,
		"--provider", provider,
	}
	if prompt := strings.TrimSpace(req.Prompt); prompt != "" {
		args = append(args, "--prompt", prompt)
	}
	if category != "" {
		args = append(args, "--category", category)
	}
	if req.Duration != nil {
		args = append(args, "--duration", fmt.Sprintf("%.3f", *req.Duration))
	}
	if req.Loop != nil && *req.Loop {
		args = append(args, "--loop")
	}
	if req.FallbackProcedural {
		args = append(args, "--fallback-procedural")
	}
	if model := strings.TrimSpace(req.Model); model != "" {
		args = append(args, "--model", model)
	}
	if req.Variation > 0 {
		args = append(args, "--variation", fmt.Sprintf("%d", req.Variation))
	}
	s.runAudioBridge(w, r, 90*time.Second, args...)
}

func (s *Service) handleAudioGenerateStarter(w http.ResponseWriter, r *http.Request) {
	var req struct {
		ProjectID          string `json:"project_id"`
		Provider           string `json:"provider"`
		FallbackProcedural bool   `json:"fallback_procedural"`
		MirliURL           string `json:"mirli_url"`
	}
	if r.Body != nil {
		body, err := io.ReadAll(io.LimitReader(r.Body, 64<<10))
		if err != nil {
			writeError(w, http.StatusBadRequest, "bad_request", err.Error())
			return
		}
		if len(bytes.TrimSpace(body)) > 0 {
			if err := json.Unmarshal(body, &req); err != nil {
				writeError(w, http.StatusBadRequest, "bad_request", err.Error())
				return
			}
		}
	}
	provider := strings.TrimSpace(req.Provider)
	if provider == "" {
		provider = "auto"
	}
	if provider != "auto" && provider != "procedural" && provider != "hybrid" && provider != "mirli" {
		writeError(w, http.StatusBadRequest, "invalid_provider", "provider must be auto, procedural, hybrid, or mirli")
		return
	}
	mirliURL, err := validateMirliURL(req.MirliURL)
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_mirli_url", err.Error())
		return
	}
	targetRoot, _, ok := s.resolvePromptTargetRoot(w, r, req.ProjectID, true)
	if !ok {
		return
	}
	args := []string{
		"generate-starter",
		"--root", targetRoot,
		"--mirli-url", mirliURL,
		"--provider", provider,
	}
	if req.FallbackProcedural {
		args = append(args, "--fallback-procedural")
	}
	s.runAudioBridge(w, r, 180*time.Second, args...)
}

func detectAudioFormat(data []byte) (string, bool) {
	if len(data) >= 4 && string(data[:4]) == "OggS" {
		return "ogg", true
	}
	if len(data) >= 12 && string(data[:4]) == "RIFF" && string(data[8:12]) == "WAVE" {
		return "wav", true
	}
	return "", false
}

func readUploadedAudioBytes(r *http.Request) ([]byte, error) {
	ct := r.Header.Get("Content-Type")
	mediaType, params, _ := mime.ParseMediaType(ct)
	if strings.HasPrefix(mediaType, "multipart/") && params["boundary"] != "" {
		mr := multipart.NewReader(io.LimitReader(r.Body, maxAudioUploadBytes+4096), params["boundary"])
		for {
			part, err := mr.NextPart()
			if err == io.EOF {
				break
			}
			if err != nil {
				return nil, err
			}
			if part.FormName() == "file" || part.FileName() != "" {
				data, rErr := io.ReadAll(io.LimitReader(part, maxAudioUploadBytes+1))
				_ = part.Close()
				if rErr != nil {
					return nil, rErr
				}
				if len(data) > maxAudioUploadBytes {
					return nil, fmt.Errorf("audio file exceeds 16 MiB limit")
				}
				return data, nil
			}
			_ = part.Close()
		}
		return nil, fmt.Errorf("missing file part in multipart upload")
	}
	data, err := io.ReadAll(io.LimitReader(r.Body, maxAudioUploadBytes+1))
	if err != nil {
		return nil, err
	}
	if len(data) > maxAudioUploadBytes {
		return nil, fmt.Errorf("audio file exceeds 16 MiB limit")
	}
	return data, nil
}

func (s *Service) upsertManifestAudio(targetRoot string, entry manifestAudioEntry) error {
	manifestPath := filepath.Join(targetRoot, "assets", "manifest.json")
	if err := os.MkdirAll(filepath.Dir(manifestPath), 0o755); err != nil {
		return err
	}
	manifest := map[string]any{
		"textures": []any{},
		"sprites":  []any{},
		"audio":    []manifestAudioEntry{},
	}
	if raw, err := os.ReadFile(manifestPath); err == nil {
		if err := json.Unmarshal(raw, &manifest); err != nil {
			return fmt.Errorf("parse manifest.json: %w", err)
		}
	} else if !os.IsNotExist(err) {
		return fmt.Errorf("read manifest.json: %w", err)
	}

	var list []manifestAudioEntry
	if existing, ok := manifest["audio"]; ok {
		if rawList, err := json.Marshal(existing); err == nil {
			_ = json.Unmarshal(rawList, &list)
		}
	}
	updated := false
	for i := range list {
		if list[i].Name == entry.Name {
			list[i] = entry
			updated = true
			break
		}
	}
	if !updated {
		list = append(list, entry)
	}
	sort.Slice(list, func(i, j int) bool {
		return list[i].Name < list[j].Name
	})
	manifest["audio"] = list
	return writeAtomicJSON(manifestPath, manifest)
}

func (s *Service) handleAudioUpload(w http.ResponseWriter, r *http.Request) {
	name := strings.TrimSpace(r.PathValue("name"))
	if !validAudioCueIDRe.MatchString(name) {
		writeError(w, http.StatusBadRequest, "invalid_asset_id", "audio name must match ^[a-z0-9_]+$")
		return
	}
	pid := strings.TrimSpace(r.URL.Query().Get("project_id"))
	targetRoot, _, ok := s.resolvePromptTargetRoot(w, r, pid, true)
	if !ok {
		return
	}
	data, err := readUploadedAudioBytes(r)
	if err != nil {
		writeError(w, http.StatusBadRequest, "upload_read_failed", err.Error())
		return
	}
	ext, valid := detectAudioFormat(data)
	if !valid {
		writeError(w, http.StatusBadRequest, "invalid_audio_format", "only valid .ogg (OggS) or .wav (RIFF/WAVE) files are supported")
		return
	}
	category := strings.TrimSpace(r.URL.Query().Get("category"))
	if category == "" {
		category = "sfx"
		for _, b := range builtinAudioSpecs {
			if b.ID == name {
				category = b.Category
				break
			}
		}
	}
	if category != "sfx" && category != "ui" && category != "ambient" {
		writeError(w, http.StatusBadRequest, "invalid_category", "category must be sfx, ui, or ambient")
		return
	}
	loop := category == "ambient"
	if lq := strings.TrimSpace(r.URL.Query().Get("loop")); lq == "true" || lq == "1" {
		loop = true
	} else if lq == "false" || lq == "0" {
		loop = false
	}

	audioDir := filepath.Join(targetRoot, "assets", "audio")
	if err := os.MkdirAll(audioDir, 0o755); err != nil {
		writeError(w, http.StatusInternalServerError, "mkdir_failed", err.Error())
		return
	}
	relPath := "assets/audio/" + name + "." + ext
	destPath := filepath.Join(audioDir, name+"."+ext)
	tmpPath := destPath + ".tmp"
	if err := os.WriteFile(tmpPath, data, 0o644); err != nil {
		writeError(w, http.StatusInternalServerError, "write_failed", err.Error())
		return
	}
	if err := os.Rename(tmpPath, destPath); err != nil {
		_ = os.Remove(tmpPath)
		writeError(w, http.StatusInternalServerError, "rename_failed", err.Error())
		return
	}

	entry := manifestAudioEntry{
		Name:     name,
		Path:     relPath,
		Format:   ext,
		Category: category,
		Loop:     loop,
		Source:   "uploaded",
	}
	if err := s.upsertManifestAudio(targetRoot, entry); err != nil {
		writeError(w, http.StatusInternalServerError, "manifest_update_failed", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"ok":       true,
		"asset_id": name,
		"path":     relPath,
		"format":   ext,
		"source":   "uploaded",
		"bytes":    len(data),
	})
}

type soundGroupRecord struct {
	Key      string `json:"key"`
	Name     string `json:"name"`
	Break    string `json:"break,omitempty"`
	Place    string `json:"place,omitempty"`
	Step     string `json:"step,omitempty"`
	Interact string `json:"interact,omitempty"`
}

func shortResourceKey(raw string) string {
	s := strings.TrimSpace(raw)
	if idx := strings.IndexByte(s, ':'); idx >= 0 && idx+1 < len(s) {
		return s[idx+1:]
	}
	return s
}

func mergeProjectBlocksOverlay(base []workbenchBlock, projPath string) []workbenchBlock {
	out := make([]workbenchBlock, len(base))
	copy(out, base)
	idxByKey := make(map[string]int, len(out))
	for i, b := range out {
		idxByKey[shortResourceKey(b.Key)] = i
	}
	applyOne := func(b workbenchBlock) {
		k := shortResourceKey(b.Key)
		if k == "" {
			return
		}
		if idx, ok := idxByKey[k]; ok {
			b.ID = out[idx].ID
			out[idx] = b
		} else {
			b.ID = len(out)
			idxByKey[k] = len(out)
			out = append(out, b)
		}
	}
	if raw, err := os.ReadFile(filepath.Join(projPath, "blocks.json")); err == nil {
		var arr []workbenchBlock
		if json.Unmarshal(raw, &arr) == nil {
			for _, b := range arr {
				applyOne(b)
			}
		}
	}
	for _, item := range readOptionalJSONDir(filepath.Join(projPath, "blocks")) {
		if raw, err := json.Marshal(item); err == nil {
			var b workbenchBlock
			if json.Unmarshal(raw, &b) == nil {
				applyOne(b)
			}
		}
	}
	return out
}

func mergeProjectRecordsOverlay(base []any, projPath, kindPlural string) []any {
	out := make([]any, 0, len(base)+4)
	idxByKey := make(map[string]int, len(base)+4)
	for _, item := range base {
		m, ok := item.(map[string]any)
		if !ok {
			continue
		}
		cp := make(map[string]any, len(m))
		for k, v := range m {
			cp[k] = v
		}
		key := shortResourceKey(anyString(cp["key"]))
		if key != "" {
			idxByKey[key] = len(out)
		}
		out = append(out, cp)
	}
	applyMap := func(m map[string]any) {
		key := shortResourceKey(anyString(m["key"]))
		if key == "" {
			return
		}
		if idx, ok := idxByKey[key]; ok {
			out[idx] = m
		} else {
			idxByKey[key] = len(out)
			out = append(out, m)
		}
	}
	for _, item := range readOptionalJSONArray(filepath.Join(projPath, kindPlural+".json")) {
		if m, ok := item.(map[string]any); ok {
			applyMap(m)
		}
	}
	for _, item := range readOptionalJSONDir(filepath.Join(projPath, kindPlural)) {
		if m, ok := item.(map[string]any); ok {
			applyMap(m)
		}
	}
	return out
}

func (s *Service) loadMergedSoundGroups(projPath string) []soundGroupRecord {
	out := make([]soundGroupRecord, 0, 8)
	idxByKey := make(map[string]int, 8)
	apply := func(rec soundGroupRecord) {
		k := shortResourceKey(rec.Key)
		if k == "" {
			return
		}
		rec.Key = k
		if strings.TrimSpace(rec.Name) == "" {
			rec.Name = k
		}
		if idx, ok := idxByKey[k]; ok {
			out[idx] = rec
		} else {
			idxByKey[k] = len(out)
			out = append(out, rec)
		}
	}
	loadFromRoot := func(dir string) {
		if dir == "" {
			return
		}
		if raw, err := os.ReadFile(filepath.Join(dir, "sound_groups.json")); err == nil {
			var arr []soundGroupRecord
			if json.Unmarshal(raw, &arr) == nil {
				for _, r := range arr {
					apply(r)
				}
			}
		}
		for _, item := range readOptionalJSONDir(filepath.Join(dir, "sound_groups")) {
			if raw, err := json.Marshal(item); err == nil {
				var r soundGroupRecord
				if json.Unmarshal(raw, &r) == nil {
					apply(r)
				}
			}
		}
	}
	loadFromRoot(filepath.Join(s.root, "data"))
	if projPath != "" {
		loadFromRoot(projPath)
	}
	return out
}

func (s *Service) computeAudioReverseBindings(projPath string, groups []soundGroupRecord) map[string][]string {
	out := make(map[string][]string)
	addRef := func(cue, label string) {
		c := strings.TrimSpace(cue)
		if c == "" {
			return
		}
		for _, existing := range out[c] {
			if existing == label {
				return
			}
		}
		out[c] = append(out[c], label)
	}

	var baseBlocks []workbenchBlock
	if raw, err := os.ReadFile(filepath.Join(s.root, "data", "blocks.json")); err == nil {
		_ = json.Unmarshal(raw, &baseBlocks)
	}
	blocks := baseBlocks
	if projPath != "" {
		blocks = mergeProjectBlocksOverlay(baseBlocks, projPath)
	}
	items := readOptionalJSONArray(filepath.Join(s.root, "data", "items.json"))
	entities := readOptionalJSONArray(filepath.Join(s.root, "data", "entities.json"))
	if projPath != "" {
		items = mergeProjectRecordsOverlay(items, projPath, "items")
		entities = mergeProjectRecordsOverlay(entities, projPath, "entities")
	}

	blocksByGroup := make(map[string][]string)
	for _, b := range blocks {
		if b.Key == "air" {
			continue
		}
		disp := b.Name
		if disp == "" {
			disp = b.Key
		}
		if sg := shortResourceKey(b.SoundGroup); sg != "" {
			blocksByGroup[sg] = append(blocksByGroup[sg], disp)
		}
		actionLabels := [][2]string{
			{"break", "破碎"},
			{"place", "放置"},
			{"step", "脚步"},
			{"interact", "交互"},
		}
		for _, pair := range actionLabels {
			if cue := strings.TrimSpace(b.Sounds[pair[0]]); cue != "" {
				addRef(cue, fmt.Sprintf("方块覆盖: %s · %s", disp, pair[1]))
			}
		}
	}

	for _, g := range groups {
		memberHint := ""
		if members := blocksByGroup[g.Key]; len(members) > 0 {
			if len(members) <= 3 {
				memberHint = " (" + strings.Join(members, "、") + ")"
			} else {
				memberHint = fmt.Sprintf(" (%s 等%d种)", strings.Join(members[:2], "、"), len(members))
			}
		}
		addRef(g.Break, fmt.Sprintf("材质组[%s] · 破碎%s", g.Name, memberHint))
		addRef(g.Place, fmt.Sprintf("材质组[%s] · 放置%s", g.Name, memberHint))
		addRef(g.Step, fmt.Sprintf("材质组[%s] · 脚步%s", g.Name, memberHint))
		addRef(g.Interact, fmt.Sprintf("材质组[%s] · 交互%s", g.Name, memberHint))
	}

	for _, rawIt := range items {
		m, ok := rawIt.(map[string]any)
		if !ok {
			continue
		}
		disp := strings.TrimSpace(anyString(m["name"]))
		if disp == "" {
			disp = anyString(m["key"])
		}
		soundsMap, _ := m["sounds"].(map[string]any)
		if soundsMap == nil {
			continue
		}
		for _, pair := range [][2]string{{"use", "使用"}, {"hit", "命中"}, {"place", "放置"}} {
			if cue := strings.TrimSpace(anyString(soundsMap[pair[0]])); cue != "" {
				addRef(cue, fmt.Sprintf("物品: %s · %s", disp, pair[1]))
			}
		}
	}

	for _, rawEnt := range entities {
		m, ok := rawEnt.(map[string]any)
		if !ok {
			continue
		}
		disp := strings.TrimSpace(anyString(m["name"]))
		if disp == "" {
			disp = anyString(m["key"])
		}
		soundsMap, _ := m["sounds"].(map[string]any)
		if soundsMap == nil {
			continue
		}
		for _, pair := range [][2]string{{"hurt", "受击"}, {"attack", "攻击"}, {"interact", "对话"}} {
			if cue := strings.TrimSpace(anyString(soundsMap[pair[0]])); cue != "" {
				addRef(cue, fmt.Sprintf("生物: %s · %s", disp, pair[1]))
			}
		}
	}
	return out
}

func cleanSoundOverridesMap(raw map[string]string, allowed []string) map[string]string {
	if len(raw) == 0 {
		return nil
	}
	allowSet := make(map[string]struct{}, len(allowed))
	for _, k := range allowed {
		allowSet[k] = struct{}{}
	}
	out := make(map[string]string)
	for k, v := range raw {
		if _, ok := allowSet[k]; !ok {
			continue
		}
		val := strings.TrimSpace(v)
		if val == "" {
			continue
		}
		if validAudioCueIDRe.MatchString(val) {
			out[k] = val
		}
	}
	if len(out) == 0 {
		return nil
	}
	return out
}

func (s *Service) handlePutSoundGroup(w http.ResponseWriter, r *http.Request) {
	key := strings.TrimSpace(r.PathValue("key"))
	if !validSlugRe.MatchString(key) {
		writeError(w, http.StatusBadRequest, "invalid_sound_group_key", "sound group key must match ^[a-z0-9_]+$")
		return
	}
	var req struct {
		ProjectID string `json:"project_id"`
		Name      string `json:"name"`
		Break     string `json:"break"`
		Place     string `json:"place"`
		Step      string `json:"step"`
		Interact  string `json:"interact"`
	}
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	name := strings.TrimSpace(req.Name)
	if name == "" {
		name = key
	}
	for _, cue := range []string{req.Break, req.Place, req.Step, req.Interact} {
		c := strings.TrimSpace(cue)
		if c != "" && !validAudioCueIDRe.MatchString(c) {
			writeError(w, http.StatusBadRequest, "invalid_cue_id", "cue ID must match ^[a-z0-9_]+$")
			return
		}
	}
	pid := strings.TrimSpace(req.ProjectID)
	if pid == "" {
		pid = strings.TrimSpace(r.URL.Query().Get("project_id"))
	}
	targetRoot, isRepo, ok := s.resolvePromptTargetRoot(w, r, pid, true)
	if !ok {
		return
	}
	rec := soundGroupRecord{
		Key:      key,
		Name:     name,
		Break:    strings.TrimSpace(req.Break),
		Place:    strings.TrimSpace(req.Place),
		Step:     strings.TrimSpace(req.Step),
		Interact: strings.TrimSpace(req.Interact),
	}
	if !isRepo {
		target := filepath.Join(targetRoot, "sound_groups", key+".json")
		if err := writeAtomicJSON(target, rec); err != nil {
			writeError(w, http.StatusInternalServerError, "write_sound_group_failed", err.Error())
			return
		}
	} else {
		groups := s.loadMergedSoundGroups("")
		updated := false
		for i := range groups {
			if groups[i].Key == key {
				groups[i] = rec
				updated = true
				break
			}
		}
		if !updated {
			groups = append(groups, rec)
		}
		if err := writeAtomicJSON(filepath.Join(s.root, "data", "sound_groups.json"), groups); err != nil {
			writeError(w, http.StatusInternalServerError, "write_sound_groups_failed", err.Error())
			return
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "sound_group": rec})
}

func (s *Service) handlePutAudioBinding(w http.ResponseWriter, r *http.Request) {
	var req struct {
		ProjectID  string            `json:"project_id"`
		TargetKind string            `json:"target_kind"`
		Key        string            `json:"key"`
		SoundGroup string            `json:"sound_group"`
		Sounds     map[string]string `json:"sounds"`
	}
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	kind := strings.TrimSpace(req.TargetKind)
	key := shortResourceKey(req.Key)
	if !validSlugRe.MatchString(key) {
		writeError(w, http.StatusBadRequest, "invalid_key", "key must match ^[a-z0-9_]+$")
		return
	}
	sg := strings.TrimSpace(req.SoundGroup)
	if sg != "" && !validSlugRe.MatchString(sg) {
		writeError(w, http.StatusBadRequest, "invalid_sound_group", "sound_group must match ^[a-z0-9_]+$")
		return
	}
	targetRoot, isRepo, ok := s.resolvePromptTargetRoot(w, r, req.ProjectID, true)
	if !ok {
		return
	}

	switch kind {
	case "block":
		var baseBlocks []workbenchBlock
		raw, err := os.ReadFile(filepath.Join(s.root, "data", "blocks.json"))
		if err != nil {
			writeError(w, http.StatusInternalServerError, "read_blocks_failed", err.Error())
			return
		}
		if err := json.Unmarshal(raw, &baseBlocks); err != nil {
			writeError(w, http.StatusInternalServerError, "parse_blocks_failed", err.Error())
			return
		}
		merged := baseBlocks
		if !isRepo {
			merged = mergeProjectBlocksOverlay(baseBlocks, targetRoot)
		}
		foundIdx := -1
		for i := range merged {
			if shortResourceKey(merged[i].Key) == key {
				foundIdx = i
				break
			}
		}
		if foundIdx < 0 {
			writeError(w, http.StatusNotFound, "block_not_found", "unknown block: "+key)
			return
		}
		merged[foundIdx].SoundGroup = sg
		merged[foundIdx].Sounds = cleanSoundOverridesMap(req.Sounds, []string{"break", "place", "step", "interact"})
		if !isRepo {
			blk := merged[foundIdx]
			blk.ID = 0
			if err := writeAtomicJSON(filepath.Join(targetRoot, "blocks", key+".json"), blk); err != nil {
				writeError(w, http.StatusInternalServerError, "write_block_overlay_failed", err.Error())
				return
			}
		} else {
			if err := writeAtomicJSON(filepath.Join(s.root, "data", "blocks.json"), merged); err != nil {
				writeError(w, http.StatusInternalServerError, "write_blocks_failed", err.Error())
				return
			}
		}

	case "item", "entity":
		plural := "items"
		allowed := []string{"use", "hit", "place"}
		if kind == "entity" {
			plural = "entities"
			allowed = []string{"hurt", "attack", "interact"}
		}
		baseList := readOptionalJSONArray(filepath.Join(s.root, "data", plural+".json"))
		merged := baseList
		if !isRepo {
			merged = mergeProjectRecordsOverlay(baseList, targetRoot, plural)
		}
		foundIdx := -1
		var foundMap map[string]any
		for i, rawRec := range merged {
			m, ok := rawRec.(map[string]any)
			if ok && shortResourceKey(anyString(m["key"])) == key {
				foundIdx = i
				foundMap = m
				break
			}
		}
		if foundIdx < 0 || foundMap == nil {
			writeError(w, http.StatusNotFound, kind+"_not_found", "unknown "+kind+": "+key)
			return
		}
		cleaned := cleanSoundOverridesMap(req.Sounds, allowed)
		if len(cleaned) == 0 {
			delete(foundMap, "sounds")
		} else {
			foundMap["sounds"] = cleaned
		}
		if !isRepo {
			if err := writeAtomicJSON(filepath.Join(targetRoot, plural, key+".json"), foundMap); err != nil {
				writeError(w, http.StatusInternalServerError, "write_overlay_failed", err.Error())
				return
			}
		} else {
			if err := writeAtomicJSON(filepath.Join(s.root, "data", plural+".json"), merged); err != nil {
				writeError(w, http.StatusInternalServerError, "write_data_failed", err.Error())
				return
			}
		}

	default:
		writeError(w, http.StatusBadRequest, "invalid_target_kind", "target_kind must be block, item, or entity")
		return
	}

	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "target_kind": kind, "key": key})
}
