package projects

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestMultiProjectCreateOpenUnregister(t *testing.T) {
	wbRoot := t.TempDir()
	stateDir := t.TempDir()

	// Create a sample_project in wbRoot to test auto-discovery.
	sampleDir := filepath.Join(wbRoot, "sample_project")
	if err := os.MkdirAll(sampleDir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(sampleDir, "project.json"), []byte(`{
		"schema_version": 3,
		"id": "sunlit_demo",
		"name": "Sunlit Demo",
		"extends_base_pack": true,
		"active_map": "sunlit_grove"
	}`), 0o644); err != nil {
		t.Fatal(err)
	}

	svc := NewService(wbRoot, stateDir, nil)
	mux := http.NewServeMux()
	svc.RegisterRoutes(mux)

	// 1. Auto-discovered sample_project should be listed.
	req := httptest.NewRequest("GET", "/api/v1/projects", nil)
	req.RemoteAddr = "127.0.0.1:12345"
	rr := httptest.NewRecorder()
	mux.ServeHTTP(rr, req)
	if rr.Code != http.StatusOK {
		t.Fatalf("GET /api/v1/projects = %d, want 200: %s", rr.Code, rr.Body.String())
	}
	var listResp struct {
		Projects []ProjectRecord `json:"projects"`
	}
	if err := json.Unmarshal(rr.Body.Bytes(), &listResp); err != nil {
		t.Fatal(err)
	}
	if len(listResp.Projects) != 1 || listResp.Projects[0].ID != "sunlit_demo" {
		t.Fatalf("expected auto-discovered sunlit_demo, got %+v", listResp.Projects)
	}
	if !listResp.Projects[0].InRepo {
		t.Fatalf("expected sample_project inside repo to have in_repo=true, got %+v", listResp.Projects[0])
	}

	// 1b. Creating a project without explicit path defaults outside the git repo under EG_USER_PROJECTS_DIR.
	extRoot := filepath.Join(t.TempDir(), "user_projects")
	t.Setenv("EG_USER_PROJECTS_DIR", extRoot)
	autoBody, _ := json.Marshal(map[string]string{
		"name":     "External World",
		"template": "sample_project",
	})
	req = httptest.NewRequest("POST", "/api/v1/projects", bytes.NewReader(autoBody))
	req.RemoteAddr = "127.0.0.1:12345"
	rr = httptest.NewRecorder()
	mux.ServeHTTP(rr, req)
	if rr.Code != http.StatusCreated {
		t.Fatalf("POST /api/v1/projects (auto path) = %d, want 201: %s", rr.Code, rr.Body.String())
	}
	var autoRec ProjectRecord
	if err := json.Unmarshal(rr.Body.Bytes(), &autoRec); err != nil {
		t.Fatal(err)
	}
	if autoRec.InRepo {
		t.Fatalf("expected external user project to have in_repo=false, got %+v", autoRec)
	}
	wantExtPath := filepath.Join(extRoot, "external_world")
	if filepath.Clean(autoRec.Path) != filepath.Clean(wantExtPath) {
		t.Fatalf("auto project path = %q, want %q", autoRec.Path, wantExtPath)
	}

	// 1c. Non-ASCII name without explicit path falls back to proj-<hex> under EG_USER_PROJECTS_DIR.
	cnBody, _ := json.Marshal(map[string]string{
		"name":     "我的新世界",
		"template": "blank",
	})
	req = httptest.NewRequest("POST", "/api/v1/projects", bytes.NewReader(cnBody))
	req.RemoteAddr = "127.0.0.1:12345"
	rr = httptest.NewRecorder()
	mux.ServeHTTP(rr, req)
	if rr.Code != http.StatusCreated {
		t.Fatalf("POST /api/v1/projects (cn name auto path) = %d, want 201: %s", rr.Code, rr.Body.String())
	}
	var cnRec ProjectRecord
	if err := json.Unmarshal(rr.Body.Bytes(), &cnRec); err != nil {
		t.Fatal(err)
	}
	if !strings.HasPrefix(cnRec.ID, "proj-") || cnRec.InRepo || filepath.Dir(cnRec.Path) != filepath.Clean(extRoot) {
		t.Fatalf("unexpected cn project record: %+v", cnRec)
	}

	// 1d. Path traversal in project id is rejected.
	badIDBody, _ := json.Marshal(map[string]string{
		"id":   "../escape",
		"name": "Bad",
	})
	req = httptest.NewRequest("POST", "/api/v1/projects", bytes.NewReader(badIDBody))
	req.RemoteAddr = "127.0.0.1:12345"
	rr = httptest.NewRecorder()
	mux.ServeHTTP(rr, req)
	if rr.Code != http.StatusBadRequest {
		t.Fatalf("POST /api/v1/projects (traversal id) = %d, want 400", rr.Code)
	}

	// 2. Create a blank project at an arbitrary local path.
	projDir := filepath.Join(t.TempDir(), "my_proj")
	body, _ := json.Marshal(map[string]string{
		"id":       "my_proj",
		"name":     "My Project",
		"path":     projDir,
		"template": "blank",
	})
	req = httptest.NewRequest("POST", "/api/v1/projects", bytes.NewReader(body))
	req.RemoteAddr = "127.0.0.1:12345"
	rr = httptest.NewRecorder()
	mux.ServeHTTP(rr, req)
	if rr.Code != http.StatusCreated {
		t.Fatalf("POST /api/v1/projects = %d, want 201: %s", rr.Code, rr.Body.String())
	}
	if _, err := os.Stat(filepath.Join(projDir, "project.json")); err != nil {
		t.Fatalf("expected project.json on disk: %v", err)
	}

	// 3. Unregister (DELETE) must NOT delete files on disk.
	req = httptest.NewRequest("DELETE", "/api/v1/projects/my_proj", nil)
	req.RemoteAddr = "127.0.0.1:12345"
	rr = httptest.NewRecorder()
	mux.ServeHTTP(rr, req)
	if rr.Code != http.StatusOK {
		t.Fatalf("DELETE /api/v1/projects/my_proj = %d, want 200", rr.Code)
	}
	if _, err := os.Stat(filepath.Join(projDir, "project.json")); err != nil {
		t.Fatalf("DELETE should NOT delete files on disk: %v", err)
	}

	// 4. Open existing project by path.
	openBody, _ := json.Marshal(map[string]string{"path": projDir})
	req = httptest.NewRequest("POST", "/api/v1/projects/open", bytes.NewReader(openBody))
	req.RemoteAddr = "127.0.0.1:12345"
	rr = httptest.NewRecorder()
	mux.ServeHTTP(rr, req)
	if rr.Code != http.StatusOK {
		t.Fatalf("POST /api/v1/projects/open = %d, want 200: %s", rr.Code, rr.Body.String())
	}
}

func TestSnapshotAndByteExactRestore(t *testing.T) {
	stateDir := t.TempDir()
	projDir := filepath.Join(t.TempDir(), "snap_proj")
	if err := os.MkdirAll(filepath.Join(projDir, "blocks"), 0o755); err != nil {
		t.Fatal(err)
	}
	origData := []byte(`{"id":"stone","solid":true}`)
	if err := os.WriteFile(filepath.Join(projDir, "project.json"), []byte(`{"id":"snap_proj","name":"Snap"}`), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(projDir, "blocks", "stone.json"), origData, 0o644); err != nil {
		t.Fatal(err)
	}

	svc := NewService("", stateDir, nil)
	svc.mu.Lock()
	svc.projects["snap_proj"] = &ProjectRecord{ID: "snap_proj", Name: "Snap", Path: projDir}
	svc.mu.Unlock()

	meta, err := svc.CreateSnapshot("snap_proj", "before-edit")
	if err != nil {
		t.Fatalf("CreateSnapshot: %v", err)
	}

	// Mutate existing file and add a new file.
	if err := os.WriteFile(filepath.Join(projDir, "blocks", "stone.json"), []byte(`{"corrupted":true}`), 0o644); err != nil {
		t.Fatal(err)
	}
	extraFile := filepath.Join(projDir, "blocks", "extra.json")
	if err := os.WriteFile(extraFile, []byte(`{}`), 0o644); err != nil {
		t.Fatal(err)
	}

	if err := svc.RestoreSnapshot("snap_proj", meta.ID); err != nil {
		t.Fatalf("RestoreSnapshot: %v", err)
	}

	got, err := os.ReadFile(filepath.Join(projDir, "blocks", "stone.json"))
	if err != nil {
		t.Fatal(err)
	}
	if !bytes.Equal(got, origData) {
		t.Fatalf("restored bytes mismatch: got %q, want %q", got, origData)
	}
	if _, err := os.Stat(extraFile); !os.IsNotExist(err) {
		t.Fatalf("expected extra.json to be removed after restore")
	}
}

func TestSnapshotRejectsPathEscapeAndSymlinkEscape(t *testing.T) {
	stateDir := t.TempDir()
	projDir := filepath.Join(t.TempDir(), "sec_proj")
	outsideFile := filepath.Join(t.TempDir(), "secret.txt")
	if err := os.MkdirAll(projDir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(outsideFile, []byte("secret"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(outsideFile, filepath.Join(projDir, "escape_link")); err != nil {
		t.Fatal(err)
	}

	svc := NewService("", stateDir, nil)
	svc.mu.Lock()
	svc.projects["sec_proj"] = &ProjectRecord{ID: "sec_proj", Name: "Sec", Path: projDir}
	svc.mu.Unlock()

	if _, err := svc.CreateSnapshot("sec_proj", "bad"); err == nil {
		t.Fatalf("expected CreateSnapshot to reject symlink escaping project root")
	}
	if err := svc.RestoreSnapshot("sec_proj", "../evil"); err == nil {
		t.Fatalf("expected RestoreSnapshot to reject path traversal snapID")
	}
}

func TestExportTemplatesAndProjectExportAPI(t *testing.T) {
	repoRoot := t.TempDir()
	stateDir := t.TempDir()
	projDir := filepath.Join(t.TempDir(), "exp_proj")
	if err := os.MkdirAll(projDir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(repoRoot, "godot", "export_templates", "linux-x86_64"), 0o755); err != nil {
		t.Fatal(err)
	}

	svc := NewService(repoRoot, stateDir, nil)
	svc.mu.Lock()
	svc.projects["exp_proj"] = &ProjectRecord{ID: "exp_proj", Name: "Export Proj", Path: projDir}
	svc.mu.Unlock()

	var capturedArgs []string
	svc.exportRunner = func(_ context.Context, args ...string) ([]byte, []byte, int, error) {
		capturedArgs = append([]string(nil), args...)
		return []byte(`{"ok":true,"mode":"pck","platform":"linux-x86_64"}`), nil, 0, nil
	}

	mux := http.NewServeMux()
	svc.RegisterRoutes(mux)

	// 1. GET /api/v1/projects/export/templates
	req := httptest.NewRequest(http.MethodGet, "/api/v1/projects/export/templates", nil)
	req.RemoteAddr = "127.0.0.1:12345"
	rec := httptest.NewRecorder()
	mux.ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("templates status = %d, want 200: %s", rec.Code, rec.Body.String())
	}
	var tplResp struct {
		Templates []exportTemplateInfo `json:"templates"`
	}
	if err := json.Unmarshal(rec.Body.Bytes(), &tplResp); err != nil {
		t.Fatal(err)
	}
	if len(tplResp.Templates) != 3 {
		t.Fatalf("expected 3 templates, got %d", len(tplResp.Templates))
	}
	if tplResp.Templates[0].Platform != "linux-x86_64" || !tplResp.Templates[0].Ready {
		t.Fatalf("expected linux-x86_64 ready=true, got %+v", tplResp.Templates[0])
	}
	if tplResp.Templates[1].Ready || tplResp.Templates[2].Ready {
		t.Fatalf("expected windows/macos ready=false, got %+v", tplResp.Templates)
	}

	// 2. POST /api/v1/projects/{id}/export rejects relative out_dir
	badReq := httptest.NewRequest(http.MethodPost, "/api/v1/projects/exp_proj/export", strings.NewReader(`{"out_dir":"relative/path"}`))
	badReq.RemoteAddr = "127.0.0.1:12345"
	badRec := httptest.NewRecorder()
	mux.ServeHTTP(badRec, badReq)
	if badRec.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 for relative out_dir, got %d", badRec.Code)
	}

	// 2b. POST /api/v1/projects/{id}/export rejects arbitrary absolute out_dir and traversal
	for _, badOut := range []string{filepath.Join(t.TempDir(), "evil"), filepath.Join(projDir, "..", "escape")} {
		arbBody := fmt.Sprintf(`{"out_dir":%q}`, badOut)
		arbReq := httptest.NewRequest(http.MethodPost, "/api/v1/projects/exp_proj/export", strings.NewReader(arbBody))
		arbReq.RemoteAddr = "127.0.0.1:12345"
		arbRec := httptest.NewRecorder()
		mux.ServeHTTP(arbRec, arbReq)
		if arbRec.Code != http.StatusBadRequest {
			t.Fatalf("expected 400 for out_dir %q, got %d", badOut, arbRec.Code)
		}
	}

	// 3. POST /api/v1/projects/{id}/export succeeds with out_dir inside project root
	outDir := filepath.Join(projDir, "dist")
	okBody := fmt.Sprintf(`{"out_dir":%q,"mode":"pck","platform":"linux-x86_64","smoke_test":true}`, outDir)
	okReq := httptest.NewRequest(http.MethodPost, "/api/v1/projects/exp_proj/export", strings.NewReader(okBody))
	okReq.RemoteAddr = "127.0.0.1:12345"
	okRec := httptest.NewRecorder()
	mux.ServeHTTP(okRec, okReq)
	if okRec.Code != http.StatusOK {
		t.Fatalf("expected 200 for valid export, got %d: %s", okRec.Code, okRec.Body.String())
	}
	if len(capturedArgs) == 0 || !strings.HasSuffix(capturedArgs[0], filepath.Join("scripts", "export_project.py")) {
		t.Fatalf("unexpected export script args: %v", capturedArgs)
	}
}
