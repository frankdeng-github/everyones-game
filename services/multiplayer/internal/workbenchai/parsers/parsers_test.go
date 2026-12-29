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
