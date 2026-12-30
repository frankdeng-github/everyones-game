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
	}
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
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
