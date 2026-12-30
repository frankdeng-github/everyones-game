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
	"time"

	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/workbenchai/parsers"
)

func TestHandoffDeterministicAndAutoFallback(t *testing.T) {
	projDir := filepath.Join(t.TempDir(), "proj_handoff")
	_ = os.MkdirAll(filepath.Join(projDir, "workspace", "cards"), 0o755)
	_ = os.WriteFile(filepath.Join(projDir, "workspace", "cards", "quest.md"), []byte("# Quest Card"), 0o644)

	provider := &mockProjectProvider{
		repoRoot: t.TempDir(),
		projects: map[string]ProjectInfo{
			"p1": {ID: "p1", Name: "Proj 1", Path: projDir},
		},
	}

	// Seed source session with secret in message.
	srcSess := &projectAISession{
		ID:         "sess-src-1",
		ProjectID:  "p1",
		Title:      "Build Quest System",
		Runtime:    "echo",
		Permission: "edit",
		Model:      "sonnet-test",
		SnapshotID: "snap-007",
		UpdatedAt:  time.Now().UTC().Format(time.RFC3339),
		Messages: []aiMessage{
			{ID: "m1", Role: "user", Text: "Use key sk-1234567890abcdef and ghp_abcdef1234567890"},
			{ID: "m2", Role: "assistant", Text: "Done with quest.md"},
		},
	}
	if err := saveProjectSessions(projDir, []*projectAISession{srcSess}); err != nil {
		t.Fatalf("saveProjectSessions: %v", err)
	}
	_, _ = AppendProjectFileOps(projDir, srcSess.ID, []parsers.FileOp{
		{Path: "workspace/cards/quest.md", Mode: "write"},
	})

	svc := NewService(t.TempDir())
	mux := http.NewServeMux()
	svc.RegisterProjectRoutes(mux, provider)

	// 1. Deterministic handoff.
	bodyDet, _ := json.Marshal(map[string]any{"mode": "deterministic"})
	req := httptest.NewRequest("POST", "/api/v1/projects/p1/ai/sessions/sess-src-1/handoff", bytes.NewReader(bodyDet))
	rr := httptest.NewRecorder()
	mux.ServeHTTP(rr, req)
	if rr.Code != http.StatusOK {
		t.Fatalf("POST handoff = %d, want 200: %s", rr.Code, rr.Body.String())
	}

	var resp struct {
		OK      bool             `json:"ok"`
		Handoff HandoffMeta      `json:"handoff"`
		Session projectAISession `json:"session"`
	}
	if err := json.Unmarshal(rr.Body.Bytes(), &resp); err != nil {
		t.Fatalf("unmarshal handoff resp: %v", err)
	}
	if !resp.OK || resp.Handoff.RelPath == "" {
		t.Fatalf("unexpected handoff response: %+v", resp)
	}
	if resp.Session.Runtime != "echo" || resp.Session.Model != "sonnet-test" || resp.Session.Permission != "edit" {
		t.Fatalf("new session did not inherit runtime/model/permission: %+v", resp.Session)
	}
	if resp.Session.HandoffFromSessionID != "sess-src-1" || resp.Session.HandoffPath != resp.Handoff.RelPath {
		t.Fatalf("new session missing handoff lineage: %+v", resp.Session)
	}

	// Verify handoff markdown scrubbed secrets and includes expected sections.
	mdBytes, err := os.ReadFile(filepath.Join(projDir, filepath.FromSlash(resp.Handoff.RelPath)))
	if err != nil {
		t.Fatalf("read handoff md: %v", err)
	}
	md := string(mdBytes)
	if strings.Contains(md, "sk-1234567890abcdef") || strings.Contains(md, "ghp_abcdef1234567890") {
		t.Fatalf("secret leaked in handoff markdown: %s", md)
	}
	if !strings.Contains(md, "[REDACTED]") || !strings.Contains(md, "snap-007") || !strings.Contains(md, "workspace/cards/quest.md") {
		t.Fatalf("missing expected handoff content: %s", md)
	}

	// Verify source session is untouched.
	sessions, _ := loadProjectSessions(projDir)
	if len(sessions) != 2 {
		t.Fatalf("expected 2 sessions, got %d", len(sessions))
	}
	var foundSrc *projectAISession
	for _, s := range sessions {
		if s.ID == "sess-src-1" {
			foundSrc = s
			break
		}
	}
	if foundSrc == nil || len(foundSrc.Messages) != 2 || foundSrc.HandoffPath != "" {
		t.Fatalf("source session was mutated: %+v", foundSrc)
	}

	// 2. Auto-fallback handoff (runtime not in PATH or non-CLI falls back cleanly).
	bodyAuto, _ := json.Marshal(map[string]any{"mode": "auto"})
	reqAuto := httptest.NewRequest("POST", "/api/v1/projects/p1/ai/sessions/sess-src-1/handoff", bytes.NewReader(bodyAuto))
	rrAuto := httptest.NewRecorder()
	mux.ServeHTTP(rrAuto, reqAuto)
	if rrAuto.Code != http.StatusOK {
		t.Fatalf("POST auto handoff = %d, want 200: %s", rrAuto.Code, rrAuto.Body.String())
	}

	// 3. List handoffs sorted newest first.
	reqList := httptest.NewRequest("GET", "/api/v1/projects/p1/ai/handoffs", nil)
	rrList := httptest.NewRecorder()
	mux.ServeHTTP(rrList, reqList)
	if rrList.Code != http.StatusOK {
		t.Fatalf("GET handoffs = %d, want 200: %s", rrList.Code, rrList.Body.String())
	}
	var listResp struct {
		Handoffs []HandoffMeta `json:"handoffs"`
	}
	_ = json.Unmarshal(rrList.Body.Bytes(), &listResp)
	if len(listResp.Handoffs) < 1 {
		t.Fatalf("expected at least 1 handoff in list, got %+v", listResp.Handoffs)
	}
}

func TestLoadProjectContextBlockAndTruncation(t *testing.T) {
	projDir := t.TempDir()
	ctxDir := filepath.Join(projDir, "workspace", "context")
	_ = os.MkdirAll(ctxDir, 0o755)
	_ = os.WriteFile(filepath.Join(ctxDir, "goals.md"), []byte("Build a cozy voxel RPG."), 0o644)
	_ = os.WriteFile(filepath.Join(ctxDir, "style.md"), []byte("Warm terracotta palette."), 0o644)
	_ = os.WriteFile(filepath.Join(ctxDir, "preferences.md"), []byte("Keep functions small."), 0o644)

	full := LoadProjectContextBlock(projDir, 6000)
	if !strings.Contains(full, "Build a cozy voxel RPG.") || !strings.Contains(full, "Warm terracotta palette.") || !strings.Contains(full, "Keep functions small.") {
		t.Fatalf("unexpected full context block: %s", full)
	}

	trunc := LoadProjectContextBlock(projDir, 30)
	if len(trunc) != 30 {
		t.Fatalf("expected truncated length 30, got %d", len(trunc))
	}
}


func TestLoadProjectContextBlockBriefFirstWithGuardrail(t *testing.T) {
	projDir := t.TempDir()
	ctxDir := filepath.Join(projDir, "workspace", "context")
	_ = os.MkdirAll(ctxDir, 0o755)
	_ = os.WriteFile(filepath.Join(ctxDir, "brief.md"), []byte("## Keep\n- Voxel charm\n## Avoid\n- Realistic gore"), 0o644)
	_ = os.WriteFile(filepath.Join(ctxDir, "goals.md"), []byte("Build a cozy voxel RPG."), 0o644)

	full := LoadProjectContextBlock(projDir, 6000)
	briefIdx := strings.Index(full, "### Game Brief & Keep/Avoid Guardrails (brief.md)")
	goalsIdx := strings.Index(full, "### Project Goals (goals.md)")
	if briefIdx < 0 || goalsIdx < 0 || briefIdx > goalsIdx {
		t.Fatalf("expected brief.md before goals.md, got:\n%s", full)
	}
	if !strings.Contains(full, "Never violate") || !strings.Contains(full, "Keep") || !strings.Contains(full, "Avoid") {
		t.Fatalf("expected explicit Keep/Avoid guardrail instruction, got:\n%s", full)
	}
}
