package workbenchai

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"time"
)

var secretPrefixRe = regexp.MustCompile(`(?i)\b(sk-[a-z0-9_-]{8,}|ghp_[a-z0-9]{8,}|github_pat_[a-z0-9_]{8,}|AKIA[0-9A-Z]{8,}|AIza[0-9A-Za-z_-]{8,}|xox[bp]-[0-9A-Za-z-]{8,}|Bearer\s+[A-Za-z0-9._-]{8,})`)

// ScrubSecrets redacts common API key / token prefixes from text.
func ScrubSecrets(s string) string {
	return secretPrefixRe.ReplaceAllString(s, "[REDACTED]")
}

// RegisterHandoffRoutes mounts Fresh-Chat handoff endpoints onto mux.
func (svc *Service) RegisterHandoffRoutes(mux *http.ServeMux, provider ProjectProvider) {
	mux.HandleFunc("GET /api/v1/projects/{id}/ai/handoffs", func(w http.ResponseWriter, r *http.Request) {
		svc.handleProjectListHandoffs(w, r, provider)
	})
	mux.HandleFunc("POST /api/v1/projects/{id}/ai/sessions/{session_id}/handoff", func(w http.ResponseWriter, r *http.Request) {
		svc.handleProjectCreateHandoff(w, r, provider)
	})
}

func handoffsDir(projectPath string) string {
	return filepath.Join(projectPath, ".studio", "handoffs")
}

// LoadProjectContextBlock reads <project>/workspace/context/{brief.md,goals.md,style.md,preferences.md}
// and returns a combined context block truncated to maxChars.
func LoadProjectContextBlock(projectPath string, maxChars int) string {
	files := []struct {
		name  string
		label string
		note  string
	}{
		{
			"brief.md",
			"Game Brief & Keep/Avoid Guardrails",
			"IMPORTANT: Never violate any Keep or Avoid guardrail items defined in this brief.",
		},
		{"goals.md", "Project Goals", ""},
		{"style.md", "Style Guide", ""},
		{"preferences.md", "Preferences", ""},
	}
	var b strings.Builder
	for _, f := range files {
		p := filepath.Join(projectPath, "workspace", "context", f.name)
		raw, err := os.ReadFile(p)
		if err != nil {
			continue
		}
		text := strings.TrimSpace(string(raw))
		if text == "" {
			continue
		}
		if b.Len() > 0 {
			b.WriteString("\n\n")
		}
		fmt.Fprintf(&b, "### %s (%s)\n", f.label, f.name)
		if f.note != "" {
			fmt.Fprintf(&b, "%s\n", f.note)
		}
		b.WriteString(text)
	}
	out := b.String()
	if maxChars > 0 && len(out) > maxChars {
		out = out[:maxChars]
	}
	return out
}

func (svc *Service) handleProjectListHandoffs(w http.ResponseWriter, r *http.Request, provider ProjectProvider) {
	if !provider.RequireLocal(w, r, false) {
		return
	}
	id := strings.TrimSpace(r.PathValue("id"))
	proj, ok := provider.GetProject(id)
	if !ok {
		writeError(w, http.StatusNotFound, "not_found", "project not found")
		return
	}
	dir := handoffsDir(proj.Path)
	entries, err := os.ReadDir(dir)
	if err != nil {
		if os.IsNotExist(err) {
			writeJSON(w, http.StatusOK, map[string]any{"handoffs": []HandoffMeta{}})
			return
		}
		writeError(w, http.StatusInternalServerError, "io_error", err.Error())
		return
	}
	var list []HandoffMeta
	for _, ent := range entries {
		if ent.IsDir() || !strings.HasSuffix(ent.Name(), ".md") {
			continue
		}
		info, err := ent.Info()
		if err != nil {
			continue
		}
		raw, _ := os.ReadFile(filepath.Join(dir, ent.Name()))
		summary := ""
		for _, line := range strings.Split(string(raw), "\n") {
			t := strings.TrimSpace(line)
			if t != "" && !strings.HasPrefix(t, "#") {
				summary = t
				if len(summary) > 160 {
					summary = summary[:160]
				}
				break
			}
		}
		list = append(list, HandoffMeta{
			ID:        strings.TrimSuffix(ent.Name(), ".md"),
			FileName:  ent.Name(),
			RelPath:   filepath.ToSlash(filepath.Join(".studio", "handoffs", ent.Name())),
			CreatedAt: info.ModTime().UTC().Format(time.RFC3339),
			Summary:   summary,
		})
	}
	sort.Slice(list, func(i, j int) bool {
		if list[i].FileName != list[j].FileName {
			return list[i].FileName > list[j].FileName
		}
		return list[i].CreatedAt > list[j].CreatedAt
	})
	if list == nil {
		list = []HandoffMeta{}
	}
	writeJSON(w, http.StatusOK, map[string]any{"handoffs": list})
}

func (svc *Service) handleProjectCreateHandoff(w http.ResponseWriter, r *http.Request, provider ProjectProvider) {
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

	var req struct {
		Mode string `json:"mode"`
	}
	if r.Body != nil {
		_ = json.NewDecoder(r.Body).Decode(&req)
	}
	mode := strings.TrimSpace(req.Mode)
	if mode == "" {
		mode = "auto"
	}
	if mode != "auto" && mode != "deterministic" {
		writeError(w, http.StatusBadRequest, "bad_request", "mode must be auto or deterministic")
		return
	}

	projSessMu.Lock()
	sessions, err := loadProjectSessions(proj.Path)
	projSessMu.Unlock()
	if err != nil {
		writeError(w, http.StatusInternalServerError, "io_error", err.Error())
		return
	}

	var src *projectAISession
	for _, s := range sessions {
		if s.ID == sessID {
			src = s
			break
		}
	}
	if src == nil {
		writeError(w, http.StatusNotFound, "not_found", "session not found")
		return
	}

	var md string
	usedMode := "deterministic"
	if mode == "auto" && (src.Runtime == "claude" || src.Runtime == "codex") {
		if cliMD, ok := tryCLIHandoff(r.Context(), proj.Path, src); ok {
			md = ScrubSecrets(cliMD)
			usedMode = "auto"
		}
	}
	if md == "" {
		md = buildDeterministicHandoff(proj, src)
	}

	ts := time.Now().UTC().Format("20060102-150405")
	slug := sanitizeHandoffSlug(src.Title)
	if slug == "" {
		slug = "session"
	}
	fileName := fmt.Sprintf("%s-%s.md", ts, slug)
	relPath := filepath.ToSlash(filepath.Join(".studio", "handoffs", fileName))
	absPath := filepath.Join(proj.Path, ".studio", "handoffs", fileName)
	if err := writeAtomicFile(absPath, []byte(md)); err != nil {
		writeError(w, http.StatusInternalServerError, "io_error", err.Error())
		return
	}

	now := time.Now().UTC().Format(time.RFC3339)
	newSess := &projectAISession{
		ID:                  "sess-" + randomHex(6),
		ProjectID:           proj.ID,
		Title:               "Handoff: " + src.Title,
		Runtime:             src.Runtime,
		Permission:          src.Permission,
		Model:               src.Model,
		Sector:              src.Sector,
		TargetID:            src.TargetID,
		HandoffFromSessionID: src.ID,
		HandoffPath:         relPath,
		Messages:            []aiMessage{},
		UpdatedAt:           now,
	}

	projSessMu.Lock()
	sessions, _ = loadProjectSessions(proj.Path)
	sessions = append(sessions, newSess)
	_ = saveProjectSessions(proj.Path, sessions)
	projSessMu.Unlock()

	meta := HandoffMeta{
		ID:        strings.TrimSuffix(fileName, ".md"),
		SessionID: newSess.ID,
		FileName:  fileName,
		RelPath:   relPath,
		Mode:      usedMode,
		CreatedAt: now,
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"ok":      true,
		"handoff": meta,
		"session": newSess,
	})
}

func tryCLIHandoff(parentCtx context.Context, projectPath string, src *projectAISession) (string, bool) {
	execPath, err := exec.LookPath(src.Runtime)
	if err != nil {
		return "", false
	}
	ctx, cancel := context.WithTimeout(parentCtx, 15*time.Second)
	defer cancel()

	prompt := "Summarize the current session state, key decisions, modified files, and next steps as a concise '# Handoff' markdown document."
	var args []string
	switch src.Runtime {
	case "claude":
		args = []string{"-p", prompt}
		if src.Model != "" {
			args = append(args, "--model", src.Model)
		}
	case "codex":
		args = []string{"exec", prompt}
		if src.Model != "" {
			args = append(args, "-m", src.Model)
		}
	default:
		return "", false
	}

	cmd := exec.CommandContext(ctx, execPath, args...)
	cmd.Dir = projectPath
	out, err := cmd.Output()
	if err != nil {
		return "", false
	}
	text := strings.TrimSpace(string(out))
	if text == "" {
		return "", false
	}
	if !strings.HasPrefix(text, "# Handoff") {
		text = "# Handoff\n\n" + text
	}
	return text, true
}

func buildDeterministicHandoff(proj ProjectInfo, src *projectAISession) string {
	var b strings.Builder
	fmt.Fprintf(&b, "# Handoff\n\n")
	fmt.Fprintf(&b, "- **Project**: %s (`%s`)\n", proj.Name, proj.ID)
	fmt.Fprintf(&b, "- **Source Session**: `%s`\n", src.ID)
	fmt.Fprintf(&b, "- **Runtime**: `%s`\n", src.Runtime)
	if src.SnapshotID != "" {
		fmt.Fprintf(&b, "- **Latest Snapshot**: `%s`\n", src.SnapshotID)
	}
	b.WriteString("\n## Recent Messages\n\n")
	msgs := src.Messages
	if len(msgs) > 8 {
		msgs = msgs[len(msgs)-8:]
	}
	if len(msgs) == 0 {
		b.WriteString("_No messages recorded._\n")
	} else {
		for _, m := range msgs {
			text := ScrubSecrets(strings.TrimSpace(m.Text))
			if len(text) > 300 {
				text = text[:300] + "..."
			}
			fmt.Fprintf(&b, "- **%s**: %s\n", m.Role, strings.ReplaceAll(text, "\n", " "))
		}
	}

	b.WriteString("\n## File Activity\n\n")
	activity, _ := LoadProjectFileActivity(proj.Path)
	if len(activity) == 0 {
		b.WriteString("_No file activity recorded._\n")
	} else {
		if len(activity) > 15 {
			activity = activity[len(activity)-15:]
		}
		for _, a := range activity {
			fmt.Fprintf(&b, "- `%s` (%s)\n", a.Path, a.Mode)
		}
	}

	b.WriteString("\n## Workspace Cards\n\n")
	wsDir := filepath.Join(proj.Path, "workspace")
	var cards []string
	_ = filepath.WalkDir(wsDir, func(path string, d os.DirEntry, err error) error {
		if err != nil || d.IsDir() {
			return nil
		}
		if strings.HasSuffix(d.Name(), ".md") || strings.HasSuffix(d.Name(), ".json") {
			if rel, rerr := filepath.Rel(proj.Path, path); rerr == nil {
				cards = append(cards, filepath.ToSlash(rel))
			}
		}
		return nil
	})
	if len(cards) == 0 {
		b.WriteString("_No workspace cards found._\n")
	} else {
		sort.Strings(cards)
		if len(cards) > 20 {
			cards = cards[:20]
		}
		for _, c := range cards {
			fmt.Fprintf(&b, "- `%s`\n", c)
		}
	}
	return b.String()
}

func sanitizeHandoffSlug(s string) string {
	s = strings.ToLower(strings.TrimSpace(s))
	var b strings.Builder
	prevDash := false
	for _, r := range s {
		if (r >= 'a' && r <= 'z') || (r >= '0' && r <= '9') {
			b.WriteRune(r)
			prevDash = false
		} else if !prevDash && b.Len() > 0 {
			b.WriteByte('-')
			prevDash = true
		}
		if b.Len() >= 32 {
			break
		}
	}
	return strings.Trim(b.String(), "-")
}

func writeAtomicFile(path string, data []byte) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	tmp, err := os.CreateTemp(filepath.Dir(path), ".tmp-*")
	if err != nil {
		return err
	}
	tmpName := tmp.Name()
	if _, err := tmp.Write(data); err != nil {
		_ = tmp.Close()
		_ = os.Remove(tmpName)
		return err
	}
	if err := tmp.Close(); err != nil {
		_ = os.Remove(tmpName)
		return err
	}
	return os.Rename(tmpName, path)
}
