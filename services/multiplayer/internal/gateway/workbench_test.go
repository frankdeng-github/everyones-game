package gateway

import (
	"bytes"
	"encoding/base64"
	"encoding/json"
	"image"
	"image/color"
	"image/png"
	"io"
	"io/fs"
	"net"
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
		ListenAddr:     "127.0.0.1:0",
		SigningSecret:  []byte("test-signing-secret-32-bytes-ok!"),
		WorkbenchRoot:  root,
		EnableRepoMode: true,
		HeartbeatTTL:   15 * time.Second,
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

	respTrav, err := http.Get(ts.URL + "/static/../workbench.go")
	if err != nil {
		t.Fatalf("GET /static/../workbench.go: %v", err)
	}
	_ = respTrav.Body.Close()
	if respTrav.StatusCode != http.StatusNotFound {
		t.Fatalf("GET /static/../workbench.go status = %d, want 404", respTrav.StatusCode)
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
		Runtimes []struct {
			ID string `json:"id"`
		} `json:"runtimes"`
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

func TestWorkbenchIconsAndManifestPreservation(t *testing.T) {
	root := t.TempDir()
	for _, sub := range []string{"data", "assets/icons/items", "assets/sprites"} {
		if err := os.MkdirAll(filepath.Join(root, sub), 0o755); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.WriteFile(filepath.Join(root, "data", "blocks.json"), []byte(`[{"id":0,"key":"air","name":"Air","solid":false,"transparent":true,"hardness":0,"light_emission":0,"textures":{},"drop_item":null}]`), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "data", "recipes.json"), []byte(`[]`), 0o644); err != nil {
		t.Fatal(err)
	}

	// Write a 1x1 PNG icon
	pngBytes := []byte{
		0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a, 0x00, 0x00, 0x00, 0x0d, 0x49, 0x48, 0x44, 0x52,
		0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x01, 0x08, 0x06, 0x00, 0x00, 0x00, 0x1f, 0x15, 0xc4,
		0x89, 0x00, 0x00, 0x00, 0x0a, 0x49, 0x44, 0x41, 0x54, 0x78, 0x9c, 0x63, 0x00, 0x01, 0x00, 0x00,
		0x05, 0x00, 0x01, 0x0d, 0x0a, 0x2d, 0xb4, 0x00, 0x00, 0x00, 0x00, 0x49, 0x45, 0x4e, 0x44, 0xae,
		0x42, 0x60, 0x82,
	}
	if err := os.WriteFile(filepath.Join(root, "assets", "icons", "items", "pickaxe.png"), pngBytes, 0o644); err != nil {
		t.Fatal(err)
	}
	initialManifest := `{"textures":[],"icons":[{"name":"pickaxe","path":"assets/icons/items/pickaxe.png","source":"create_art"}],"sprites":[{"name":"existing_mob","path":"assets/sprites/existing_mob.png","size":[16,24],"source":"create_art"}]}`
	if err := os.WriteFile(filepath.Join(root, "assets", "manifest.json"), []byte(initialManifest), 0o644); err != nil {
		t.Fatal(err)
	}

	srv := NewServer(config.Config{WorkbenchRoot: root, EnableRepoMode: true}, nil, nil, nil)
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	// Icon serving: 200 OK, 400 bad name, 404 missing
	resp, err := http.Get(ts.URL + "/assets/icons/items/pickaxe.png")
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 for pickaxe.png, got %v, %v", err, resp)
	}
	_ = resp.Body.Close()

	badResp, err := http.Get(ts.URL + "/assets/icons/items/BAD-NAME.png")
	if err != nil || badResp.StatusCode != http.StatusBadRequest {
		t.Fatalf("expected 400 for invalid icon name, got %v, %v", err, badResp)
	}
	_ = badResp.Body.Close()

	missResp, err := http.Get(ts.URL + "/assets/icons/items/missing.png")
	if err != nil || missResp.StatusCode != http.StatusNotFound {
		t.Fatalf("expected 404 for missing icon, got %v, %v", err, missResp)
	}
	_ = missResp.Body.Close()

	// handlePostSprite preserves icons and existing sprite source, marks saved sprite as manual
	postResp, err := http.Post(ts.URL+"/api/v1/workbench/sprites/hero", "image/png", bytes.NewReader(pngBytes))
	if err != nil || postResp.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 for POST sprite, got %v, %v", err, postResp)
	}
	_ = postResp.Body.Close()

	rawManifest, err := os.ReadFile(filepath.Join(root, "assets", "manifest.json"))
	if err != nil {
		t.Fatal(err)
	}
	var parsed map[string]any
	if err := json.Unmarshal(rawManifest, &parsed); err != nil {
		t.Fatal(err)
	}
	icons, _ := parsed["icons"].([]any)
	if len(icons) != 1 {
		t.Fatalf("expected icons preserved, got %v", parsed["icons"])
	}
	sprites, _ := parsed["sprites"].([]any)
	if len(sprites) != 2 {
		t.Fatalf("expected 2 sprites, got %v", parsed["sprites"])
	}
	sources := map[string]string{}
	for _, s := range sprites {
		m, _ := s.(map[string]any)
		name, _ := m["name"].(string)
		src, _ := m["source"].(string)
		sources[name] = src
	}
	if sources["existing_mob"] != "create_art" || sources["hero"] != "manual" {
		t.Fatalf("unexpected sprite sources: %v", sources)
	}
}

func TestWorkbenchCatalogArtAndGodotProbe(t *testing.T) {
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, "data"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "data", "blocks.json"), []byte(`[{"id":0,"key":"air","name":"Air","solid":false,"transparent":true,"hardness":0,"light_emission":0,"textures":{},"drop_item":null}]`), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "data", "recipes.json"), []byte(`[]`), 0o644); err != nil {
		t.Fatal(err)
	}

	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer ln.Close()
	go func() {
		for {
			c, err := ln.Accept()
			if err != nil {
				return
			}
			_ = c.Close()
		}
	}()
	t.Setenv("EG_GODOT_BRIDGE_ADDR", ln.Addr().String())
	t.Setenv("EG_CREATE_ART_URL", "http://127.0.0.1:1")

	srv := NewServer(config.Config{WorkbenchRoot: root, EnableRepoMode: true}, nil, nil, nil)
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	catResp, err := http.Get(ts.URL + "/api/v1/workbench/catalog")
	if err != nil || catResp.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 catalog, got %v, %v", err, catResp)
	}
	var cat map[string]any
	if err := json.NewDecoder(catResp.Body).Decode(&cat); err != nil {
		t.Fatal(err)
	}
	_ = catResp.Body.Close()
	for _, key := range []string{"icons", "art_summary", "create_art", "godot_bridge"} {
		if _, ok := cat[key]; !ok {
			t.Fatalf("catalog missing %q", key)
		}
	}
	gb, _ := cat["godot_bridge"].(map[string]any)
	if connected, _ := gb["connected"].(bool); !connected {
		t.Fatalf("expected godot_bridge.connected=true, got %v", gb)
	}

	stResp, err := http.Get(ts.URL + "/api/v1/workbench/godot/status")
	if err != nil || stResp.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 godot/status, got %v, %v", err, stResp)
	}
	var st map[string]any
	if err := json.NewDecoder(stResp.Body).Decode(&st); err != nil {
		t.Fatal(err)
	}
	_ = stResp.Body.Close()
	if connected, _ := st["connected"].(bool); !connected {
		t.Fatalf("expected godot/status connected=true, got %v", st)
	}
}

func TestWorkbenchRuntimeOverridesAndRefresh(t *testing.T) {
	t.Setenv("EG_SKIP_MODEL_PROBE", "1")
	root := t.TempDir()
	stateDir := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, "data"), 0o755); err != nil {
		t.Fatal(err)
	}
	srv := NewServer(config.Config{WorkbenchRoot: root, StateDir: stateDir, EnableRepoMode: true}, nil, nil, nil)
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	body := `{"enabled":false,"default_model":"gpt-5-codex","permission_profile":"read-only"}`
	req, _ := http.NewRequest(http.MethodPut, ts.URL+"/api/v1/workbench/runtimes/codex", strings.NewReader(body))
	req.Header.Set("Content-Type", "application/json")
	resp, err := http.DefaultClient.Do(req)
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("PUT runtime failed: %v, %v", err, resp)
	}
	_ = resp.Body.Close()

	getResp, err := http.Get(ts.URL + "/api/v1/workbench/runtimes")
	if err != nil || getResp.StatusCode != http.StatusOK {
		t.Fatalf("GET runtimes failed: %v, %v", err, getResp)
	}
	defer getResp.Body.Close()
	type rtInfo struct {
		ID                string `json:"id"`
		Enabled           bool   `json:"enabled"`
		DefaultModel      string `json:"default_model"`
		PermissionProfile string `json:"permission_profile"`
	}
	var parsed struct {
		Runtimes []rtInfo `json:"runtimes"`
	}
	if err := json.NewDecoder(getResp.Body).Decode(&parsed); err != nil {
		t.Fatal(err)
	}
	var codexRT *rtInfo
	for i := range parsed.Runtimes {
		if parsed.Runtimes[i].ID == "codex" {
			codexRT = &parsed.Runtimes[i]
			break
		}
	}
	if codexRT == nil || codexRT.Enabled || codexRT.DefaultModel != "gpt-5-codex" || codexRT.PermissionProfile != "read-only" {
		t.Fatalf("unexpected codex runtime after override: %+v", codexRT)
	}
	if _, err := os.Stat(filepath.Join(stateDir, "runtimes.json")); err != nil {
		t.Fatalf("expected runtimes.json persisted: %v", err)
	}
}

func TestHandleMapPreviewInvalidMapKey(t *testing.T) {
	root := t.TempDir()
	binPath := filepath.Join(root, "rust", "target", "release", "voxel-map-preview")
	if err := os.MkdirAll(filepath.Dir(binPath), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(binPath, []byte("#!/bin/sh\nexit 0\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	srv := NewServer(config.Config{WorkbenchRoot: root, StateDir: t.TempDir(), EnableRepoMode: true}, nil, nil, nil)
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	resp, err := http.Post(ts.URL+"/api/v1/workbench/map-preview", "application/json", strings.NewReader(`{"map_key":"../bad"}`))
	if err != nil {
		t.Fatal(err)
	}
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusBadRequest {
		t.Fatalf("expected 400 for invalid map_key, got %d", resp.StatusCode)
	}
}

func TestArtBridgeCLIArgs(t *testing.T) {
	root := t.TempDir()
	scriptPath := filepath.Join(root, "tools", "assets", "create_art_bridge.py")
	if err := os.MkdirAll(filepath.Dir(scriptPath), 0o755); err != nil {
		t.Fatal(err)
	}
	script := "#!/usr/bin/env python3\nimport json, sys\nprint(json.dumps({'args': sys.argv[1:]}))\n"
	if err := os.WriteFile(scriptPath, []byte(script), 0o755); err != nil {
		t.Fatal(err)
	}

	srv := NewServer(config.Config{WorkbenchRoot: root, StateDir: t.TempDir(), EnableRepoMode: true}, nil, nil, nil)
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	// 1. gaps -> scan --root <root>
	resp, err := http.Get(ts.URL + "/api/v1/workbench/art/gaps")
	if err != nil {
		t.Fatal(err)
	}
	var out struct {
		Args []string `json:"args"`
	}
	_ = json.NewDecoder(resp.Body).Decode(&out)
	_ = resp.Body.Close()
	if len(out.Args) < 3 || out.Args[0] != "scan" || out.Args[1] != "--root" || out.Args[2] != root {
		t.Fatalf("unexpected scan args: %+v", out.Args)
	}

	// 2. enqueue -> enqueue --root <root> --asset-ids a,b
	resp2, err := http.Post(ts.URL+"/api/v1/workbench/art/enqueue", "application/json", strings.NewReader(`{"items":[{"key":"a"},{"key":"b"}]}`))
	if err != nil {
		t.Fatal(err)
	}
	out.Args = nil
	_ = json.NewDecoder(resp2.Body).Decode(&out)
	_ = resp2.Body.Close()
	if len(out.Args) < 5 || out.Args[0] != "enqueue" || out.Args[3] != "--asset-ids" || out.Args[4] != "a,b" {
		t.Fatalf("unexpected enqueue args: %+v", out.Args)
	}

	// 3. generate -> generate --root <root> --asset-id a --prompt p
	resp3, err := http.Post(ts.URL+"/api/v1/workbench/art/generate", "application/json", strings.NewReader(`{"item":{"key":"a","prompt":"p"}}`))
	if err != nil {
		t.Fatal(err)
	}
	out.Args = nil
	_ = json.NewDecoder(resp3.Body).Decode(&out)
	_ = resp3.Body.Close()
	if len(out.Args) < 7 || out.Args[0] != "generate" || out.Args[3] != "--asset-id" || out.Args[4] != "a" || out.Args[5] != "--prompt" || out.Args[6] != "p" {
		t.Fatalf("unexpected generate args: %+v", out.Args)
	}
}

func TestWorkbenchEmbeddedAppJSAIContract(t *testing.T) {
	var buf strings.Builder
	err := fs.WalkDir(workbenchFS, "web", func(p string, d fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		if d.IsDir() || !strings.HasSuffix(p, ".js") {
			return nil
		}
		raw, err := workbenchFS.ReadFile(p)
		if err != nil {
			return err
		}
		buf.Write(raw)
		buf.WriteByte('\n')
		return nil
	})
	if err != nil {
		t.Fatal(err)
	}
	js := buf.String()
	for _, required := range []string{`r.label`, `"text_delta"`, `"thinking_delta"`, `"tool_start"`, `"tool_end"`, `ev.delta`, `ev.error`} {
		if !strings.Contains(js, required) {
			t.Fatalf("web/*.js missing required AI contract token %q", required)
		}
	}
	if strings.Contains(js, `ev.type === "delta"`) {
		t.Fatalf("web/*.js regressed to legacy ev.type === \"delta\"")
	}
}

func TestWorkbenchGodotReimportTCPBridge(t *testing.T) {
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer ln.Close()
	go func() {
		for {
			c, err := ln.Accept()
			if err != nil {
				return
			}
			buf := make([]byte, 256)
			_, _ = c.Read(buf)
			_, _ = c.Write([]byte("{\"ok\":true,\"scanned\":true}\n"))
			_ = c.Close()
		}
	}()
	t.Setenv("EG_GODOT_BRIDGE_ADDR", ln.Addr().String())

	srv := NewServer(config.Config{WorkbenchRoot: t.TempDir(), EnableRepoMode: true}, nil, nil, nil)
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	resp, err := http.Post(ts.URL+"/api/v1/workbench/godot/reimport", "application/json", nil)
	if err != nil || resp.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 godot/reimport, got %v, %v", err, resp)
	}
	var body map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&body); err != nil {
		t.Fatal(err)
	}
	_ = resp.Body.Close()
	if ok, _ := body["ok"].(bool); !ok {
		t.Fatalf("expected ok=true in reimport response, got %v", body)
	}
}

func TestWorkbench3DCharacterStudioEndpoints(t *testing.T) {
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, "data"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "data", "entities.json"), []byte(`[{"key":"player","name":"Hero","sprite":"hero","model":"hero","visual_type":"sprite_2d"}]`), 0o644); err != nil {
		t.Fatal(err)
	}
	srv := newTestWorkbenchServer(t, root)
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	// 1. Regression: PUT /api/v1/workbench/sprites/{name} must succeed (previously 405)
	sp := makeTestPNG(t, 16, 24)
	reqPut, _ := http.NewRequest(http.MethodPut, ts.URL+"/api/v1/workbench/sprites/hero_put", bytes.NewReader(sp))
	reqPut.Header.Set("Content-Type", "image/png")
	respPut, err := http.DefaultClient.Do(reqPut)
	if err != nil || respPut.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 on PUT sprite, got %v, %v", err, respPut)
	}
	_ = respPut.Body.Close()

	// 2. model/upload rejects non-glTF bytes
	respBad, err := http.Post(ts.URL+"/api/v1/workbench/entities/player/model/upload", "model/gltf-binary", strings.NewReader("not-a-glb"))
	if err != nil || respBad.StatusCode != http.StatusBadRequest {
		t.Fatalf("expected 400 for invalid glb, got %v, %v", err, respBad)
	}
	_ = respBad.Body.Close()

	// 3. model/upload accepts valid glTF bytes and serves via GET /assets/models/entities/hero.glb
	glbBytes := []byte("glTF\x02\x00\x00\x00\x14\x00\x00\x00\x00\x00\x00\x00JSON")
	respUp, err := http.Post(ts.URL+"/api/v1/workbench/entities/player/model/upload", "model/gltf-binary", bytes.NewReader(glbBytes))
	if err != nil || respUp.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 for valid glb upload, got %v, %v", err, respUp)
	}
	_ = respUp.Body.Close()

	respGet, err := http.Get(ts.URL + "/assets/models/entities/hero.glb")
	if err != nil || respGet.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 on GET hero.glb, got %v, %v", err, respGet)
	}
	if ct := respGet.Header.Get("Content-Type"); ct != "model/gltf-binary" {
		t.Fatalf("expected model/gltf-binary, got %q", ct)
	}
	_ = respGet.Body.Close()

	// 4. concept/upload validates PNG and serves via GET /assets/concepts/entities/hero.png
	conceptPNG := makeTestPNG(t, 64, 64)
	respConcept, err := http.Post(ts.URL+"/api/v1/workbench/entities/player/concept/upload", "image/png", bytes.NewReader(conceptPNG))
	if err != nil || respConcept.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 on concept upload, got %v, %v", err, respConcept)
	}
	_ = respConcept.Body.Close()

	respGetConcept, err := http.Get(ts.URL + "/assets/concepts/entities/hero.png")
	if err != nil || respGetConcept.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 on GET hero.png, got %v, %v", err, respGetConcept)
	}
	_ = respGetConcept.Body.Close()

	// 5. PUT /api/v1/workbench/entities/{key}/visual updates entities.json and rejects invalid visual_type
	reqVisBad, _ := http.NewRequest(http.MethodPut, ts.URL+"/api/v1/workbench/entities/player/visual", strings.NewReader(`{"visual_type":"invalid_mode"}`))
	reqVisBad.Header.Set("Content-Type", "application/json")
	respVisBad, err := http.DefaultClient.Do(reqVisBad)
	if err != nil || respVisBad.StatusCode != http.StatusBadRequest {
		t.Fatalf("expected 400 for invalid visual_type, got %v, %v", err, respVisBad)
	}
	_ = respVisBad.Body.Close()

	reqVisOk, _ := http.NewRequest(http.MethodPut, ts.URL+"/api/v1/workbench/entities/player/visual", strings.NewReader(`{"visual_type":"voxel_model","model":"hero","art_prompt":"voxel hero"}`))
	reqVisOk.Header.Set("Content-Type", "application/json")
	respVisOk, err := http.DefaultClient.Do(reqVisOk)
	if err != nil || respVisOk.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 for valid visual update, got %v, %v", err, respVisOk)
	}
	_ = respVisOk.Body.Close()
}

func TestWorkbenchWebUIScopedTabsEBOAndToastWrap(t *testing.T) {
	appJS, err := fs.ReadFile(workbenchFS, "web/app.js")
	if err != nil {
		t.Fatal(err)
	}
	appStr := string(appJS)
	if strings.Contains(appStr, `querySelectorAll('[role="tab"]')`) || strings.Contains(appStr, `querySelectorAll('[role="tabpanel"]')`) {
		t.Fatalf("web/app.js must scope top-level tab/panel queries to .studio-pane")
	}
	if !strings.Contains(appStr, `.studio-pane > .tablist > [role="tab"]`) || !strings.Contains(appStr, `.studio-pane > [role="tabpanel"]`) {
		t.Fatalf("web/app.js missing scoped .studio-pane tab/panel selectors")
	}

	viewerJS, err := fs.ReadFile(workbenchFS, "web/js/viewer3d.js")
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(viewerJS), `return { vao, buffers, ebo,`) {
		t.Fatalf("web/js/viewer3d.js must return ebo on primitive object for indexed GLB rendering")
	}

	stylesCSS, err := fs.ReadFile(workbenchFS, "web/styles.css")
	if err != nil {
		t.Fatal(err)
	}
	cssStr := string(stylesCSS)
	if !strings.Contains(cssStr, "max-width:") || !strings.Contains(cssStr, "overflow-wrap:") {
		t.Fatalf("web/styles.css .toast must define max-width and overflow-wrap")
	}
	if !strings.Contains(cssStr, "white-space: nowrap") || !strings.Contains(cssStr, "flex-shrink: 0") {
		t.Fatalf("web/styles.css .tool-name must prevent mid-word wrapping")
	}
	if !strings.Contains(cssStr, "[hidden] { display: none !important; }") {
		t.Fatalf("web/styles.css must enforce [hidden] { display: none !important; }")
	}

	stateJS, err := fs.ReadFile(workbenchFS, "web/js/state.js")
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(stateJS), "ensureEditablePermission") {
		t.Fatalf("web/js/state.js must auto-switch read-only permission on edit prompts")
	}

	aiJS, err := fs.ReadFile(workbenchFS, "web/js/ai.js")
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(aiJS), "updatePermissionBadgeStyle") {
		t.Fatalf("web/js/ai.js must highlight read-only permission and reset on new chat")
	}
}

func TestWorkbenchAIChatMapContextAndMarkdown(t *testing.T) {
	aiBytes, err := fs.ReadFile(workbenchFS, "web/js/ai.js")
	if err != nil {
		t.Fatal(err)
	}
	aiStr := string(aiBytes)
	if !strings.Contains(aiStr, "m?.gen?.sea_level") {
		t.Fatalf("web/js/ai.js must read sea_level from m?.gen?.sea_level")
	}
	if strings.Contains(aiStr, "sea_level=${m.sea_level}") {
		t.Fatalf("web/js/ai.js must not read top-level m.sea_level directly")
	}
	if !strings.Contains(aiStr, "prefixTemplate") {
		t.Fatalf("web/js/ai.js must guard against submitting unedited prefixTemplate")
	}
	if !strings.Contains(aiStr, "export function renderSafeMarkdown") {
		t.Fatalf("web/js/ai.js must export renderSafeMarkdown")
	}
	for _, cls := range []string{"msg-file-ref", "msg-link", "msg-hr", "msg-h", "msg-ol"} {
		if !strings.Contains(aiStr, cls) {
			t.Fatalf("web/js/ai.js missing markdown class %q", cls)
		}
	}

	stateBytes, err := fs.ReadFile(workbenchFS, "web/js/state.js")
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(stateBytes), "prefixTemplate") {
		t.Fatalf("web/js/state.js must track prefixTemplate on injectAIPrompt/sendPromptToAI")
	}

	cssBytes, err := fs.ReadFile(workbenchFS, "web/styles.css")
	if err != nil {
		t.Fatal(err)
	}
	cssStr := string(cssBytes)
	for _, sel := range []string{".msg-h", ".msg-hr", ".msg-ol", ".msg-link", ".msg-file-ref"} {
		if !strings.Contains(cssStr, sel) {
			t.Fatalf("web/styles.css missing markdown style %q", sel)
		}
	}
}

func TestWorkbenchBridgeUnwrapsJSONError(t *testing.T) {
	root := t.TempDir()
	scriptDir := filepath.Join(root, "tools", "assets")
	if err := os.MkdirAll(scriptDir, 0o755); err != nil {
		t.Fatal(err)
	}
	fakeBridge := "#!/usr/bin/env python3\nimport json, sys\nprint(json.dumps({'ok': False, 'error': 'gateway failed: 需要登录'}, ensure_ascii=False))\nsys.exit(1)\n"
	if err := os.WriteFile(filepath.Join(scriptDir, "create_art_bridge.py"), []byte(fakeBridge), 0o755); err != nil {
		t.Fatal(err)
	}

	srv := NewServer(config.Config{WorkbenchRoot: root, EnableRepoMode: true}, nil, nil, nil)
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	resp, err := http.Post(ts.URL+"/api/v1/workbench/art/generate", "application/json", strings.NewReader(`{"item":{"key":"a","prompt":"p"}}`))
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusBadGateway {
		t.Fatalf("expected 502, got %d", resp.StatusCode)
	}
	var body struct {
		Error struct {
			Code    string `json:"code"`
			Message string `json:"message"`
		} `json:"error"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&body); err != nil {
		t.Fatal(err)
	}
	if body.Error.Message != "gateway failed: 需要登录" {
		t.Fatalf("expected unwrapped error message, got %q", body.Error.Message)
	}
}

func TestWorkbenchBlockTextureUpload(t *testing.T) {
	root := t.TempDir()
	srv := newTestWorkbenchServer(t, root)
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	// 1. Reject air and invalid texture names
	pngBytes := makeTestPNG(t, 16, 16)
	for _, badName := range []string{"air", "Bad-Name"} {
		respBad, err := http.Post(ts.URL+"/api/v1/workbench/blocks/textures/"+badName, "image/png", bytes.NewReader(pngBytes))
		if err != nil {
			t.Fatal(err)
		}
		_ = respBad.Body.Close()
		if respBad.StatusCode != http.StatusBadRequest {
			t.Fatalf("expected 400 for %q, got %d", badName, respBad.StatusCode)
		}
	}

	// 2. Upload valid PNG for grass_top and verify GET serves it with no-store
	respOk, err := http.Post(ts.URL+"/api/v1/workbench/blocks/textures/grass_top", "image/png", bytes.NewReader(pngBytes))
	if err != nil {
		t.Fatal(err)
	}
	_ = respOk.Body.Close()
	if respOk.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 for grass_top upload, got %d", respOk.StatusCode)
	}

	respGet, err := http.Get(ts.URL + "/assets/blocks/grass_top.png")
	if err != nil {
		t.Fatal(err)
	}
	defer respGet.Body.Close()
	if respGet.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 on GET grass_top.png, got %d", respGet.StatusCode)
	}
	if cc := respGet.Header.Get("Cache-Control"); cc != "no-store" {
		t.Fatalf("expected Cache-Control: no-store, got %q", cc)
	}
}

func TestWorkbenchLaunchAcceptsMapAndMapKeyAndDetaches(t *testing.T) {
	root := t.TempDir()
	scriptsDir := filepath.Join(root, "scripts")
	if err := os.MkdirAll(scriptsDir, 0o755); err != nil {
		t.Fatal(err)
	}
	markerPath := filepath.Join(root, "launch_marker.json")
	stubScript := `#!/usr/bin/env python3
import json, os, sys
tmp = sys.argv[1] if False else "` + markerPath + `.tmp"
out = "` + markerPath + `"
payload = {
    "argv": sys.argv[1:],
    "reuse_backend": os.environ.get("EG_REUSE_BACKEND", ""),
    "detached": os.getsid(0) == os.getpid(),
}
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(payload, f)
os.replace(tmp, out)
`
	if err := os.WriteFile(filepath.Join(scriptsDir, "launcher.py"), []byte(stubScript), 0o755); err != nil {
		t.Fatal(err)
	}

	srv := newTestWorkbenchServer(t, root)
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	waitMarker := func() map[string]any {
		deadline := time.Now().Add(2 * time.Second)
		for time.Now().Before(deadline) {
			if raw, err := os.ReadFile(markerPath); err == nil {
				_ = os.Remove(markerPath)
				var m map[string]any
				if err := json.Unmarshal(raw, &m); err != nil {
					t.Fatalf("unmarshal marker: %v", err)
				}
				return m
			}
			time.Sleep(15 * time.Millisecond)
		}
		t.Fatalf("timed out waiting for %s", markerPath)
		return nil
	}

	// 1. Backwards-compatible map_key + reset_save
	resp1, err := http.Post(ts.URL+"/api/v1/workbench/launch", "application/json", strings.NewReader(`{"target":"play","reset_save":true,"map_key":"sunlit_grove"}`))
	if err != nil {
		t.Fatal(err)
	}
	_ = resp1.Body.Close()
	if resp1.StatusCode != http.StatusAccepted {
		t.Fatalf("expected 202 for map_key launch, got %d", resp1.StatusCode)
	}
	m1 := waitMarker()
	if m1["reuse_backend"] != "1" {
		t.Fatalf("expected EG_REUSE_BACKEND=1, got %v", m1["reuse_backend"])
	}
	if detached, _ := m1["detached"].(bool); !detached {
		t.Fatalf("expected detached session, got %v", m1["detached"])
	}
	argv1, _ := m1["argv"].([]any)
	want1 := []string{"start", "--keep-backend", "--map", "sunlit_grove", "--reset-save"}
	if len(argv1) != len(want1) {
		t.Fatalf("argv1 = %v, want %v", argv1, want1)
	}
	for i, w := range want1 {
		if argv1[i] != w {
			t.Fatalf("argv1[%d] = %v, want %s", i, argv1[i], w)
		}
	}

	// 2. Canonical map field
	resp2, err := http.Post(ts.URL+"/api/v1/workbench/launch", "application/json", strings.NewReader(`{"target":"play","reset_save":false,"map":"highland_ruins"}`))
	if err != nil {
		t.Fatal(err)
	}
	_ = resp2.Body.Close()
	if resp2.StatusCode != http.StatusAccepted {
		t.Fatalf("expected 202 for map launch, got %d", resp2.StatusCode)
	}
	m2 := waitMarker()
	argv2, _ := m2["argv"].([]any)
	want2 := []string{"start", "--keep-backend", "--map", "highland_ruins"}
	if len(argv2) != len(want2) {
		t.Fatalf("argv2 = %v, want %v", argv2, want2)
	}
	for i, w := range want2 {
		if argv2[i] != w {
			t.Fatalf("argv2[%d] = %v, want %s", i, argv2[i], w)
		}
	}

	// 3. Conflicting map and map_key rejected
	resp3, err := http.Post(ts.URL+"/api/v1/workbench/launch", "application/json", strings.NewReader(`{"target":"play","map":"sunlit_grove","map_key":"highland_ruins"}`))
	if err != nil {
		t.Fatal(err)
	}
	_ = resp3.Body.Close()
	if resp3.StatusCode != http.StatusBadRequest {
		t.Fatalf("expected 400 for conflicting map/map_key, got %d", resp3.StatusCode)
	}

	// 4. Invalid map_key rejected
	resp4, err := http.Post(ts.URL+"/api/v1/workbench/launch", "application/json", strings.NewReader(`{"target":"play","map_key":"../bad"}`))
	if err != nil {
		t.Fatal(err)
	}
	_ = resp4.Body.Close()
	if resp4.StatusCode != http.StatusBadRequest {
		t.Fatalf("expected 400 for invalid map_key, got %d", resp4.StatusCode)
	}

	// 5. Embedded web/js/art.js sends map: (not map_key:) and uses formatErr
	artJS, err := fs.ReadFile(workbenchFS, "web/js/art.js")
	if err != nil {
		t.Fatal(err)
	}
	artStr := string(artJS)
	if strings.Contains(artStr, "map_key:") {
		t.Fatalf("web/js/art.js must send map: instead of map_key:")
	}
	if !strings.Contains(artStr, "map: state.catalog.active_map") || !strings.Contains(artStr, "formatErr(data, res.status)") {
		t.Fatalf("web/js/art.js missing canonical map payload or formatErr")
	}
}

func TestRepoModeDisabledGuardsLegacyWritesAndHealthz(t *testing.T) {
	root, err := filepath.Abs("../../../..")
	if err != nil {
		t.Fatal(err)
	}
	cfg := config.Config{
		ListenAddr:     "127.0.0.1:0",
		SigningSecret:  []byte("test-signing-secret-32-bytes-ok!"),
		WorkbenchRoot:  root,
		EnableRepoMode: false,
		HeartbeatTTL:   15 * time.Second,
		SessionTTL:     time.Hour,
		JoinTicketTTL:  time.Minute,
	}
	srv := NewServer(cfg, registry.NewStore(nil), auth.NewTokenService(cfg.SigningSecret, nil), nil)
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	// 1. /healthz reports repo_mode_enabled: false
	resp, err := http.Get(ts.URL + "/healthz")
	if err != nil {
		t.Fatal(err)
	}
	var health map[string]any
	if err := json.NewDecoder(resp.Body).Decode(&health); err != nil {
		t.Fatal(err)
	}
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 on /healthz, got %d", resp.StatusCode)
	}
	if enabled, ok := health["repo_mode_enabled"].(bool); !ok || enabled {
		t.Fatalf("expected repo_mode_enabled=false, got %v", health["repo_mode_enabled"])
	}

	// 2. GET /api/v1/workbench/catalog succeeds (200)
	catResp, err := http.Get(ts.URL + "/api/v1/workbench/catalog")
	if err != nil {
		t.Fatal(err)
	}
	_ = catResp.Body.Close()
	if catResp.StatusCode != http.StatusOK {
		t.Fatalf("expected 200 on GET /api/v1/workbench/catalog, got %d", catResp.StatusCode)
	}

	// 3. PUT /api/v1/workbench/blocks returns 403 repo_mode_disabled
	putReq, _ := http.NewRequest(http.MethodPut, ts.URL+"/api/v1/workbench/blocks", strings.NewReader(`{"blocks":[]}`))
	putReq.Header.Set("Content-Type", "application/json")
	putResp, err := http.DefaultClient.Do(putReq)
	if err != nil {
		t.Fatal(err)
	}
	var putErr map[string]map[string]any
	_ = json.NewDecoder(putResp.Body).Decode(&putErr)
	_ = putResp.Body.Close()
	if putResp.StatusCode != http.StatusForbidden || putErr["error"]["code"] != "repo_mode_disabled" {
		t.Fatalf("expected 403 repo_mode_disabled on PUT /blocks, got %d %v", putResp.StatusCode, putErr)
	}

	// 4. POST /api/v1/workbench/art/sync returns 403 repo_mode_disabled
	syncResp, err := http.Post(ts.URL+"/api/v1/workbench/art/sync", "application/json", strings.NewReader(`{}`))
	if err != nil {
		t.Fatal(err)
	}
	var syncErr map[string]map[string]any
	_ = json.NewDecoder(syncResp.Body).Decode(&syncErr)
	_ = syncResp.Body.Close()
	if syncResp.StatusCode != http.StatusForbidden || syncErr["error"]["code"] != "repo_mode_disabled" {
		t.Fatalf("expected 403 repo_mode_disabled on POST /art/sync, got %d %v", syncResp.StatusCode, syncErr)
	}

	// 5. POST /api/v1/workbench/chat/stream returns 403 repo_mode_disabled
	chatResp, err := http.Post(ts.URL+"/api/v1/workbench/chat/stream", "application/json", strings.NewReader(`{"prompt":"hi","permission":"workspace-write"}`))
	if err != nil {
		t.Fatal(err)
	}
	var chatErr map[string]map[string]any
	_ = json.NewDecoder(chatResp.Body).Decode(&chatErr)
	_ = chatResp.Body.Close()
	if chatResp.StatusCode != http.StatusForbidden || chatErr["error"]["code"] != "repo_mode_disabled" {
		t.Fatalf("expected 403 repo_mode_disabled on POST /chat/stream, got %d %v", chatResp.StatusCode, chatErr)
	}
}

func TestWorkbenchArtPromptEndpointsProjectAndRepoGate(t *testing.T) {
	repoRoot, err := filepath.Abs(filepath.Join("..", "..", "..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	stateDir := t.TempDir()
	projDir := filepath.Join(t.TempDir(), "prompt-proj")
	srv := NewServer(config.Config{WorkbenchRoot: repoRoot, StateDir: stateDir, EnableRepoMode: false}, nil, nil, nil)
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	createBody, _ := json.Marshal(map[string]string{
		"id":       "prompt-test-proj",
		"name":     "PromptTestProj",
		"path":     projDir,
		"template": "blank",
	})
	reqProj, _ := http.NewRequest(http.MethodPost, ts.URL+"/api/v1/projects", bytes.NewReader(createBody))
	reqProj.Header.Set("Content-Type", "application/json")
	reqProj.Header.Set("Origin", ts.URL)
	respProj, err := http.DefaultClient.Do(reqProj)
	if err != nil {
		t.Fatal(err)
	}
	_ = respProj.Body.Close()
	if respProj.StatusCode != http.StatusCreated {
		t.Fatalf("POST /api/v1/projects = %d, want 201", respProj.StatusCode)
	}

	respChip, err := http.Get(ts.URL + "/api/v1/workbench/art/style-chipsets")
	if err != nil {
		t.Fatal(err)
	}
	_ = respChip.Body.Close()
	if respChip.StatusCode != http.StatusOK {
		t.Fatalf("GET style-chipsets = %d, want 200", respChip.StatusCode)
	}

	reqPut, _ := http.NewRequest(
		http.MethodPut,
		ts.URL+"/api/v1/workbench/art/prompt/specs/player",
		strings.NewReader(`{"project_id":"prompt-test-proj","spec":{"archetype":"forest scout"}}`),
	)
	reqPut.Header.Set("Content-Type", "application/json")
	reqPut.Header.Set("Origin", ts.URL)
	respPut, err := http.DefaultClient.Do(reqPut)
	if err != nil {
		t.Fatal(err)
	}
	_ = respPut.Body.Close()
	if respPut.StatusCode != http.StatusOK {
		t.Fatalf("Project Mode PUT prompt spec = %d, want 200", respPut.StatusCode)
	}

	reqCompile, _ := http.NewRequest(
		http.MethodPost,
		ts.URL+"/api/v1/workbench/art/prompt/compile",
		strings.NewReader(`{"project_id":"prompt-test-proj","asset_id":"player","view_mode":"turnaround_sheet"}`),
	)
	reqCompile.Header.Set("Content-Type", "application/json")
	reqCompile.Header.Set("Origin", ts.URL)
	respCompile, err := http.DefaultClient.Do(reqCompile)
	if err != nil {
		t.Fatal(err)
	}
	var compOut map[string]any
	_ = json.NewDecoder(respCompile.Body).Decode(&compOut)
	_ = respCompile.Body.Close()
	if respCompile.StatusCode != http.StatusOK || compOut["aspect_ratio"] != "16:9" {
		t.Fatalf("POST compile = %d aspect_ratio=%v, want 200 / 16:9", respCompile.StatusCode, compOut["aspect_ratio"])
	}

	req404, _ := http.NewRequest(
		http.MethodPut,
		ts.URL+"/api/v1/workbench/art/prompt/specs/player",
		strings.NewReader(`{"project_id":"does-not-exist","spec":{"archetype":"missing"}}`),
	)
	req404.Header.Set("Content-Type", "application/json")
	req404.Header.Set("Origin", ts.URL)
	resp404, err := http.DefaultClient.Do(req404)
	if err != nil {
		t.Fatal(err)
	}
	_ = resp404.Body.Close()
	if resp404.StatusCode != http.StatusNotFound {
		t.Fatalf("Unknown project PUT prompt spec = %d, want 404", resp404.StatusCode)
	}

	reqRepoPut, _ := http.NewRequest(
		http.MethodPut,
		ts.URL+"/api/v1/workbench/art/prompt/specs/player",
		strings.NewReader(`{"project_id":"__repo__","spec":{"archetype":"blocked"}}`),
	)
	reqRepoPut.Header.Set("Content-Type", "application/json")
	reqRepoPut.Header.Set("Origin", ts.URL)
	respRepoPut, err := http.DefaultClient.Do(reqRepoPut)
	if err != nil {
		t.Fatal(err)
	}
	_ = respRepoPut.Body.Close()
	if respRepoPut.StatusCode != http.StatusForbidden {
		t.Fatalf("Repo Mode PUT prompt spec = %d, want 403", respRepoPut.StatusCode)
	}
}

func TestWorkbenchWebProjectInitAndErrorFormatting(t *testing.T) {
	appJS, err := fs.ReadFile(workbenchFS, "web/app.js")
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(appJS), `opts.unshift({ id: "sample_project"`) {
		t.Fatalf("web/app.js must not inject phantom sample_project option")
	}

	aiJS, err := fs.ReadFile(workbenchFS, "web/js/ai.js")
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(aiJS), "formatApiError") {
		t.Fatalf("web/js/ai.js must use formatApiError")
	}
	if strings.Contains(string(aiJS), "${errBody.error ||") {
		t.Fatalf("web/js/ai.js must not interpolate raw errBody.error object")
	}

	for _, rel := range []string{"web/js/entity3d.js", "web/js/art.js", "web/js/catalog.js", "web/js/sprite.js"} {
		raw, readErr := fs.ReadFile(workbenchFS, rel)
		if readErr != nil {
			t.Fatalf("read %s: %v", rel, readErr)
		}
		if !strings.Contains(string(raw), "project_id") {
			t.Fatalf("%s must pass project_id for Project Sandbox Mode support", rel)
		}
	}
}

func TestWorkbenchArtAnd3DProjectSandboxIsolation(t *testing.T) {
	repoRoot, err := filepath.Abs(filepath.Join("..", "..", "..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	tmpRepo := t.TempDir()
	// Minimal isolated repo copy with real tools/assets scripts via symlink + temp data/assets so repoRoot is never touched.
	if err := os.Symlink(filepath.Join(repoRoot, "tools"), filepath.Join(tmpRepo, "tools")); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(filepath.Join(repoRoot, ".agents"), filepath.Join(tmpRepo, ".agents")); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(tmpRepo, "data"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(tmpRepo, "assets", "textures", "blocks"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(tmpRepo, "data", "blocks.json"), []byte(`[{"id":0,"key":"air","name":"Air","solid":false,"transparent":true,"hardness":0,"light_emission":0,"textures":{}},{"id":1,"key":"dirt","name":"Dirt","solid":true,"transparent":false,"hardness":1,"light_emission":0,"textures":{"top":"dirt","side":"dirt","bottom":"dirt"}}]`), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(tmpRepo, "data", "recipes.json"), []byte(`[]`), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(tmpRepo, "data", "items.json"), []byte(`[]`), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(tmpRepo, "data", "entities.json"), []byte(`[{"key":"player","name":"Hero","category":"player","faction":"player","visual_type":"sprite_2d","sprite":"hero","model":"hero","max_hp":100,"move_speed":5.0,"width":0.6,"height":1.8}]`), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(tmpRepo, "assets", "manifest.json"), []byte(`{"textures":[],"sprites":[],"icons":[],"models":[],"concepts":[]}`), 0o644); err != nil {
		t.Fatal(err)
	}

	// Mock CreateArt HTTP server for enqueue & sync
	samplePNG := makeTestPNG(t, 16, 16)
	mockCA := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch {
		case r.Method == http.MethodPost && r.URL.Path == "/api/jobs/from-generic":
			w.Header().Set("Content-Type", "application/json")
			_, _ = w.Write([]byte(`{"ok":true,"job":{"id":"job-proj-1"}}`))
		case r.Method == http.MethodGet && r.URL.Path == "/api/jobs":
			w.Header().Set("Content-Type", "application/json")
			_, _ = w.Write([]byte(`{"jobs":[{"id":"job-proj-1","tasks":[{"id":"t1","status":"completed","selectedVersion":1,"source":{"kind":"generic","externalKey":"concept_hero"},"candidates":[{"version":1,"approved":true}]}]}]}`))
		case r.Method == http.MethodGet && r.URL.Path == "/api/candidates/job-proj-1/t1/1":
			w.Header().Set("Content-Type", "image/png")
			_, _ = w.Write(samplePNG)
		default:
			http.NotFound(w, r)
		}
	}))
	defer mockCA.Close()
	t.Setenv("EG_CREATE_ART_URL", mockCA.URL)
	t.Setenv("PIXELFIXER_BIN", "/nonexistent/pixelfixer")

	stateDir := t.TempDir()
	projDir := filepath.Join(t.TempDir(), "sandbox-proj")
	srv := NewServer(config.Config{WorkbenchRoot: tmpRepo, StateDir: stateDir, EnableRepoMode: false}, nil, nil, nil)
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	// Create project with extends_base_pack: true
	createBody, _ := json.Marshal(map[string]any{
		"id":                "sandbox_proj",
		"name":              "SandboxProj",
		"path":              projDir,
		"template":          "blank",
		"extends_base_pack": true,
	})
	reqProj, _ := http.NewRequest(http.MethodPost, ts.URL+"/api/v1/projects", bytes.NewReader(createBody))
	reqProj.Header.Set("Content-Type", "application/json")
	reqProj.Header.Set("Origin", ts.URL)
	respProj, err := http.DefaultClient.Do(reqProj)
	if err != nil {
		t.Fatal(err)
	}
	_ = respProj.Body.Close()
	if respProj.StatusCode != http.StatusCreated {
		t.Fatalf("POST /api/v1/projects = %d, want 201", respProj.StatusCode)
	}

	// 1. Concept enqueue in Project Mode succeeds; without project_id returns 403 repo_mode_disabled
	enqReq, _ := http.NewRequest(http.MethodPost, ts.URL+"/api/v1/workbench/entities/player/concept/enqueue", strings.NewReader(`{"project_id":"sandbox_proj","prompt":"sunlit hero"}`))
	enqReq.Header.Set("Content-Type", "application/json")
	enqReq.Header.Set("Origin", ts.URL)
	enqResp, err := http.DefaultClient.Do(enqReq)
	if err != nil {
		t.Fatal(err)
	}
	enqRaw, _ := io.ReadAll(enqResp.Body)
	_ = enqResp.Body.Close()
	if enqResp.StatusCode != http.StatusOK {
		t.Fatalf("Project concept enqueue = %d %s, want 200", enqResp.StatusCode, string(enqRaw))
	}
	if _, err := os.Stat(filepath.Join(projDir, "outputs", "art-raw", "bridge-state.json")); err != nil {
		t.Fatalf("expected bridge-state.json in project dir: %v", err)
	}
	if _, err := os.Stat(filepath.Join(tmpRepo, "outputs", "art-raw", "bridge-state.json")); !os.IsNotExist(err) {
		t.Fatalf("repo dir must remain untouched")
	}

	blockedEnq, _ := http.NewRequest(http.MethodPost, ts.URL+"/api/v1/workbench/entities/player/concept/enqueue", strings.NewReader(`{"prompt":"blocked"}`))
	blockedEnq.Header.Set("Content-Type", "application/json")
	blockedEnq.Header.Set("Origin", ts.URL)
	blockedResp, err := http.DefaultClient.Do(blockedEnq)
	if err != nil {
		t.Fatal(err)
	}
	_ = blockedResp.Body.Close()
	if blockedResp.StatusCode != http.StatusForbidden {
		t.Fatalf("Repo concept enqueue without project_id = %d, want 403", blockedResp.StatusCode)
	}

	// 2. Art sync in Project Mode downloads into project sandbox & serves via /assets/concepts/entities/hero.png?project_id=sandbox_proj
	syncReq, _ := http.NewRequest(http.MethodPost, ts.URL+"/api/v1/workbench/art/sync", strings.NewReader(`{"project_id":"sandbox_proj"}`))
	syncReq.Header.Set("Content-Type", "application/json")
	syncReq.Header.Set("Origin", ts.URL)
	syncResp, err := http.DefaultClient.Do(syncReq)
	if err != nil {
		t.Fatal(err)
	}
	syncRaw, _ := io.ReadAll(syncResp.Body)
	_ = syncResp.Body.Close()
	if syncResp.StatusCode != http.StatusOK || !strings.Contains(string(syncRaw), "concept_hero") {
		t.Fatalf("Project art sync = %d %s, want 200 with concept_hero", syncResp.StatusCode, string(syncRaw))
	}
	if _, err := os.Stat(filepath.Join(projDir, "assets", "concepts", "entities", "hero.png")); err != nil {
		t.Fatalf("expected concept PNG in project sandbox: %v", err)
	}
	if _, err := os.Stat(filepath.Join(tmpRepo, "assets", "concepts", "entities", "hero.png")); !os.IsNotExist(err) {
		t.Fatalf("concept PNG must not be written to repo root")
	}
	getConcept, err := http.Get(ts.URL + "/assets/concepts/entities/hero.png?project_id=sandbox_proj")
	if err != nil {
		t.Fatal(err)
	}
	_ = getConcept.Body.Close()
	if getConcept.StatusCode != http.StatusOK {
		t.Fatalf("GET project concept asset = %d, want 200", getConcept.StatusCode)
	}

	// 3. Block texture upload & Sprite upload in Project Mode
	texReq, _ := http.NewRequest(http.MethodPost, ts.URL+"/api/v1/workbench/blocks/textures/dirt?project_id=sandbox_proj", bytes.NewReader(samplePNG))
	texReq.Header.Set("Content-Type", "image/png")
	texReq.Header.Set("Origin", ts.URL)
	texResp, err := http.DefaultClient.Do(texReq)
	if err != nil {
		t.Fatal(err)
	}
	texRaw, _ := io.ReadAll(texResp.Body)
	_ = texResp.Body.Close()
	if texResp.StatusCode != http.StatusOK {
		t.Fatalf("Project block texture upload = %d %s, want 200", texResp.StatusCode, string(texRaw))
	}
	if _, err := os.Stat(filepath.Join(projDir, "assets", "textures", "blocks", "dirt.png")); err != nil {
		t.Fatalf("expected dirt.png in project sandbox: %v", err)
	}
	getTex, err := http.Get(ts.URL + "/assets/blocks/dirt.png?project_id=sandbox_proj")
	if err != nil {
		t.Fatal(err)
	}
	_ = getTex.Body.Close()
	if getTex.StatusCode != http.StatusOK {
		t.Fatalf("GET project block texture = %d, want 200", getTex.StatusCode)
	}

	sprReq, _ := http.NewRequest(http.MethodPost, ts.URL+"/api/v1/workbench/sprites/hero?project_id=sandbox_proj", bytes.NewReader(samplePNG))
	sprReq.Header.Set("Content-Type", "image/png")
	sprReq.Header.Set("Origin", ts.URL)
	sprResp, err := http.DefaultClient.Do(sprReq)
	if err != nil {
		t.Fatal(err)
	}
	_ = sprResp.Body.Close()
	if sprResp.StatusCode != http.StatusOK {
		t.Fatalf("Project sprite upload = %d, want 200", sprResp.StatusCode)
	}

	// 4. Model upload & visual mode activation in Project Mode writes only project overlay
	realHeroGLB, err := os.ReadFile(filepath.Join(repoRoot, "assets", "models", "entities", "hero.glb"))
	if err != nil {
		t.Fatalf("read repo hero.glb: %v", err)
	}
	modReq, _ := http.NewRequest(http.MethodPost, ts.URL+"/api/v1/workbench/entities/player/model/upload?project_id=sandbox_proj", bytes.NewReader(realHeroGLB))
	modReq.Header.Set("Content-Type", "model/gltf-binary")
	modReq.Header.Set("Origin", ts.URL)
	modResp, err := http.DefaultClient.Do(modReq)
	if err != nil {
		t.Fatal(err)
	}
	_ = modResp.Body.Close()
	if modResp.StatusCode != http.StatusOK {
		t.Fatalf("Project model upload = %d, want 200", modResp.StatusCode)
	}
	getMod, err := http.Get(ts.URL + "/assets/models/entities/hero.glb?project_id=sandbox_proj")
	if err != nil {
		t.Fatal(err)
	}
	_ = getMod.Body.Close()
	if getMod.StatusCode != http.StatusOK {
		t.Fatalf("GET project model asset = %d, want 200", getMod.StatusCode)
	}

	visReq, _ := http.NewRequest(http.MethodPut, ts.URL+"/api/v1/workbench/entities/player/visual", strings.NewReader(`{"project_id":"sandbox_proj","visual_type":"model_3d","model":"hero"}`))
	visReq.Header.Set("Content-Type", "application/json")
	visReq.Header.Set("Origin", ts.URL)
	visResp, err := http.DefaultClient.Do(visReq)
	if err != nil {
		t.Fatal(err)
	}
	_ = visResp.Body.Close()
	if visResp.StatusCode != http.StatusOK {
		t.Fatalf("Project entity visual put = %d, want 200", visResp.StatusCode)
	}
	if _, err := os.Stat(filepath.Join(projDir, "entities", "player.json")); err != nil {
		t.Fatalf("expected project entities/player.json overlay: %v", err)
	}

	// 5. Godot reimport in Project Mode returns 200 overlay mode; without project_id returns 403
	reimpReq, _ := http.NewRequest(http.MethodPost, ts.URL+"/api/v1/workbench/godot/reimport", strings.NewReader(`{"project_id":"sandbox_proj"}`))
	reimpReq.Header.Set("Content-Type", "application/json")
	reimpReq.Header.Set("Origin", ts.URL)
	reimpResp, err := http.DefaultClient.Do(reimpReq)
	if err != nil {
		t.Fatal(err)
	}
	_ = reimpResp.Body.Close()
	if reimpResp.StatusCode != http.StatusOK {
		t.Fatalf("Project godot reimport = %d, want 200", reimpResp.StatusCode)
	}

	// 6. Entity animations list/upsert/delete work in Project Sandbox Mode and stay blocked for __repo__
	listAnimResp, err := http.Get(ts.URL + "/api/v1/workbench/entities/player/animations?project_id=sandbox_proj")
	if err != nil {
		t.Fatal(err)
	}
	listAnimRaw, _ := io.ReadAll(listAnimResp.Body)
	_ = listAnimResp.Body.Close()
	if listAnimResp.StatusCode != http.StatusOK || !strings.Contains(string(listAnimRaw), `"jump"`) || !strings.Contains(string(listAnimRaw), `"swim"`) || !strings.Contains(string(listAnimRaw), `"tread"`) {
		t.Fatalf("GET entity animations = %d %s, want 200 with jump/swim/tread clips", listAnimResp.StatusCode, string(listAnimRaw))
	}

	upAnimBody := `{"project_id":"sandbox_proj","clip":{"label":"挥手","category":"emote","duration":0.6,"loop":true,"tracks":{"ArmR":[{"t":0,"rotation_deg":[0,0,0]},{"t":0.3,"rotation_deg":[-140,0,-20]},{"t":0.6,"rotation_deg":[0,0,0]}]}}}`
	upAnimReq, _ := http.NewRequest(http.MethodPut, ts.URL+"/api/v1/workbench/entities/player/animations/wave", strings.NewReader(upAnimBody))
	upAnimReq.Header.Set("Content-Type", "application/json")
	upAnimReq.Header.Set("Origin", ts.URL)
	upAnimResp, err := http.DefaultClient.Do(upAnimReq)
	if err != nil {
		t.Fatal(err)
	}
	upAnimRaw, _ := io.ReadAll(upAnimResp.Body)
	_ = upAnimResp.Body.Close()
	if upAnimResp.StatusCode != http.StatusOK || !strings.Contains(string(upAnimRaw), `"wave"`) {
		t.Fatalf("PUT project entity animation = %d %s, want 200", upAnimResp.StatusCode, string(upAnimRaw))
	}
	if _, err := os.Stat(filepath.Join(projDir, "assets", "models", "entities", "hero.animations.json")); err != nil {
		t.Fatalf("expected project hero.animations.json: %v", err)
	}
	if _, err := os.Stat(filepath.Join(tmpRepo, "assets", "models", "entities", "hero.animations.json")); !os.IsNotExist(err) {
		t.Fatalf("repo hero.animations.json must not be created in project mode")
	}

	blockedAnimReq, _ := http.NewRequest(http.MethodPut, ts.URL+"/api/v1/workbench/entities/player/animations/wave", strings.NewReader(`{"clip":{"duration":0.5,"tracks":{"Root":[{"t":0,"position":[0,0,0]}]}}}`))
	blockedAnimReq.Header.Set("Content-Type", "application/json")
	blockedAnimReq.Header.Set("Origin", ts.URL)
	blockedAnimResp, err := http.DefaultClient.Do(blockedAnimReq)
	if err != nil {
		t.Fatal(err)
	}
	_ = blockedAnimResp.Body.Close()
	if blockedAnimResp.StatusCode != http.StatusForbidden {
		t.Fatalf("PUT entity animation without project_id = %d, want 403", blockedAnimResp.StatusCode)
	}

	delAnimReq, _ := http.NewRequest(http.MethodDelete, ts.URL+"/api/v1/workbench/entities/player/animations/wave?project_id=sandbox_proj", nil)
	delAnimReq.Header.Set("Origin", ts.URL)
	delAnimResp, err := http.DefaultClient.Do(delAnimReq)
	if err != nil {
		t.Fatal(err)
	}
	_ = delAnimResp.Body.Close()
	if delAnimResp.StatusCode != http.StatusOK {
		t.Fatalf("DELETE project entity animation = %d, want 200", delAnimResp.StatusCode)
	}

	// Verify UI includes jump/swim/tread action pills and AI action authoring trigger
	indexHTML, err := fs.ReadFile(workbenchFS, "web/index.html")
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(indexHTML), `data-anim-mode="jump"`) ||
		!strings.Contains(string(indexHTML), `data-anim-mode="swim"`) ||
		!strings.Contains(string(indexHTML), `data-anim-mode="tread"`) ||
		!strings.Contains(string(indexHTML), `id="btn-ent3d-ai-anim"`) {
		t.Fatalf("web/index.html must include jump/swim/tread action pills and btn-ent3d-ai-anim button")
	}
	for _, needle := range []string{
		`id="ent3d-step2-chipset"`,
		`value="sunlit-cedar-voxel"`,
		`value="crisp-minecraft-voxel"`,
		`value="cozy-storybook-lowpoly"`,
		`value="dark-dungeon-voxel"`,
		`id="btn-ent3d-step2-ai"`,
		`id="btn-ent3d-generate"`,
		`id="btn-ent3d-recompile"`,
		`id="ent3d-gen-progress"`,
		`id="ent3d-gen-progressbar"`,
		`id="ent3d-gen-bar-fill"`,
		`id="btn-ent3d-gen-undo"`,
		`id="ent3d-blueprint-guard"`,
	} {
		if !strings.Contains(string(indexHTML), needle) {
			t.Fatalf("web/index.html missing 4-style 3D control %s", needle)
		}
	}

	entity3dJS, err := fs.ReadFile(workbenchFS, "web/js/entity3d.js")
	if err != nil {
		t.Fatal(err)
	}
	entity3dStr := string(entity3dJS)
	for _, needle := range []string{
		`applyStyleChipsetToProject`,
		`chipsetDirty`,
		`updateStep2BlueprintBanner`,
		`ent3d-blueprint-guard`,
	} {
		if !strings.Contains(entity3dStr, needle) {
			t.Fatalf("web/js/entity3d.js missing style sync / blueprint guard symbol %s", needle)
		}
	}
	aiJSBytes, err := fs.ReadFile(workbenchFS, "web/js/ai.js")
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(aiJSBytes), `hooks.refresh3DStatus`) {
		t.Fatalf("web/js/ai.js must refresh 3D status when AI turn completes")
	}

	// Verify POST /model/generate creates an auto-snapshot before overwriting custom blueprint,
	// rejects bad style_chipset, and supports recompile_existing without clobbering blueprint.
	bpDir := filepath.Join(projDir, "assets", "models", "entities")
	if err := os.MkdirAll(bpDir, 0o755); err != nil {
		t.Fatal(err)
	}
	origBP := `{"archetype":"custom_hero","authored_by":"ai","height":1.8,"parts":[{"name":"Torso","pivot":[0,1,0],"boxes":[{"center":[0,1,0],"size":[0.4,0.6,0.3],"color":"#EAE0CA"}]}]}`
	bpPath := filepath.Join(bpDir, "hero.blueprint.json")
	if err := os.WriteFile(bpPath, []byte(origBP), 0o644); err != nil {
		t.Fatal(err)
	}

	badChipReq, _ := http.NewRequest(
		http.MethodPost,
		ts.URL+"/api/v1/workbench/entities/player/model/generate",
		strings.NewReader(`{"project_id":"sandbox_proj","style_chipset":"../bad"}`),
	)
	badChipReq.Header.Set("Origin", ts.URL)
	badChipResp, err := http.DefaultClient.Do(badChipReq)
	if err != nil {
		t.Fatal(err)
	}
	_ = badChipResp.Body.Close()
	if badChipResp.StatusCode != http.StatusBadRequest {
		t.Fatalf("invalid style_chipset = %d, want 400", badChipResp.StatusCode)
	}

	recompReq, _ := http.NewRequest(
		http.MethodPost,
		ts.URL+"/api/v1/workbench/entities/player/model/generate",
		strings.NewReader(`{"project_id":"sandbox_proj","provider":"local_voxel_blender","recompile_existing":true,"activate":true}`),
	)
	recompReq.Header.Set("Origin", ts.URL)
	recompResp, err := http.DefaultClient.Do(recompReq)
	if err != nil {
		t.Fatal(err)
	}
	var recompBody map[string]any
	_ = json.NewDecoder(recompResp.Body).Decode(&recompBody)
	_ = recompResp.Body.Close()
	if recompResp.StatusCode != http.StatusOK || recompBody["recompiled_existing"] != true {
		t.Fatalf("recompile_existing response = %d %+v, want 200 recompiled_existing=true", recompResp.StatusCode, recompBody)
	}
	gotBPBytes, err := os.ReadFile(bpPath)
	if err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(string(gotBPBytes), `"custom_hero"`) {
		t.Fatalf("recompile_existing overwrote custom blueprint: %s", string(gotBPBytes))
	}

	genReq, _ := http.NewRequest(
		http.MethodPost,
		ts.URL+"/api/v1/workbench/entities/player/model/generate",
		strings.NewReader(`{"project_id":"sandbox_proj","provider":"local_voxel_blender","style_chipset":"cozy-storybook-lowpoly","activate":true}`),
	)
	genReq.Header.Set("Origin", ts.URL)
	genResp, err := http.DefaultClient.Do(genReq)
	if err != nil {
		t.Fatal(err)
	}
	var genBody map[string]any
	_ = json.NewDecoder(genResp.Body).Decode(&genBody)
	_ = genResp.Body.Close()
	if genResp.StatusCode != http.StatusOK {
		t.Fatalf("generate cozy-storybook-lowpoly = %d %+v, want 200", genResp.StatusCode, genBody)
	}
	if genBody["style_chipset"] != "cozy-storybook-lowpoly" {
		t.Fatalf("style_chipset = %v, want cozy-storybook-lowpoly", genBody["style_chipset"])
	}
	snapID, _ := genBody["snapshot_id"].(string)
	if snapID == "" {
		t.Fatalf("expected auto snapshot_id before overwrite, got %+v", genBody)
	}

	// Restoring the auto-snapshot must bring back the original custom blueprint byte-for-byte
	restoreReq, _ := http.NewRequest(
		http.MethodPost,
		ts.URL+"/api/v1/projects/sandbox_proj/snapshots/"+snapID+"/restore",
		nil,
	)
	restoreReq.Header.Set("Origin", ts.URL)
	restoreResp, err := http.DefaultClient.Do(restoreReq)
	if err != nil {
		t.Fatal(err)
	}
	_ = restoreResp.Body.Close()
	if restoreResp.StatusCode != http.StatusOK {
		t.Fatalf("restore snapshot %s = %d, want 200", snapID, restoreResp.StatusCode)
	}
	restoredBP, err := os.ReadFile(bpPath)
	if err != nil {
		t.Fatal(err)
	}
	if string(restoredBP) != string(gotBPBytes) || !strings.Contains(string(restoredBP), `"custom_hero"`) {
		t.Fatalf("restored blueprint mismatch: got %q, want %q", string(restoredBP), string(gotBPBytes))
	}

	// Verify SSE streaming progress endpoint emits real stage events + final result payload
	sseReq, _ := http.NewRequest(
		http.MethodPost,
		ts.URL+"/api/v1/workbench/entities/player/model/generate?stream=1",
		strings.NewReader(`{"project_id":"sandbox_proj","provider":"local_voxel_blender","style_chipset":"dark-dungeon-voxel","activate":true}`),
	)
	sseReq.Header.Set("Origin", ts.URL)
	sseReq.Header.Set("Accept", "text/event-stream")
	sseResp, err := http.DefaultClient.Do(sseReq)
	if err != nil {
		t.Fatal(err)
	}
	sseBytes, err := io.ReadAll(sseResp.Body)
	_ = sseResp.Body.Close()
	if err != nil {
		t.Fatal(err)
	}
	if sseResp.StatusCode != http.StatusOK || !strings.Contains(sseResp.Header.Get("Content-Type"), "text/event-stream") {
		t.Fatalf("SSE response = %d ct=%q body=%s", sseResp.StatusCode, sseResp.Header.Get("Content-Type"), string(sseBytes))
	}
	sseText := string(sseBytes)
	for _, needle := range []string{
		"event: progress",
		`"stage":"snapshot"`,
		`"stage":"blueprint"`,
		`"stage":"build"`,
		`"stage":"bake_anim"`,
		"event: result",
		`"style_chipset":"dark-dungeon-voxel"`,
		`"snapshot_id":`,
	} {
		if !strings.Contains(sseText, needle) {
			t.Fatalf("SSE stream missing %s; got:\n%s", needle, sseText)
		}
	}
}
