package projects

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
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
