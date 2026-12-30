package gateway

import (
	"bytes"
	"encoding/json"
	"io"
	"io/fs"
	"net/http"
	"net/http/httptest"
	"os"
	"path"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"time"

	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/auth"
	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/config"
	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/protocol"
	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/registry"
)

func TestHTTPControlPlaneE2E(t *testing.T) {
	cfg := config.Config{
		ListenAddr:    "127.0.0.1:0",
		SigningSecret: []byte("test-signing-secret-32-bytes-ok!"),
		NodeAuthToken: "node-secret-xyz",
		HeartbeatTTL:  15 * time.Second,
		SessionTTL:    time.Hour,
		JoinTicketTTL: time.Minute,
	}
	store := registry.NewStore(nil)
	tokens := auth.NewTokenService(cfg.SigningSecret, nil)
	srv := NewServer(cfg, store, tokens, nil)
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	// 1. Healthz
	resp, err := http.Get(ts.URL + "/healthz")
	if err != nil {
		t.Fatalf("healthz: %v", err)
	}
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("healthz status = %d", resp.StatusCode)
	}

	// 2. Guest auth (host + guest2)
	hostAuth := postJSON[protocol.GuestAuthResponse](t, ts.URL+"/api/v1/auth/guest", "", protocol.GuestAuthRequest{DisplayName: "Host"}, http.StatusOK)
	guest2Auth := postJSON[protocol.GuestAuthResponse](t, ts.URL+"/api/v1/auth/guest", "", protocol.GuestAuthRequest{DisplayName: "Guest2"}, http.StatusOK)

	// 3. Node register (unauthorized without token, succeeds with token)
	_ = postJSON[protocol.ErrorResponse](t, ts.URL+"/api/v1/nodes/register", "", protocol.RegisterNodeRequest{
		ID:              "rust-node-1",
		PublicAddr:      "127.0.0.1:25565",
		ProtocolVersion: protocol.ProtocolVersion,
		MaxRooms:        8,
		MaxPlayers:      64,
	}, http.StatusUnauthorized)

	_ = postJSON[protocol.NodeInfo](t, ts.URL+"/api/v1/nodes/register", cfg.NodeAuthToken, protocol.RegisterNodeRequest{
		ID:              "rust-node-1",
		PublicAddr:      "127.0.0.1:25565",
		ProtocolVersion: protocol.ProtocolVersion,
		MaxRooms:        8,
		MaxPlayers:      64,
	}, http.StatusOK)

	// 4. Create room (MaxPlayers = 1 to test capacity)
	room := postJSON[protocol.RoomInfo](t, ts.URL+"/api/v1/rooms", hostAuth.SessionToken, protocol.CreateRoomRequest{
		Name:       "OurWorld",
		Seed:       42,
		MaxPlayers: 1,
	}, http.StatusCreated)

	// 5. Host joins & Rust node verifies ticket (with ExpectedNodeID and replay rejection)
	ticket := postJSON[protocol.JoinTicketResponse](t, ts.URL+"/api/v1/rooms/"+room.ID+"/join", hostAuth.SessionToken, protocol.JoinRoomRequest{}, http.StatusOK)
	nodeMismatch := postJSON[protocol.VerifyTicketResponse](t, ts.URL+"/api/v1/tickets/verify", cfg.NodeAuthToken, protocol.VerifyTicketRequest{
		JoinToken:      ticket.JoinToken,
		ExpectedRoomID: room.ID,
		ExpectedNodeID: "wrong-node",
	}, http.StatusOK)
	if nodeMismatch.Valid || nodeMismatch.Reason != "node_id mismatch" {
		t.Fatalf("expected node_id mismatch, got %+v", nodeMismatch)
	}

	verified := postJSON[protocol.VerifyTicketResponse](t, ts.URL+"/api/v1/tickets/verify", cfg.NodeAuthToken, protocol.VerifyTicketRequest{
		JoinToken:      ticket.JoinToken,
		ExpectedRoomID: room.ID,
		ExpectedNodeID: room.NodeID,
	}, http.StatusOK)
	if !verified.Valid || verified.PlayerID != hostAuth.PlayerID || verified.Role != "host" {
		t.Fatalf("unexpected verify response: %+v", verified)
	}

	replayed := postJSON[protocol.VerifyTicketResponse](t, ts.URL+"/api/v1/tickets/verify", cfg.NodeAuthToken, protocol.VerifyTicketRequest{
		JoinToken:      ticket.JoinToken,
		ExpectedRoomID: room.ID,
		ExpectedNodeID: room.NodeID,
	}, http.StatusOK)
	if replayed.Valid || replayed.Reason != "ticket already used" {
		t.Fatalf("expected ticket replay rejection, got %+v", replayed)
	}

	// 6. Guest2 cannot join full room (409)
	_ = postJSON[protocol.ErrorResponse](t, ts.URL+"/api/v1/rooms/"+room.ID+"/join", guest2Auth.SessionToken, protocol.JoinRoomRequest{}, http.StatusConflict)

	// 7. Non-host cannot delete room (403), host can delete (200)
	reqDelFail, _ := http.NewRequest(http.MethodDelete, ts.URL+"/api/v1/rooms/"+room.ID, nil)
	reqDelFail.Header.Set("Authorization", "Bearer "+guest2Auth.SessionToken)
	resDelFail, err := http.DefaultClient.Do(reqDelFail)
	if err != nil {
		t.Fatalf("delete fail req: %v", err)
	}
	_ = resDelFail.Body.Close()
	if resDelFail.StatusCode != http.StatusForbidden {
		t.Fatalf("expected 403, got %d", resDelFail.StatusCode)
	}

	reqDelOK, _ := http.NewRequest(http.MethodDelete, ts.URL+"/api/v1/rooms/"+room.ID, nil)
	reqDelOK.Header.Set("Authorization", "Bearer "+hostAuth.SessionToken)
	resDelOK, err := http.DefaultClient.Do(reqDelOK)
	if err != nil {
		t.Fatalf("delete ok req: %v", err)
	}
	_ = resDelOK.Body.Close()
	if resDelOK.StatusCode != http.StatusOK {
		t.Fatalf("expected 200, got %d", resDelOK.StatusCode)
	}
}

func postJSON[T any](t *testing.T, url, bearer string, body any, wantStatus int) T {
	t.Helper()
	raw, err := json.Marshal(body)
	if err != nil {
		t.Fatalf("marshal: %v", err)
	}
	req, err := http.NewRequest(http.MethodPost, url, bytes.NewReader(raw))
	if err != nil {
		t.Fatalf("new req: %v", err)
	}
	req.Header.Set("Content-Type", "application/json")
	if bearer != "" {
		req.Header.Set("Authorization", "Bearer "+bearer)
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		t.Fatalf("do %s: %v", url, err)
	}
	defer func() { _ = resp.Body.Close() }()
	if resp.StatusCode != wantStatus {
		t.Fatalf("%s status = %d, want %d", url, resp.StatusCode, wantStatus)
	}
	var out T
	if err := json.NewDecoder(resp.Body).Decode(&out); err != nil {
		t.Fatalf("decode %s: %v", url, err)
	}
	return out
}

func TestGatewayWorkbenchRoutesIntegration(t *testing.T) {
	tmpDir := t.TempDir()
	sampleDir := filepath.Join(tmpDir, "sample_project")
	if err := os.MkdirAll(sampleDir, 0o755); err != nil {
		t.Fatalf("mkdir sample_project: %v", err)
	}
	if err := os.WriteFile(filepath.Join(sampleDir, "project.json"), []byte(`{"id":"sample_project","name":"Sample Project"}`), 0o644); err != nil {
		t.Fatalf("write project.json: %v", err)
	}
	cfg := config.Config{
		ListenAddr:    "127.0.0.1:0",
		SigningSecret: []byte("test-signing-secret-32-bytes-ok!"),
		NodeAuthToken: "node-secret-xyz",
		HeartbeatTTL:  15 * time.Second,
		SessionTTL:    time.Hour,
		JoinTicketTTL: time.Minute,
		WorkbenchRoot: tmpDir,
		StateDir:      tmpDir,
	}
	store := registry.NewStore(nil)
	tokens := auth.NewTokenService(cfg.SigningSecret, nil)
	srv := NewServer(cfg, store, tokens, nil)
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	paths := []string{
		"/api/v1/projects/sample_project/workspace/cards",
		"/api/v1/projects/sample_project/files/activity",
		"/api/v1/projects/sample_project/ai/handoffs",
		"/api/v1/export/templates",
	}
	for _, p := range paths {
		resp, err := http.Get(ts.URL + p)
		if err != nil {
			t.Fatalf("GET %s: %v", p, err)
		}
		_ = resp.Body.Close()
		if resp.StatusCode != http.StatusOK {
			t.Fatalf("GET %s status = %d, want 200", p, resp.StatusCode)
		}
	}
}

func TestWebShellSmoke(t *testing.T) {
	cfg := config.Config{
		ListenAddr:    "127.0.0.1:0",
		SigningSecret: []byte("test-signing-secret-32-bytes-ok!"),
		NodeAuthToken: "node-secret-xyz",
		HeartbeatTTL:  15 * time.Second,
		SessionTTL:    time.Hour,
		JoinTicketTTL: time.Minute,
	}
	store := registry.NewStore(nil)
	tokens := auth.NewTokenService(cfg.SigningSecret, nil)
	srv := NewServer(cfg, store, tokens, nil)
	ts := httptest.NewServer(srv.Handler())
	defer ts.Close()

	resp, err := http.Get(ts.URL + "/")
	if err != nil {
		t.Fatalf("GET /: %v", err)
	}
	bodyBytes, err := io.ReadAll(resp.Body)
	_ = resp.Body.Close()
	if err != nil {
		t.Fatalf("read /: %v", err)
	}
	if resp.StatusCode != http.StatusOK {
		t.Fatalf("GET / status = %d, want 200", resp.StatusCode)
	}
	html := string(bodyBytes)
	for _, needle := range []string{`id="tab-cards"`, `id="select-active-project"`, `id="file-diff-dialog"`} {
		if !strings.Contains(html, needle) {
			t.Fatalf("GET / missing %s", needle)
		}
	}

	assets := []string{
		"/static/js/cards.js",
		"/static/js/activity.js",
		"/static/cards.css",
		"/static/activity.css",
	}
	for _, asset := range assets {
		r, err := http.Get(ts.URL + asset)
		if err != nil {
			t.Fatalf("GET %s: %v", asset, err)
		}
		_ = r.Body.Close()
		if r.StatusCode != http.StatusOK {
			t.Fatalf("GET %s status = %d, want 200", asset, r.StatusCode)
		}
	}
}

func TestWebESModuleImportExportIntegrity(t *testing.T) {
	exportRe := regexp.MustCompile(`(?m)^export\s+(?:async\s+)?(?:function|const|let|var|class)\s+([A-Za-z0-9_$]+)`)
	importRe := regexp.MustCompile(`import\s*\{([^}]+)\}\s*from\s*"([^"]+)"`)

	jsFiles := []string{"web/app.js"}
	entries, err := fs.ReadDir(workbenchFS, "web/js")
	if err != nil {
		t.Fatalf("ReadDir web/js: %v", err)
	}
	for _, e := range entries {
		if !e.IsDir() && strings.HasSuffix(e.Name(), ".js") {
			jsFiles = append(jsFiles, "web/js/"+e.Name())
		}
	}

	exports := make(map[string]map[string]bool, len(jsFiles))
	contents := make(map[string]string, len(jsFiles))
	for _, file := range jsFiles {
		raw, err := fs.ReadFile(workbenchFS, file)
		if err != nil {
			t.Fatalf("ReadFile %s: %v", file, err)
		}
		txt := string(raw)
		contents[file] = txt
		exSet := make(map[string]bool)
		for _, m := range exportRe.FindAllStringSubmatch(txt, -1) {
			exSet[m[1]] = true
		}
		exports[file] = exSet
	}

	if strings.Contains(contents["web/app.js"], "innerHTML") {
		t.Fatal("web/app.js must not use innerHTML")
	}

	for _, file := range jsFiles {
		txt := contents[file]
		dir := path.Dir(file)
		for _, m := range importRe.FindAllStringSubmatch(txt, -1) {
			target := path.Clean(path.Join(dir, m[2]))
			exSet, ok := exports[target]
			if !ok {
				t.Fatalf("%s imports from missing module %s (resolved %s)", file, m[2], target)
			}
			for _, rawName := range strings.Split(m[1], ",") {
				name := strings.TrimSpace(rawName)
				if name == "" {
					continue
				}
				if idx := strings.Index(name, " as "); idx >= 0 {
					name = strings.TrimSpace(name[:idx])
				}
				if !exSet[name] {
					t.Fatalf("%s imports %q from %s, but %s does not export it", file, name, m[2], target)
				}
			}
		}
	}
}
