package workbenchai

import (
	"bufio"
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"time"

	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/workbenchai/parsers"
)

const maxPersistedSessions = 30

type aiModelOption struct {
	ID    string `json:"id"`
	Label string `json:"label"`
}

type aiRuntimeOverride struct {
	Enabled           *bool  `json:"enabled,omitempty"`
	ExecutablePath    string `json:"executable_path,omitempty"`
	ConfigDir         string `json:"config_dir,omitempty"`
	DefaultModel      string `json:"default_model,omitempty"`
	PermissionProfile string `json:"permission_profile,omitempty"`
}

type aiRuntimeInfo struct {
	ID                string          `json:"id"`
	Label             string          `json:"label"`
	Available         bool            `json:"available"`
	Installed         bool            `json:"installed"`
	Enabled           bool            `json:"enabled"`
	Path              string          `json:"path,omitempty"`
	ExecutablePath    string          `json:"executable_path,omitempty"`
	Source            string          `json:"source"`
	Version           string          `json:"version,omitempty"`
	ConfigDir         string          `json:"config_dir,omitempty"`
	DefaultModel      string          `json:"default_model,omitempty"`
	PermissionProfile string          `json:"permission_profile"`
	ProbeDurationMs   int64           `json:"probe_duration_ms"`
	AvailableModels   []aiModelOption `json:"available_models,omitempty"`
}

type aiMessage struct {
	ID         string         `json:"id"`
	Role       string         `json:"role"`
	Text       string         `json:"text"`
	Thinking   string         `json:"thinking,omitempty"`
	Tools      []parsers.ToolRecord `json:"tools,omitempty"`
	Usage      *parsers.Usage       `json:"usage,omitempty"`
	DurationMs int64          `json:"duration_ms,omitempty"`
	Runtime    string         `json:"runtime,omitempty"`
	Model      string         `json:"model,omitempty"`
	Error      string         `json:"error,omitempty"`
	CreatedAt  string         `json:"created_at"`
}

type aiSession struct {
	ID              string      `json:"id"`
	Title           string      `json:"title"`
	Runtime         string      `json:"runtime"`
	Permission      string      `json:"permission"`
	Model           string      `json:"model,omitempty"`
	NativeSessionID string      `json:"native_session_id,omitempty"`
	Messages        []aiMessage `json:"messages"`
	Running         bool        `json:"running"`
	UpdatedAt       string      `json:"updated_at,omitempty"`
}

type Service struct {
	requireLocal    func(http.ResponseWriter, *http.Request, bool) bool
	rootDir         func() string
	stateDir        string
	repoModeEnabled bool
	mu              sync.Mutex
	sessions        map[string]*aiSession
	cancels         map[string]context.CancelFunc
	runtimeMu       sync.Mutex
	cachedRT        []aiRuntimeInfo
	cachedDefRT     string
}

func NewService(stateDir string) *Service {
	svc := &Service{
		stateDir: strings.TrimSpace(stateDir),
		sessions: make(map[string]*aiSession),
		cancels:  make(map[string]context.CancelFunc),
	}
	svc.loadSessionsFromDisk()
	return svc
}

func (svc *Service) runtimesConfigPath() string {
	if svc.stateDir == "" {
		return ""
	}
	return filepath.Join(svc.stateDir, "runtimes.json")
}

func (svc *Service) sessionsFilePath() string {
	if svc.stateDir == "" {
		return ""
	}
	return filepath.Join(svc.stateDir, "sessions.json")
}

func (svc *Service) readRuntimeOverrides() map[string]aiRuntimeOverride {
	p := svc.runtimesConfigPath()
	if p == "" {
		return map[string]aiRuntimeOverride{}
	}
	raw, err := os.ReadFile(p)
	if err != nil {
		return map[string]aiRuntimeOverride{}
	}
	var out map[string]aiRuntimeOverride
	if err := json.Unmarshal(raw, &out); err != nil || out == nil {
		return map[string]aiRuntimeOverride{}
	}
	return out
}

func (svc *Service) writeRuntimeOverrides(overrides map[string]aiRuntimeOverride) error {
	p := svc.runtimesConfigPath()
	if p == "" {
		return nil
	}
	return writeAtomicJSON(p, overrides)
}

func (svc *Service) loadSessionsFromDisk() {
	p := svc.sessionsFilePath()
	if p == "" {
		return
	}
	raw, err := os.ReadFile(p)
	if err != nil {
		return
	}
	var list []*aiSession
	if err := json.Unmarshal(raw, &list); err != nil {
		return
	}
	svc.mu.Lock()
	defer svc.mu.Unlock()
	for _, sess := range list {
		if sess == nil || sess.ID == "" {
			continue
		}
		sess.Running = false
		svc.sessions[sess.ID] = sess
	}
}

func (svc *Service) saveSessionsToDiskLocked() {
	p := svc.sessionsFilePath()
	if p == "" {
		return
	}
	list := make([]*aiSession, 0, len(svc.sessions))
	for _, sess := range svc.sessions {
		cp := *sess
		cp.Running = false
		cp.Messages = append([]aiMessage(nil), sess.Messages...)
		list = append(list, &cp)
	}
	sort.Slice(list, func(i, j int) bool {
		return list[i].UpdatedAt > list[j].UpdatedAt
	})
	if len(list) > maxPersistedSessions {
		list = list[:maxPersistedSessions]
	}
	if len(svc.sessions) > maxPersistedSessions {
		type sessionAge struct {
			id        string
			updatedAt string
		}
		var evictable []sessionAge
		for id, sess := range svc.sessions {
			if !sess.Running {
				evictable = append(evictable, sessionAge{id: id, updatedAt: sess.UpdatedAt})
			}
		}
		sort.Slice(evictable, func(i, j int) bool {
			return evictable[i].updatedAt < evictable[j].updatedAt
		})
		excess := len(svc.sessions) - maxPersistedSessions
		for i := 0; i < len(evictable) && i < excess; i++ {
			delete(svc.sessions, evictable[i].id)
		}
	}
	_ = writeAtomicJSON(p, list)
}

func isValidRuntimeID(id string) bool {
	return id == "antigravity" || id == "claude" || id == "codex"
}

func isValidPermissionProfile(perm string) bool {
	return perm == "read-only" || perm == "workspace-write" || perm == "full-access"
}

func isValidModelID(id string) bool {
	if id == "" {
		return false
	}
	for i := 0; i < len(id); i++ {
		c := id[i]
		if (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') {
			continue
		}
		if i > 0 && (c == '.' || c == '_' || c == ':' || c == '/' || c == '-') {
			continue
		}
		return false
	}
	return true
}

func parseAgyModelsOutput(raw string) []aiModelOption {
	var models []aiModelOption
	for _, line := range strings.Split(raw, "\n") {
		if strings.ContainsRune(line, '\r') {
			segs := strings.Split(line, "\r")
			line = ""
			for i := len(segs) - 1; i >= 0; i-- {
				if strings.TrimSpace(segs[i]) != "" {
					line = segs[i]
					break
				}
			}
		}
		trimmed := strings.TrimSpace(line)
		if trimmed == "" || strings.HasPrefix(trimmed, "Fetching ") {
			continue
		}
		if tabIdx := strings.IndexByte(trimmed, '\t'); tabIdx > 0 {
			id := strings.TrimSpace(trimmed[:tabIdx])
			label := strings.TrimSpace(trimmed[tabIdx+1:])
			if label == "" {
				label = id
			}
			if isValidModelID(id) {
				models = append(models, aiModelOption{ID: id, Label: label})
			}
			continue
		}
		fields := strings.Fields(trimmed)
		if len(fields) == 0 {
			continue
		}
		id := fields[0]
		if !isValidModelID(id) {
			continue
		}
		label := id
		if len(fields) > 1 {
			label = strings.Join(fields[1:], " ")
		}
		models = append(models, aiModelOption{ID: id, Label: label})
	}
	return models
}

func parseCodexConfigModel(configDir string) string {
	dir := strings.TrimSpace(configDir)
	if dir == "" {
		dir = strings.TrimSpace(os.Getenv("CODEX_HOME"))
	}
	if dir == "" {
		if home, err := os.UserHomeDir(); err == nil {
			dir = filepath.Join(home, ".codex")
		}
	}
	if dir == "" {
		return ""
	}
	raw, err := os.ReadFile(filepath.Join(dir, "config.toml"))
	if err != nil {
		return ""
	}
	for _, line := range strings.Split(string(raw), "\n") {
		trimmed := strings.TrimSpace(line)
		if trimmed == "" || strings.HasPrefix(trimmed, "#") || strings.HasPrefix(trimmed, "[") {
			continue
		}
		if !strings.HasPrefix(trimmed, "model") {
			continue
		}
		eq := strings.IndexByte(trimmed, '=')
		if eq <= 0 || strings.TrimSpace(trimmed[:eq]) != "model" {
			continue
		}
		val := strings.TrimSpace(trimmed[eq+1:])
		if len(val) >= 2 && ((val[0] == '"' && val[len(val)-1] == '"') || (val[0] == '\'' && val[len(val)-1] == '\'')) {
			return strings.TrimSpace(val[1 : len(val)-1])
		}
	}
	return ""
}

func appendUniqueModelOption(models []aiModelOption, id, label string) []aiModelOption {
	id = strings.TrimSpace(id)
	if id == "" {
		return models
	}
	for _, m := range models {
		if m.ID == id {
			return models
		}
	}
	if label == "" {
		label = id
	}
	return append(models, aiModelOption{ID: id, Label: label})
}

func (svc *Service) modelsCachePath() string {
	if svc.stateDir == "" {
		return ""
	}
	return filepath.Join(svc.stateDir, "models-cache.json")
}

func (svc *Service) readModelsCache() map[string][]aiModelOption {
	p := svc.modelsCachePath()
	if p == "" {
		return map[string][]aiModelOption{}
	}
	raw, err := os.ReadFile(p)
	if err != nil {
		return map[string][]aiModelOption{}
	}
	var out map[string][]aiModelOption
	if err := json.Unmarshal(raw, &out); err != nil || out == nil {
		return map[string][]aiModelOption{}
	}
	return out
}

func (svc *Service) writeModelsCache(cache map[string][]aiModelOption) {
	p := svc.modelsCachePath()
	if p == "" {
		return
	}
	_ = writeAtomicJSON(p, cache)
}

func (svc *Service) getRuntimes(forceRefresh bool) ([]aiRuntimeInfo, string) {
	svc.runtimeMu.Lock()
	if !forceRefresh && len(svc.cachedRT) > 0 {
		out := append([]aiRuntimeInfo(nil), svc.cachedRT...)
		def := svc.cachedDefRT
		svc.runtimeMu.Unlock()
		return out, def
	}
	svc.runtimeMu.Unlock()

	overrides := svc.readRuntimeOverrides()
	home, _ := os.UserHomeDir()
	specs := []struct {
		id         string
		label      string
		bin        string
		candidates []string
	}{
		{
			id:    "antigravity",
			label: "Antigravity (agy)",
			bin:   "agy",
			candidates: []string{
				filepath.Join(home, ".local", "bin", "agy"),
				"/usr/local/bin/agy",
			},
		},
		{
			id:    "claude",
			label: "Claude Code",
			bin:   "claude",
			candidates: []string{
				filepath.Join(home, ".local", "bin", "claude"),
				filepath.Join(home, ".npm-global", "bin", "claude"),
				"/usr/local/bin/claude",
			},
		},
		{
			id:    "codex",
			label: "Codex CLI",
			bin:   "codex",
			candidates: []string{
				filepath.Join(home, ".npm-global", "bin", "codex"),
				filepath.Join(home, ".local", "bin", "codex"),
				"/usr/local/bin/codex",
			},
		},
	}

	out := make([]aiRuntimeInfo, len(specs))
	var wg sync.WaitGroup
	for i, sp := range specs {
		wg.Add(1)
		go func(idx int, spID, spLabel, spBin string, cands []string) {
			defer wg.Done()
			started := time.Now()
			ov := overrides[spID]

			resolved := ""
			source := "not-found"
			manualPath := strings.TrimSpace(ov.ExecutablePath)
			if manualPath != "" {
				if st, err := os.Stat(manualPath); err == nil && !st.IsDir() {
					resolved = manualPath
					source = "manual"
				}
			} else if p, err := exec.LookPath(spBin); err == nil {
				resolved = p
				source = "path"
			} else {
				for _, cand := range cands {
					if st, err := os.Stat(cand); err == nil && !st.IsDir() {
						resolved = cand
						source = "known-location"
						break
					}
				}
			}

			installed := resolved != ""
			enabled := installed
			if ov.Enabled != nil {
				enabled = *ov.Enabled
			}
			perm := strings.TrimSpace(ov.PermissionProfile)
			if !isValidPermissionProfile(perm) {
				perm = "workspace-write"
			}

			info := aiRuntimeInfo{
				ID:                spID,
				Label:             spLabel,
				Available:         installed && enabled,
				Installed:         installed,
				Enabled:           enabled,
				Path:              resolved,
				ExecutablePath:    manualPath,
				Source:            source,
				ConfigDir:         strings.TrimSpace(ov.ConfigDir),
				DefaultModel:      strings.TrimSpace(ov.DefaultModel),
				PermissionProfile: perm,
			}

			if installed {
				ctx, cancel := context.WithTimeout(context.Background(), 3*time.Second)
				verOut, err := exec.CommandContext(ctx, resolved, "--version").CombinedOutput()
				cancel()
				if err == nil {
					line := strings.TrimSpace(strings.Split(string(verOut), "\n")[0])
					info.Version = line
				}
				if spID == "antigravity" && os.Getenv("EG_SKIP_MODEL_PROBE") != "1" {
					mCtx, mCancel := context.WithTimeout(context.Background(), 15*time.Second)
					mOut, mErr := exec.CommandContext(mCtx, resolved, "models").Output()
					mCancel()
					if mErr == nil {
						probed := parseAgyModelsOutput(string(mOut))
						if len(probed) > 0 {
							info.AvailableModels = probed
							cache := svc.readModelsCache()
							cache["antigravity"] = probed
							svc.writeModelsCache(cache)
						}
					}
					if len(info.AvailableModels) == 0 {
						if cached := svc.readModelsCache()["antigravity"]; len(cached) > 0 {
							info.AvailableModels = cached
						}
					}
				}
				switch spID {
				case "antigravity":
					info.AvailableModels = appendUniqueModelOption(info.AvailableModels, info.DefaultModel, info.DefaultModel)
				case "claude":
					info.AvailableModels = appendUniqueModelOption(info.AvailableModels, info.DefaultModel, info.DefaultModel)
					info.AvailableModels = appendUniqueModelOption(info.AvailableModels, "opus", "Claude Opus (default alias)")
					info.AvailableModels = appendUniqueModelOption(info.AvailableModels, "sonnet", "Claude Sonnet")
					info.AvailableModels = appendUniqueModelOption(info.AvailableModels, "haiku", "Claude Haiku")
				case "codex":
					info.AvailableModels = appendUniqueModelOption(info.AvailableModels, info.DefaultModel, info.DefaultModel)
					if cfgModel := parseCodexConfigModel(info.ConfigDir); cfgModel != "" {
						info.AvailableModels = appendUniqueModelOption(info.AvailableModels, cfgModel, cfgModel+" (config.toml)")
					}
				}
			}
			info.ProbeDurationMs = time.Since(started).Milliseconds()
			out[idx] = info
		}(i, sp.id, sp.label, sp.bin, sp.candidates)
	}
	wg.Wait()

	defaultID := ""
	for _, rt := range out {
		if rt.Installed && rt.Enabled {
			defaultID = rt.ID
			break
		}
	}
	if defaultID == "" {
		for _, rt := range out {
			if rt.Installed {
				defaultID = rt.ID
				break
			}
		}
	}

	svc.runtimeMu.Lock()
	svc.cachedRT = append([]aiRuntimeInfo(nil), out...)
	svc.cachedDefRT = defaultID
	svc.runtimeMu.Unlock()

	return out, defaultID
}

func (svc *Service) handleGetRuntimes(w http.ResponseWriter, r *http.Request) {
	if !svc.requireLocal(w, r, false) {
		return
	}
	_ = http.NewResponseController(w).SetWriteDeadline(time.Now().Add(20 * time.Second))
	refresh := r.URL.Query().Get("refresh") == "1" || r.URL.Query().Get("refresh") == "true"
	runtimes, def := svc.getRuntimes(refresh)
	writeJSON(w, http.StatusOK, map[string]any{
		"runtimes":        runtimes,
		"default_runtime": def,
	})
}

func (svc *Service) handlePutRuntime(w http.ResponseWriter, r *http.Request) {
	if !svc.requireLocal(w, r, true) {
		return
	}
	_ = http.NewResponseController(w).SetWriteDeadline(time.Now().Add(20 * time.Second))
	id := strings.TrimSpace(r.PathValue("id"))
	if !isValidRuntimeID(id) {
		writeError(w, http.StatusBadRequest, "invalid_runtime", "unknown runtime id")
		return
	}
	var req struct {
		Enabled           *bool   `json:"enabled"`
		ExecutablePath    *string `json:"executable_path"`
		ConfigDir         *string `json:"config_dir"`
		DefaultModel      *string `json:"default_model"`
		PermissionProfile *string `json:"permission_profile"`
	}
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	if req.PermissionProfile != nil && *req.PermissionProfile != "" && !isValidPermissionProfile(*req.PermissionProfile) {
		writeError(w, http.StatusBadRequest, "invalid_permission", "permission_profile must be read-only, workspace-write, or full-access")
		return
	}

	svc.runtimeMu.Lock()
	overrides := svc.readRuntimeOverrides()
	cur := overrides[id]
	if req.Enabled != nil {
		cur.Enabled = req.Enabled
	}
	if req.ExecutablePath != nil {
		cur.ExecutablePath = strings.TrimSpace(*req.ExecutablePath)
	}
	if req.ConfigDir != nil {
		cur.ConfigDir = strings.TrimSpace(*req.ConfigDir)
	}
	if req.DefaultModel != nil {
		cur.DefaultModel = strings.TrimSpace(*req.DefaultModel)
	}
	if req.PermissionProfile != nil {
		cur.PermissionProfile = strings.TrimSpace(*req.PermissionProfile)
	}
	overrides[id] = cur
	if err := svc.writeRuntimeOverrides(overrides); err != nil {
		svc.runtimeMu.Unlock()
		writeError(w, http.StatusInternalServerError, "save_runtime_failed", err.Error())
		return
	}
	svc.runtimeMu.Unlock()

	runtimes, def := svc.getRuntimes(true)
	var updated *aiRuntimeInfo
	for i := range runtimes {
		if runtimes[i].ID == id {
			updated = &runtimes[i]
			break
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"runtime":         updated,
		"runtimes":        runtimes,
		"default_runtime": def,
	})
}

func (svc *Service) handleGetSessions(w http.ResponseWriter, r *http.Request) {
	if !svc.requireLocal(w, r, false) {
		return
	}
	svc.mu.Lock()
	list := make([]aiSession, 0, len(svc.sessions))
	for _, sess := range svc.sessions {
		cp := *sess
		cp.Messages = append([]aiMessage(nil), sess.Messages...)
		list = append(list, cp)
	}
	svc.mu.Unlock()
	sort.Slice(list, func(i, j int) bool {
		return list[i].UpdatedAt > list[j].UpdatedAt
	})
	writeJSON(w, http.StatusOK, map[string]any{"sessions": list})
}

func (svc *Service) handleDeleteSession(w http.ResponseWriter, r *http.Request) {
	if !svc.requireLocal(w, r, true) {
		return
	}
	id := strings.TrimSpace(r.PathValue("id"))
	if id == "" {
		writeError(w, http.StatusBadRequest, "bad_request", "session id is required")
		return
	}
	svc.mu.Lock()
	if cancel, ok := svc.cancels[id]; ok && cancel != nil {
		cancel()
		delete(svc.cancels, id)
	}
	_, existed := svc.sessions[id]
	delete(svc.sessions, id)
	svc.saveSessionsToDiskLocked()
	svc.mu.Unlock()
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "deleted": existed})
}

func (svc *Service) handleChatAbort(w http.ResponseWriter, r *http.Request) {
	if !svc.requireLocal(w, r, true) {
		return
	}
	var req struct {
		SessionID string `json:"session_id"`
	}
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	svc.mu.Lock()
	cancel, ok := svc.cancels[req.SessionID]
	svc.mu.Unlock()
	if ok && cancel != nil {
		cancel()
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "aborted": ok})
}

func (svc *Service) handleRunVerify(w http.ResponseWriter, r *http.Request) {
	if !svc.requireLocal(w, r, true) {
		return
	}
	_ = http.NewResponseController(w).SetWriteDeadline(time.Now().Add(70 * time.Second))
	ctx, cancel := context.WithTimeout(r.Context(), 60*time.Second)
	defer cancel()

	cmd := exec.CommandContext(ctx, "/usr/bin/python3", filepath.Join(svc.rootDir(), "scripts", "verify.py"), "--fast")
	cmd.Dir = svc.rootDir()
	out, err := cmd.CombinedOutput()
	exitCode := 0
	if err != nil {
		if ee, ok := err.(*exec.ExitError); ok {
			exitCode = ee.ExitCode()
		} else {
			exitCode = 1
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"ok":        err == nil,
		"exit_code": exitCode,
		"output":    string(out),
	})
}

func (svc *Service) handleChatStream(w http.ResponseWriter, r *http.Request) {
	if !svc.requireLocal(w, r, true) {
		return
	}
	if !svc.IsRepoModeEnabled() {
		writeError(w, http.StatusForbidden, ErrCodeRepoModeDisabled, "repo mode is disabled; start server with EG_ENABLE_REPO_MODE=1")
		return
	}
	var req struct {
		SessionID  string `json:"session_id"`
		Runtime    string `json:"runtime"`
		Permission string `json:"permission"`
		Model      string `json:"model"`
		Prompt     string `json:"prompt"`
	}
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	prompt := strings.TrimSpace(req.Prompt)
	if prompt == "" {
		writeError(w, http.StatusBadRequest, "empty_prompt", "prompt is required")
		return
	}

	runtimes, defRuntime := svc.getRuntimes(false)
	runtimeID := strings.TrimSpace(req.Runtime)
	if runtimeID == "" {
		runtimeID = defRuntime
	}
	var selectedRT *aiRuntimeInfo
	for i := range runtimes {
		if runtimes[i].ID == runtimeID && runtimes[i].Available {
			selectedRT = &runtimes[i]
			break
		}
	}
	if selectedRT == nil {
		writeError(w, http.StatusServiceUnavailable, "runtime_unavailable", "selected AI CLI is not available")
		return
	}

	permission := strings.TrimSpace(req.Permission)
	if !isValidPermissionProfile(permission) {
		permission = selectedRT.PermissionProfile
		if !isValidPermissionProfile(permission) {
			permission = "workspace-write"
		}
	}
	model := strings.TrimSpace(req.Model)
	if model == "" {
		model = selectedRT.DefaultModel
	}

	sessID := strings.TrimSpace(req.SessionID)
	if sessID == "" {
		sessID = "wb-" + randomHex(6)
	}
	userMsgID := "msg-" + randomHex(5)
	asstMsgID := "msg-" + randomHex(5)
	nowStr := time.Now().Format(time.RFC3339)

	svc.mu.Lock()
	sess, exists := svc.sessions[sessID]
	if exists && sess.Running {
		svc.mu.Unlock()
		writeError(w, http.StatusConflict, "session_busy", "session is already running")
		return
	}
	if !exists {
		title := prompt
		if len([]rune(title)) > 24 {
			title = string([]rune(title)[:24]) + "…"
		}
		sess = &aiSession{
			ID:         sessID,
			Title:      title,
			Runtime:    runtimeID,
			Permission: permission,
			Model:      model,
		}
		svc.sessions[sessID] = sess
	}
	sess.Runtime = runtimeID
	sess.Permission = permission
	sess.Model = model
	sess.Running = true
	sess.UpdatedAt = nowStr
	nativeID := sess.NativeSessionID
	sess.Messages = append(sess.Messages, aiMessage{
		ID:        userMsgID,
		Role:      "user",
		Text:      prompt,
		CreatedAt: nowStr,
	})
	svc.saveSessionsToDiskLocked()
	svc.mu.Unlock()

	// Lift HTTP server WriteTimeout for long-running SSE streaming.
	_ = http.NewResponseController(w).SetWriteDeadline(time.Time{})

	w.Header().Set("Content-Type", "text/event-stream; charset=utf-8")
	w.Header().Set("Cache-Control", "no-cache")
	w.Header().Set("Connection", "keep-alive")
	w.Header().Set("X-Accel-Buffering", "no")

	flusher, _ := w.(http.Flusher)

	ctx, cancel := context.WithCancel(r.Context())
	svc.mu.Lock()
	svc.cancels[sessID] = cancel
	svc.mu.Unlock()

	var writeMu sync.Mutex
	var pingWG sync.WaitGroup
	pingStop := make(chan struct{})
	pingWG.Add(1)
	go func() {
		defer pingWG.Done()
		ticker := time.NewTicker(15 * time.Second)
		defer ticker.Stop()
		for {
			select {
			case <-pingStop:
				return
			case <-ctx.Done():
				return
			case <-ticker.C:
				writeMu.Lock()
				_, _ = fmt.Fprint(w, ": ping\n\n")
				if flusher != nil {
					flusher.Flush()
				}
				writeMu.Unlock()
			}
		}
	}()

	defer func() {
		close(pingStop)
		cancel()
		pingWG.Wait()
		svc.mu.Lock()
		delete(svc.cancels, sessID)
		if cur, ok := svc.sessions[sessID]; ok {
			cur.Running = false
			cur.UpdatedAt = time.Now().Format(time.RFC3339)
			svc.saveSessionsToDiskLocked()
		}
		svc.mu.Unlock()
	}()

	emit := func(ev parsers.StreamEvent) {
		ev.SessionID = sessID
		ev.MessageID = asstMsgID
		raw, err := json.Marshal(ev)
		if err != nil {
			return
		}
		writeMu.Lock()
		_, _ = fmt.Fprintf(w, "data: %s\n\n", raw)
		if flusher != nil {
			flusher.Flush()
		}
		writeMu.Unlock()
	}

	emit(parsers.StreamEvent{Type: "session", NativeSessionID: nativeID})

	sysPrompt := "You are the AI assistant inside everyones-game Workbench (" + svc.rootDir() + "). " +
		"The user works in the Web Workbench and does NOT need to open Godot Editor manually. " +
		"You can inspect and edit all workbench sectors via `everyones-game` MCP tools (`eg_*`, `art_*`, `godot_*`) or direct file edits: " +
		"blocks (data/blocks.json), items (data/items.json), recipes (data/recipes.json), entities (data/entities.json), biomes (data/biomes.json), maps (data/maps/*.json), structures (data/structures/*.json), workbench config (data/workbench.json), sprites/icons (assets/sprites/, assets/icons/items/, assets/manifest.json), 3D character models/blueprints/concepts (assets/models/entities/*.glb, assets/models/entities/*.blueprint.json, assets/concepts/entities/*.png, via `entity_generate_3d_voxel`, `entity_upsert_blueprint_and_build`, `entity_inspect_3d_model`, `entity_get_3d_status`, or CC0 props/textures via `cc0_search_assets` and `cc0_import_asset`), Godot scenes/scripts (godot/scenes/*.tscn, godot/scripts/*.gd), Rust crates (rust/crates/), and Go services (services/multiplayer/). " +
		"When Godot Editor (:18085) is closed, `godot_get_scene_tree`, `godot_add_node`, `godot_update_node_properties`, `godot_delete_node`, `godot_reimport_assets`, and `godot_get_runtime_errors` automatically run via Godot 4.8 headless fallback and save `.tscn` files directly. " +
		"For missing art or icons, call `art_scan_gaps` (or `python3 tools/assets/create_art_bridge.py scan`) and generate via CreateArt (`art_enqueue_create_art` + `art_sync_create_art` or `art_generate_via_gateway`). " +
		"After editing data/code, run `python3 scripts/verify.py --fast` (or `./scripts/verify.sh --full` when modifying Godot scenes/scripts or Rust crates). Reply concisely in Chinese."

	cmd, stdinPayload := buildAICommand(ctx, runtimeID, selectedRT.Path, svc.rootDir(), permission, model, selectedRT.ConfigDir, nativeID, sysPrompt, prompt)
	stdoutPipe, err := cmd.StdoutPipe()
	if err != nil {
		emit(parsers.StreamEvent{Type: "error", Error: err.Error()})
		emit(parsers.StreamEvent{Type: "done"})
		return
	}
	stderrBuf := &cappedBuffer{max: 64 * 1024}
	cmd.Stderr = stderrBuf

	if stdinPayload != "" {
		cmd.Stdin = strings.NewReader(stdinPayload)
	}

	turnStart := time.Now()
	if err := cmd.Start(); err != nil {
		emit(parsers.StreamEvent{Type: "error", Error: err.Error()})
		emit(parsers.StreamEvent{Type: "done"})
		return
	}

	var textOut strings.Builder
	var thinkOut strings.Builder
	tools := make([]parsers.ToolRecord, 0)
	toolIdx := make(map[string]int)
	var streamErr string
	var lastUsage *parsers.Usage
	newNativeID := nativeID

	recordEvent := func(ev parsers.StreamEvent) {
		switch ev.Type {
		case "native_session":
			if ev.NativeSessionID != "" {
				newNativeID = ev.NativeSessionID
			}
		case "text_delta":
			textOut.WriteString(ev.Delta)
		case "thinking_delta":
			thinkOut.WriteString(ev.Delta)
		case "tool_start":
			if ev.Tool != nil {
				if idx, ok := toolIdx[ev.Tool.ID]; !ok {
					toolIdx[ev.Tool.ID] = len(tools)
					tools = append(tools, *ev.Tool)
				} else if ev.Tool.Summary != "" {
					tools[idx].Summary = ev.Tool.Summary
				}
			}
		case "tool_end":
			if ev.Tool != nil {
				if idx, ok := toolIdx[ev.Tool.ID]; ok {
					tools[idx].Status = ev.Tool.Status
					if ev.Tool.Summary != "" {
						tools[idx].Summary = ev.Tool.Summary
					}
					if ev.Tool.OutputSummary != "" {
						tools[idx].OutputSummary = ev.Tool.OutputSummary
					}
				}
			}
		case "usage":
			if ev.Usage != nil {
				cp := *ev.Usage
				lastUsage = &cp
			}
		case "error":
			if ev.Error != "" {
				streamErr = ev.Error
			}
		}
		emit(ev)
	}

	agyP := &parsers.AntigravityParser{}
	claudeP := &parsers.ClaudeParser{}
	codexP := &parsers.CodexParser{}

	scanner := bufio.NewScanner(stdoutPipe)
	scanner.Buffer(make([]byte, 64*1024), 2*1024*1024)
	for scanner.Scan() {
		line := scanner.Text()
		var events []parsers.StreamEvent
		switch runtimeID {
		case "antigravity":
			events = agyP.HandleLine(line)
		case "claude":
			events = claudeP.HandleLine(line)
		case "codex":
			events = codexP.HandleLine(line)
		}
		for _, ev := range events {
			recordEvent(ev)
		}
	}
	if err := scanner.Err(); err != nil && streamErr == "" && ctx.Err() == nil {
		streamErr = err.Error()
		emit(parsers.StreamEvent{Type: "error", Error: streamErr})
	}

	waitErr := cmd.Wait()
	if waitErr != nil && streamErr == "" && ctx.Err() == nil {
		msg := strings.TrimSpace(stderrBuf.String())
		if msg == "" {
			msg = waitErr.Error()
		}
		streamErr = msg
		emit(parsers.StreamEvent{Type: "error", Error: msg})
	}

	svc.mu.Lock()
	if cur, ok := svc.sessions[sessID]; ok {
		if newNativeID != "" {
			cur.NativeSessionID = newNativeID
		}
		cur.Messages = append(cur.Messages, aiMessage{
			ID:         asstMsgID,
			Role:       "assistant",
			Text:       textOut.String(),
			Thinking:   thinkOut.String(),
			Tools:      tools,
			Usage:      lastUsage,
			DurationMs: time.Since(turnStart).Milliseconds(),
			Runtime:    runtimeID,
			Model:      model,
			Error:      streamErr,
			CreatedAt:  time.Now().Format(time.RFC3339),
		})
	}
	svc.mu.Unlock()

	emit(parsers.StreamEvent{Type: "done", NativeSessionID: newNativeID})
}

var agyReadOnlyAllowRules = []string{
	"command(ls)", "command(find)", "command(rg)", "command(grep)",
	"command(cat)", "command(head)", "command(tail)", "command(wc)",
	"command(tree)", "command(stat)", "command(file)", "command(pwd)",
	"command(git status)", "command(git diff)", "command(git log)",
	"command(git show)", "command(git ls-files)",
}

var agyReadOnlyDenyRules = []string{
	"write_file(*)", "edit_file(*)", "replace_file_content(*)", "multi_replace_file_content(*)",
	"command(rm)", "command(mv)", "command(cp)", "command(mkdir)", "command(touch)",
	"command(tee)", "command(chmod)", "command(chown)", "command(truncate)",
	"command(dd)", "command(ln)", "command(install)", "command(patch)",
	"command(git add)", "command(git commit)", "command(git checkout)",
	"command(git reset)", "command(git clean)", "command(git apply)",
	"command(git stash)", "command(git push)",
}

var agyReadOnlyMCPAllowRules = []string{
	"mcp(everyones-game/eg_get_catalog)",
	"mcp(everyones-game/art_scan_gaps)",
	"mcp(everyones-game/audio_scan_gaps)",
	"mcp(everyones-game/entity_get_3d_status)",
	"mcp(everyones-game/entity_inspect_3d_model)",
	"mcp(everyones-game/godot_get_status)",
	"mcp(everyones-game/godot_get_scene_tree)",
	"mcp(everyones-game/godot_get_runtime_errors)",
	"mcp(everyones-game/cc0_search_assets)",
}

func buildAgyReadOnlySettingsJSON(configDir string) string {
	allow := append([]string(nil), agyReadOnlyAllowRules...)
	allow = append(allow, agyReadOnlyMCPAllowRules...)
	return buildAgySettingsJSON(configDir, allow, agyReadOnlyDenyRules)
}

func buildAgySettingsJSON(configDir string, extraAllow, extraDeny []string) string {
	base := map[string]any{}
	trimmed := strings.TrimSpace(configDir)
	if trimmed != "" {
		raw := trimmed
		if !strings.HasPrefix(trimmed, "{") {
			if b, err := os.ReadFile(trimmed); err == nil {
				raw = string(b)
			}
		}
		_ = json.Unmarshal([]byte(raw), &base)
	} else if home, err := os.UserHomeDir(); err == nil {
		if b, err := os.ReadFile(filepath.Join(home, ".gemini", "antigravity-cli", "settings.json")); err == nil {
			_ = json.Unmarshal(b, &base)
		}
	}
	perms, _ := base["permissions"].(map[string]any)
	if perms == nil {
		perms = map[string]any{}
	}
	mergeList := func(existing any, extra []string) []string {
		seen := map[string]bool{}
		var out []string
		if arr, ok := existing.([]any); ok {
			for _, v := range arr {
				if s, ok := v.(string); ok {
					s = strings.TrimSpace(s)
					if s != "" && !seen[s] {
						seen[s] = true
						out = append(out, s)
					}
				}
			}
		}
		for _, s := range extra {
			if !seen[s] {
				seen[s] = true
				out = append(out, s)
			}
		}
		return out
	}
	if len(extraAllow) > 0 {
		perms["allow"] = mergeList(perms["allow"], extraAllow)
	}
	if len(extraDeny) > 0 {
		perms["deny"] = mergeList(perms["deny"], extraDeny)
	}
	base["permissions"] = perms
	b, _ := json.Marshal(base)
	return string(b)
}

func normalizeProjectPermission(permission string) string {
	switch strings.TrimSpace(permission) {
	case PermissionReadOnly:
		return PermissionReadOnly
	default:
		return PermissionWorkspaceWrite
	}
}

var projectReadOnlyMCPAllowRules = []string{
	"mcp(everyones-game/eg_get_catalog)",
	"mcp(everyones-game/project_get_manifest)",
	"mcp(everyones-game/project_get_schemas)",
	"mcp(everyones-game/project_list_snapshots)",
	"mcp(everyones-game/workspace_list_cards)",
	"mcp(everyones-game/workspace_get_card)",
	"mcp(everyones-game/art_scan_gaps)",
	"mcp(everyones-game/audio_scan_gaps)",
	"mcp(everyones-game/entity_get_3d_status)",
	"mcp(everyones-game/entity_inspect_3d_model)",
	"mcp(everyones-game/godot_get_status)",
	"mcp(everyones-game/godot_get_scene_tree)",
	"mcp(everyones-game/godot_get_runtime_errors)",
	"mcp(everyones-game/cc0_search_assets)",
}

func buildAgyProjectSettingsJSON(configDir, projectPath, repoRoot, permission string) string {
	perm := normalizeProjectPermission(permission)
	cleanRepo := filepath.Clean(strings.TrimSpace(repoRoot))
	cleanProj := filepath.Clean(strings.TrimSpace(projectPath))

	deny := []string{"command(*)"}
	if cleanRepo != "" && cleanRepo != "." {
		deny = append(deny,
			"write_file("+cleanRepo+")",
			"edit_file("+cleanRepo+")",
			"replace_file_content("+cleanRepo+")",
			"multi_replace_file_content("+cleanRepo+")",
		)
	}

	var allow []string
	if perm == PermissionReadOnly {
		deny = append(deny,
			"write_file(*)",
			"edit_file(*)",
			"replace_file_content(*)",
			"multi_replace_file_content(*)",
		)
		allow = append(allow, projectReadOnlyMCPAllowRules...)
	} else {
		allow = append(allow, "mcp(everyones-game/*)")
		if cleanProj != "" && cleanProj != "." {
			allow = append(allow, "write_file("+cleanProj+")")
		}
	}
	return buildAgySettingsJSON(configDir, allow, deny)
}

func tomlQuote(s string) string {
	b, _ := json.Marshal(s)
	return string(b)
}

func buildProjectAICommand(
	ctx context.Context,
	runtimeID, execPath, projectPath, repoRoot, mcpPath, permission, model, configDir, nativeID, sysPrompt, prompt string,
) (*exec.Cmd, string) {
	perm := normalizeProjectPermission(permission)
	var cmd *exec.Cmd
	var stdinPayload string

	switch runtimeID {
	case "antigravity":
		body := prompt
		if nativeID == "" {
			body = sysPrompt + "\n\n---\nUser request:\n" + prompt
		}
		args := []string{
			"--no-server",
			"--output-format", "stream-json",
			"--mode", "auto",
			"--sandbox",
			"--settings", buildAgyProjectSettingsJSON(configDir, projectPath, repoRoot, perm),
		}
		if nativeID != "" {
			args = append(args, "--resume", nativeID)
		}
		if strings.TrimSpace(model) != "" {
			args = append(args, "--model", strings.TrimSpace(model))
		}
		args = append(args, "-p="+body)
		cmd = exec.CommandContext(ctx, execPath, args...)
		cmd.Dir = projectPath

	case "claude":
		permMode := "acceptEdits"
		if perm == PermissionReadOnly {
			permMode = "plan"
		}
		args := []string{
			"-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
			"--restricted", "--strict-mcp-config", "--mcp-config", mcpPath,
			"--permission-mode", permMode,
			"--append-system-prompt", sysPrompt,
		}
		if nativeID != "" {
			args = append(args, "--resume", nativeID)
		}
		if strings.TrimSpace(model) != "" {
			args = append(args, "--model", strings.TrimSpace(model))
		}
		cmd = exec.CommandContext(ctx, execPath, args...)
		cmd.Dir = projectPath
		env := append(os.Environ(),
			"CLAUDE_CODE_ENTRYPOINT=everyones-game-workbench",
			"CLAUDE_CODE_DISABLE_ARTIFACT=1",
			"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1",
			"CLAUDE_CODE_DISABLE_CRON=1",
		)
		if strings.TrimSpace(configDir) != "" {
			env = append(env, "CLAUDE_CONFIG_DIR="+strings.TrimSpace(configDir))
		}
		cmd.Env = env
		stdinPayload = prompt

	case "codex":
		var args []string
		if nativeID != "" {
			args = []string{"exec", "resume", nativeID}
		} else {
			args = []string{"exec"}
		}
		args = append(args, "--json", "--skip-git-repo-check", "-s", perm)
		if nativeID == "" {
			args = append(args, "-C", projectPath)
		}
		mcpScript := filepath.Join(repoRoot, "tools", "mcp", "everyones_game_mcp.py")
		basePack := filepath.Join(repoRoot, "data")
		args = append(args,
			"-c", fmt.Sprintf("mcp_servers.everyones-game.command=%s", tomlQuote("python3")),
			"-c", fmt.Sprintf("mcp_servers.everyones-game.args=[%s, %s, %s, %s, %s]",
				tomlQuote(mcpScript),
				tomlQuote("--project"),
				tomlQuote(projectPath),
				tomlQuote("--base-pack"),
				tomlQuote(basePack),
			),
			"-c", fmt.Sprintf("mcp_servers.everyones-game.cwd=%s", tomlQuote(projectPath)),
		)
		if strings.TrimSpace(model) != "" {
			args = append(args, "-m", strings.TrimSpace(model))
		}
		args = append(args, "-")
		cmd = exec.CommandContext(ctx, execPath, args...)
		cmd.Dir = projectPath
		if strings.TrimSpace(configDir) != "" {
			cmd.Env = append(os.Environ(), "CODEX_HOME="+strings.TrimSpace(configDir))
		}
		if nativeID == "" {
			stdinPayload = sysPrompt + "\n\n---\nUser request:\n" + prompt
		} else {
			stdinPayload = prompt
		}
	}
	return cmd, stdinPayload
}

func buildAICommand(
	ctx context.Context,
	runtimeID, execPath, workdir, permission, model, configDir, nativeID, sysPrompt, prompt string,
) (*exec.Cmd, string) {
	var cmd *exec.Cmd
	var stdinPayload string
	switch runtimeID {
	case "antigravity":
		body := prompt
		if nativeID == "" {
			body = sysPrompt + "\n\n---\nUser request:\n" + prompt
		}
		args := []string{"--output-format", "stream-json"}
		switch permission {
		case "read-only":
			args = append(args, "--mode", "auto", "--sandbox", "--settings", buildAgyReadOnlySettingsJSON(configDir))
		case "full-access":
			args = append(args, "--mode", "auto", "--dangerously-skip-permissions")
			if strings.TrimSpace(configDir) != "" {
				args = append(args, "--settings", strings.TrimSpace(configDir))
			}
		default:
			extraAllow := []string{"mcp(everyones-game/*)"}
			if absWorkdir := strings.TrimSpace(workdir); absWorkdir != "" {
				extraAllow = append(extraAllow, "write_file("+filepath.Clean(absWorkdir)+")")
			}
			args = append(args, "--mode", "auto", "--sandbox", "--settings", buildAgySettingsJSON(configDir, extraAllow, nil))
		}
		if nativeID != "" {
			args = append(args, "--resume", nativeID)
		}
		if strings.TrimSpace(model) != "" {
			args = append(args, "--model", strings.TrimSpace(model))
		}
		args = append(args, "-p="+body)
		cmd = exec.CommandContext(ctx, execPath, args...)
	case "claude":
		var permArgs []string
		switch permission {
		case "read-only":
			permArgs = []string{"--permission-mode", "plan"}
		case "full-access":
			permArgs = []string{"--permission-mode", "bypassPermissions", "--allow-dangerously-skip-permissions"}
		default:
			permArgs = []string{"--permission-mode", "acceptEdits"}
		}
		args := append([]string{
			"-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
		}, permArgs...)
		args = append(args, "--append-system-prompt", sysPrompt)
		if nativeID != "" {
			args = append(args, "--resume", nativeID)
		}
		if strings.TrimSpace(model) != "" {
			args = append(args, "--model", strings.TrimSpace(model))
		}
		mcpConfigPath := filepath.Join(workdir, ".mcp.json")
		if info, err := os.Stat(mcpConfigPath); err == nil && !info.IsDir() {
			args = append(args, "--mcp-config", mcpConfigPath)
		}
		cmd = exec.CommandContext(ctx, execPath, args...)
		env := append(os.Environ(),
			"CLAUDE_CODE_ENTRYPOINT=everyones-game-workbench",
			"CLAUDE_CODE_DISABLE_ARTIFACT=1",
			"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1",
			"CLAUDE_CODE_DISABLE_CRON=1",
		)
		if strings.TrimSpace(configDir) != "" {
			env = append(env, "CLAUDE_CONFIG_DIR="+strings.TrimSpace(configDir))
		}
		cmd.Env = env
		stdinPayload = prompt
	case "codex":
		sandbox := "workspace-write"
		switch permission {
		case "read-only":
			sandbox = "read-only"
		case "full-access":
			sandbox = "danger-full-access"
		}
		var args []string
		body := prompt
		if nativeID != "" {
			args = []string{"exec", "resume", "--json", "--skip-git-repo-check", "-c", `sandbox_mode="` + sandbox + `"`}
			if strings.TrimSpace(model) != "" {
				args = append(args, "-m", strings.TrimSpace(model))
			}
			args = append(args, nativeID, "-")
		} else {
			args = []string{"exec", "--json", "--skip-git-repo-check", "-C", workdir, "-s", sandbox}
			if strings.TrimSpace(model) != "" {
				args = append(args, "-m", strings.TrimSpace(model))
			}
			args = append(args, "-")
			body = sysPrompt + "\n\n---\nUser request:\n" + prompt
		}
		cmd = exec.CommandContext(ctx, execPath, args...)
		if strings.TrimSpace(configDir) != "" {
			cmd.Env = append(os.Environ(), "CODEX_HOME="+strings.TrimSpace(configDir))
		}
		stdinPayload = body
	}
	if cmd != nil {
		cmd.Dir = workdir
	}
	return cmd, stdinPayload
}

type cappedBuffer struct {
	buf bytes.Buffer
	max int
}

func (b *cappedBuffer) Write(p []byte) (int, error) {
	if b.max <= 0 {
		return len(p), nil
	}
	rem := b.max - b.buf.Len()
	if rem > 0 {
		if len(p) > rem {
			b.buf.Write(p[:rem])
		} else {
			b.buf.Write(p)
		}
	}
	return len(p), nil
}

func (b *cappedBuffer) String() string {
	return b.buf.String()
}


func (svc *Service) RegisterRoutes(mux *http.ServeMux, requireLocal func(http.ResponseWriter, *http.Request, bool) bool, rootDir func() string) {
	svc.requireLocal = requireLocal
	svc.rootDir = rootDir
	mux.HandleFunc("GET /api/v1/workbench/runtimes", svc.handleGetRuntimes)
	mux.HandleFunc("PUT /api/v1/workbench/runtimes/{id}", svc.handlePutRuntime)
	mux.HandleFunc("GET /api/v1/workbench/sessions", svc.handleGetSessions)
	mux.HandleFunc("DELETE /api/v1/workbench/sessions/{id}", svc.handleDeleteSession)
	mux.HandleFunc("POST /api/v1/workbench/chat/stream", svc.handleChatStream)
	mux.HandleFunc("POST /api/v1/workbench/chat/abort", svc.handleChatAbort)
	mux.HandleFunc("POST /api/v1/workbench/verify", svc.handleRunVerify)
	mux.HandleFunc("GET /api/v1/workbench/skills/health", svc.handleGetSkillsHealth)
}

func writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}

func writeError(w http.ResponseWriter, status int, code, message string) {
	writeJSON(w, status, map[string]any{"error": map[string]any{"code": code, "message": message}})
}

func randomHex(n int) string {
	b := make([]byte, n)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}

func decodeJSON(w http.ResponseWriter, r *http.Request, dst any) error {
	r.Body = http.MaxBytesReader(w, r.Body, 64<<10)
	dec := json.NewDecoder(r.Body)
	dec.DisallowUnknownFields()
	return dec.Decode(dst)
}

func writeAtomicJSON(path string, payload any) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	raw, err := json.MarshalIndent(payload, "", "  ")
	if err != nil {
		return err
	}
	raw = append(raw, '\n')
	tmp, err := os.CreateTemp(filepath.Dir(path), ".tmp-*.json")
	if err != nil {
		return err
	}
	tmpPath := tmp.Name()
	if _, err := tmp.Write(raw); err != nil {
		_ = tmp.Close()
		_ = os.Remove(tmpPath)
		return err
	}
	if err := tmp.Close(); err != nil {
		_ = os.Remove(tmpPath)
		return err
	}
	return os.Rename(tmpPath, path)
}
