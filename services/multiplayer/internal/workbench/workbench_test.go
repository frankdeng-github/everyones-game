package workbench

import (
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
