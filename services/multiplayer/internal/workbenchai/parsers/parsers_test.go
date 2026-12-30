package parsers

import (
	"strings"
	"testing"
)

func TestAIStreamParsers(t *testing.T) {
	agyEvs := ParseAntigravityLine(`{"event":"step_update","conversation_id":"c-1","step_update":{"step_index":1,"step_type":"run_command","tool_name":"run_command","state":"DONE","text_delta":"你好"}}`, false)
	if len(agyEvs) < 3 {
		t.Fatalf("expected >=3 antigravity events, got %d", len(agyEvs))
	}

	claudeEvs := ParseClaudeLine(`{"type":"stream_event","session_id":"s-1","event":{"type":"content_block_delta","delta":{"type":"text_delta","text":"hi"}}}`, false)
	if len(claudeEvs) != 2 || claudeEvs[1].Delta != "hi" {
		t.Fatalf("unexpected claude events: %+v", claudeEvs)
	}

	codexEvs := ParseCodexLine(`{"type":"thread.started","thread_id":"t-1"}`)
	if len(codexEvs) != 1 || codexEvs[0].NativeSessionID != "t-1" {
		t.Fatalf("unexpected codex events: %+v", codexEvs)
	}
}

func TestAIStreamParsersExtended(t *testing.T) {
	agyP := &AntigravityParser{}
	evs := agyP.HandleLine(`{"event":"step_update","step_update":{"step_index":2,"step_type":"run_command","tool_name":"run_command","state":"RUNNING","tool_info":{"parameters":{"CommandLine":"ls -la"}}}}`)
	if len(evs) != 1 || evs[0].Tool == nil || !strings.Contains(evs[0].Tool.Summary, "ls -la") {
		t.Fatalf("expected agy tool_info summary, got %+v", evs)
	}
}

func TestTruncateRunesUTF8(t *testing.T) {
	s := strings.Repeat("中", 150)
	got := TruncateRunes(s, 140)
	if len([]rune(got)) != 140 {
		t.Fatalf("expected 140 runes, got %d", len([]rune(got)))
	}
}

func TestParserFileOps(t *testing.T) {
	// Claude: Read -> read, Edit -> write
	cp := &ClaudeParser{}
	evs := cp.HandleLine(`{"type":"assistant","message":{"content":[{"type":"tool_use","id":"c1","name":"Read","input":{"file_path":"src/main.rs"}},{"type":"tool_use","id":"c2","name":"Edit","input":{"file_path":"src/lib.rs"}},{"type":"tool_use","id":"c3","name":"Bash","input":{"command":"ls"}}]}}`)
	if len(evs) != 3 {
		t.Fatalf("expected 3 claude events, got %d", len(evs))
	}
	if len(evs[0].Tool.FileOps) != 1 || evs[0].Tool.FileOps[0] != (FileOp{Path: "src/main.rs", Mode: "read"}) {
		t.Fatalf("unexpected claude Read FileOps: %+v", evs[0].Tool.FileOps)
	}
	if len(evs[1].Tool.FileOps) != 1 || evs[1].Tool.FileOps[0] != (FileOp{Path: "src/lib.rs", Mode: "write"}) {
		t.Fatalf("unexpected claude Edit FileOps: %+v", evs[1].Tool.FileOps)
	}
	if len(evs[2].Tool.FileOps) != 0 {
		t.Fatalf("expected no FileOps for Bash, got %+v", evs[2].Tool.FileOps)
	}

	// Codex: file_change -> write
	xp := &CodexParser{}
	xevs := xp.HandleLine(`{"type":"item.completed","item":{"id":"fc1","type":"file_change","status":"completed","changes":[{"path":"a.go"},{"path":"b.go"}]}}`)
	if len(xevs) != 2 {
		t.Fatalf("expected 2 codex events, got %d", len(xevs))
	}
	if len(xevs[1].Tool.FileOps) != 2 || xevs[1].Tool.FileOps[0] != (FileOp{Path: "a.go", Mode: "write"}) || xevs[1].Tool.FileOps[1] != (FileOp{Path: "b.go", Mode: "write"}) {
		t.Fatalf("unexpected codex FileOps: %+v", xevs[1].Tool.FileOps)
	}

	// Antigravity: read_file -> read, write_file -> write
	ap := &AntigravityParser{}
	aevs := ap.HandleLine(`{"event":"step_update","step_update":{"step_index":1,"step_type":"tool","tool_name":"read_file","state":"DONE","tool_info":{"parameters":{"Path":"docs/README.md"}}}}`)
	if len(aevs) != 2 || len(aevs[0].Tool.FileOps) != 1 || aevs[0].Tool.FileOps[0] != (FileOp{Path: "docs/README.md", Mode: "read"}) {
		t.Fatalf("unexpected antigravity read_file FileOps: %+v", aevs)
	}
	aevs2 := ap.HandleLine(`{"event":"step_update","step_update":{"step_index":2,"step_type":"tool","tool_name":"write_file","state":"DONE","args":{"TargetFile":"docs/OUT.md"}}}`)
	if len(aevs2) != 2 || len(aevs2[1].Tool.FileOps) != 1 || aevs2[1].Tool.FileOps[0] != (FileOp{Path: "docs/OUT.md", Mode: "write"}) {
		t.Fatalf("unexpected antigravity write_file FileOps: %+v", aevs2)
	}
}

func TestClaudeParserEmitsFileOpsOnToolEnd(t *testing.T) {
	cp := &ClaudeParser{emittedTools: map[string]bool{}}
	startEvs := cp.HandleLine(`{"type":"assistant","message":{"content":[{"type":"tool_use","id":"toolu_1","name":"Edit","input":{"file_path":"src/main.rs"}}]}}`)
	if len(startEvs) != 1 || startEvs[0].Type != "tool_start" || len(startEvs[0].Tool.FileOps) != 1 {
		t.Fatalf("expected tool_start with FileOps, got %+v", startEvs)
	}
	endEvs := cp.HandleLine(`{"type":"user","message":{"content":[{"type":"tool_result","tool_use_id":"toolu_1","content":"ok"}]}}`)
	if len(endEvs) != 1 || endEvs[0].Type != "tool_end" {
		t.Fatalf("expected tool_end, got %+v", endEvs)
	}
	if len(endEvs[0].Tool.FileOps) != 1 || endEvs[0].Tool.FileOps[0] != (FileOp{Path: "src/main.rs", Mode: "write"}) {
		t.Fatalf("expected FileOps on tool_end, got %+v", endEvs[0].Tool.FileOps)
	}
}
