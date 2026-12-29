package workbench

import (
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
