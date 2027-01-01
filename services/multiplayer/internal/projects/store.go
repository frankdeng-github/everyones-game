package projects

import (
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"time"
)

// ProjectRecord represents a registered everyones-game project.
type ProjectRecord struct {
	ID              string `json:"id"`
	Name            string `json:"name"`
	Path            string `json:"path"`
	ExtendsBasePack bool   `json:"extends_base_pack"`
	ActiveMap       string `json:"active_map,omitempty"`
	LastOpenedAt    string `json:"last_opened_at"`
	InRepo          bool   `json:"in_repo,omitempty"`
}

// DefaultUserProjectsDir returns the isolated directory outside the engine git repo
// where user-created projects are stored by default.
func DefaultUserProjectsDir() string {
	if custom := strings.TrimSpace(os.Getenv("EG_USER_PROJECTS_DIR")); custom != "" {
		return custom
	}
	if xdg := strings.TrimSpace(os.Getenv("XDG_DATA_HOME")); xdg != "" {
		return filepath.Join(xdg, "everyones-game", "projects")
	}
	if home, err := os.UserHomeDir(); err == nil && home != "" {
		return filepath.Join(home, ".local", "share", "everyones-game", "projects")
	}
	return filepath.Join(os.TempDir(), "everyones-game-projects")
}

type projectManifest struct {
	SchemaVersion   int    `json:"schema_version"`
	ID              string `json:"id"`
	Name            string `json:"name"`
	Description     string `json:"description,omitempty"`
	Namespace       string `json:"namespace,omitempty"`
	ExtendsBasePack bool   `json:"extends_base_pack"`
	ActiveMap       string `json:"active_map,omitempty"`
}

// Service manages the multi-project registry, snapshots, and project HTTP APIs.
type Service struct {
	workbenchRoot string
	stateDir      string
	repoRoot      string
	logger        *slog.Logger

	mu       sync.RWMutex
	projects map[string]*ProjectRecord

	schemaMu    sync.Mutex
	schemaCache []byte

	// Optional override for testing CLI invocations.
	cliRunner    func(ctx context.Context, args ...string) (stdout []byte, stderr []byte, exitCode int, err error)
	exportRunner func(ctx context.Context, args ...string) (stdout []byte, stderr []byte, exitCode int, err error)
}

// NewService creates a projects Service, loading persisted projects and auto-discovering sample_project.
func NewService(workbenchRoot, stateDir string, logger *slog.Logger) *Service {
	if logger == nil {
		logger = slog.Default()
	}
	wbRoot := strings.TrimSpace(workbenchRoot)
	repoRoot := wbRoot
	svc := &Service{
		workbenchRoot: wbRoot,
		stateDir:      strings.TrimSpace(stateDir),
		repoRoot:      repoRoot,
		logger:        logger,
		projects:      make(map[string]*ProjectRecord),
	}
	svc.loadFromDisk()
	svc.autoDiscoverSampleProject()
	return svc
}

// RepoRoot returns the repository root path (used for base-pack and MCP server).
func (s *Service) RepoRoot() string {
	return s.repoRoot
}

// RequireLocal enforces loopback-only access and Origin checks on mutating requests.
func (s *Service) RequireLocal(w http.ResponseWriter, r *http.Request, checkOrigin bool) bool {
	if !isLoopbackRequest(r) {
		writeError(w, http.StatusForbidden, "forbidden", "project endpoints are restricted to loopback")
		return false
	}
	if checkOrigin {
		if origin := strings.TrimSpace(r.Header.Get("Origin")); origin != "" {
			if !strings.HasPrefix(origin, "http://127.0.0.1:") &&
				!strings.HasPrefix(origin, "http://localhost:") &&
				origin != "http://127.0.0.1" &&
				origin != "http://localhost" {
				writeError(w, http.StatusForbidden, "forbidden_origin", "cross-origin mutation rejected")
				return false
			}
		}
	}
	return true
}

func isLoopbackRequest(r *http.Request) bool {
	host, _, err := net.SplitHostPort(strings.TrimSpace(r.RemoteAddr))
	if err != nil {
		host = strings.TrimSpace(r.RemoteAddr)
	}
	ip := net.ParseIP(host)
	return ip != nil && ip.IsLoopback()
}

// RegisterRoutes mounts all /api/v1/projects endpoints onto mux.
func (s *Service) RegisterRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/projects", s.handleListProjects)
	mux.HandleFunc("POST /api/v1/projects", s.handleCreateProject)
	mux.HandleFunc("POST /api/v1/projects/open", s.handleOpenProject)
	mux.HandleFunc("DELETE /api/v1/projects/{id}", s.handleDeleteProject)
	mux.HandleFunc("GET /api/v1/projects/{id}/manifest", s.handleGetManifest)
	mux.HandleFunc("GET /api/v1/projects/{id}/schemas", s.handleGetSchemas)
	mux.HandleFunc("POST /api/v1/projects/{id}/validate", s.handleValidateProject)
	mux.HandleFunc("GET /api/v1/projects/export/templates", s.handleGetExportTemplates)
	mux.HandleFunc("GET /api/v1/export/templates", s.handleGetExportTemplates)
	mux.HandleFunc("POST /api/v1/projects/{id}/export", s.handleExportProject)
	mux.HandleFunc("GET /api/v1/projects/{id}/snapshots", s.handleListSnapshots)
	mux.HandleFunc("POST /api/v1/projects/{id}/snapshots", s.handleCreateSnapshot)
	mux.HandleFunc("POST /api/v1/projects/{id}/snapshots/{snap_id}/restore", s.handleRestoreSnapshot)
}

// GetProject returns a copy of the ProjectRecord for the given ID, or nil if not found.
func (s *Service) GetProject(id string) (*ProjectRecord, bool) {
	s.mu.RLock()
	defer s.mu.RUnlock()
	rec, ok := s.projects[id]
	if !ok {
		return nil, false
	}
	cp := *rec
	cp.InRepo = s.isInsideRepo(cp.Path)
	return &cp, true
}

func (s *Service) isInsideRepo(p string) bool {
	if s.repoRoot == "" || p == "" {
		return false
	}
	absRepo, err1 := filepath.Abs(s.repoRoot)
	absPath, err2 := filepath.Abs(p)
	if err1 != nil || err2 != nil {
		return false
	}
	rel, err := filepath.Rel(absRepo, absPath)
	if err != nil {
		return false
	}
	return rel == "." || (rel != ".." && !strings.HasPrefix(rel, ".."+string(filepath.Separator)))
}

func (s *Service) projectsFilePath() string {
	if s.stateDir == "" {
		return ""
	}
	return filepath.Join(s.stateDir, "projects.json")
}

func (s *Service) loadFromDisk() {
	p := s.projectsFilePath()
	if p == "" {
		return
	}
	data, err := os.ReadFile(p)
	if err != nil {
		return
	}
	var list []*ProjectRecord
	if err := json.Unmarshal(data, &list); err != nil {
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, rec := range list {
		if rec != nil && rec.ID != "" && rec.Path != "" {
			s.projects[rec.ID] = rec
		}
	}
}

func (s *Service) saveToDiskLocked() error {
	p := s.projectsFilePath()
	if p == "" {
		return nil
	}
	if err := os.MkdirAll(filepath.Dir(p), 0o755); err != nil {
		return err
	}
	list := make([]*ProjectRecord, 0, len(s.projects))
	for _, rec := range s.projects {
		list = append(list, rec)
	}
	sort.Slice(list, func(i, j int) bool {
		return list[i].LastOpenedAt > list[j].LastOpenedAt
	})
	data, err := json.MarshalIndent(list, "", "  ")
	if err != nil {
		return err
	}
	return writeFileAtomic(p, data, 0o644)
}

func (s *Service) autoDiscoverSampleProject() {
	if s.workbenchRoot == "" {
		return
	}
	sampleDir := filepath.Join(s.workbenchRoot, "sample_project")
	manifestPath := filepath.Join(sampleDir, "project.json")
	data, err := os.ReadFile(manifestPath)
	if err != nil {
		return
	}
	var m projectManifest
	if err := json.Unmarshal(data, &m); err != nil {
		return
	}
	absSample, err := filepath.Abs(sampleDir)
	if err != nil {
		absSample = sampleDir
	}

	s.mu.Lock()
	defer s.mu.Unlock()
	for _, rec := range s.projects {
		if filepath.Clean(rec.Path) == filepath.Clean(absSample) {
			return
		}
	}
	id := strings.TrimSpace(m.ID)
	if id == "" {
		id = "sample_project"
	}
	if _, exists := s.projects[id]; exists {
		return
	}
	name := strings.TrimSpace(m.Name)
	if name == "" {
		name = "Sample Project"
	}
	s.projects[id] = &ProjectRecord{
		ID:              id,
		Name:            name,
		Path:            absSample,
		ExtendsBasePack: m.ExtendsBasePack,
		ActiveMap:       m.ActiveMap,
		LastOpenedAt:    time.Now().UTC().Format(time.RFC3339),
	}
	_ = s.saveToDiskLocked()
}

func (s *Service) handleListProjects(w http.ResponseWriter, r *http.Request) {
	if !s.RequireLocal(w, r, false) {
		return
	}
	s.mu.RLock()
	list := make([]ProjectRecord, 0, len(s.projects))
	for _, rec := range s.projects {
		cp := *rec
		cp.InRepo = s.isInsideRepo(cp.Path)
		list = append(list, cp)
	}
	s.mu.RUnlock()
	sort.Slice(list, func(i, j int) bool {
		return list[i].LastOpenedAt > list[j].LastOpenedAt
	})
	writeJSON(w, http.StatusOK, map[string]any{"projects": list})
}

func (s *Service) handleCreateProject(w http.ResponseWriter, r *http.Request) {
	if !s.RequireLocal(w, r, true) {
		return
	}
	var req struct {
		ID       string `json:"id"`
		Name     string `json:"name"`
		Path     string `json:"path"`
		Template string `json:"template"`
	}
	if err := decodeJSON(r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	req.Path = strings.TrimSpace(req.Path)
	req.Name = strings.TrimSpace(req.Name)
	req.Template = strings.TrimSpace(req.Template)
	id := strings.TrimSpace(req.ID)
	if id != "" && (id == "." || id == ".." || strings.ContainsAny(id, `/\`)) {
		writeError(w, http.StatusBadRequest, "bad_request", "invalid project id")
		return
	}
	if id == "" && req.Name != "" {
		id = slugify(req.Name)
	}
	if req.Path == "" {
		if id == "" && req.Name == "" {
			writeError(w, http.StatusBadRequest, "bad_request", "path or name/id is required")
			return
		}
		if id == "" {
			id = "proj-" + randomHex(4)
		}
		req.Path = filepath.Join(DefaultUserProjectsDir(), id)
	}
	absPath, err := filepath.Abs(req.Path)
	if err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", "invalid path")
		return
	}
	if req.Name == "" {
		req.Name = filepath.Base(absPath)
	}
	if id == "" {
		id = slugify(req.Name)
	}
	if id == "" {
		id = "proj-" + randomHex(4)
	}

	if req.Template == "" {
		req.Template = "blank"
	}
	if req.Template != "blank" && req.Template != "sample_project" {
		writeError(w, http.StatusBadRequest, "bad_request", "template must be 'blank' or 'sample_project'")
		return
	}

	if err := os.MkdirAll(absPath, 0o755); err != nil {
		writeError(w, http.StatusInternalServerError, "io_error", err.Error())
		return
	}

	var manifest projectManifest
	if req.Template == "sample_project" {
		if s.workbenchRoot == "" {
			writeError(w, http.StatusBadRequest, "bad_request", "workbenchRoot not configured for sample_project template")
			return
		}
		sampleDir := filepath.Join(s.workbenchRoot, "sample_project")
		if err := copyDirFiltered(sampleDir, absPath); err != nil {
			writeError(w, http.StatusInternalServerError, "io_error", fmt.Sprintf("copy sample_project: %v", err))
			return
		}
		manifest = projectManifest{
			SchemaVersion:   3,
			ID:              id,
			Name:            req.Name,
			Description:     "Created from sample_project",
			Namespace:       id,
			ExtendsBasePack: true,
			ActiveMap:       "sunlit_grove",
		}
	} else {
		manifest = projectManifest{
			SchemaVersion:   3,
			ID:              id,
			Name:            req.Name,
			Namespace:       id,
			ExtendsBasePack: true,
			ActiveMap:       "default",
		}
	}

	mBytes, err := json.MarshalIndent(manifest, "", "  ")
	if err != nil {
		writeError(w, http.StatusInternalServerError, "io_error", err.Error())
		return
	}
	if err := writeFileAtomic(filepath.Join(absPath, "project.json"), mBytes, 0o644); err != nil {
		writeError(w, http.StatusInternalServerError, "io_error", err.Error())
		return
	}

	rec := &ProjectRecord{
		ID:              id,
		Name:            req.Name,
		Path:            absPath,
		ExtendsBasePack: manifest.ExtendsBasePack,
		ActiveMap:       manifest.ActiveMap,
		LastOpenedAt:    time.Now().UTC().Format(time.RFC3339),
		InRepo:          s.isInsideRepo(absPath),
	}

	s.mu.Lock()
	s.projects[rec.ID] = rec
	err = s.saveToDiskLocked()
	s.mu.Unlock()
	if err != nil {
		writeError(w, http.StatusInternalServerError, "io_error", err.Error())
		return
	}
	writeJSON(w, http.StatusCreated, rec)
}

func (s *Service) handleOpenProject(w http.ResponseWriter, r *http.Request) {
	if !s.RequireLocal(w, r, true) {
		return
	}
	var req struct {
		Path string `json:"path"`
	}
	if err := decodeJSON(r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	req.Path = strings.TrimSpace(req.Path)
	if req.Path == "" {
		writeError(w, http.StatusBadRequest, "bad_request", "path is required")
		return
	}
	absPath, err := filepath.Abs(req.Path)
	if err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", "invalid path")
		return
	}
	info, err := os.Stat(absPath)
	if err != nil || !info.IsDir() {
		writeError(w, http.StatusNotFound, "not_found", "project directory does not exist")
		return
	}

	manifestPath := filepath.Join(absPath, "project.json")
	mBytes, err := os.ReadFile(manifestPath)
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_project", "missing project.json in directory")
		return
	}
	var m projectManifest
	if err := json.Unmarshal(mBytes, &m); err != nil {
		writeError(w, http.StatusBadRequest, "invalid_project", "invalid project.json")
		return
	}

	id := strings.TrimSpace(m.ID)
	if id == "" {
		id = slugify(filepath.Base(absPath))
	}
	if id == "" {
		id = "proj-" + randomHex(4)
	}
	name := strings.TrimSpace(m.Name)
	if name == "" {
		name = filepath.Base(absPath)
	}

	now := time.Now().UTC().Format(time.RFC3339)
	s.mu.Lock()
	var rec *ProjectRecord
	for _, existing := range s.projects {
		if filepath.Clean(existing.Path) == filepath.Clean(absPath) {
			rec = existing
			break
		}
	}
	if rec == nil {
		rec = &ProjectRecord{
			ID:   id,
			Path: absPath,
		}
		s.projects[id] = rec
	}
	rec.Name = name
	rec.ExtendsBasePack = m.ExtendsBasePack
	rec.ActiveMap = m.ActiveMap
	rec.LastOpenedAt = now
	err = s.saveToDiskLocked()
	cp := *rec
	cp.InRepo = s.isInsideRepo(cp.Path)
	s.mu.Unlock()

	if err != nil {
		writeError(w, http.StatusInternalServerError, "io_error", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, cp)
}

func (s *Service) handleDeleteProject(w http.ResponseWriter, r *http.Request) {
	if !s.RequireLocal(w, r, true) {
		return
	}
	id := strings.TrimSpace(r.PathValue("id"))
	if id == "" {
		writeError(w, http.StatusBadRequest, "bad_request", "project id required")
		return
	}
	s.mu.Lock()
	_, ok := s.projects[id]
	if ok {
		delete(s.projects, id)
		_ = s.saveToDiskLocked()
	}
	s.mu.Unlock()
	if !ok {
		writeError(w, http.StatusNotFound, "not_found", "project not found")
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "id": id})
}

func (s *Service) handleGetManifest(w http.ResponseWriter, r *http.Request) {
	if !s.RequireLocal(w, r, false) {
		return
	}
	id := strings.TrimSpace(r.PathValue("id"))
	rec, ok := s.GetProject(id)
	if !ok {
		writeError(w, http.StatusNotFound, "not_found", "project not found")
		return
	}
	data, err := os.ReadFile(filepath.Join(rec.Path, "project.json"))
	if err != nil {
		writeError(w, http.StatusNotFound, "not_found", "project.json not found")
		return
	}
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(data)
}

func (s *Service) handleGetSchemas(w http.ResponseWriter, r *http.Request) {
	if !s.RequireLocal(w, r, false) {
		return
	}
	id := strings.TrimSpace(r.PathValue("id"))
	if _, ok := s.GetProject(id); !ok {
		writeError(w, http.StatusNotFound, "not_found", "project not found")
		return
	}

	s.schemaMu.Lock()
	cached := s.schemaCache
	s.schemaMu.Unlock()
	if len(cached) > 0 {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write(cached)
		return
	}

	stdout, stderr, exitCode, err := s.runSchemaCLI(r.Context(), "export-schemas")
	if err != nil || exitCode != 0 {
		msg := strings.TrimSpace(string(stderr))
		if err != nil && msg == "" {
			msg = err.Error()
		}
		writeError(w, http.StatusInternalServerError, "schema_export_failed", msg)
		return
	}

	s.schemaMu.Lock()
	s.schemaCache = stdout
	s.schemaMu.Unlock()

	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(stdout)
}

func (s *Service) handleValidateProject(w http.ResponseWriter, r *http.Request) {
	if !s.RequireLocal(w, r, true) {
		return
	}
	id := strings.TrimSpace(r.PathValue("id"))
	rec, ok := s.GetProject(id)
	if !ok {
		writeError(w, http.StatusNotFound, "not_found", "project not found")
		return
	}
	args := []string{"validate", "--project", rec.Path}
	if s.repoRoot != "" {
		basePack := filepath.Join(s.repoRoot, "data")
		if info, err := os.Stat(basePack); err == nil && info.IsDir() {
			args = append(args, "--base-pack", basePack)
		}
	}
	stdout, stderr, exitCode, err := s.runSchemaCLI(r.Context(), args...)
	valid := err == nil && exitCode == 0
	writeJSON(w, http.StatusOK, map[string]any{
		"valid":     valid,
		"exit_code": exitCode,
		"stdout":    string(stdout),
		"stderr":    string(stderr),
	})
}

func (s *Service) runSchemaCLI(ctx context.Context, args ...string) ([]byte, []byte, int, error) {
	if s.cliRunner != nil {
		return s.cliRunner(ctx, args...)
	}
	var cmd *exec.Cmd
	if bin, err := exec.LookPath("voxel-schema-cli"); err == nil {
		cmd = exec.CommandContext(ctx, bin, args...)
	} else if s.repoRoot != "" {
		relBin := filepath.Join(s.repoRoot, "rust", "target", "release", "voxel-schema-cli")
		dbgBin := filepath.Join(s.repoRoot, "rust", "target", "debug", "voxel-schema-cli")
		if _, err := os.Stat(relBin); err == nil {
			cmd = exec.CommandContext(ctx, relBin, args...)
		} else if _, err := os.Stat(dbgBin); err == nil {
			cmd = exec.CommandContext(ctx, dbgBin, args...)
		} else {
			cargoArgs := append([]string{"run", "--quiet", "--manifest-path", filepath.Join(s.repoRoot, "rust", "Cargo.toml"), "-p", "voxel-schema-cli", "--"}, args...)
			cmd = exec.CommandContext(ctx, "cargo", cargoArgs...)
		}
	} else {
		return nil, nil, 1, errors.New("voxel-schema-cli not found")
	}

	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	err := cmd.Run()
	exitCode := 0
	if err != nil {
		var exitErr *exec.ExitError
		if errors.As(err, &exitErr) {
			exitCode = exitErr.ExitCode()
		} else {
			exitCode = 1
		}
	}
	return stdout.Bytes(), stderr.Bytes(), exitCode, err
}

func writeFileAtomic(path string, data []byte, perm os.FileMode) error {
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	tmp, err := os.CreateTemp(dir, ".tmp-*")
	if err != nil {
		return err
	}
	tmpName := tmp.Name()
	if _, err := tmp.Write(data); err != nil {
		_ = tmp.Close()
		_ = os.Remove(tmpName)
		return err
	}
	if err := tmp.Chmod(perm); err != nil {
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

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeError(w http.ResponseWriter, status int, code, msg string) {
	writeJSON(w, status, map[string]string{
		"error":   code,
		"message": msg,
	})
}

func decodeJSON(r *http.Request, dst any) error {
	dec := json.NewDecoder(io.LimitReader(r.Body, 1<<20))
	return dec.Decode(dst)
}

func randomHex(nBytes int) string {
	b := make([]byte, nBytes)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}

func slugify(s string) string {
	s = strings.ToLower(strings.TrimSpace(s))
	var b strings.Builder
	lastUnderscore := false
	for _, r := range s {
		if (r >= 'a' && r <= 'z') || (r >= '0' && r <= '9') {
			b.WriteRune(r)
			lastUnderscore = false
		} else if !lastUnderscore && b.Len() > 0 {
			b.WriteByte('_')
			lastUnderscore = true
		}
	}
	return strings.Trim(b.String(), "_")
}
