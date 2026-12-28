package gateway

import (
	"bytes"
	"encoding/base64"
	"encoding/json"
	"image"
	"image/color"
	"image/png"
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

func makeTestPNG(t *testing.T, w, h int) []byte {
	t.Helper()
	img := image.NewRGBA(image.Rect(0, 0, w, h))
	img.Set(0, 0, color.RGBA{R: 255, G: 0, B: 0, A: 255})
	var buf bytes.Buffer
	if err := png.Encode(&buf, img); err != nil {
		t.Fatalf("png.Encode: %v", err)
	}
	return buf.Bytes()
}

func TestWorkbenchM1Endpoints(t *testing.T) {
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, "data"), 0o755); err != nil {
		t.Fatalf("mkdir data: %v", err)
	}
	if err := os.WriteFile(filepath.Join(root, "data", "blocks.json"), []byte(`[{"id":0,"key":"air","name":"Air","solid":false,"transparent":true,"hardness":0,"light_emission":0,"textures":{},"drop_item":null}]`), 0o644); err != nil {
		t.Fatalf("write blocks.json: %v", err)
	}
	if err := os.WriteFile(filepath.Join(root, "data", "recipes.json"), []byte(`[]`), 0o644); err != nil {
		t.Fatalf("write recipes.json: %v", err)
	}
	srv := newTestWorkbenchServer(t, root)
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	// 1. Catalog in minimal temp dir returns empty arrays for optional resources
	res, err := http.Get(ts.URL + "/api/v1/workbench/catalog")
	if err != nil {
		t.Fatalf("GET catalog: %v", err)
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 catalog, got %d", res.StatusCode)
	}
	var cat map[string]any
	if err := json.NewDecoder(res.Body).Decode(&cat); err != nil {
		t.Fatalf("decode catalog: %v", err)
	}
	if _, ok := cat["preview_ready"].(bool); !ok {
		t.Fatalf("expected preview_ready bool in catalog")
	}
	for _, field := range []string{"items", "entities", "biomes", "maps", "structures", "sprites"} {
		arr, ok := cat[field].([]any)
		if !ok || len(arr) != 0 {
			t.Fatalf("expected empty array for %s, got %#v", field, cat[field])
		}
	}

	// 2. PUT items
	putReq, _ := http.NewRequest(http.MethodPut, ts.URL+"/api/v1/workbench/items",
		bytes.NewBufferString(`[{"key":"wood_sword","name":"Wood Sword","max_stack":1}]`))
	putReq.Header.Set("Content-Type", "application/json")
	if resp, err := http.DefaultClient.Do(putReq); err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("PUT items failed: %v, %v", err, resp)
	}

	// 3. PUT entities (must keep player)
	entBad, _ := http.NewRequest(http.MethodPut, ts.URL+"/api/v1/workbench/entities",
		bytes.NewBufferString(`[{"key":"slime","name":"Slime"}]`))
	if resp, err := http.DefaultClient.Do(entBad); err != nil || resp.StatusCode != http.StatusBadRequest {
		t.Fatalf("expected 400 when player missing, got %v, %v", err, resp)
	}
	entGood, _ := http.NewRequest(http.MethodPut, ts.URL+"/api/v1/workbench/entities",
		bytes.NewBufferString(`[{"key":"player","name":"Hero"}]`))
	if resp, err := http.DefaultClient.Do(entGood); err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("PUT entities failed: %v, %v", err, resp)
	}

	// 4. PUT biomes (len >= 1)
	bioBad, _ := http.NewRequest(http.MethodPut, ts.URL+"/api/v1/workbench/biomes", bytes.NewBufferString(`[]`))
	if resp, err := http.DefaultClient.Do(bioBad); err != nil || resp.StatusCode != http.StatusBadRequest {
		t.Fatalf("expected 400 for empty biomes, got %v, %v", err, resp)
	}
	bioGood, _ := http.NewRequest(http.MethodPut, ts.URL+"/api/v1/workbench/biomes",
		bytes.NewBufferString(`[{"key":"plains","name":"Plains"}]`))
	if resp, err := http.DefaultClient.Do(bioGood); err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("PUT biomes failed: %v, %v", err, resp)
	}

	// 5. Maps & active-map
	for _, k := range []string{"sunlit_grove", "highland_ruins"} {
		mReq, _ := http.NewRequest(http.MethodPut, ts.URL+"/api/v1/workbench/maps/"+k,
			bytes.NewBufferString(`{"name":"Map `+k+`"}`))
		if resp, err := http.DefaultClient.Do(mReq); err != nil || resp.StatusCode != http.StatusOK {
			t.Fatalf("PUT map %s failed: %v, %v", k, err, resp)
		}
	}
	actReq, _ := http.NewRequest(http.MethodPut, ts.URL+"/api/v1/workbench/active-map",
		bytes.NewBufferString(`{"active_map":"sunlit_grove"}`))
	if resp, err := http.DefaultClient.Do(actReq); err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("PUT active-map failed: %v, %v", err, resp)
	}
	delActive, _ := http.NewRequest(http.MethodDelete, ts.URL+"/api/v1/workbench/maps/sunlit_grove", nil)
	if resp, err := http.DefaultClient.Do(delActive); err != nil || resp.StatusCode != http.StatusBadRequest {
		t.Fatalf("expected 400 deleting active map, got %v, %v", err, resp)
	}
	delOther, _ := http.NewRequest(http.MethodDelete, ts.URL+"/api/v1/workbench/maps/highland_ruins", nil)
	if resp, err := http.DefaultClient.Do(delOther); err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("DELETE non-active map failed: %v, %v", err, resp)
	}

	// 6. Structures (size 1..=32)
	stBad, _ := http.NewRequest(http.MethodPut, ts.URL+"/api/v1/workbench/structures/camp",
		bytes.NewBufferString(`{"name":"Camp","size":[33,4,5]}`))
	if resp, err := http.DefaultClient.Do(stBad); err != nil || resp.StatusCode != http.StatusBadRequest {
		t.Fatalf("expected 400 for structure size > 32, got %v, %v", err, resp)
	}
	stGood, _ := http.NewRequest(http.MethodPut, ts.URL+"/api/v1/workbench/structures/camp",
		bytes.NewBufferString(`{"name":"Camp","size":[5,4,5]}`))
	if resp, err := http.DefaultClient.Do(stGood); err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("PUT structure failed: %v, %v", err, resp)
	}
	stDel, _ := http.NewRequest(http.MethodDelete, ts.URL+"/api/v1/workbench/structures/camp", nil)
	if resp, err := http.DefaultClient.Do(stDel); err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("DELETE structure failed: %v, %v", err, resp)
	}

	// 7. Sprites (16x24 raw PNG + 32x32 JSON base64 + invalid 10x10)
	spBad := makeTestPNG(t, 10, 10)
	respBad, err := http.Post(ts.URL+"/api/v1/workbench/sprites/bad_sprite", "image/png", bytes.NewReader(spBad))
	if err != nil || respBad.StatusCode != http.StatusBadRequest {
		t.Fatalf("expected 400 for 10x10 sprite, got %v, %v", err, respBad)
	}

	spHero := makeTestPNG(t, 16, 24)
	respHero, err := http.Post(ts.URL+"/api/v1/workbench/sprites/zebra", "image/png", bytes.NewReader(spHero))
	if err != nil || respHero.StatusCode != http.StatusOK {
		t.Fatalf("POST raw sprite failed: %v, %v", err, respHero)
	}

	spAlpha := makeTestPNG(t, 32, 32)
	b64Body, _ := json.Marshal(map[string]string{"png_base64": base64.StdEncoding.EncodeToString(spAlpha)})
	respAlpha, err := http.Post(ts.URL+"/api/v1/workbench/sprites/alpha", "application/json", bytes.NewReader(b64Body))
	if err != nil || respAlpha.StatusCode != http.StatusOK {
		t.Fatalf("POST base64 sprite failed: %v, %v", err, respAlpha)
	}

	getSp, err := http.Get(ts.URL + "/assets/sprites/zebra.png")
	if err != nil || getSp.StatusCode != http.StatusOK {
		t.Fatalf("GET sprite asset failed: %v, %v", err, getSp)
	}

	// Verify manifest sorted by name
	manifestRaw, err := os.ReadFile(filepath.Join(root, "assets", "manifest.json"))
	if err != nil {
		t.Fatalf("read manifest: %v", err)
	}
	var manifest struct {
		Sprites []struct {
			Name string `json:"name"`
		} `json:"sprites"`
	}
	if err := json.Unmarshal(manifestRaw, &manifest); err != nil {
		t.Fatalf("unmarshal manifest: %v", err)
	}
	if len(manifest.Sprites) != 2 || manifest.Sprites[0].Name != "alpha" || manifest.Sprites[1].Name != "zebra" {
		t.Fatalf("expected sorted sprites [alpha, zebra], got %#v", manifest.Sprites)
	}

	// 8. Map preview returns 503 preview_unavailable when binary missing
	prevResp, err := http.Post(ts.URL+"/api/v1/workbench/map-preview", "application/json", bytes.NewBufferString(`{}`))
	if err != nil || prevResp.StatusCode != http.StatusServiceUnavailable {
		t.Fatalf("expected 503 preview_unavailable, got %v, %v", err, prevResp)
	}
}
