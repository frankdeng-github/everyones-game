package workbenchai

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/workbenchai/parsers"
)

type stubProjectProvider struct {
	projects map[string]ProjectInfo
	repoRoot string
}

func (s *stubProjectProvider) RequireLocal(w http.ResponseWriter, r *http.Request, checkOrigin bool) bool {
	return true
}

func (s *stubProjectProvider) GetProject(id string) (ProjectInfo, bool) {
	p, ok := s.projects[id]
	return p, ok
}

func (s *stubProjectProvider) CreateSnapshot(projectID, label string) (string, error) {
	return "", nil
}

func (s *stubProjectProvider) RepoRoot() string {
	return s.repoRoot
}

func TestGenerateUnifiedDiffAndBinaryGuard(t *testing.T) {
	before := "line1\nline2\nline3\n"
	after := "line1\nline2-mod\nline3\nline4\n"
	diff := GenerateUnifiedDiff("foo.txt", before, after)
	if !strings.Contains(diff, "--- a/foo.txt") || !strings.Contains(diff, "+++ b/foo.txt") {
		t.Fatalf("missing unified diff header: %s", diff)
	}
	if !strings.Contains(diff, "-line2\n+line2-mod") || !strings.Contains(diff, "+line4") {
		t.Fatalf("unexpected diff body: %s", diff)
	}

	binDiff := GenerateUnifiedDiff("bin.dat", "abc\x00def", "abc\x00xyz")
	if !strings.Contains(binDiff, "Binary files") {
		t.Fatalf("expected binary guard, got: %s", binDiff)
	}
}

func TestFileActivityGitModeAndMerge(t *testing.T) {
	dir := t.TempDir()
	runGit := func(args ...string) {
		t.Helper()
		cmd := exec.Command("git", args...)
		cmd.Dir = dir
		if out, err := cmd.CombinedOutput(); err != nil {
			t.Fatalf("git %v failed: %v\n%s", args, err, string(out))
		}
	}
	runGit("init")
	runGit("config", "user.email", "test@example.com")
	runGit("config", "user.name", "Test")
	if err := os.WriteFile(filepath.Join(dir, "main.go"), []byte("package main\nfunc main() {}\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	runGit("add", "main.go")
	runGit("commit", "-m", "init")

	// Modify main.go and add untracked.txt
	if err := os.WriteFile(filepath.Join(dir, "main.go"), []byte("package main\nfunc main() { println(1) }\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "untracked.txt"), []byte("hello\n"), 0o644); err != nil {
		t.Fatal(err)
	}

	// Persist agent file ops for two sessions
	if _, err := AppendProjectFileOps(dir, "sess-1", []parsers.FileOp{
		{Path: "main.go", Mode: "read"},
		{Path: "main.go", Mode: "write"},
	}); err != nil {
		t.Fatal(err)
	}
	if _, err := AppendProjectFileOps(dir, "sess-2", []parsers.FileOp{
		{Path: "other.txt", Mode: "read"},
	}); err != nil {
		t.Fatal(err)
	}

	svc := &Service{}
	mux := http.NewServeMux()
	prov := &stubProjectProvider{
		projects: map[string]ProjectInfo{"p1": {ID: "p1", Name: "P1", Path: dir}},
		repoRoot: dir,
	}
	svc.RegisterFileActivityRoutes(mux, prov)

	// Activity filtered by session_id=sess-1
	req := httptest.NewRequest(http.MethodGet, "/api/v1/projects/p1/files/activity?session_id=sess-1", nil)
	rec := httptest.NewRecorder()
	mux.ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d: %s", rec.Code, rec.Body.String())
	}
	var act FileActivityResponse
	if err := json.Unmarshal(rec.Body.Bytes(), &act); err != nil {
		t.Fatal(err)
	}
	if act.Mode != "git" {
		t.Fatalf("expected git mode, got %s", act.Mode)
	}
	var foundMain bool
	for _, f := range act.Files {
		if f.Path == "main.go" {
			foundMain = true
			if f.GitStatus != "M" || len(f.AgentModes) != 2 || f.LastSessionID != "sess-1" {
				t.Fatalf("unexpected main.go status: %+v", f)
			}
		}
		if f.Path == "other.txt" {
			t.Fatalf("other.txt should be filtered out for session_id=sess-1")
		}
	}
	if !foundMain {
		t.Fatalf("main.go not found in activity response")
	}

	// Diff for main.go
	dreq := httptest.NewRequest(http.MethodGet, "/api/v1/projects/p1/files/diff?path=main.go", nil)
	drec := httptest.NewRecorder()
	mux.ServeHTTP(drec, dreq)
	if drec.Code != http.StatusOK {
		t.Fatalf("expected 200 diff, got %d: %s", drec.Code, drec.Body.String())
	}
	var diffResp FileDiffResponse
	if err := json.Unmarshal(drec.Body.Bytes(), &diffResp); err != nil {
		t.Fatal(err)
	}
	if diffResp.Mode != "git" || !strings.Contains(diffResp.Diff, "println(1)") {
		t.Fatalf("unexpected git diff response: %+v", diffResp)
	}
}

func TestFileActivitySnapshotModeSecurityAndCap(t *testing.T) {
	dir := t.TempDir()
	snapDir := filepath.Join(dir, ".studio", "snapshots", "snap-001")
	if err := os.MkdirAll(snapDir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(snapDir, "a.txt"), []byte("old\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(snapDir, "deleted.txt"), []byte("gone\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "a.txt"), []byte("new\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "added.txt"), []byte("hi\n"), 0o644); err != nil {
		t.Fatal(err)
	}

	// Create a symlink escaping project root
	outsideDir := t.TempDir()
	outsideFile := filepath.Join(outsideDir, "secret.txt")
	if err := os.WriteFile(outsideFile, []byte("secret\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	_ = os.Symlink(outsideFile, filepath.Join(dir, "escape.txt"))

	// Large file > 1 MiB for cap test
	bigContent := strings.Repeat("A", maxDiffBytes+500) + "\n"
	if err := os.WriteFile(filepath.Join(dir, "big.txt"), []byte(bigContent), 0o644); err != nil {
		t.Fatal(err)
	}

	svc := &Service{}
	mux := http.NewServeMux()
	prov := &stubProjectProvider{
		projects: map[string]ProjectInfo{"p1": {ID: "p1", Name: "P1", Path: dir}},
		repoRoot: dir,
	}
	svc.RegisterFileActivityRoutes(mux, prov)

	// Snapshot activity
	req := httptest.NewRequest(http.MethodGet, "/api/v1/projects/p1/files/activity", nil)
	rec := httptest.NewRecorder()
	mux.ServeHTTP(rec, req)
	if rec.Code != http.StatusOK {
		t.Fatalf("expected 200, got %d", rec.Code)
	}
	var act FileActivityResponse
	if err := json.Unmarshal(rec.Body.Bytes(), &act); err != nil {
		t.Fatal(err)
	}
	if act.Mode != "snapshot" || act.SnapshotID != "snap-001" {
		t.Fatalf("expected snapshot mode snap-001, got %+v", act)
	}

	// Path traversal rejection
	for _, bad := range []string{"../etc/passwd", "/etc/passwd", "escape.txt"} {
		breq := httptest.NewRequest(http.MethodGet, "/api/v1/projects/p1/files/diff?path="+bad, nil)
		brec := httptest.NewRecorder()
		mux.ServeHTTP(brec, breq)
		if brec.Code != http.StatusBadRequest {
			t.Fatalf("expected 400 for %q, got %d", bad, brec.Code)
		}
	}

	// 1 MiB cap
	creq := httptest.NewRequest(http.MethodGet, "/api/v1/projects/p1/files/diff?path=big.txt", nil)
	crec := httptest.NewRecorder()
	mux.ServeHTTP(crec, creq)
	if crec.Code != http.StatusOK {
		t.Fatalf("expected 200 for big.txt, got %d", crec.Code)
	}
	var bigDiff FileDiffResponse
	if err := json.Unmarshal(crec.Body.Bytes(), &bigDiff); err != nil {
		t.Fatal(err)
	}
	if !bigDiff.Truncated || len(bigDiff.Diff) != maxDiffBytes {
		t.Fatalf("expected truncated 1 MiB diff, got truncated=%v len=%d", bigDiff.Truncated, len(bigDiff.Diff))
	}
}

func TestSnapshotFileActivityAndDiffUsesFilesSubdir(t *testing.T) {
	projDir := t.TempDir()
	snapFilesDir := filepath.Join(projDir, ".studio", "snapshots", "snap-1", "files")
	if err := os.MkdirAll(snapFilesDir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(snapFilesDir, "hello.txt"), []byte("before\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(projDir, "hello.txt"), []byte("after\n"), 0o644); err != nil {
		t.Fatal(err)
	}

	svc := NewService(t.TempDir())
	mux := http.NewServeMux()
	svc.RegisterFileActivityRoutes(mux, &mockProjectProvider{
		projects: map[string]ProjectInfo{"p1": {ID: "p1", Name: "P1", Path: projDir}},
	})

	areq := httptest.NewRequest(http.MethodGet, "/api/v1/projects/p1/files/activity?snapshot_id=snap-1", nil)
	arec := httptest.NewRecorder()
	mux.ServeHTTP(arec, areq)
	if arec.Code != http.StatusOK {
		t.Fatalf("activity status = %d, want 200: %s", arec.Code, arec.Body.String())
	}
	var act FileActivityResponse
	if err := json.Unmarshal(arec.Body.Bytes(), &act); err != nil {
		t.Fatal(err)
	}
	if len(act.Files) != 1 || act.Files[0].Path != "hello.txt" || act.Files[0].GitStatus != "M" {
		t.Fatalf("expected hello.txt M from snapshot files subdir, got %+v", act.Files)
	}

	dreq := httptest.NewRequest(http.MethodGet, "/api/v1/projects/p1/files/diff?path=hello.txt&snapshot_id=snap-1", nil)
	drec := httptest.NewRecorder()
	mux.ServeHTTP(drec, dreq)
	if drec.Code != http.StatusOK {
		t.Fatalf("diff status = %d, want 200: %s", drec.Code, drec.Body.String())
	}
	var diff FileDiffResponse
	if err := json.Unmarshal(drec.Body.Bytes(), &diff); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(diff.Diff, "-before") || !strings.Contains(diff.Diff, "+after") {
		t.Fatalf("expected diff between before and after, got:\n%s", diff.Diff)
	}
}
