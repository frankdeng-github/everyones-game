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

func TestProjectAIMessageAliasAbortAliasAndContextInjection(t *testing.T) {
	projDir := filepath.Join(t.TempDir(), "proj_c")
	ctxDir := filepath.Join(projDir, "workspace", "context")
	_ = os.MkdirAll(ctxDir, 0o755)
	_ = os.WriteFile(filepath.Join(ctxDir, "goals.md"), []byte("Ship multiplayer voxel sandbox."), 0o644)

	provider := &mockProjectProvider{
		repoRoot: t.TempDir(),
		projects: map[string]ProjectInfo{
			"c": {ID: "c", Name: "Project C", Path: projDir},
		},
	}

	svc := NewService(t.TempDir())
	mux := http.NewServeMux()
	svc.RegisterProjectRoutes(mux, provider)

	// Verify system prompt injects workspace/context/goals.md.
	sysPrompt := BuildProjectSystemPrompt(provider.projects["c"], "", "", ".studio/handoffs/test.md")
	if !strings.Contains(sysPrompt, "Ship multiplayer voxel sandbox.") {
		t.Fatalf("expected goals.md in system prompt, got: %s", sysPrompt)
	}
	if !strings.Contains(sysPrompt, ".studio/handoffs/test.md") {
		t.Fatalf("expected handoff_path in system prompt, got: %s", sysPrompt)
	}

	// Verify "message" alias + canonical SSE events + handoff_recommended at threshold 1.
	body, _ := json.Marshal(map[string]any{
		"session_id":          "sess-c1",
		"message":             "hello via message alias",
		"runtime":             "echo",
		"handoff_after_turns": 1,
	})
	req := httptest.NewRequest("POST", "/api/v1/projects/c/ai/chat/stream", bytes.NewReader(body))
	rr := httptest.NewRecorder()
	mux.ServeHTTP(rr, req)
	if rr.Code != http.StatusOK {
		t.Fatalf("POST stream = %d, want 200: %s", rr.Code, rr.Body.String())
	}
	sse := rr.Body.String()
	for _, want := range []string{
		`"type":"session"`,
		`"type":"text_delta"`,
		`"delta":`,
		`"text":`,
		`"type":"handoff_recommended"`,
		`"type":"done"`,
	} {
		if !strings.Contains(sse, want) {
			t.Fatalf("expected %s in SSE output, got: %s", want, sse)
		}
	}

	// Verify /ai/abort compatibility alias.
	abortBody, _ := json.Marshal(map[string]any{"session_id": "sess-c1"})
	reqAbort := httptest.NewRequest("POST", "/api/v1/projects/c/ai/abort", bytes.NewReader(abortBody))
	rrAbort := httptest.NewRecorder()
	mux.ServeHTTP(rrAbort, reqAbort)
	if rrAbort.Code != http.StatusOK {
		t.Fatalf("POST /ai/abort = %d, want 200: %s", rrAbort.Code, rrAbort.Body.String())
	}
}

func TestProjectAINativeSessionPersistence(t *testing.T) {
	projDir := t.TempDir()
	prov := &mockProjectProvider{
		projects: map[string]ProjectInfo{"p-nat": {ID: "p-nat", Name: "NativeProj", Path: projDir}},
		repoRoot: t.TempDir(),
	}
	svc := NewService(t.TempDir())
	mux := http.NewServeMux()
	svc.RegisterProjectRoutes(mux, prov)

	// Fake claude script that emits stream-json with session_id (captured as native_session).
	fakeBinDir := t.TempDir()
	fakeClaude := filepath.Join(fakeBinDir, "claude")
	script := "#!/bin/sh\necho '{\"type\":\"system\",\"subtype\":\"init\",\"session_id\":\"nat-xyz-123\"}'\necho '{\"type\":\"assistant\",\"message\":{\"content\":[{\"type\":\"text\",\"text\":\"ok\"}]}}'\n"
	if err := os.WriteFile(fakeClaude, []byte(script), 0o755); err != nil {
		t.Fatal(err)
	}
	svc.runtimeMu.Lock()
	svc.cachedRT = []aiRuntimeInfo{{ID: "claude", Path: fakeClaude, Available: true}}
	svc.runtimeMu.Unlock()

	body, _ := json.Marshal(map[string]any{
		"session_id": "sess-nat-1",
		"runtime":    "claude",
		"prompt":     "hello",
	})
	req := httptest.NewRequest("POST", "/api/v1/projects/p-nat/ai/chat/stream", bytes.NewReader(body))
	rr := httptest.NewRecorder()
	mux.ServeHTTP(rr, req)
	if rr.Code != http.StatusOK {
		t.Fatalf("POST /ai/chat/stream = %d, want 200: %s", rr.Code, rr.Body.String())
	}

	sessions, err := loadProjectSessions(projDir)
	if err != nil {
		t.Fatal(err)
	}
	if len(sessions) != 1 || sessions[0].NativeSessionID != "nat-xyz-123" {
		t.Fatalf("expected NativeSessionID=nat-xyz-123, got %+v", sessions)
	}
}

func TestProjectAIConflictAndStderrError(t *testing.T) {
	projDir := t.TempDir()
	svc := NewService(t.TempDir())
	mux := http.NewServeMux()
	svc.RegisterProjectRoutes(mux, &mockProjectProvider{
		projects: map[string]ProjectInfo{"p-lock": {ID: "p-lock", Name: "Lock", Path: projDir}},
	})

	// 1. Simulate active run lock -> 409 Conflict
	if !tryAcquireProjectRun("p-lock") {
		t.Fatal("expected initial lock acquire to succeed")
	}
	body, _ := json.Marshal(map[string]any{"prompt": "hi"})
	req := httptest.NewRequest("POST", "/api/v1/projects/p-lock/ai/chat/stream", bytes.NewReader(body))
	rr := httptest.NewRecorder()
	mux.ServeHTTP(rr, req)
	releaseProjectRun("p-lock")
	if rr.Code != http.StatusConflict {
		t.Fatalf("expected 409 Conflict when project run is active, got %d: %s", rr.Code, rr.Body.String())
	}

	// 2. Failing command emits stderr as SSE error event
	binDir := t.TempDir()
	fakeClaude := filepath.Join(binDir, "claude")
	script := "#!/bin/sh\necho 'boom on stderr' >&2\nexit 1\n"
	if err := os.WriteFile(fakeClaude, []byte(script), 0o755); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", binDir+string(os.PathListSeparator)+os.Getenv("PATH"))

	req2 := httptest.NewRequest("POST", "/api/v1/projects/p-lock/ai/chat/stream", bytes.NewReader(body))
	rr2 := httptest.NewRecorder()
	mux.ServeHTTP(rr2, req2)
	if rr2.Code != http.StatusOK {
		t.Fatalf("expected 200 SSE stream, got %d", rr2.Code)
	}
	if !strings.Contains(rr2.Body.String(), "boom on stderr") {
		t.Fatalf("expected stderr error in SSE stream, got:\n%s", rr2.Body.String())
	}
}
