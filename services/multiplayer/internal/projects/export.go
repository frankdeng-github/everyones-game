package projects

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"time"
)

type exportTemplateInfo struct {
	Platform string `json:"platform"`
	Ready    bool   `json:"ready"`
	Path     string `json:"path"`
}

type exportProjectRequest struct {
	OutDir    string `json:"out_dir"`
	Mode      string `json:"mode"`
	Platform  string `json:"platform"`
	SmokeTest bool   `json:"smoke_test"`
}

var supportedExportPlatforms = []struct {
	platform string
	relPath  string
}{
	{platform: "linux-x86_64", relPath: filepath.Join("godot", "export_templates", "linux-x86_64")},
	{platform: "windows-x86_64", relPath: filepath.Join("godot", "export_templates", "windows-x86_64")},
	{platform: "macos-universal", relPath: filepath.Join("godot", "export_templates", "macos-universal")},
}

func (s *Service) handleGetExportTemplates(w http.ResponseWriter, r *http.Request) {
	if !s.RequireLocal(w, r, false) {
		return
	}
	templates := make([]exportTemplateInfo, 0, len(supportedExportPlatforms))
	for _, item := range supportedExportPlatforms {
		p := filepath.Join(s.repoRoot, item.relPath)
		_, err := os.Stat(p)
		templates = append(templates, exportTemplateInfo{
			Platform: item.platform,
			Ready:    err == nil,
			Path:     p,
		})
	}
	writeJSON(w, http.StatusOK, map[string]any{"templates": templates})
}

func (s *Service) handleExportProject(w http.ResponseWriter, r *http.Request) {
	if !s.RequireLocal(w, r, true) {
		return
	}
	id := r.PathValue("id")
	rec, ok := s.GetProject(id)
	if !ok {
		writeError(w, http.StatusNotFound, "not_found", "project not found")
		return
	}

	var req exportProjectRequest
	if err := json.NewDecoder(r.Body).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	req.OutDir = strings.TrimSpace(req.OutDir)
	cleanOutDir, err := validateExportOutDir(rec.Path, s.stateDir, req.OutDir)
	if err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	req.OutDir = cleanOutDir

	mode := strings.TrimSpace(req.Mode)
	if mode == "" {
		mode = "game_data"
	}
	if mode != "game_data" && mode != "pck" {
		writeError(w, http.StatusBadRequest, "bad_request", "mode must be 'game_data' or 'pck'")
		return
	}

	platform := strings.TrimSpace(req.Platform)
	if platform == "" {
		platform = "linux-x86_64"
	}

	scriptPath := filepath.Join(s.repoRoot, "scripts", "export_project.py")
	args := []string{
		scriptPath,
		"--project", rec.Path,
		"--out-dir", req.OutDir,
		"--mode", mode,
		"--platform", platform,
	}
	if req.SmokeTest {
		args = append(args, "--smoke-test")
	}

	ctx, cancel := context.WithTimeout(r.Context(), 120*time.Second)
	defer cancel()

	stdout, stderr, exitCode, err := s.runExportScript(ctx, args...)
	if err != nil || exitCode != 0 {
		msg := strings.TrimSpace(string(stderr))
		if msg == "" {
			msg = strings.TrimSpace(string(stdout))
		}
		if msg == "" && err != nil {
			msg = err.Error()
		}
		if msg == "" {
			msg = fmt.Sprintf("export_project.py exited with code %d", exitCode)
		}
		writeError(w, http.StatusInternalServerError, "export_failed", msg)
		return
	}

	var parsed map[string]any
	if err := json.Unmarshal(stdout, &parsed); err == nil && parsed != nil {
		writeJSON(w, http.StatusOK, parsed)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"ok":       true,
		"project":  rec.ID,
		"out_dir":  req.OutDir,
		"mode":     mode,
		"platform": platform,
		"output":   strings.TrimSpace(string(stdout)),
	})
}

func (s *Service) runExportScript(ctx context.Context, args ...string) ([]byte, []byte, int, error) {
	if s.exportRunner != nil {
		return s.exportRunner(ctx, args...)
	}
	cmd := exec.CommandContext(ctx, "python3", args...)
	var outBuf, errBuf bytes.Buffer
	cmd.Stdout = &outBuf
	cmd.Stderr = &errBuf
	err := cmd.Run()
	exitCode := 0
	if err != nil {
		if exitErr, ok := err.(*exec.ExitError); ok {
			exitCode = exitErr.ExitCode()
		} else {
			exitCode = -1
		}
	}
	return outBuf.Bytes(), errBuf.Bytes(), exitCode, err
}

func validateExportOutDir(projectPath, stateDir, rawOutDir string) (string, error) {
	if rawOutDir == "" || !filepath.IsAbs(rawOutDir) {
		return "", fmt.Errorf("out_dir must be a non-empty absolute path")
	}
	cleanOut := filepath.Clean(rawOutDir)
	if strings.Contains(filepath.ToSlash(rawOutDir), "/../") || strings.HasSuffix(filepath.ToSlash(rawOutDir), "/..") {
		return "", fmt.Errorf("out_dir must not contain path traversal")
	}
	allowedRoots := []string{projectPath}
	if stateDir != "" {
		allowedRoots = append(allowedRoots, filepath.Join(stateDir, "exports"))
	}
	for _, root := range allowedRoots {
		if root == "" {
			continue
		}
		absRoot, err := filepath.Abs(root)
		if err != nil {
			continue
		}
		rel, err := filepath.Rel(absRoot, cleanOut)
		if err == nil && rel != ".." && !strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
			return cleanOut, nil
		}
	}
	return "", fmt.Errorf("out_dir must be inside project root or exports directory")
}
