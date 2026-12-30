package workspacecards

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"mime/multipart"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
)

type stubProvider struct {
	projects      map[string]ProjectInfo
	denyLocal     bool
	requireOrigin bool
}

func (p *stubProvider) RequireLocal(w http.ResponseWriter, r *http.Request, checkOrigin bool) bool {
	if p.denyLocal {
		writeJSONError(w, http.StatusForbidden, "loopback required")
		return false
	}
	if checkOrigin && p.requireOrigin && r.Header.Get("Origin") == "https://evil.example" {
		writeJSONError(w, http.StatusForbidden, "origin denied")
		return false
	}
	return true
}

func (p *stubProvider) GetProject(id string) (ProjectInfo, bool) {
	proj, ok := p.projects[id]
	return proj, ok
}

func newTestServer(t *testing.T, projDir string) (*httptest.Server, *stubProvider) {
	t.Helper()
	prov := &stubProvider{
		projects: map[string]ProjectInfo{
			"p1": {ID: "p1", Name: "Test Project", Path: projDir},
		},
		requireOrigin: true,
	}
	svc := NewService(prov, nil)
	mux := http.NewServeMux()
	svc.RegisterRoutes(mux)
	srv := httptest.NewServer(mux)
	t.Cleanup(srv.Close)
	return srv, prov
}

func TestSampleProjectCompatibility(t *testing.T) {
	sampleRoot := filepath.Join("..", "..", "..", "..", "sample_project")
	absSample, err := filepath.Abs(sampleRoot)
	if err != nil {
		t.Fatalf("abs sample_project: %v", err)
	}
	if _, err := os.Stat(filepath.Join(absSample, "workspace", "workspace.json")); err != nil {
		t.Skipf("sample_project not found at %s: %v", absSample, err)
	}

	prov := &stubProvider{
		projects: map[string]ProjectInfo{
			"sample": {ID: "sample", Name: "Sample", Path: absSample},
		},
	}
	svc := NewService(prov, nil)
	mux := http.NewServeMux()
	svc.RegisterRoutes(mux)
	srv := httptest.NewServer(mux)
	defer srv.Close()

	resp, err := http.Get(srv.URL + "/api/v1/projects/sample/workspace/cards")
	if err != nil {
		t.Fatalf("GET cards: %v", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("status = %d, want 200", resp.StatusCode)
	}
	var listResp struct {
		Workspace *WorkspaceRegistry `json:"workspace"`
		Cards     []CardSummary      `json:"cards"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&listResp); err != nil {
		t.Fatalf("decode list: %v", err)
	}
	if listResp.Workspace == nil || listResp.Workspace.Format != WorkspaceFormat {
		t.Fatalf("unexpected workspace: %+v", listResp.Workspace)
	}
	if len(listResp.Cards) < 2 {
		t.Fatalf("expected >= 2 sample cards, got %d", len(listResp.Cards))
	}

	// Read brief card and verify ETag header
	cardResp, err := http.Get(srv.URL + "/api/v1/projects/sample/workspace/cards/2026-12-30_smelter-hub/brief")
	if err != nil {
		t.Fatalf("GET brief: %v", err)
	}
	defer cardResp.Body.Close()
	if cardResp.StatusCode != http.StatusOK {
		t.Fatalf("GET brief status = %d", cardResp.StatusCode)
	}
	if etag := cardResp.Header.Get("ETag"); !strings.HasPrefix(etag, "sha256:") {
		t.Fatalf("expected sha256: ETag, got %q", etag)
	}
}

func TestCardCRUDConflictAndBackup(t *testing.T) {
	projDir := t.TempDir()
	srv, _ := newTestServer(t, projDir)

	// 1. Create card
	createBody := `{
		"step_path": "2026-12-30_test-step",
		"card_id": "design",
		"template": "gallery",
		"title": "Test Gallery",
		"summary": "Initial summary",
		"items": [{"id": "item1", "title": "First", "status": "candidate"}]
	}`
	resp, err := http.Post(srv.URL+"/api/v1/projects/p1/workspace/cards", "application/json", strings.NewReader(createBody))
	if err != nil {
		t.Fatalf("POST create: %v", err)
	}
	resp.Body.Close()
	if resp.StatusCode != http.StatusCreated {
		t.Fatalf("create status = %d, want 201", resp.StatusCode)
	}
	etag1 := resp.Header.Get("ETag")
	if !strings.HasPrefix(etag1, "sha256:") {
		t.Fatalf("missing ETag on create: %q", etag1)
	}

	// Create a receipt file alongside the card to verify backup copies it too.
	receiptPath := filepath.Join(projDir, "workspace", "2026-12-30_test-step", "design.receipt.json")
	if err := os.WriteFile(receiptPath, []byte(`{"receipt":"r1"}`), 0o644); err != nil {
		t.Fatalf("write receipt: %v", err)
	}

	// 2. PUT with wrong ETag -> 409 Conflict
	conflictReq, _ := http.NewRequest(http.MethodPut, srv.URL+"/api/v1/projects/p1/workspace/cards/2026-12-30_test-step/design", strings.NewReader(`{
		"expected_etag": "sha256:0000",
		"template": "gallery",
		"title": "Updated",
		"items": []
	}`))
	conflictResp, err := http.DefaultClient.Do(conflictReq)
	if err != nil {
		t.Fatalf("PUT conflict: %v", err)
	}
	var conflictBody map[string]any
	_ = json.NewDecoder(conflictResp.Body).Decode(&conflictBody)
	conflictResp.Body.Close()
	if conflictResp.StatusCode != http.StatusConflict {
		t.Fatalf("conflict status = %d, want 409", conflictResp.StatusCode)
	}
	if conflictBody["current_etag"] != etag1 {
		t.Fatalf("conflict current_etag = %v, want %s", conflictBody["current_etag"], etag1)
	}

	// 3. PUT with valid If-Match -> 200 OK + backup created
	putReq, _ := http.NewRequest(http.MethodPut, srv.URL+"/api/v1/projects/p1/workspace/cards/2026-12-30_test-step/design", strings.NewReader(`{
		"template": "gallery",
		"title": "Updated Gallery",
		"items": [{"id": "item1", "title": "First", "status": "accepted"}]
	}`))
	putReq.Header.Set("If-Match", etag1)
	putResp, err := http.DefaultClient.Do(putReq)
	if err != nil {
		t.Fatalf("PUT update: %v", err)
	}
	putResp.Body.Close()
	if putResp.StatusCode != http.StatusOK {
		t.Fatalf("PUT status = %d, want 200", putResp.StatusCode)
	}
	if putResp.Header.Get("ETag") == etag1 {
		t.Fatalf("expected new ETag after update")
	}

	backups, err := os.ReadDir(filepath.Join(projDir, ".studio", "card-backups"))
	if err != nil || len(backups) < 2 {
		t.Fatalf("expected card + receipt backups in .studio/card-backups, got %v (err=%v)", backups, err)
	}

	// 4. PATCH step metadata
	patchReq, _ := http.NewRequest(http.MethodPatch, srv.URL+"/api/v1/projects/p1/workspace/cards/2026-12-30_test-step", strings.NewReader(`{"status":"accepted"}`))
	patchResp, err := http.DefaultClient.Do(patchReq)
	if err != nil {
		t.Fatalf("PATCH step: %v", err)
	}
	patchResp.Body.Close()
	if patchResp.StatusCode != http.StatusOK {
		t.Fatalf("PATCH status = %d, want 200", patchResp.StatusCode)
	}
}

func TestMediaUploadServeAndSymlinkRejection(t *testing.T) {
	projDir := t.TempDir()
	srv, _ := newTestServer(t, projDir)

	// 1. Multipart upload
	var buf bytes.Buffer
	mw := multipart.NewWriter(&buf)
	fw, err := mw.CreateFormFile("file", "hero_shot.png")
	if err != nil {
		t.Fatalf("CreateFormFile: %v", err)
	}
	_, _ = fw.Write([]byte("fake-png-bytes"))
	mw.Close()

	resp, err := http.Post(srv.URL+"/api/v1/projects/p1/workspace/cards/step1/media", mw.FormDataContentType(), &buf)
	if err != nil {
		t.Fatalf("POST media: %v", err)
	}
	resp.Body.Close()
	if resp.StatusCode != http.StatusCreated {
		t.Fatalf("media upload status = %d, want 201", resp.StatusCode)
	}

	// 2. Serve uploaded media
	getResp, err := http.Get(srv.URL + "/api/v1/projects/p1/workspace/cards/step1/media/hero_shot.png")
	if err != nil {
		t.Fatalf("GET media: %v", err)
	}
	gotBytes, _ := io.ReadAll(getResp.Body)
	getResp.Body.Close()
	if getResp.StatusCode != http.StatusOK || string(gotBytes) != "fake-png-bytes" {
		t.Fatalf("GET media = (%d, %q)", getResp.StatusCode, string(gotBytes))
	}

	// 3. Reject > 16 MiB raw upload
	bigReq, _ := http.NewRequest(http.MethodPost, srv.URL+"/api/v1/projects/p1/workspace/cards/step1/media", bytes.NewReader(make([]byte, MaxMediaBytes+10)))
	bigReq.Header.Set("X-Filename", "huge.png")
	bigResp, err := http.DefaultClient.Do(bigReq)
	if err != nil {
		t.Fatalf("POST big media: %v", err)
	}
	bigResp.Body.Close()
	if bigResp.StatusCode != http.StatusRequestEntityTooLarge {
		t.Fatalf("big media status = %d, want 413", bigResp.StatusCode)
	}

	// 4. Reject symlink escape on GET media
	outsideFile := filepath.Join(t.TempDir(), "secret.png")
	_ = os.WriteFile(outsideFile, []byte("secret"), 0o644)
	symlinkPath := filepath.Join(projDir, "workspace", "step1", "media", "escape.png")
	if err := os.Symlink(outsideFile, symlinkPath); err != nil {
		t.Skipf("symlink not supported: %v", err)
	}
	escResp, err := http.Get(srv.URL + "/api/v1/projects/p1/workspace/cards/step1/media/escape.png")
	if err != nil {
		t.Fatalf("GET symlink: %v", err)
	}
	escResp.Body.Close()
	if escResp.StatusCode != http.StatusBadRequest {
		t.Fatalf("symlink escape status = %d, want 400", escResp.StatusCode)
	}
}

func TestDeliveryBuildVerifyTamperAndSecrets(t *testing.T) {
	projDir := t.TempDir()
	stepDir := filepath.Join(projDir, "workspace", "step_deliv")
	if err := os.MkdirAll(filepath.Join(stepDir, "media"), 0o755); err != nil {
		t.Fatalf("mkdir: %v", err)
	}
	outFile := filepath.Join(stepDir, "media", "render.png")
	if err := os.WriteFile(outFile, []byte("render-v1"), 0o644); err != nil {
		t.Fatalf("write outFile: %v", err)
	}

	srv, _ := newTestServer(t, projDir)

	// 1. Reject secret prefix in provenance
	secretPlan := `{
		"approval_state": "visual_accepted",
		"outputs": [{"path": "media/render.png", "role": "preview"}],
		"provenance": {"provider": "openai", "receipt_id": "sk-123456"}
	}`
	secResp, err := http.Post(srv.URL+"/api/v1/projects/p1/workspace/cards/step_deliv/delivery/build", "application/json", strings.NewReader(secretPlan))
	if err != nil {
		t.Fatalf("POST secret build: %v", err)
	}
	secResp.Body.Close()
	if secResp.StatusCode != http.StatusBadRequest {
		t.Fatalf("secret provenance status = %d, want 400", secResp.StatusCode)
	}

	// 2. Valid build
	validPlan := `{
		"approval_state": "visual_accepted",
		"outputs": [{"path": "media/render.png", "role": "preview"}],
		"provenance": {"provider": "local-blender", "model": "cycles", "receipt_id": "rcpt-001"}
	}`
	buildResp, err := http.Post(srv.URL+"/api/v1/projects/p1/workspace/cards/step_deliv/delivery/build", "application/json", strings.NewReader(validPlan))
	if err != nil {
		t.Fatalf("POST build: %v", err)
	}
	buildResp.Body.Close()
	if buildResp.StatusCode != http.StatusOK {
		t.Fatalf("build status = %d, want 200", buildResp.StatusCode)
	}

	// 3. Verify passes
	verResp, err := http.Post(srv.URL+"/api/v1/projects/p1/workspace/cards/step_deliv/delivery/verify", "application/json", nil)
	if err != nil {
		t.Fatalf("POST verify: %v", err)
	}
	var vr DeliveryVerifyResult
	_ = json.NewDecoder(verResp.Body).Decode(&vr)
	verResp.Body.Close()
	if !vr.OK || !vr.IntegrityVerified || !vr.VisualApproved || vr.EngineReady {
		t.Fatalf("unexpected verify result: %+v", vr)
	}

	// 4. Tamper output file -> verify fails integrity
	_ = os.WriteFile(outFile, []byte("tampered"), 0o644)
	verResp2, err := http.Post(srv.URL+"/api/v1/projects/p1/workspace/cards/step_deliv/delivery/verify", "application/json", nil)
	if err != nil {
		t.Fatalf("POST verify2: %v", err)
	}
	var vr2 DeliveryVerifyResult
	_ = json.NewDecoder(verResp2.Body).Decode(&vr2)
	verResp2.Body.Close()
	if vr2.OK || vr2.IntegrityVerified {
		t.Fatalf("expected tamper to fail integrity: %+v", vr2)
	}
}

func TestContextAndLoopbackEnforcement(t *testing.T) {
	projDir := t.TempDir()
	srv, prov := newTestServer(t, projDir)

	// PUT context/goals.md
	putReq, _ := http.NewRequest(http.MethodPut, srv.URL+"/api/v1/projects/p1/workspace/context/goals.md", strings.NewReader(`{"content":"# Goals\nBuild fun voxel game."}`))
	putResp, err := http.DefaultClient.Do(putReq)
	if err != nil {
		t.Fatalf("PUT context: %v", err)
	}
	putResp.Body.Close()
	if putResp.StatusCode != http.StatusOK {
		t.Fatalf("PUT context status = %d, want 200", putResp.StatusCode)
	}

	// GET context/goals.md
	getResp, err := http.Get(srv.URL + "/api/v1/projects/p1/workspace/context/goals.md")
	if err != nil {
		t.Fatalf("GET context: %v", err)
	}
	getResp.Body.Close()
	if getResp.StatusCode != http.StatusOK {
		t.Fatalf("GET context status = %d, want 200", getResp.StatusCode)
	}

	// Reject non-whitelisted context file
	badResp, err := http.Get(srv.URL + "/api/v1/projects/p1/workspace/context/secrets.md")
	if err != nil {
		t.Fatalf("GET bad context: %v", err)
	}
	badResp.Body.Close()
	if badResp.StatusCode != http.StatusBadRequest {
		t.Fatalf("bad context status = %d, want 400", badResp.StatusCode)
	}

	// Origin enforcement
	evilReq, _ := http.NewRequest(http.MethodPut, srv.URL+"/api/v1/projects/p1/workspace/context/goals.md", strings.NewReader(`{"content":"x"}`))
	evilReq.Header.Set("Origin", "https://evil.example")
	evilResp, err := http.DefaultClient.Do(evilReq)
	if err != nil {
		t.Fatalf("PUT evil origin: %v", err)
	}
	evilResp.Body.Close()
	if evilResp.StatusCode != http.StatusForbidden {
		t.Fatalf("evil origin status = %d, want 403", evilResp.StatusCode)
	}

	// Loopback enforcement
	prov.denyLocal = true
	loopResp, err := http.Get(srv.URL + "/api/v1/projects/p1/workspace/cards")
	if err != nil {
		t.Fatalf("GET denyLocal: %v", err)
	}
	loopResp.Body.Close()
	if loopResp.StatusCode != http.StatusForbidden {
		t.Fatalf("denyLocal status = %d, want 403", loopResp.StatusCode)
	}
}

func TestWorkspaceCardsConcurrentMutations(t *testing.T) {
	srv, _ := newTestServer(t, t.TempDir())

	var wg sync.WaitGroup
	const workers = 6
	errs := make(chan error, workers)
	for i := 0; i < workers; i++ {
		wg.Add(1)
		go func(idx int) {
			defer wg.Done()
			body := fmt.Sprintf(`{"step_path":"2026-12-30_test-step","card_id":"card-%d","template":"gallery","title":"card-%d"}`, idx, idx)
			resp, err := http.Post(srv.URL+"/api/v1/projects/p1/workspace/cards", "application/json", strings.NewReader(body))
			if err != nil {
				errs <- err
				return
			}
			resp.Body.Close()
			if resp.StatusCode != http.StatusCreated && resp.StatusCode != http.StatusOK {
				errs <- fmt.Errorf("worker %d status = %d", idx, resp.StatusCode)
			}
		}(i)
	}
	wg.Wait()
	close(errs)
	for err := range errs {
		t.Fatal(err)
	}
}


func TestValidateChecklistAndBriefFields(t *testing.T) {
	doc := &CardDocument{
		Format:   CardFormat,
		Version:  CardVersion,
		Template: "checklist",
		Title:    "Slice Checklist",
		BriefRef: "workspace/context/brief.md",
		Items: []CardItem{
			{
				ID:          "c1",
				Title:       "Core loop",
				BriefItemID: "F1",
				Verdict:     "pass",
				Evidence:    "media/proof.png",
			},
		},
	}
	if err := ValidateCardDocument(doc, ""); err != nil {
		t.Fatalf("expected valid checklist doc, got: %v", err)
	}

	badBrief := *doc
	badBrief.BriefRef = "../secret.md"
	if err := ValidateCardDocument(&badBrief, ""); err == nil {
		t.Fatalf("expected traversal brief_ref to fail")
	}

	badVerdict := *doc
	badVerdict.Items = []CardItem{{ID: "c1", Title: "Core loop", Verdict: "unknown"}}
	if err := ValidateCardDocument(&badVerdict, ""); err == nil {
		t.Fatalf("expected invalid verdict to fail")
	}

	badEvidence := *doc
	badEvidence.Items = []CardItem{{ID: "c1", Title: "Core loop", Verdict: "pass", Evidence: "../../etc/passwd"}}
	if err := ValidateCardDocument(&badEvidence, ""); err == nil {
		t.Fatalf("expected traversal evidence to fail")
	}
}

func TestScanProjectGapsAndEndpoint(t *testing.T) {
	projDir := t.TempDir()
	srv, _ := newTestServer(t, projDir)

	// 1. concept stage (no brief.md)
	resp, err := http.Get(srv.URL + "/api/v1/projects/p1/workspace/gaps")
	if err != nil {
		t.Fatalf("GET gaps: %v", err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("status = %d, want 200", resp.StatusCode)
	}
	var gaps ProjectGapsResponse
	if err := json.NewDecoder(resp.Body).Decode(&gaps); err != nil {
		t.Fatalf("decode gaps: %v", err)
	}
	if gaps.Stage != "concept" || gaps.HasBrief {
		t.Fatalf("expected concept stage without brief, got %+v", gaps)
	}

	// 2. brief_ready stage
	ctxDir := filepath.Join(projDir, "workspace", "context")
	_ = os.MkdirAll(ctxDir, 0o755)
	_ = os.WriteFile(filepath.Join(ctxDir, "brief.md"), []byte("# Brief\n## Keep\n- Cozy\n## Avoid\n- Gore\n- F1: Jump\n"), 0o644)
	gaps = ScanProjectGaps("p1", projDir)
	if gaps.Stage != "brief_ready" || !gaps.HasBrief || !gaps.HasKeepAvoid || gaps.BriefItemCount != 1 {
		t.Fatalf("expected brief_ready stage, got %+v", gaps)
	}

	// 3. vertical_slice stage (checklist with broken item)
	stepDir := filepath.Join(projDir, "workspace", "slice-1")
	_ = os.MkdirAll(stepDir, 0o755)
	card := CardDocument{
		Format:   CardFormat,
		Version:  CardVersion,
		Template: "checklist",
		Title:    "Slice 1",
		Items: []CardItem{
			{ID: "i1", Title: "Jump", Verdict: "broken"},
		},
	}
	raw, _ := json.Marshal(card)
	_ = os.WriteFile(filepath.Join(stepDir, "check.card.json"), raw, 0o644)
	gaps = ScanProjectGaps("p1", projDir)
	if gaps.Stage != "vertical_slice" || gaps.ChecklistSummary["broken"] != 1 {
		t.Fatalf("expected vertical_slice stage with 1 broken, got %+v", gaps)
	}

	// 4. playtest_pending stage (all pass, HumanPlaytested=false)
	card.Items[0].Verdict = "pass"
	raw, _ = json.Marshal(card)
	_ = os.WriteFile(filepath.Join(stepDir, "check.card.json"), raw, 0o644)
	gaps = ScanProjectGaps("p1", projDir)
	if gaps.Stage != "playtest_pending" || gaps.HumanPlaytested {
		t.Fatalf("expected playtest_pending stage, got %+v", gaps)
	}

	// 5. ready_for_export stage (HumanPlaytested=true)
	card.HumanPlaytested = true
	raw, _ = json.Marshal(card)
	_ = os.WriteFile(filepath.Join(stepDir, "check.card.json"), raw, 0o644)
	gaps = ScanProjectGaps("p1", projDir)
	if gaps.Stage != "ready_for_export" || !gaps.HumanPlaytested {
		t.Fatalf("expected ready_for_export stage, got %+v", gaps)
	}
}
