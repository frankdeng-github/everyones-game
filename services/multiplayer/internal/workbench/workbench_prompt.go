package workbench

import (
	"context"
	"encoding/json"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

func (s *Service) SetProjectResolver(fn func(projectID string) (string, bool)) {
	s.projectResolver = fn
}

func (s *Service) resolvePromptTargetRoot(w http.ResponseWriter, r *http.Request, projectID string, mutating bool) (string, bool, bool) {
	pid := strings.TrimSpace(projectID)
	if pid != "" && pid != "__repo__" {
		if !s.requireWorkbenchLocal(w, r, mutating) {
			return "", false, false
		}
		if s.projectResolver == nil {
			writeError(w, http.StatusServiceUnavailable, "project_resolver_unavailable", "project resolver is not configured")
			return "", false, false
		}
		projPath, ok := s.projectResolver(pid)
		if !ok || strings.TrimSpace(projPath) == "" {
			writeError(w, http.StatusNotFound, "project_not_found", "unknown project: "+pid)
			return "", false, false
		}
		return projPath, false, true
	}
	if mutating {
		if !s.requireRepoWrite(w, r) {
			return "", true, false
		}
	} else if !s.requireWorkbenchLocal(w, r, false) {
		return "", true, false
	}
	return s.root, true, true
}

func (s *Service) runPromptCompiler(w http.ResponseWriter, r *http.Request, args ...string) {
	scriptPath := filepath.Join(s.root, "tools", "assets", "prompt_compiler.py")
	if info, err := os.Stat(scriptPath); err != nil || info.IsDir() {
		writeError(w, http.StatusServiceUnavailable, "prompt_compiler_unavailable", "tools/assets/prompt_compiler.py not found")
		return
	}
	timeout := 15 * time.Second
	_ = http.NewResponseController(w).SetWriteDeadline(time.Now().Add(timeout + 5*time.Second))
	ctx, cancel := context.WithTimeout(r.Context(), timeout)
	defer cancel()

	cmdArgs := append([]string{scriptPath}, args...)
	cmd := exec.CommandContext(ctx, "python3", cmdArgs...)
	cmd.Dir = s.root
	out, err := cmd.CombinedOutput()
	var parsed map[string]any
	if json.Unmarshal(out, &parsed) == nil {
		if err != nil {
			writeJSON(w, http.StatusBadRequest, parsed)
			return
		}
		writeJSON(w, http.StatusOK, parsed)
		return
	}
	if err != nil {
		writeError(w, http.StatusBadGateway, "prompt_compiler_failed", strings.TrimSpace(string(out)))
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "output": strings.TrimSpace(string(out))})
}

func (s *Service) handleListStyleChipsets(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, false) {
		return
	}
	s.runPromptCompiler(w, r, "list-chipsets")
}

func (s *Service) handleApplyStyleChipset(w http.ResponseWriter, r *http.Request) {
	var req struct {
		ProjectID string         `json:"project_id"`
		ChipsetID string         `json:"chipset_id"`
		Overrides map[string]any `json:"overrides"`
	}
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	targetRoot, _, ok := s.resolvePromptTargetRoot(w, r, req.ProjectID, true)
	if !ok {
		return
	}
	cid := strings.TrimSpace(req.ChipsetID)
	if cid == "" {
		writeError(w, http.StatusBadRequest, "missing_chipset_id", "chipset_id is required")
		return
	}
	args := []string{"apply-chipset", "--root", targetRoot, "--id", cid}
	if len(req.Overrides) > 0 {
		rawOv, _ := json.Marshal(req.Overrides)
		args = append(args, "--overrides-json", string(rawOv))
	}
	s.runPromptCompiler(w, r, args...)
}

func (s *Service) handleGetPromptSpecs(w http.ResponseWriter, r *http.Request) {
	q := r.URL.Query()
	targetRoot, _, ok := s.resolvePromptTargetRoot(w, r, q.Get("project_id"), false)
	if !ok {
		return
	}
	args := []string{"get-spec", "--root", targetRoot}
	if aid := strings.TrimSpace(q.Get("asset_id")); aid != "" {
		args = append(args, "--asset-id", aid)
	}
	if kind := strings.TrimSpace(q.Get("kind")); kind != "" {
		args = append(args, "--kind", kind)
	}
	if vm := strings.TrimSpace(q.Get("view_mode")); vm != "" {
		args = append(args, "--view-mode", vm)
	}
	s.runPromptCompiler(w, r, args...)
}

func (s *Service) handlePutPromptSpec(w http.ResponseWriter, r *http.Request) {
	assetID := strings.TrimSpace(r.PathValue("asset_id"))
	if !validSlugRe.MatchString(assetID) {
		writeError(w, http.StatusBadRequest, "invalid_asset_id", "asset_id must match ^[a-z0-9_]+$")
		return
	}
	var req struct {
		ProjectID  string         `json:"project_id"`
		Spec       map[string]any `json:"spec"`
		SyncEntity bool           `json:"sync_entity"`
	}
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	targetRoot, isRepo, ok := s.resolvePromptTargetRoot(w, r, req.ProjectID, true)
	if !ok {
		return
	}
	rawSpec, err := json.Marshal(req.Spec)
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_spec", err.Error())
		return
	}
	args := []string{"upsert-spec", "--root", targetRoot, "--asset-id", assetID, "--spec-json", string(rawSpec)}
	if req.SyncEntity && isRepo {
		args = append(args, "--sync-entity")
	}
	s.runPromptCompiler(w, r, args...)
}

func (s *Service) handleCompilePrompt(w http.ResponseWriter, r *http.Request) {
	var req struct {
		ProjectID string         `json:"project_id"`
		AssetID   string         `json:"asset_id"`
		Kind      string         `json:"kind"`
		ViewMode  string         `json:"view_mode"`
		Spec      map[string]any `json:"spec"`
	}
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	targetRoot, _, ok := s.resolvePromptTargetRoot(w, r, req.ProjectID, false)
	if !ok {
		return
	}
	aid := strings.TrimSpace(req.AssetID)
	if aid == "" {
		writeError(w, http.StatusBadRequest, "missing_asset_id", "asset_id is required")
		return
	}
	args := []string{"compile", "--root", targetRoot, "--asset-id", aid}
	if k := strings.TrimSpace(req.Kind); k != "" {
		args = append(args, "--kind", k)
	}
	if vm := strings.TrimSpace(req.ViewMode); vm != "" {
		args = append(args, "--view-mode", vm)
	}
	if len(req.Spec) > 0 {
		rawSpec, _ := json.Marshal(req.Spec)
		args = append(args, "--spec-json", string(rawSpec))
	}
	s.runPromptCompiler(w, r, args...)
}
