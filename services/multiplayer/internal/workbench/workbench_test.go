package workbench

import (
	"bytes"
	"encoding/binary"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestCorruptManifestRefusal(t *testing.T) {
	root := t.TempDir()
	manifestPath := filepath.Join(root, "assets", "manifest.json")
	if err := os.MkdirAll(filepath.Dir(manifestPath), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(manifestPath, []byte("{corrupt json"), 0o644); err != nil {
		t.Fatal(err)
	}
	svc := New(root, t.TempDir(), nil, nil)
	if err := svc.upsertManifestSprite("hero", "assets/sprites/hero.png", 16, 16); err == nil {
		t.Fatalf("expected error on corrupt manifest.json, got nil")
	}
	raw, _ := os.ReadFile(manifestPath)
	if string(raw) != "{corrupt json" {
		t.Fatalf("corrupt manifest.json should not be overwritten, got %q", string(raw))
	}
}

func TestProbeCreateArtNestedHealth(t *testing.T) {
	ts := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/health" {
			http.NotFound(w, r)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		_, _ = w.Write([]byte(`{"ok":true,"extension":{"connected":true},"browser":{"connected":false}}`))
	}))
	defer ts.Close()

	t.Setenv("EG_CREATE_ART_URL", ts.URL)
	got := probeCreateArt()
	if got["reachable"] != true {
		t.Fatalf("expected reachable=true, got %#v", got)
	}
	if got["extension_connected"] != true {
		t.Fatalf("expected extension_connected=true, got %#v", got)
	}
	if got["browser_connected"] != false {
		t.Fatalf("expected browser_connected=false, got %#v", got)
	}
}

func TestProbeCreateArtRejectsNonJSON(t *testing.T) {
	ts := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/html")
		_, _ = w.Write([]byte(`<!doctype html><html><body>SPA</body></html>`))
	}))
	defer ts.Close()

	t.Setenv("EG_CREATE_ART_URL", ts.URL)
	got := probeCreateArt()
	if got["reachable"] != false || got["extension_connected"] != false {
		t.Fatalf("expected unreachable on HTML response, got %#v", got)
	}
}

func TestProbeCreateArtUnreachable(t *testing.T) {
	ts := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {}))
	url := ts.URL
	ts.Close()

	t.Setenv("EG_CREATE_ART_URL", url)
	got := probeCreateArt()
	if got["reachable"] != false || got["extension_connected"] != false {
		t.Fatalf("expected unreachable on closed server, got %#v", got)
	}
}

func makeTinyWAV() []byte {
	var buf bytes.Buffer
	buf.WriteString("RIFF")
	_ = binary.Write(&buf, binary.LittleEndian, uint32(36+4))
	buf.WriteString("WAVEfmt ")
	_ = binary.Write(&buf, binary.LittleEndian, uint32(16))
	_ = binary.Write(&buf, binary.LittleEndian, uint16(1))
	_ = binary.Write(&buf, binary.LittleEndian, uint16(1))
	_ = binary.Write(&buf, binary.LittleEndian, uint32(44100))
	_ = binary.Write(&buf, binary.LittleEndian, uint32(88200))
	_ = binary.Write(&buf, binary.LittleEndian, uint16(2))
	_ = binary.Write(&buf, binary.LittleEndian, uint16(16))
	buf.WriteString("data")
	_ = binary.Write(&buf, binary.LittleEndian, uint32(4))
	buf.Write([]byte{0, 0, 0, 0})
	return buf.Bytes()
}

func TestAudioCatalogUploadAndSSRFGuard(t *testing.T) {
	root := t.TempDir()
	projDir := t.TempDir()
	baseAudioDir := filepath.Join(root, "assets", "audio")
	if err := os.MkdirAll(baseAudioDir, 0o755); err != nil {
		t.Fatal(err)
	}
	oggStub := []byte("OggS\x00\x02stub")
	if err := os.WriteFile(filepath.Join(baseAudioDir, "ui_click.ogg"), oggStub, 0o644); err != nil {
		t.Fatal(err)
	}
	baseManifest := `{"textures":[],"sprites":[],"audio":[{"name":"ui_click","path":"assets/audio/ui_click.ogg","format":"ogg","category":"ui","loop":false,"source":"procedural_sfx","duration_sec":0.12}]}`
	if err := os.WriteFile(filepath.Join(root, "assets", "manifest.json"), []byte(baseManifest), 0o644); err != nil {
		t.Fatal(err)
	}

	svc := New(root, t.TempDir(), nil, nil)
	svc.SetRepoModeEnabled(false)
	svc.SetProjectResolver(func(id string) (string, bool) {
		if id == "demo" {
			return projDir, true
		}
		return "", false
	})
	mux := http.NewServeMux()
	svc.RegisterRoutes(mux)

	// 1. SSRF guard rejects non-loopback mirli_url
	reqBad := httptest.NewRequest(http.MethodGet, "/api/v1/workbench/audio/catalog?project_id=demo&mirli_url=http://169.254.169.254:80", nil)
	reqBad.RemoteAddr = "127.0.0.1:54321"
	recBad := httptest.NewRecorder()
	mux.ServeHTTP(recBad, reqBad)
	if recBad.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 on SSRF mirli_url, got %d: %s", recBad.Code, recBad.Body.String())
	}

	// 2. Upload invalid audio bytes is rejected
	reqInvalid := httptest.NewRequest(http.MethodPost, "/api/v1/workbench/audio/upload/custom_chime?project_id=demo&category=ui", bytes.NewReader([]byte("not-an-audio-file")))
	reqInvalid.RemoteAddr = "127.0.0.1:54321"
	recInvalid := httptest.NewRecorder()
	mux.ServeHTTP(recInvalid, reqInvalid)
	if recInvalid.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 on invalid audio format, got %d", recInvalid.Code)
	}

	// 3. Upload valid WAV into project sandbox succeeds even when repoModeEnabled=false
	wavBytes := makeTinyWAV()
	reqUp := httptest.NewRequest(http.MethodPost, "/api/v1/workbench/audio/upload/custom_chime?project_id=demo&category=ui", bytes.NewReader(wavBytes))
	reqUp.RemoteAddr = "127.0.0.1:54321"
	recUp := httptest.NewRecorder()
	mux.ServeHTTP(recUp, reqUp)
	if recUp.Code != http.StatusOK {
		t.Fatalf("expected 200 on project WAV upload, got %d: %s", recUp.Code, recUp.Body.String())
	}

	// 4. Catalog merges base-pack ui_click (scope=base) and project custom_chime (scope=project)
	reqCat := httptest.NewRequest(http.MethodGet, "/api/v1/workbench/audio/catalog?project_id=demo", nil)
	reqCat.RemoteAddr = "127.0.0.1:54321"
	recCat := httptest.NewRecorder()
	mux.ServeHTTP(recCat, reqCat)
	if recCat.Code != http.StatusOK {
		t.Fatalf("expected 200 on catalog, got %d: %s", recCat.Code, recCat.Body.String())
	}
	var catResp struct {
		OK    bool             `json:"ok"`
		Items []map[string]any `json:"items"`
	}
	if err := json.Unmarshal(recCat.Body.Bytes(), &catResp); err != nil {
		t.Fatal(err)
	}
	scopes := map[string]string{}
	for _, it := range catResp.Items {
		id, _ := it["id"].(string)
		sc, _ := it["scope"].(string)
		scopes[id] = sc
	}
	if scopes["ui_click"] != "base" {
		t.Fatalf("expected ui_click scope=base, got %q", scopes["ui_click"])
	}
	if scopes["custom_chime"] != "project" {
		t.Fatalf("expected custom_chime scope=project, got %q", scopes["custom_chime"])
	}

	// 5. Audio streaming endpoint serves project WAV with audio/wav Content-Type
	reqStream := httptest.NewRequest(http.MethodGet, "/assets/audio/custom_chime.wav?project_id=demo", nil)
	reqStream.RemoteAddr = "127.0.0.1:54321"
	recStream := httptest.NewRecorder()
	mux.ServeHTTP(recStream, reqStream)
	if recStream.Code != http.StatusOK || recStream.Header().Get("Content-Type") != "audio/wav" {
		t.Fatalf("expected 200 audio/wav stream, got %d (%s)", recStream.Code, recStream.Header().Get("Content-Type"))
	}
}

func TestSoundGroupsAndProjectAudioBindings(t *testing.T) {
	root := t.TempDir()
	projDir := t.TempDir()
	dataDir := filepath.Join(root, "data")
	if err := os.MkdirAll(dataDir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(root, "assets"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "assets", "manifest.json"), []byte(`{"textures":[],"sprites":[],"audio":[]}`), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dataDir, "recipes.json"), []byte(`[]`), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dataDir, "sound_groups.json"), []byte(`[{"key":"wood","name":"木材","break":"wood_break","place":"wood_place","step":"wood_step"}]`), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dataDir, "blocks.json"), []byte(`[
		{"id":0,"key":"air","name":"空气","solid":false,"transparent":true,"hardness":0,"light_emission":0,"textures":{"top":"air","side":"air","bottom":"air"}},
		{"id":1,"key":"oak_log","name":"橡木原木","solid":true,"transparent":false,"hardness":2,"light_emission":0,"textures":{"top":"oak_log_top","side":"oak_log","bottom":"oak_log_top"},"sound_group":"wood"}
	]`), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dataDir, "items.json"), []byte(`[{"key":"stone_sword","name":"石剑","kind":"weapon","max_stack":1,"attack_damage":12}]`), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dataDir, "entities.json"), []byte(`[{"key":"stone_golem","name":"巨石傀儡","category":"monster","faction":"hostile","sprite":"stone_golem","ai_profile":"chase_melee","max_hp":80,"move_speed":2,"width":1,"height":2}]`), 0o644); err != nil {
		t.Fatal(err)
	}

	svc := New(root, t.TempDir(), nil, nil)
	svc.SetRepoModeEnabled(false) // Project Sandbox Mode
	svc.SetProjectResolver(func(id string) (string, bool) {
		if id == "demo" {
			return projDir, true
		}
		return "", false
	})
	mux := http.NewServeMux()
	svc.RegisterRoutes(mux)

	// 1. Create custom sound group in project sandbox mode
	sgBody := `{"project_id":"demo","name":"水晶","break":"beacon_chime","place":"beacon_chime","step":"stone_step"}`
	reqSG := httptest.NewRequest(http.MethodPut, "/api/v1/workbench/sound-groups/crystal", bytes.NewBufferString(sgBody))
	reqSG.RemoteAddr = "127.0.0.1:54321"
	reqSG.Header.Set("Content-Type", "application/json")
	recSG := httptest.NewRecorder()
	mux.ServeHTTP(recSG, reqSG)
	if recSG.Code != http.StatusOK {
		t.Fatalf("expected 200 on PUT sound-groups/crystal, got %d: %s", recSG.Code, recSG.Body.String())
	}

	// 2. Bind block, item, and entity sounds in project sandbox mode
	for _, payload := range []string{
		`{"project_id":"demo","target_kind":"block","key":"oak_log","sound_group":"crystal","sounds":{"interact":"smelter_open"}}`,
		`{"project_id":"demo","target_kind":"item","key":"stone_sword","sounds":{"hit":"sword_stone_hit"}}`,
		`{"project_id":"demo","target_kind":"entity","key":"stone_golem","sounds":{"hurt":"golem_hurt"}}`,
	} {
		reqBind := httptest.NewRequest(http.MethodPut, "/api/v1/workbench/audio/bindings", bytes.NewBufferString(payload))
		reqBind.RemoteAddr = "127.0.0.1:54321"
		reqBind.Header.Set("Content-Type", "application/json")
		recBind := httptest.NewRecorder()
		mux.ServeHTTP(recBind, reqBind)
		if recBind.Code != http.StatusOK {
			t.Fatalf("expected 200 on PUT audio/bindings (%s), got %d: %s", payload, recBind.Code, recBind.Body.String())
		}
	}

	// 3. Verify GET /api/v1/workbench/catalog?project_id=demo merges sound_groups and overlays
	reqWbCat := httptest.NewRequest(http.MethodGet, "/api/v1/workbench/catalog?project_id=demo", nil)
	reqWbCat.RemoteAddr = "127.0.0.1:54321"
	recWbCat := httptest.NewRecorder()
	mux.ServeHTTP(recWbCat, reqWbCat)
	if recWbCat.Code != http.StatusOK {
		t.Fatalf("expected 200 on workbench catalog, got %d: %s", recWbCat.Code, recWbCat.Body.String())
	}
	var wbCat struct {
		SoundGroups []map[string]any `json:"sound_groups"`
		Blocks      []workbenchBlock `json:"blocks"`
	}
	if err := json.Unmarshal(recWbCat.Body.Bytes(), &wbCat); err != nil {
		t.Fatal(err)
	}
	if len(wbCat.SoundGroups) != 2 {
		t.Fatalf("expected 2 merged sound_groups (wood + crystal), got %d", len(wbCat.SoundGroups))
	}
	var foundOak bool
	for _, b := range wbCat.Blocks {
		if b.Key == "oak_log" {
			foundOak = true
			if b.SoundGroup != "crystal" || b.Sounds["interact"] != "smelter_open" {
				t.Fatalf("unexpected oak_log overlay: group=%q sounds=%v", b.SoundGroup, b.Sounds)
			}
		}
	}
	if !foundOak {
		t.Fatal("oak_log not found in merged catalog")
	}

	// 4. Verify GET /api/v1/workbench/audio/catalog?project_id=demo computes reverse bound_to references
	reqAudCat := httptest.NewRequest(http.MethodGet, "/api/v1/workbench/audio/catalog?project_id=demo", nil)
	reqAudCat.RemoteAddr = "127.0.0.1:54321"
	recAudCat := httptest.NewRecorder()
	mux.ServeHTTP(recAudCat, reqAudCat)
	if recAudCat.Code != http.StatusOK {
		t.Fatalf("expected 200 on audio catalog, got %d: %s", recAudCat.Code, recAudCat.Body.String())
	}
	var audCat struct {
		Items []struct {
			ID      string   `json:"id"`
			BoundTo []string `json:"bound_to"`
		} `json:"items"`
	}
	if err := json.Unmarshal(recAudCat.Body.Bytes(), &audCat); err != nil {
		t.Fatal(err)
	}
	boundByCue := map[string][]string{}
	for _, it := range audCat.Items {
		boundByCue[it.ID] = it.BoundTo
	}
	if len(boundByCue["smelter_open"]) == 0 || len(boundByCue["sword_stone_hit"]) == 0 || len(boundByCue["golem_hurt"]) == 0 || len(boundByCue["beacon_chime"]) == 0 {
		t.Fatalf("expected reverse bound_to entries for smelter_open, sword_stone_hit, golem_hurt, beacon_chime; got smelter=%v sword=%v golem=%v beacon=%v",
			boundByCue["smelter_open"], boundByCue["sword_stone_hit"], boundByCue["golem_hurt"], boundByCue["beacon_chime"])
	}
}

func TestVisualProfileGetAndPut(t *testing.T) {
	tmp := t.TempDir()
	baseData := filepath.Join(tmp, "data")
	projDir := filepath.Join(tmp, "projects", "demo")
	if err := os.MkdirAll(baseData, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(projDir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(baseData, "visual_profile.json"), []byte(`{
  "schema_version": 1,
  "preset_name": "sunlit_cedar",
  "quality_tier": "medium",
  "weather": {
    "enabled": true,
    "default_weather": "clear",
    "cloud_height": 68.0
  }
}`), 0o644); err != nil {
		t.Fatal(err)
	}

	svc := New(tmp, t.TempDir(), nil, nil)
	svc.SetProjectResolver(func(id string) (string, bool) {
		if id == "demo" {
			return projDir, true
		}
		return "", false
	})
	mux := http.NewServeMux()
	svc.RegisterRoutes(mux)

	// 1. GET merged profile for project demo
	reqGet := httptest.NewRequest(http.MethodGet, "/api/v1/workbench/visual-profile?project_id=demo", nil)
	reqGet.RemoteAddr = "127.0.0.1:54321"
	recGet := httptest.NewRecorder()
	mux.ServeHTTP(recGet, reqGet)
	if recGet.Code != http.StatusOK {
		t.Fatalf("expected 200 GET visual-profile, got %d: %s", recGet.Code, recGet.Body.String())
	}

	// 2. PUT invalid weather value -> 400
	reqBad := httptest.NewRequest(http.MethodPut, "/api/v1/workbench/visual-profile", strings.NewReader(`{
		"project_id": "demo",
		"profile": { "weather": { "default_weather": "tornado" } }
	}`))
	reqBad.RemoteAddr = "127.0.0.1:54321"
	recBad := httptest.NewRecorder()
	mux.ServeHTTP(recBad, reqBad)
	if recBad.Code != http.StatusBadRequest {
		t.Fatalf("expected 400 for invalid weather kind, got %d: %s", recBad.Code, recBad.Body.String())
	}

	// 3. PUT valid weather + cloud/star update -> persists to project visual_profile.json
	reqPut := httptest.NewRequest(http.MethodPut, "/api/v1/workbench/visual-profile", strings.NewReader(`{
		"project_id": "demo",
		"profile": {
			"quality_tier": "high",
			"weather": {
				"default_weather": "rain",
				"cloud_height": 74.0,
				"star_density": 1.15,
				"wet_ground_gloss": 0.90
			}
		}
	}`))
	reqPut.RemoteAddr = "127.0.0.1:54321"
	recPut := httptest.NewRecorder()
	mux.ServeHTTP(recPut, reqPut)
	if recPut.Code != http.StatusOK {
		t.Fatalf("expected 200 PUT visual-profile, got %d: %s", recPut.Code, recPut.Body.String())
	}

	// 4. Re-GET confirms merged saved project fields
	reqGet2 := httptest.NewRequest(http.MethodGet, "/api/v1/workbench/visual-profile?project_id=demo", nil)
	reqGet2.RemoteAddr = "127.0.0.1:54321"
	recGet2 := httptest.NewRecorder()
	mux.ServeHTTP(recGet2, reqGet2)
	if recGet2.Code != http.StatusOK {
		t.Fatalf("expected 200 re-GET visual-profile, got %d", recGet2.Code)
	}
	var body struct {
		HasOverride bool           `json:"has_project_override"`
		Profile     map[string]any `json:"profile"`
	}
	if err := json.Unmarshal(recGet2.Body.Bytes(), &body); err != nil {
		t.Fatal(err)
	}
	if !body.HasOverride {
		t.Fatalf("expected has_project_override=true after PUT")
	}
	wMap, _ := body.Profile["weather"].(map[string]any)
	if wMap["default_weather"] != "rain" || wMap["cloud_height"] != float64(74) {
		t.Fatalf("unexpected persisted weather fields: %v", wMap)
	}
}
