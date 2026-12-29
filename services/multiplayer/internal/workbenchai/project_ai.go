package workbenchai

import (
	"bufio"
	"context"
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

// ProjectInfo is the minimal project metadata needed by project-scoped AI routes.
type ProjectInfo struct {
	ID   string
	Name string
	Path string
}

// ProjectProvider bridges projects.Service into workbenchai without circular imports.
type ProjectProvider interface {
	RequireLocal(w http.ResponseWriter, r *http.Request, checkOrigin bool) bool
	GetProject(id string) (ProjectInfo, bool)
	CreateSnapshot(projectID, label string) (string, error)
	RepoRoot() string
}

type projectAISession struct {
	ID              string      `json:"id"`
	ProjectID       string      `json:"project_id"`
	Title           string      `json:"title"`
	Runtime         string      `json:"runtime"`
	Permission      string      `json:"permission"`
	Model           string      `json:"model,omitempty"`
	Sector          string      `json:"sector,omitempty"`
	TargetID        string      `json:"target_id,omitempty"`
	SnapshotID      string      `json:"snapshot_id,omitempty"`
	NativeSessionID string      `json:"native_session_id,omitempty"`
	Messages        []aiMessage `json:"messages"`
	Running         bool        `json:"running"`
	UpdatedAt       string      `json:"updated_at,omitempty"`
}

var (
	projSessMu      sync.Mutex
	projCancelsMu   sync.Mutex
	projCancels     = make(map[string]context.CancelFunc)
)

// RegisterProjectRoutes mounts project-scoped AI endpoints onto mux.
func (svc *Service) RegisterProjectRoutes(mux *http.ServeMux, provider ProjectProvider) {
	mux.HandleFunc("GET /api/v1/projects/{id}/ai/sessions", func(w http.ResponseWriter, r *http.Request) {
		svc.handleProjectGetSessions(w, r, provider)
	})
	mux.HandleFunc("DELETE /api/v1/projects/{id}/ai/sessions/{session_id}", func(w http.ResponseWriter, r *http.Request) {
		svc.handleProjectDeleteSession(w, r, provider)
	})
	mux.HandleFunc("POST /api/v1/projects/{id}/ai/chat/stream", func(w http.ResponseWriter, r *http.Request) {
		svc.handleProjectChatStream(w, r, provider)
	})
	mux.HandleFunc("POST /api/v1/projects/{id}/ai/chat/abort", func(w http.ResponseWriter, r *http.Request) {
		svc.handleProjectChatAbort(w, r, provider)
	})
}

func projectSessionsPath(projectPath string) string {
	return filepath.Join(projectPath, ".studio", "sessions.json")
}

func loadProjectSessions(projectPath string) ([]*projectAISession, error) {
	p := projectSessionsPath(projectPath)
	raw, err := os.ReadFile(p)
	if err != nil {
		if os.IsNotExist(err) {
			return []*projectAISession{}, nil
		}
		return nil, err
	}
	var list []*projectAISession
	if err := json.Unmarshal(raw, &list); err != nil {
		return []*projectAISession{}, nil
	}
	return list, nil
}

func saveProjectSessions(projectPath string, list []*projectAISession) error {
	sort.Slice(list, func(i, j int) bool {
		return list[i].UpdatedAt > list[j].UpdatedAt
	})
	if len(list) > maxPersistedSessions {
		list = list[:maxPersistedSessions]
	}
	return writeAtomicJSON(projectSessionsPath(projectPath), list)
}

func (svc *Service) handleProjectGetSessions(w http.ResponseWriter, r *http.Request, provider ProjectProvider) {
	if !provider.RequireLocal(w, r, false) {
		return
	}
	id := strings.TrimSpace(r.PathValue("id"))
	proj, ok := provider.GetProject(id)
	if !ok {
		writeError(w, http.StatusNotFound, "not_found", "project not found")
		return
	}
	projSessMu.Lock()
	list, err := loadProjectSessions(proj.Path)
	projSessMu.Unlock()
	if err != nil {
		writeError(w, http.StatusInternalServerError, "io_error", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"sessions": list})
}

func (svc *Service) handleProjectDeleteSession(w http.ResponseWriter, r *http.Request, provider ProjectProvider) {
	if !provider.RequireLocal(w, r, true) {
		return
	}
	id := strings.TrimSpace(r.PathValue("id"))
	sessID := strings.TrimSpace(r.PathValue("session_id"))
	proj, ok := provider.GetProject(id)
	if !ok {
		writeError(w, http.StatusNotFound, "not_found", "project not found")
		return
	}
	projSessMu.Lock()
	defer projSessMu.Unlock()
	list, err := loadProjectSessions(proj.Path)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "io_error", err.Error())
		return
	}
	filtered := make([]*projectAISession, 0, len(list))
	found := false
	for _, s := range list {
		if s.ID == sessID {
			found = true
			continue
		}
		filtered = append(filtered, s)
	}
	if !found {
		writeError(w, http.StatusNotFound, "not_found", "session not found")
		return
	}
	if err := saveProjectSessions(proj.Path, filtered); err != nil {
		writeError(w, http.StatusInternalServerError, "io_error", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "id": sessID})
}

func (svc *Service) handleProjectChatAbort(w http.ResponseWriter, r *http.Request, provider ProjectProvider) {
	if !provider.RequireLocal(w, r, true) {
		return
	}
	id := strings.TrimSpace(r.PathValue("id"))
	if _, ok := provider.GetProject(id); !ok {
		writeError(w, http.StatusNotFound, "not_found", "project not found")
		return
	}
	var req struct {
		SessionID string `json:"session_id"`
	}
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	key := id + ":" + strings.TrimSpace(req.SessionID)
	projCancelsMu.Lock()
	cancel, ok := projCancels[key]
	projCancelsMu.Unlock()
	if ok && cancel != nil {
		cancel()
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "aborted": ok})
}

// WriteProjectMCPConfig writes <projectPath>/.studio/mcp.json pointing to everyones_game_mcp.py.
func WriteProjectMCPConfig(projectPath, repoRoot string) (string, error) {
	mcpPath := filepath.Join(projectPath, ".studio", "mcp.json")
	scriptPath := filepath.Join(repoRoot, "tools", "mcp", "everyones_game_mcp.py")
	basePack := filepath.Join(repoRoot, "data")
	cfg := map[string]any{
		"mcpServers": map[string]any{
			"everyones-game": map[string]any{
				"command": "python3",
				"args": []string{
					scriptPath,
					"--project", projectPath,
					"--base-pack", basePack,
				},
			},
		},
	}
	if err := writeAtomicJSON(mcpPath, cfg); err != nil {
		return "", err
	}
	return mcpPath, nil
}

// BuildProjectSystemPrompt builds a project-sandboxed system prompt with sector and target_id.
func BuildProjectSystemPrompt(proj ProjectInfo, sector, targetID string) string {
	var b strings.Builder
	fmt.Fprintf(&b, "You are the everyones-game AI assistant for project %q (id: %s).\n", proj.Name, proj.ID)
	fmt.Fprintf(&b, "STRICT SANDBOX RULE: You may ONLY read or modify files inside %s. Never access or modify files outside this project directory.\n", proj.Path)
	if sector != "" {
		fmt.Fprintf(&b, "Active Sector: %s\n", sector)
	}
	if targetID != "" {
		fmt.Fprintf(&b, "Active Target ID: %s\n", targetID)
	}
	return b.String()
}

func (svc *Service) handleProjectChatStream(w http.ResponseWriter, r *http.Request, provider ProjectProvider) {
	if !provider.RequireLocal(w, r, true) {
		return
	}
	id := strings.TrimSpace(r.PathValue("id"))
	proj, ok := provider.GetProject(id)
	if !ok {
		writeError(w, http.StatusNotFound, "not_found", "project not found")
		return
	}

	var req struct {
		SessionID    string `json:"session_id"`
		Prompt       string `json:"prompt"`
		Runtime      string `json:"runtime"`
		Permission   string `json:"permission"`
		Model        string `json:"model"`
		Sector       string `json:"sector"`
		TargetID     string `json:"target_id"`
		AutoSnapshot *bool  `json:"auto_snapshot"`
	}
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	req.Prompt = strings.TrimSpace(req.Prompt)
	if req.Prompt == "" {
		writeError(w, http.StatusBadRequest, "bad_request", "prompt is required")
		return
	}
	sessID := strings.TrimSpace(req.SessionID)
	if sessID == "" {
		sessID = "sess-" + randomHex(6)
	}
	runtimeID := strings.TrimSpace(req.Runtime)
	if runtimeID == "" {
		runtimeID = "claude"
	}
	perm := strings.TrimSpace(req.Permission)
	if perm == "" {
		perm = "edit"
	}
	autoSnap := true
	if req.AutoSnapshot != nil {
		autoSnap = *req.AutoSnapshot
	}

	// Lift WriteTimeout for long-running SSE stream.
	rc := http.NewResponseController(w)
	_ = rc.SetWriteDeadline(time.Time{})

	w.Header().Set("Content-Type", "text/event-stream")
	w.Header().Set("Cache-Control", "no-cache")
	w.Header().Set("Connection", "keep-alive")
	w.WriteHeader(http.StatusOK)

	emitSSE := func(payload any) {
		raw, err := json.Marshal(payload)
		if err != nil {
			return
		}
		_, _ = fmt.Fprintf(w, "data: %s\n\n", raw)
		if f, ok := w.(http.Flusher); ok {
			f.Flush()
		}
	}

	var snapID string
	if autoSnap && perm != "read-only" {
		if sid, err := provider.CreateSnapshot(proj.ID, "pre-ai"); err == nil && sid != "" {
			snapID = sid
			emitSSE(map[string]any{"type": "snapshot", "snapshot_id": snapID})
		}
	}

	repoRoot := provider.RepoRoot()
	mcpPath, err := WriteProjectMCPConfig(proj.Path, repoRoot)
	if err != nil {
		emitSSE(map[string]any{"type": "error", "error": fmt.Sprintf("failed to write mcp.json: %v", err)})
		emitSSE(map[string]any{"type": "done", "session_id": sessID})
		return
	}

	sysPrompt := BuildProjectSystemPrompt(proj, strings.TrimSpace(req.Sector), strings.TrimSpace(req.TargetID))

	ctx, cancel := context.WithCancel(r.Context())
	defer cancel()
	cancelKey := proj.ID + ":" + sessID
	projCancelsMu.Lock()
	projCancels[cancelKey] = cancel
	projCancelsMu.Unlock()
	defer func() {
		projCancelsMu.Lock()
		delete(projCancels, cancelKey)
		projCancelsMu.Unlock()
	}()

	execPath := runtimeID
	if p, err := exec.LookPath(runtimeID); err == nil {
		execPath = p
	}

	var args []string
	switch runtimeID {
	case "claude":
		args = []string{"-p", req.Prompt, "--output-format", "stream-json", "--verbose", "--mcp-config", mcpPath, "--append-system-prompt", sysPrompt}
		if req.Model != "" {
			args = append(args, "--model", req.Model)
		}
	case "codex":
		args = []string{"exec", "--json", req.Prompt}
		if req.Model != "" {
			args = append(args, "-m", req.Model)
		}
	default:
		args = []string{"-p", req.Prompt}
	}

	cmd := exec.CommandContext(ctx, execPath, args...)
	cmd.Dir = proj.Path
	cmd.Env = append(os.Environ(),
		"EG_PROJECT_ROOT="+proj.Path,
		"EG_BASE_PACK="+filepath.Join(repoRoot, "data"),
	)

	stdout, err := cmd.StdoutPipe()
	if err != nil {
		emitSSE(map[string]any{"type": "error", "error": err.Error()})
		emitSSE(map[string]any{"type": "done", "session_id": sessID})
		return
	}

	var replyText strings.Builder
	if err := cmd.Start(); err != nil {
		emitSSE(map[string]any{"type": "error", "error": err.Error()})
	} else {
		scanner := bufio.NewScanner(stdout)
		scanner.Buffer(make([]byte, 0, 64*1024), 1024*1024)
		for scanner.Scan() {
			line := scanner.Text()
			if runtimeID == "claude" {
				events := parsers.ParseClaudeLine(line, true)
				for _, ev := range events {
					if ev.Delta != "" {
						replyText.WriteString(ev.Delta)
						emitSSE(map[string]any{"type": "text", "text": ev.Delta})
					}
				}
				if len(events) > 0 {
					continue
				}
			}
			replyText.WriteString(line)
			replyText.WriteByte('\n')
			emitSSE(map[string]any{"type": "text", "text": line + "\n"})
		}
		_ = cmd.Wait()
	}

	now := time.Now().UTC().Format(time.RFC3339)
	projSessMu.Lock()
	sessions, _ := loadProjectSessions(proj.Path)
	var target *projectAISession
	for _, s := range sessions {
		if s.ID == sessID {
			target = s
			break
		}
	}
	if target == nil {
		target = &projectAISession{
			ID:        sessID,
			ProjectID: proj.ID,
			Title:     req.Prompt,
		}
		sessions = append(sessions, target)
	}
	target.Runtime = runtimeID
	target.Permission = perm
	target.Model = req.Model
	target.Sector = req.Sector
	target.TargetID = req.TargetID
	if snapID != "" {
		target.SnapshotID = snapID
	}
	target.Running = false
	target.UpdatedAt = now
	target.Messages = append(target.Messages,
		aiMessage{ID: "m-" + randomHex(4), Role: "user", Text: req.Prompt, CreatedAt: now},
		aiMessage{ID: "m-" + randomHex(4), Role: "assistant", Text: replyText.String(), Runtime: runtimeID, Model: req.Model, CreatedAt: now},
	)
	_ = saveProjectSessions(proj.Path, sessions)
	projSessMu.Unlock()

	emitSSE(map[string]any{"type": "done", "session_id": sessID, "snapshot_id": snapID})
}
