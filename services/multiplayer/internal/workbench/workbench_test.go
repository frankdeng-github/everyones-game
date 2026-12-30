package workbench

import (
	"bytes"
	"encoding/binary"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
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
