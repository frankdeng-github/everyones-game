package gateway

import (
	"bufio"
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"time"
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

type aiUsage struct {
	InputTokens     int     `json:"input_tokens,omitempty"`
	OutputTokens    int     `json:"output_tokens,omitempty"`
	CacheReadTokens int     `json:"cache_read_tokens,omitempty"`
	CostUSD         float64 `json:"cost_usd,omitempty"`
}

type aiToolRecord struct {
	ID            string `json:"id"`
	Name          string `json:"name"`
	Summary       string `json:"summary,omitempty"`
	OutputSummary string `json:"output_summary,omitempty"`
	Status        string `json:"status"`
}

type aiMessage struct {
	ID         string         `json:"id"`
	Role       string         `json:"role"`
	Text       string         `json:"text"`
	Thinking   string         `json:"thinking,omitempty"`
	Tools      []aiToolRecord `json:"tools,omitempty"`
	Usage      *aiUsage       `json:"usage,omitempty"`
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

type aiStreamEvent struct {
	Type            string        `json:"type"`
	SessionID       string        `json:"session_id,omitempty"`
	MessageID       string        `json:"message_id,omitempty"`
	Delta           string        `json:"delta,omitempty"`
	NativeSessionID string        `json:"native_session_id,omitempty"`
	Tool            *aiToolRecord `json:"tool,omitempty"`
	Usage           *aiUsage      `json:"usage,omitempty"`
	Error           string        `json:"error,omitempty"`
}

type workbenchAIService struct {
	stateDir    string
	mu          sync.Mutex
	sessions    map[string]*aiSession
	cancels     map[string]context.CancelFunc
	runtimeMu   sync.Mutex
	cachedRT    []aiRuntimeInfo
	cachedDefRT string
}

func newWorkbenchAIService(stateDir string) *workbenchAIService {
	svc := &workbenchAIService{
		stateDir: strings.TrimSpace(stateDir),
		sessions: make(map[string]*aiSession),
		cancels:  make(map[string]context.CancelFunc),
	}
	svc.loadSessionsFromDisk()
	return svc
}

func (svc *workbenchAIService) runtimesConfigPath() string {
	if svc.stateDir == "" {
		return ""
	}
	return filepath.Join(svc.stateDir, "runtimes.json")
}

func (svc *workbenchAIService) sessionsFilePath() string {
	if svc.stateDir == "" {
		return ""
	}
	return filepath.Join(svc.stateDir, "sessions.json")
}

func (svc *workbenchAIService) readRuntimeOverrides() map[string]aiRuntimeOverride {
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

func (svc *workbenchAIService) writeRuntimeOverrides(overrides map[string]aiRuntimeOverride) error {
	p := svc.runtimesConfigPath()
	if p == "" {
		return nil
	}
	return atomicWriteJSON(p, overrides)
}

func (svc *workbenchAIService) loadSessionsFromDisk() {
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

func (svc *workbenchAIService) saveSessionsToDiskLocked() {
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
	_ = atomicWriteJSON(p, list)
}

func atomicWriteJSON(targetPath string, v any) error {
	if err := os.MkdirAll(filepath.Dir(targetPath), 0o755); err != nil {
		return err
	}
	raw, err := json.MarshalIndent(v, "", "  ")
	if err != nil {
		return err
	}
	tmp, err := os.CreateTemp(filepath.Dir(targetPath), filepath.Base(targetPath)+".tmp-*")
	if err != nil {
		return err
	}
	tmpName := tmp.Name()
	if _, err := tmp.Write(raw); err != nil {
		_ = tmp.Close()
		_ = os.Remove(tmpName)
		return err
	}
	if err := tmp.Close(); err != nil {
		_ = os.Remove(tmpName)
		return err
	}
	return os.Rename(tmpName, targetPath)
}

func isValidRuntimeID(id string) bool {
	return id == "antigravity" || id == "claude" || id == "codex"
}

func isValidPermissionProfile(perm string) bool {
	return perm == "read-only" || perm == "workspace-write" || perm == "full-access"
}

func parseAgyModelsOutput(raw string) []aiModelOption {
	var models []aiModelOption
	for _, line := range strings.Split(raw, "\n") {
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
			if id != "" {
				models = append(models, aiModelOption{ID: id, Label: label})
			}
			continue
		}
		fields := strings.Fields(trimmed)
		if len(fields) == 0 {
			continue
		}
		id := fields[0]
		label := id
		if len(fields) > 1 {
			label = strings.Join(fields[1:], " ")
		}
		models = append(models, aiModelOption{ID: id, Label: label})
	}
	return models
}

func (svc *workbenchAIService) getRuntimes(forceRefresh bool) ([]aiRuntimeInfo, string) {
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
					mCtx, mCancel := context.WithTimeout(context.Background(), 5*time.Second)
					mOut, mErr := exec.CommandContext(mCtx, resolved, "models").Output()
					mCancel()
					if mErr == nil {
						info.AvailableModels = parseAgyModelsOutput(string(mOut))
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

func (s *Server) handleGetRuntimes(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, false) {
		return
	}
	_ = http.NewResponseController(w).SetWriteDeadline(time.Now().Add(20 * time.Second))
	refresh := r.URL.Query().Get("refresh") == "1" || r.URL.Query().Get("refresh") == "true"
	runtimes, def := s.ai.getRuntimes(refresh)
	writeJSON(w, http.StatusOK, map[string]any{
		"runtimes":        runtimes,
		"default_runtime": def,
	})
}

func (s *Server) handlePutRuntime(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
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

	overrides := s.ai.readRuntimeOverrides()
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
	if err := s.ai.writeRuntimeOverrides(overrides); err != nil {
		writeError(w, http.StatusInternalServerError, "save_runtime_failed", err.Error())
		return
	}

	runtimes, def := s.ai.getRuntimes(true)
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

func (s *Server) handleGetSessions(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, false) {
		return
	}
	s.ai.mu.Lock()
	list := make([]aiSession, 0, len(s.ai.sessions))
	for _, sess := range s.ai.sessions {
		cp := *sess
		cp.Messages = append([]aiMessage(nil), sess.Messages...)
		list = append(list, cp)
	}
	s.ai.mu.Unlock()
	sort.Slice(list, func(i, j int) bool {
		return list[i].UpdatedAt > list[j].UpdatedAt
	})
	writeJSON(w, http.StatusOK, map[string]any{"sessions": list})
}

func (s *Server) handleDeleteSession(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	id := strings.TrimSpace(r.PathValue("id"))
	if id == "" {
		writeError(w, http.StatusBadRequest, "bad_request", "session id is required")
		return
	}
	s.ai.mu.Lock()
	if cancel, ok := s.ai.cancels[id]; ok && cancel != nil {
		cancel()
		delete(s.ai.cancels, id)
	}
	_, existed := s.ai.sessions[id]
	delete(s.ai.sessions, id)
	s.ai.saveSessionsToDiskLocked()
	s.ai.mu.Unlock()
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "deleted": existed})
}

func (s *Server) handleChatAbort(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	var req struct {
		SessionID string `json:"session_id"`
	}
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	s.ai.mu.Lock()
	cancel, ok := s.ai.cancels[req.SessionID]
	s.ai.mu.Unlock()
	if ok && cancel != nil {
		cancel()
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "aborted": ok})
}

func (s *Server) handleRunVerify(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	_ = http.NewResponseController(w).SetWriteDeadline(time.Now().Add(70 * time.Second))
	ctx, cancel := context.WithTimeout(r.Context(), 60*time.Second)
	defer cancel()

	cmd := exec.CommandContext(ctx, "/usr/bin/python3", filepath.Join(s.cfg.WorkbenchRoot, "scripts", "verify.py"), "--fast")
	cmd.Dir = s.cfg.WorkbenchRoot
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

func (s *Server) handleChatStream(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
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

	runtimes, defRuntime := s.ai.getRuntimes(false)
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

	// Lift HTTP server WriteTimeout for long-running SSE streaming.
	_ = http.NewResponseController(w).SetWriteDeadline(time.Time{})

	w.Header().Set("Content-Type", "text/event-stream; charset=utf-8")
	w.Header().Set("Cache-Control", "no-cache")
	w.Header().Set("Connection", "keep-alive")
	w.Header().Set("X-Accel-Buffering", "no")

	flusher, _ := w.(http.Flusher)

	sessID := strings.TrimSpace(req.SessionID)
	if sessID == "" {
		sessID = "wb-" + aiRandomHex(6)
	}
	userMsgID := "msg-" + aiRandomHex(5)
	asstMsgID := "msg-" + aiRandomHex(5)
	nowStr := time.Now().Format(time.RFC3339)

	s.ai.mu.Lock()
	sess, exists := s.ai.sessions[sessID]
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
		s.ai.sessions[sessID] = sess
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
	s.ai.saveSessionsToDiskLocked()
	s.ai.mu.Unlock()

	ctx, cancel := context.WithCancel(r.Context())
	s.ai.mu.Lock()
	s.ai.cancels[sessID] = cancel
	s.ai.mu.Unlock()

	var writeMu sync.Mutex
	pingStop := make(chan struct{})
	go func() {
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
		s.ai.mu.Lock()
		delete(s.ai.cancels, sessID)
		if cur, ok := s.ai.sessions[sessID]; ok {
			cur.Running = false
			cur.UpdatedAt = time.Now().Format(time.RFC3339)
			s.ai.saveSessionsToDiskLocked()
		}
		s.ai.mu.Unlock()
	}()

	emit := func(ev aiStreamEvent) {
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

	emit(aiStreamEvent{Type: "session", NativeSessionID: nativeID})

	sysPrompt := "You are the AI assistant inside Everyone's Game Workbench (" + s.cfg.WorkbenchRoot + "). " +
		"The user works in the Web Workbench and does NOT need to open Godot Editor manually. " +
		"You can inspect and edit all workbench sectors via `everyones-game` MCP tools (`eg_*`, `art_*`, `godot_*`) or direct file edits: " +
		"blocks (data/blocks.json), items (data/items.json), recipes (data/recipes.json), entities (data/entities.json), biomes (data/biomes.json), maps (data/maps/*.json), structures (data/structures/*.json), workbench config (data/workbench.json), sprites/icons (assets/sprites/, assets/icons/items/, assets/manifest.json), Godot scenes/scripts (godot/scenes/*.tscn, godot/scripts/*.gd), Rust crates (rust/crates/), and Go services (services/multiplayer/). " +
		"When Godot Editor (:18085) is closed, `godot_get_scene_tree`, `godot_add_node`, `godot_update_node_properties`, `godot_delete_node`, `godot_reimport_assets`, and `godot_get_runtime_errors` automatically run via Godot 4.8 headless fallback and save `.tscn` files directly. " +
		"For missing art or icons, call `art_scan_gaps` (or `python3 tools/assets/create_art_bridge.py scan`) and generate via CreateArt (`art_enqueue_create_art` + `art_sync_create_art` or `art_generate_via_gateway`). " +
		"After editing data/code, run `python3 scripts/verify.py --fast` (or `./scripts/verify.sh --full` when modifying Godot scenes/scripts or Rust crates). Reply concisely in Chinese."

	cmd, stdinPayload := buildAICommand(ctx, runtimeID, selectedRT.Path, s.cfg.WorkbenchRoot, permission, model, selectedRT.ConfigDir, nativeID, sysPrompt, prompt)
	stdoutPipe, err := cmd.StdoutPipe()
	if err != nil {
		emit(aiStreamEvent{Type: "error", Error: err.Error()})
		emit(aiStreamEvent{Type: "done"})
		return
	}
	var stderrBuf bytes.Buffer
	cmd.Stderr = &stderrBuf

	if stdinPayload != "" {
		cmd.Stdin = strings.NewReader(stdinPayload)
	}

	turnStart := time.Now()
	if err := cmd.Start(); err != nil {
		emit(aiStreamEvent{Type: "error", Error: err.Error()})
		emit(aiStreamEvent{Type: "done"})
		return
	}

	var textOut strings.Builder
	var thinkOut strings.Builder
	tools := make([]aiToolRecord, 0)
	toolIdx := make(map[string]int)
	var streamErr string
	var lastUsage *aiUsage
	newNativeID := nativeID

	recordEvent := func(ev aiStreamEvent) {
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

	agyP := &antigravityStreamParser{}
	claudeP := &claudeStreamParser{}
	codexP := &codexStreamParser{}

	scanner := bufio.NewScanner(stdoutPipe)
	scanner.Buffer(make([]byte, 64*1024), 2*1024*1024)
	for scanner.Scan() {
		line := scanner.Text()
		var events []aiStreamEvent
		switch runtimeID {
		case "antigravity":
			events = agyP.handleLine(line)
		case "claude":
			events = claudeP.handleLine(line)
		case "codex":
			events = codexP.handleLine(line)
		}
		for _, ev := range events {
			recordEvent(ev)
		}
	}

	waitErr := cmd.Wait()
	if waitErr != nil && streamErr == "" && ctx.Err() == nil {
		msg := strings.TrimSpace(stderrBuf.String())
		if msg == "" {
			msg = waitErr.Error()
		}
		streamErr = msg
		emit(aiStreamEvent{Type: "error", Error: msg})
	}

	s.ai.mu.Lock()
	if cur, ok := s.ai.sessions[sessID]; ok {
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
	s.ai.mu.Unlock()

	emit(aiStreamEvent{Type: "done", NativeSessionID: newNativeID})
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

func buildAgyReadOnlySettingsJSON(configDir string) string {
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
	perms["allow"] = mergeList(perms["allow"], agyReadOnlyAllowRules)
	perms["deny"] = mergeList(perms["deny"], agyReadOnlyDenyRules)
	base["permissions"] = perms
	b, _ := json.Marshal(base)
	return string(b)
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
			args = append(args, "--mode", "auto", "--sandbox")
			if strings.TrimSpace(configDir) != "" {
				args = append(args, "--settings", strings.TrimSpace(configDir))
			}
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

type antigravityStreamParser struct {
	streamedText bool
	startedSteps map[string]bool
	stepSummary  map[string]string
}

func summarizeAgyStep(step map[string]any) string {
	for _, k := range []string{"command", "path", "file_path", "target_file", "query", "summary", "title"} {
		if v, ok := step[k].(string); ok && strings.TrimSpace(v) != "" {
			s := strings.TrimSpace(v)
			if len(s) > 140 {
				s = s[:140] + "…"
			}
			return k + ": " + s
		}
	}
	var params map[string]any
	if ti, ok := step["tool_info"].(map[string]any); ok {
		params, _ = ti["parameters"].(map[string]any)
	}
	if params == nil {
		params, _ = step["args"].(map[string]any)
	}
	if params != nil {
		for _, k := range []string{"CommandLine", "Path", "TargetFile", "file_path", "path", "command", "DirectoryPath", "Query", "query", "Pattern"} {
			if v, ok := params[k].(string); ok && strings.TrimSpace(v) != "" {
				s := strings.TrimSpace(v)
				if len(s) > 140 {
					s = s[:140] + "…"
				}
				return k + ": " + s
			}
		}
		if b, err := json.Marshal(params); err == nil {
			s := string(b)
			if len(s) > 140 {
				s = s[:140] + "…"
			}
			return s
		}
	}
	return ""
}

func extractAgyStepOutput(step map[string]any) string {
	for _, k := range []string{"output", "error"} {
		if v, ok := step[k].(string); ok && strings.TrimSpace(v) != "" {
			return strings.TrimSpace(v)
		}
	}
	if ti, ok := step["tool_info"].(map[string]any); ok {
		for _, k := range []string{"output", "error"} {
			if v, ok := ti[k].(string); ok && strings.TrimSpace(v) != "" {
				return strings.TrimSpace(v)
			}
		}
		if errObj, ok := ti["error"].(map[string]any); ok {
			if msg, ok := errObj["message"].(string); ok && strings.TrimSpace(msg) != "" {
				return strings.TrimSpace(msg)
			}
		}
	}
	return ""
}

func (p *antigravityStreamParser) handleLine(line string) []aiStreamEvent {
	trimmed := strings.TrimSpace(line)
	if trimmed == "" {
		return nil
	}
	var payload map[string]any
	if err := json.Unmarshal([]byte(trimmed), &payload); err != nil {
		return nil
	}
	if p.startedSteps == nil {
		p.startedSteps = map[string]bool{}
		p.stepSummary = map[string]string{}
	}
	var out []aiStreamEvent
	if cid, ok := payload["conversation_id"].(string); ok && cid != "" {
		out = append(out, aiStreamEvent{Type: "native_session", NativeSessionID: cid})
	}
	evType, _ := payload["event"].(string)
	if evType == "" {
		evType, _ = payload["type"].(string)
	}
	switch evType {
	case "step_update":
		step, _ := payload["step_update"].(map[string]any)
		if step == nil {
			return out
		}
		if cid, ok := step["conversation_id"].(string); ok && cid != "" {
			out = append(out, aiStreamEvent{Type: "native_session", NativeSessionID: cid})
		}
		if td, ok := step["text_delta"].(string); ok && td != "" {
			p.streamedText = true
			out = append(out, aiStreamEvent{Type: "text_delta", Delta: td})
		}
		if th, ok := step["thinking_delta"].(string); ok && th != "" {
			out = append(out, aiStreamEvent{Type: "thinking_delta", Delta: th})
		} else if th, ok := step["thought_delta"].(string); ok && th != "" {
			out = append(out, aiStreamEvent{Type: "thinking_delta", Delta: th})
		}
		stepType, _ := step["step_type"].(string)
		state, _ := step["state"].(string)
		if stepType != "" && stepType != "user_input" && stepType != "agent_response" {
			toolName, _ := step["tool_name"].(string)
			if toolName == "" {
				toolName = stepType
			}
			stepID := fmt.Sprintf("step-%v", step["step_index"])
			summary := summarizeAgyStep(step)
			if !p.startedSteps[stepID] || (summary != "" && summary != p.stepSummary[stepID] && state != "DONE" && state != "ERROR" && state != "FAILED" && state != "CANCELLED") {
				p.startedSteps[stepID] = true
				if summary != "" {
					p.stepSummary[stepID] = summary
				}
				out = append(out, aiStreamEvent{Type: "tool_start", Tool: &aiToolRecord{ID: stepID, Name: toolName, Summary: p.stepSummary[stepID], Status: "running"}})
			}
			if state == "DONE" || state == "ERROR" || state == "FAILED" || state == "CANCELLED" {
				st := "done"
				if state != "DONE" {
					st = "error"
				}
				outText := extractAgyStepOutput(step)
				if len(outText) > 200 {
					outText = outText[:200]
				}
				out = append(out, aiStreamEvent{Type: "tool_end", Tool: &aiToolRecord{ID: stepID, Name: toolName, Summary: p.stepSummary[stepID], OutputSummary: outText, Status: st}})
			}
		}
		if u, ok := step["usage"].(map[string]any); ok {
			out = append(out, aiStreamEvent{Type: "usage", Usage: parseUsageMap(u, 0)})
		}
	case "result":
		res, _ := payload["result"].(map[string]any)
		if res == nil {
			return out
		}
		if cid, ok := res["conversation_id"].(string); ok && cid != "" {
			out = append(out, aiStreamEvent{Type: "native_session", NativeSessionID: cid})
		}
		if u, ok := res["usage"].(map[string]any); ok {
			out = append(out, aiStreamEvent{Type: "usage", Usage: parseUsageMap(u, 0)})
		}
		status, _ := res["status"].(string)
		status = strings.ToUpper(status)
		respText, _ := res["response"].(string)
		var denied []string
		if rawDenied, ok := res["denied_actions"].([]any); ok {
			for _, d := range rawDenied {
				if dm, ok := d.(map[string]any); ok {
					if dn, _ := dm["display_name"].(string); dn != "" {
						denied = append(denied, dn)
					} else if act, _ := dm["action"].(string); act != "" {
						denied = append(denied, act)
					}
				}
			}
		}
		if status != "" && status != "SUCCESS" && status != "OK" {
			errMsg, _ := res["error"].(string)
			if errMsg == "" {
				errMsg = "Antigravity finished with status " + status
			}
			out = append(out, aiStreamEvent{Type: "error", Error: errMsg})
		} else if len(denied) > 0 && !p.streamedText && strings.TrimSpace(respText) == "" {
			out = append(out, aiStreamEvent{Type: "error", Error: "Antigravity CLI denied headless permissions (" + strings.Join(denied, ", ") + ") and produced no output"})
		} else if !p.streamedText && respText != "" {
			p.streamedText = true
			out = append(out, aiStreamEvent{Type: "text_delta", Delta: respText})
		}
	case "error":
		if errStr, ok := payload["error"].(string); ok && errStr != "" {
			out = append(out, aiStreamEvent{Type: "error", Error: errStr})
		} else if errObj, ok := payload["error"].(map[string]any); ok {
			if msg, _ := errObj["message"].(string); msg != "" {
				out = append(out, aiStreamEvent{Type: "error", Error: msg})
			}
		} else if msg, ok := payload["message"].(string); ok && msg != "" {
			out = append(out, aiStreamEvent{Type: "error", Error: msg})
		}
	}
	return out
}

func parseAntigravityLine(line string, hasStreamedText bool) []aiStreamEvent {
	p := &antigravityStreamParser{streamedText: hasStreamedText}
	return p.handleLine(line)
}

type claudeStreamParser struct {
	streamedText     bool
	streamedThinking bool
	emittedTools     map[string]bool
}

func summarizeClaudeInput(input any) string {
	obj, ok := input.(map[string]any)
	if !ok || obj == nil {
		return ""
	}
	for _, k := range []string{"command", "file_path", "path", "pattern", "query", "description"} {
		if v, ok := obj[k].(string); ok && strings.TrimSpace(v) != "" {
			s := strings.TrimSpace(v)
			if len(s) > 140 {
				s = s[:140] + "…"
			}
			return k + ": " + s
		}
	}
	if b, err := json.Marshal(obj); err == nil {
		s := string(b)
		if s == "{}" {
			return ""
		}
		if len(s) > 140 {
			s = s[:140] + "…"
		}
		return s
	}
	return ""
}

func (p *claudeStreamParser) handleLine(line string) []aiStreamEvent {
	trimmed := strings.TrimSpace(line)
	if trimmed == "" {
		return nil
	}
	var payload map[string]any
	if err := json.Unmarshal([]byte(trimmed), &payload); err != nil {
		return nil
	}
	if p.emittedTools == nil {
		p.emittedTools = map[string]bool{}
	}
	var out []aiStreamEvent
	if sid, ok := payload["session_id"].(string); ok && sid != "" {
		out = append(out, aiStreamEvent{Type: "native_session", NativeSessionID: sid})
	}
	evType, _ := payload["type"].(string)
	switch evType {
	case "stream_event":
		ev, _ := payload["event"].(map[string]any)
		if ev == nil {
			return out
		}
		innerType, _ := ev["type"].(string)
		switch innerType {
		case "content_block_delta":
			delta, _ := ev["delta"].(map[string]any)
			if delta != nil {
				dt, _ := delta["type"].(string)
				if dt == "text_delta" {
					if t, ok := delta["text"].(string); ok && t != "" {
						p.streamedText = true
						out = append(out, aiStreamEvent{Type: "text_delta", Delta: t})
					}
				} else if dt == "thinking_delta" {
					if t, ok := delta["thinking"].(string); ok && t != "" {
						p.streamedThinking = true
						out = append(out, aiStreamEvent{Type: "thinking_delta", Delta: t})
					}
				}
			}
		case "content_block_start":
			blk, _ := ev["content_block"].(map[string]any)
			if blk != nil && blk["type"] == "tool_use" {
				id, _ := blk["id"].(string)
				name, _ := blk["name"].(string)
				if id != "" && name != "" && !p.emittedTools[id] {
					p.emittedTools[id] = true
					out = append(out, aiStreamEvent{Type: "tool_start", Tool: &aiToolRecord{ID: id, Name: name, Summary: summarizeClaudeInput(blk["input"]), Status: "running"}})
				}
			}
		}
	case "assistant":
		msg, _ := payload["message"].(map[string]any)
		if msg == nil {
			return out
		}
		content, _ := msg["content"].([]any)
		for _, item := range content {
			blk, _ := item.(map[string]any)
			if blk == nil {
				continue
			}
			bt, _ := blk["type"].(string)
			switch bt {
			case "text":
				if !p.streamedText {
					if t, ok := blk["text"].(string); ok && t != "" {
						p.streamedText = true
						out = append(out, aiStreamEvent{Type: "text_delta", Delta: t})
					}
				}
			case "thinking":
				if !p.streamedThinking {
					if t, ok := blk["thinking"].(string); ok && t != "" {
						p.streamedThinking = true
						out = append(out, aiStreamEvent{Type: "thinking_delta", Delta: t})
					}
				}
			case "tool_use":
				id, _ := blk["id"].(string)
				name, _ := blk["name"].(string)
				summary := summarizeClaudeInput(blk["input"])
				if id != "" && name != "" && (!p.emittedTools[id] || summary != "") {
					p.emittedTools[id] = true
					out = append(out, aiStreamEvent{Type: "tool_start", Tool: &aiToolRecord{ID: id, Name: name, Summary: summary, Status: "running"}})
				}
			}
		}
	case "user":
		msg, _ := payload["message"].(map[string]any)
		if msg == nil {
			return out
		}
		content, _ := msg["content"].([]any)
		for _, item := range content {
			blk, _ := item.(map[string]any)
			if blk == nil || blk["type"] != "tool_result" {
				continue
			}
			toolID, _ := blk["tool_use_id"].(string)
			if toolID == "" {
				continue
			}
			isErr, _ := blk["is_error"].(bool)
			st := "done"
			if isErr {
				st = "error"
			}
			rawText := ""
			switch c := blk["content"].(type) {
			case string:
				rawText = c
			case []any:
				var parts []string
				for _, sub := range c {
					if sm, ok := sub.(map[string]any); ok {
						if txt, ok := sm["text"].(string); ok && txt != "" {
							parts = append(parts, txt)
						}
					}
				}
				rawText = strings.Join(parts, "\n")
			}
			rawText = strings.TrimSpace(rawText)
			if len(rawText) > 200 {
				rawText = rawText[:200]
			}
			out = append(out, aiStreamEvent{Type: "tool_end", Tool: &aiToolRecord{ID: toolID, OutputSummary: rawText, Status: st}})
		}
	case "result":
		if u, ok := payload["usage"].(map[string]any); ok {
			cost, _ := payload["total_cost_usd"].(float64)
			out = append(out, aiStreamEvent{Type: "usage", Usage: parseUsageMap(u, cost)})
		}
		if isErr, _ := payload["is_error"].(bool); isErr {
			errMsg, _ := payload["result"].(string)
			if strings.TrimSpace(errMsg) == "" {
				errMsg = "Claude Code returned an error result"
			}
			out = append(out, aiStreamEvent{Type: "error", Error: strings.TrimSpace(errMsg)})
		} else if !p.streamedText {
			if r, ok := payload["result"].(string); ok && r != "" {
				p.streamedText = true
				out = append(out, aiStreamEvent{Type: "text_delta", Delta: r})
			}
		}
	}
	return out
}

func parseClaudeLine(line string, hasStreamedText bool) []aiStreamEvent {
	p := &claudeStreamParser{streamedText: hasStreamedText}
	return p.handleLine(line)
}

type codexStreamParser struct {
	itemText     map[string]string
	startedTools map[string]bool
}

func (p *codexStreamParser) emitIncremental(key, fullText, evType string) []aiStreamEvent {
	if p.itemText == nil {
		p.itemText = map[string]string{}
	}
	prev := p.itemText[key]
	if fullText == prev {
		return nil
	}
	delta := fullText
	if strings.HasPrefix(fullText, prev) {
		delta = fullText[len(prev):]
	}
	p.itemText[key] = fullText
	if delta == "" {
		return nil
	}
	return []aiStreamEvent{{Type: evType, Delta: delta}}
}

func (p *codexStreamParser) handleLine(line string) []aiStreamEvent {
	trimmed := strings.TrimSpace(line)
	if trimmed == "" {
		return nil
	}
	var payload map[string]any
	if err := json.Unmarshal([]byte(trimmed), &payload); err != nil {
		return nil
	}
	if p.startedTools == nil {
		p.startedTools = map[string]bool{}
	}
	var out []aiStreamEvent
	evType, _ := payload["type"].(string)
	switch evType {
	case "thread.started":
		if tid, ok := payload["thread_id"].(string); ok && tid != "" {
			out = append(out, aiStreamEvent{Type: "native_session", NativeSessionID: tid})
		}
	case "item.started", "item.updated", "item.completed":
		item, _ := payload["item"].(map[string]any)
		if item == nil {
			return out
		}
		itemType, _ := item["type"].(string)
		id, _ := item["id"].(string)
		if id == "" {
			id = "item"
		}
		switch itemType {
		case "agent_message":
			if t, ok := item["text"].(string); ok {
				out = append(out, p.emitIncremental(id, t, "text_delta")...)
			}
		case "reasoning":
			if t, ok := item["text"].(string); ok {
				out = append(out, p.emitIncremental("reason:"+id, t, "thinking_delta")...)
			}
		case "command_execution":
			cmdStr, _ := item["command"].(string)
			if len(cmdStr) > 140 {
				cmdStr = cmdStr[:140]
			}
			if !p.startedTools[id] {
				p.startedTools[id] = true
				out = append(out, aiStreamEvent{Type: "tool_start", Tool: &aiToolRecord{ID: id, Name: "command_execution", Summary: cmdStr, Status: "running"}})
			}
			if evType == "item.completed" {
				st := "done"
				if ec, ok := item["exit_code"].(float64); ok && int(ec) != 0 {
					st = "error"
				}
				aggOut, _ := item["aggregated_output"].(string)
				aggOut = strings.TrimSpace(aggOut)
				if len(aggOut) > 200 {
					aggOut = aggOut[:200]
				}
				out = append(out, aiStreamEvent{Type: "tool_end", Tool: &aiToolRecord{ID: id, Name: "command_execution", Summary: cmdStr, OutputSummary: aggOut, Status: st}})
			}
		case "file_change":
			changes, _ := item["changes"].([]any)
			var paths []string
			for _, c := range changes {
				if cm, ok := c.(map[string]any); ok {
					if cp, ok := cm["path"].(string); ok && cp != "" {
						paths = append(paths, cp)
					}
				}
			}
			summary := strings.Join(paths, ", ")
			if len(summary) > 140 {
				summary = summary[:140]
			}
			if !p.startedTools[id] {
				p.startedTools[id] = true
				out = append(out, aiStreamEvent{Type: "tool_start", Tool: &aiToolRecord{ID: id, Name: "file_change", Summary: summary, Status: "running"}})
			}
			if evType == "item.completed" {
				st := "done"
				if item["status"] == "failed" {
					st = "error"
				}
				out = append(out, aiStreamEvent{Type: "tool_end", Tool: &aiToolRecord{ID: id, Name: "file_change", Summary: summary, OutputSummary: summary, Status: st}})
			}
		}
	case "turn.completed":
		if u, ok := payload["usage"].(map[string]any); ok {
			out = append(out, aiStreamEvent{Type: "usage", Usage: parseUsageMap(u, 0)})
		}
	case "turn.failed", "error":
		errMsg := ""
		if s, ok := payload["error"].(string); ok && s != "" {
			errMsg = s
		} else if em, ok := payload["error"].(map[string]any); ok {
			errMsg, _ = em["message"].(string)
		} else if m, ok := payload["message"].(string); ok {
			errMsg = m
		}
		if errMsg == "" {
			errMsg = "Codex turn failed"
		}
		out = append(out, aiStreamEvent{Type: "error", Error: errMsg})
	}
	return out
}

func parseCodexLine(line string) []aiStreamEvent {
	p := &codexStreamParser{}
	return p.handleLine(line)
}

func parseUsageMap(u map[string]any, costUSD float64) *aiUsage {
	res := &aiUsage{CostUSD: costUSD}
	if v, ok := u["input_tokens"].(float64); ok {
		res.InputTokens = int(v)
	}
	if v, ok := u["output_tokens"].(float64); ok {
		res.OutputTokens = int(v)
	}
	if v, ok := u["cache_read_tokens"].(float64); ok {
		res.CacheReadTokens = int(v)
	} else if v, ok := u["cache_read_input_tokens"].(float64); ok {
		res.CacheReadTokens = int(v)
	} else if v, ok := u["cached_input_tokens"].(float64); ok {
		res.CacheReadTokens = int(v)
	}
	return res
}

func aiRandomHex(nBytes int) string {
	b := make([]byte, nBytes)
	if _, err := rand.Read(b); err != nil {
		return "000000"
	}
	return hex.EncodeToString(b)
}

var _ = io.Discard
