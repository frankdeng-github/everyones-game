package workbenchai

import (
	"bytes"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

type mockProjectProvider struct {
	projects map[string]ProjectInfo
	repoRoot string
	snapSeq  int
}

func (m *mockProjectProvider) RequireLocal(w http.ResponseWriter, r *http.Request, checkOrigin bool) bool {
	return true
}

func (m *mockProjectProvider) GetProject(id string) (ProjectInfo, bool) {
	p, ok := m.projects[id]
	return p, ok
}

func (m *mockProjectProvider) CreateSnapshot(projectID, label string) (string, error) {
	m.snapSeq++
	return "snap-test-001", nil
}

func (m *mockProjectProvider) RepoRoot() string {
	return m.repoRoot
}

func TestProjectSessionIsolationAndMCPGeneration(t *testing.T) {
	projA := filepath.Join(t.TempDir(), "proj_a")
	projB := filepath.Join(t.TempDir(), "proj_b")
	repoRoot := t.TempDir()
	_ = os.MkdirAll(projA, 0o755)
	_ = os.MkdirAll(projB, 0o755)

	provider := &mockProjectProvider{
		repoRoot: repoRoot,
		projects: map[string]ProjectInfo{
			"a": {ID: "a", Name: "Project A", Path: projA},
			"b": {ID: "b", Name: "Project B", Path: projB},
		},
	}

	svc := NewService(t.TempDir())
	mux := http.NewServeMux()
	svc.RegisterProjectRoutes(mux, provider)

	// Stream a chat on project "a" using "echo" as a harmless runtime.
	body, _ := json.Marshal(map[string]any{
		"session_id": "sess-a1",
		"prompt":     "hello",
		"runtime":    "echo",
		"permission": "edit",
		"sector":     "blocks",
		"target_id":  "stone",
	})
	req := httptest.NewRequest("POST", "/api/v1/projects/a/ai/chat/stream", bytes.NewReader(body))
	rr := httptest.NewRecorder()
	mux.ServeHTTP(rr, req)
	if rr.Code != http.StatusOK {
		t.Fatalf("POST stream = %d, want 200: %s", rr.Code, rr.Body.String())
	}
	sse := rr.Body.String()
	if !strings.Contains(sse, `"type":"snapshot"`) || !strings.Contains(sse, `"snapshot_id":"snap-test-001"`) {
		t.Fatalf("expected snapshot SSE event, got: %s", sse)
	}

	// Verify mcp.json was generated in projA/.studio/mcp.json.
	mcpBytes, err := os.ReadFile(filepath.Join(projA, ".studio", "mcp.json"))
	if err != nil {
		t.Fatalf("expected mcp.json: %v", err)
	}
	if !strings.Contains(string(mcpBytes), "everyones_game_mcp.py") || !strings.Contains(string(mcpBytes), projA) {
		t.Fatalf("unexpected mcp.json contents: %s", mcpBytes)
	}

	// Verify project A has 1 session, project B has 0 sessions.
	reqA := httptest.NewRequest("GET", "/api/v1/projects/a/ai/sessions", nil)
	rrA := httptest.NewRecorder()
	mux.ServeHTTP(rrA, reqA)
	var respA struct {
		Sessions []projectAISession `json:"sessions"`
	}
	_ = json.Unmarshal(rrA.Body.Bytes(), &respA)
	if len(respA.Sessions) != 1 || respA.Sessions[0].ID != "sess-a1" || respA.Sessions[0].SnapshotID != "snap-test-001" {
		t.Fatalf("unexpected sessions for project A: %+v", respA.Sessions)
	}

	reqB := httptest.NewRequest("GET", "/api/v1/projects/b/ai/sessions", nil)
	rrB := httptest.NewRecorder()
	mux.ServeHTTP(rrB, reqB)
	var respB struct {
		Sessions []projectAISession `json:"sessions"`
	}
	_ = json.Unmarshal(rrB.Body.Bytes(), &respB)
	if len(respB.Sessions) != 0 {
		t.Fatalf("expected 0 sessions for project B, got %+v", respB.Sessions)
	}

	// Verify system prompt includes sandbox, sector, and target_id.
	prompt := BuildProjectSystemPrompt(provider.projects["a"], "blocks", "stone")
	if !strings.Contains(prompt, projA) || !strings.Contains(prompt, "blocks") || !strings.Contains(prompt, "stone") {
		t.Fatalf("unexpected system prompt: %s", prompt)
	}
}
