package gateway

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

	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/auth"
	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/config"
	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/registry"
)

func newTestWorkbenchServer(t *testing.T, root string) *Server {
	t.Helper()
	cfg := config.Config{
		ListenAddr:    "127.0.0.1:0",
		SigningSecret: []byte("test-signing-secret-32-bytes-ok!"),
		WorkbenchRoot: root,
		HeartbeatTTL:  15 * time.Second,
		SessionTTL:    time.Hour,
		JoinTicketTTL: time.Minute,
	}
	return NewServer(cfg, registry.NewStore(nil), auth.NewTokenService(cfg.SigningSecret, nil), nil)
}

func TestWorkbenchStaticAndDisabledState(t *testing.T) {
	srv := newTestWorkbenchServer(t, "")
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	for _, path := range []string{"/", "/favicon.ico", "/static/styles.css", "/static/app.js"} {
		resp, err := http.Get(ts.URL + path)
		if err != nil {
			t.Fatalf("GET %s: %v", path, err)
		}
		_ = resp.Body.Close()
		if resp.StatusCode != http.StatusOK {
			t.Fatalf("GET %s status = %d, want 200", path, resp.StatusCode)
		}
	}

	resp404, err := http.Get(ts.URL + "/does-not-exist")
	if err != nil {
		t.Fatalf("GET /does-not-exist: %v", err)
	}
	_ = resp404.Body.Close()
	if resp404.StatusCode != http.StatusNotFound {
		t.Fatalf("GET /does-not-exist status = %d, want 404", resp404.StatusCode)
	}

	catResp, err := http.Get(ts.URL + "/api/v1/workbench/catalog")
	if err != nil {
		t.Fatalf("GET catalog: %v", err)
	}
	_ = catResp.Body.Close()
	if catResp.StatusCode != http.StatusNotFound {
		t.Fatalf("catalog when disabled = %d, want 404", catResp.StatusCode)
	}
}

func TestWorkbenchCatalogBlocksRecipesAssetsAndSecurity(t *testing.T) {
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, "data"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(root, "assets", "textures", "blocks"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "assets", "textures", "blocks", "dirt.png"), []byte("png"), 0o644); err != nil {
		t.Fatal(err)
	}
	blocks := `[{"id":0,"key":"air","name":"Air","solid":false,"transparent":true,"hardness":0,"light_emission":0,"textures":{"top":"air"},"drop_item":null},{"id":1,"key":"dirt","name":"Dirt","solid":true,"transparent":false,"hardness":0.5,"light_emission":0,"textures":{"top":"dirt"},"drop_item":"dirt"}]`
	recipes := `[{"key":"craft_dirt","name":"Dirt","inputs":[{"item":"dirt","count":1}],"output":{"item":"dirt","count":1}}]`
	if err := os.WriteFile(filepath.Join(root, "data", "blocks.json"), []byte(blocks), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "data", "recipes.json"), []byte(recipes), 0o644); err != nil {
		t.Fatal(err)
	}

	srv := newTestWorkbenchServer(t, root)
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	// Catalog
	catResp, err := http.Get(ts.URL + "/api/v1/workbench/catalog")
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = catResp.Body.Close() }()
	if catResp.StatusCode != http.StatusOK {
		t.Fatalf("catalog status = %d", catResp.StatusCode)
	}

	// Block asset valid + invalid
	assetOK, err := http.Get(ts.URL + "/assets/blocks/dirt.png")
	if err != nil {
		t.Fatal(err)
	}
	_ = assetOK.Body.Close()
	if assetOK.StatusCode != http.StatusOK {
		t.Fatalf("dirt.png status = %d", assetOK.StatusCode)
	}

	assetBad, err := http.Get(ts.URL + "/assets/blocks/bad.txt")
	if err != nil {
		t.Fatal(err)
	}
	_ = assetBad.Body.Close()
	if assetBad.StatusCode != http.StatusBadRequest {
		t.Fatalf("bad.txt status = %d, want 400", assetBad.StatusCode)
	}

	// PUT blocks rejects missing air
	reqBadAir, _ := http.NewRequest(http.MethodPut, ts.URL+"/api/v1/workbench/blocks", strings.NewReader(`[{"id":1,"key":"dirt","name":"Dirt","hardness":0.5,"light_emission":0}]`))
	resBadAir, err := http.DefaultClient.Do(reqBadAir)
	if err != nil {
		t.Fatal(err)
	}
	_ = resBadAir.Body.Close()
	if resBadAir.StatusCode != http.StatusBadRequest {
		t.Fatalf("missing air status = %d, want 400", resBadAir.StatusCode)
	}

	// Non-loopback RemoteAddr rejected (403)
	rec := httptest.NewRecorder()
	reqRemote := httptest.NewRequest(http.MethodPut, "/api/v1/workbench/blocks", bytes.NewReader([]byte(blocks)))
	reqRemote.RemoteAddr = "203.0.113.10:12345"
	srv.Handler().ServeHTTP(rec, reqRemote)
	if rec.Code != http.StatusForbidden {
		t.Fatalf("non-loopback status = %d, want 403", rec.Code)
	}

	// Runtimes endpoint
	rtResp, err := http.Get(ts.URL + "/api/v1/workbench/runtimes")
	if err != nil {
		t.Fatal(err)
	}
	defer func() { _ = rtResp.Body.Close() }()
	if rtResp.StatusCode != http.StatusOK {
		t.Fatalf("runtimes status = %d", rtResp.StatusCode)
	}
	var rtBody struct {
		Runtimes []aiRuntimeInfo `json:"runtimes"`
	}
	if err := json.NewDecoder(rtResp.Body).Decode(&rtBody); err != nil {
		t.Fatal(err)
	}
	if len(rtBody.Runtimes) != 3 {
		t.Fatalf("expected 3 runtimes, got %d", len(rtBody.Runtimes))
	}

	// Launch rejects unknown target
	lResp, err := http.Post(ts.URL+"/api/v1/workbench/launch", "application/json", strings.NewReader(`{"target":"rm"}`))
	if err != nil {
		t.Fatal(err)
	}
	_ = lResp.Body.Close()
	if lResp.StatusCode != http.StatusBadRequest {
		t.Fatalf("invalid launch target = %d, want 400", lResp.StatusCode)
	}
}

func TestAIStreamParsers(t *testing.T) {
	agyEvs := parseAntigravityLine(`{"event":"step_update","conversation_id":"c-1","step_update":{"step_index":1,"step_type":"run_command","tool_name":"run_command","state":"DONE","text_delta":"你好"}}`, false)
	if len(agyEvs) < 3 {
		t.Fatalf("expected >=3 antigravity events, got %d", len(agyEvs))
	}

	claudeEvs := parseClaudeLine(`{"type":"stream_event","session_id":"s-1","event":{"type":"content_block_delta","delta":{"type":"text_delta","text":"hi"}}}`, false)
	if len(claudeEvs) != 2 || claudeEvs[1].Delta != "hi" {
		t.Fatalf("unexpected claude events: %+v", claudeEvs)
	}

	codexEvs := parseCodexLine(`{"type":"thread.started","thread_id":"t-1"}`)
	if len(codexEvs) != 1 || codexEvs[0].NativeSessionID != "t-1" {
		t.Fatalf("unexpected codex events: %+v", codexEvs)
	}
}
