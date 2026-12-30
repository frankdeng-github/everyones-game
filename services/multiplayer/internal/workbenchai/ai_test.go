package workbenchai

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestBuildAICommandMCPConfig(t *testing.T) {
	workdir := t.TempDir()
	mcpPath := filepath.Join(workdir, ".mcp.json")
	if err := os.WriteFile(mcpPath, []byte(`{"mcpServers":{}}`), 0o644); err != nil {
		t.Fatal(err)
	}

	cmd, _ := buildAICommand(context.Background(), "claude", "claude", workdir, "workspace-write", "", "", "", "sys", "hello")
	foundMCP := false
	for i := 0; i < len(cmd.Args)-1; i++ {
		if cmd.Args[i] == "--mcp-config" && cmd.Args[i+1] == mcpPath {
			foundMCP = true
			break
		}
	}
	if !foundMCP {
		t.Fatalf("expected --mcp-config %s in args: %v", mcpPath, cmd.Args)
	}
	for _, env := range cmd.Env {
		if env == "STUDIO_EXTERNAL_MCP_DISABLED=1" {
			t.Fatalf("did not expect STUDIO_EXTERNAL_MCP_DISABLED=1 in env")
		}
	}
}

func TestParseAgyModelsOutput(t *testing.T) {
	raw := "\nFetching available models...\ngemini-4-neon-high\tGemini Neon (High)\nclaude-opus-5-5-medium\tClaude Opus 5.5 (Medium)\n"
	models := parseAgyModelsOutput(raw)
	if len(models) != 2 {
		t.Fatalf("expected 2 models, got %d: %+v", len(models), models)
	}
	if models[0].ID != "gemini-4-neon-high" || models[0].Label != "Gemini Neon (High)" {
		t.Fatalf("unexpected first model: %+v", models[0])
	}
	if models[1].ID != "claude-opus-5-5-medium" || models[1].Label != "Claude Opus 5.5 (Medium)" {
		t.Fatalf("unexpected second model: %+v", models[1])
	}
}

func TestBuildAICommandProfilesAndMCP(t *testing.T) {
	workdir := t.TempDir()
	cmdAgy, _ := buildAICommand(context.Background(), "antigravity", "agy", workdir, "full-access", "gemini-4-neon-high", "", "conv-1", "sys", "hi")
	joinedAgy := strings.Join(cmdAgy.Args, " ")
	if !strings.Contains(joinedAgy, "--dangerously-skip-permissions") || !strings.Contains(joinedAgy, "--resume conv-1") || !strings.Contains(joinedAgy, "--model gemini-4-neon-high") {
		t.Fatalf("unexpected agy args: %v", cmdAgy.Args)
	}

	cmdCodex, stdinCodex := buildAICommand(context.Background(), "codex", "codex", workdir, "read-only", "o3", "/tmp/codex-home", "", "sys", "hi")
	joinedCodex := strings.Join(cmdCodex.Args, " ")
	if !strings.Contains(joinedCodex, "-s read-only") || !strings.Contains(joinedCodex, "-m o3") || !strings.Contains(stdinCodex, "sys") {
		t.Fatalf("unexpected codex args/stdin: %v / %q", cmdCodex.Args, stdinCodex)
	}
}

func TestConcurrentChatStreamConflict409(t *testing.T) {
	svc := NewService(t.TempDir())
	svc.SetRepoModeEnabled(true)
	svc.mu.Lock()
	svc.sessions["wb-busy"] = &aiSession{ID: "wb-busy", Running: true}
	svc.mu.Unlock()

	mux := http.NewServeMux()
	root := t.TempDir()
	svc.RegisterRoutes(mux, func(http.ResponseWriter, *http.Request, bool) bool { return true }, func() string { return root })
	ts := httptest.NewServer(mux)
	defer ts.Close()

	resp, err := http.Post(ts.URL+"/api/v1/workbench/chat/stream", "application/json", strings.NewReader(`{"session_id":"wb-busy","prompt":"hi"}`))
	if err != nil {
		t.Fatal(err)
	}
	_ = resp.Body.Close()
	if resp.StatusCode != http.StatusConflict {
		t.Fatalf("expected 409 Conflict for busy session, got %d", resp.StatusCode)
	}
}

func TestWorkbenchChatStreamDeniedWhenRepoModeDisabled(t *testing.T) {
	svc := NewService(t.TempDir())
	mux := http.NewServeMux()
	root := t.TempDir()
	svc.RegisterRoutes(mux, func(http.ResponseWriter, *http.Request, bool) bool { return true }, func() string { return root })
	ts := httptest.NewServer(mux)
	defer ts.Close()

	resp, err := http.Post(ts.URL+"/api/v1/workbench/chat/stream", "application/json", strings.NewReader(`{"session_id":"wb-1","prompt":"hi"}`))
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusForbidden {
		t.Fatalf("expected 403 Forbidden when repo mode disabled, got %d", resp.StatusCode)
	}
}

func TestBuildProjectAICommand(t *testing.T) {
	projDir := t.TempDir()
	repoRoot := t.TempDir()
	mcpPath := filepath.Join(projDir, ".mcp.json")

	// Claude: strict mcp config, restricted, full-access clamped to acceptEdits.
	claudeCfg := t.TempDir()
	cmdClaude, stdinClaude := buildProjectAICommand(
		context.Background(), "claude", "claude", projDir, repoRoot, mcpPath, "full-access", "sonnet", claudeCfg, "nat-1", "sys", "hello",
	)
	joinedClaude := strings.Join(cmdClaude.Args, " ")
	for _, want := range []string{"--restricted", "--strict-mcp-config", "--mcp-config " + mcpPath, "--permission-mode acceptEdits", "--resume nat-1", "--model sonnet"} {
		if !strings.Contains(joinedClaude, want) {
			t.Fatalf("claude args missing %q: %v", want, cmdClaude.Args)
		}
	}
	if strings.Contains(joinedClaude, "bypassPermissions") || strings.Contains(joinedClaude, "dangerously-skip-permissions") {
		t.Fatalf("claude args must not contain bypass flags: %v", cmdClaude.Args)
	}
	if cmdClaude.Dir != projDir || stdinClaude != "hello" {
		t.Fatalf("unexpected claude dir/stdin: %q / %q", cmdClaude.Dir, stdinClaude)
	}

	// Codex: full-access clamped to workspace-write, resume, TOML mcp_servers.
	codexHome := t.TempDir()
	cmdCodex, stdinCodex := buildProjectAICommand(
		context.Background(), "codex", "codex", projDir, repoRoot, mcpPath, "full-access", "o3", codexHome, "codex-nat", "sys", "hello",
	)
	joinedCodex := strings.Join(cmdCodex.Args, " ")
	for _, want := range []string{"exec resume codex-nat", "-s workspace-write", "mcp_servers.everyones-game.command=", "-m o3"} {
		if !strings.Contains(joinedCodex, want) {
			t.Fatalf("codex args missing %q: %v", want, cmdCodex.Args)
		}
	}
	if strings.Contains(joinedCodex, "danger-full-access") {
		t.Fatalf("codex args must not contain danger-full-access: %v", cmdCodex.Args)
	}
	if cmdCodex.Dir != projDir || stdinCodex != "hello" {
		t.Fatalf("unexpected codex dir/stdin: %q / %q", cmdCodex.Dir, stdinCodex)
	}

	// Antigravity: --no-server --sandbox, deny command(*) + repoRoot, read-only denies write_file(*).
	cmdAgy, _ := buildProjectAICommand(
		context.Background(), "antigravity", "agy", projDir, repoRoot, mcpPath, "read-only", "gemini", "", "", "sys", "hello",
	)
	joinedAgy := strings.Join(cmdAgy.Args, " ")
	if !strings.Contains(joinedAgy, "--no-server") || !strings.Contains(joinedAgy, "--sandbox") {
		t.Fatalf("agy args missing --no-server or --sandbox: %v", cmdAgy.Args)
	}
	if strings.Contains(joinedAgy, "--dangerously-skip-permissions") {
		t.Fatalf("agy args must not contain --dangerously-skip-permissions: %v", cmdAgy.Args)
	}
	var settingsJSON string
	for i := 0; i < len(cmdAgy.Args)-1; i++ {
		if cmdAgy.Args[i] == "--settings" {
			settingsJSON = cmdAgy.Args[i+1]
			break
		}
	}
	for _, want := range []string{"command(*)", "write_file(*)", "write_file(" + filepath.Clean(repoRoot) + ")", "mcp(everyones-game/eg_get_catalog)"} {
		if !strings.Contains(settingsJSON, want) {
			t.Fatalf("agy read-only settings missing %q: %s", want, settingsJSON)
		}
	}
}

func TestBuildAgySettingsWorkspaceWriteAllowsProjectMCP(t *testing.T) {
	workdir := t.TempDir()
	cfgPath := filepath.Join(t.TempDir(), "settings.json")
	if err := os.WriteFile(cfgPath, []byte(`{"permissions":{"deny":["command(git push origin)"]}}`), 0o644); err != nil {
		t.Fatal(err)
	}

	cmdWW, _ := buildAICommand(context.Background(), "antigravity", "agy", workdir, "workspace-write", "", cfgPath, "", "sys", "hi")
	var settingsWW string
	for i := 0; i < len(cmdWW.Args)-1; i++ {
		if cmdWW.Args[i] == "--settings" {
			settingsWW = cmdWW.Args[i+1]
			break
		}
	}
	if settingsWW == "" {
		t.Fatalf("expected --settings in workspace-write agy args: %v", cmdWW.Args)
	}
	var parsedWW struct {
		Permissions struct {
			Allow []string `json:"allow"`
			Deny  []string `json:"deny"`
		} `json:"permissions"`
	}
	if err := json.Unmarshal([]byte(settingsWW), &parsedWW); err != nil {
		t.Fatalf("invalid --settings JSON: %v", err)
	}
	joinedAllow := strings.Join(parsedWW.Permissions.Allow, "\n")
	if !strings.Contains(joinedAllow, "mcp(everyones-game/*)") || !strings.Contains(joinedAllow, "write_file("+filepath.Clean(workdir)+")") {
		t.Fatalf("expected mcp(everyones-game/*) and write_file(workdir) in allow, got %v", parsedWW.Permissions.Allow)
	}
	joinedDeny := strings.Join(parsedWW.Permissions.Deny, "\n")
	if !strings.Contains(joinedDeny, "command(git push origin)") || strings.Contains(joinedDeny, "write_file(*)") {
		t.Fatalf("expected preserved user deny rule without write_file(*), got %v", parsedWW.Permissions.Deny)
	}

	cmdRO, _ := buildAICommand(context.Background(), "antigravity", "agy", workdir, "read-only", "", cfgPath, "", "sys", "hi")
	var settingsRO string
	for i := 0; i < len(cmdRO.Args)-1; i++ {
		if cmdRO.Args[i] == "--settings" {
			settingsRO = cmdRO.Args[i+1]
			break
		}
	}
	var parsedRO struct {
		Permissions struct {
			Allow []string `json:"allow"`
			Deny  []string `json:"deny"`
		} `json:"permissions"`
	}
	if err := json.Unmarshal([]byte(settingsRO), &parsedRO); err != nil {
		t.Fatalf("invalid read-only --settings JSON: %v", err)
	}
	if !strings.Contains(strings.Join(parsedRO.Permissions.Deny, "\n"), "write_file(*)") {
		t.Fatalf("expected write_file(*) in read-only deny, got %v", parsedRO.Permissions.Deny)
	}
	if !strings.Contains(strings.Join(parsedRO.Permissions.Allow, "\n"), "mcp(everyones-game/entity_get_3d_status)") {
		t.Fatalf("expected read-only MCP tool in allow, got %v", parsedRO.Permissions.Allow)
	}
}

func TestParseAgyModelsOutputWithSpinnerAndSpaces(t *testing.T) {
	raw := "\r⠋ Fetching available models...\r⠙ Fetching available models...\rgemini-4-neon-xhigh           Gemini Neon (XHigh)\nclaude-sonnet-5-5-high        Claude Sonnet 5.5 (High)\n"
	models := parseAgyModelsOutput(raw)
	if len(models) != 2 {
		t.Fatalf("expected 2 models, got %d: %+v", len(models), models)
	}
	if models[0].ID != "gemini-4-neon-xhigh" || models[0].Label != "Gemini Neon (XHigh)" {
		t.Fatalf("unexpected model[0]: %+v", models[0])
	}
	if models[1].ID != "claude-sonnet-5-5-high" || models[1].Label != "Claude Sonnet 5.5 (High)" {
		t.Fatalf("unexpected model[1]: %+v", models[1])
	}
}

func TestParseCodexConfigModel(t *testing.T) {
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, "config.toml"), []byte("model = \"gpt-6.2-sol\"\nmodel_reasoning_effort = \"ultra\"\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	if got := parseCodexConfigModel(dir); got != "gpt-6.2-sol" {
		t.Fatalf("parseCodexConfigModel = %q, want gpt-6.2-sol", got)
	}
}
