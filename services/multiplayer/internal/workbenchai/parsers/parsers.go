package parsers

import (
	"encoding/json"
	"fmt"
	"strings"
	"unicode/utf8"
)

type Usage struct {
	InputTokens     int     `json:"input_tokens,omitempty"`
	OutputTokens    int     `json:"output_tokens,omitempty"`
	CacheReadTokens int     `json:"cache_read_tokens,omitempty"`
	CostUSD         float64 `json:"cost_usd,omitempty"`
}

type FileOp struct {
	Path string `json:"path"`
	Mode string `json:"mode"`
}

type ToolRecord struct {
	ID            string   `json:"id"`
	Name          string   `json:"name"`
	Summary       string   `json:"summary,omitempty"`
	OutputSummary string   `json:"output_summary,omitempty"`
	Status        string   `json:"status"`
	FileOps       []FileOp `json:"file_ops,omitempty"`
}

type StreamEvent struct {
	Type            string      `json:"type"`
	SessionID       string      `json:"session_id,omitempty"`
	MessageID       string      `json:"message_id,omitempty"`
	Delta           string      `json:"delta,omitempty"`
	NativeSessionID string      `json:"native_session_id,omitempty"`
	Tool            *ToolRecord `json:"tool,omitempty"`
	Usage           *Usage      `json:"usage,omitempty"`
	Error           string      `json:"error,omitempty"`
}

type StreamParser interface {
	HandleLine(line string) []StreamEvent
}

func TruncateRunes(s string, max int) string {
	if max <= 0 {
		return ""
	}
	if utf8.RuneCountInString(s) <= max {
		return s
	}
	n := 0
	for i := range s {
		if n == max {
			return s[:i]
		}
		n++
	}
	return s
}

type AntigravityParser struct {
	streamedText bool
	startedSteps map[string]bool
	stepSummary  map[string]string
}

func summarizeAgyStep(step map[string]any) string {
	for _, k := range []string{"command", "path", "file_path", "target_file", "query", "summary", "title"} {
		if v, ok := step[k].(string); ok && strings.TrimSpace(v) != "" {
			s := strings.TrimSpace(v)
			if len(s) > 140 {
				s = TruncateRunes(s, 140) + "…"
			}
			return k + ": " + s
		}
	}
	var params map[string]any
	if ti, ok := step["tool_info"].(map[string]any); ok {
		params, _ = ti["parameters"].(map[string]any)
	}
	if params == nil {
		params, _ = step["args"].(map[string]any)
	}
	if params != nil {
		for _, k := range []string{"CommandLine", "Path", "TargetFile", "file_path", "path", "command", "DirectoryPath", "Query", "query", "Pattern"} {
			if v, ok := params[k].(string); ok && strings.TrimSpace(v) != "" {
				s := strings.TrimSpace(v)
				if len(s) > 140 {
					s = TruncateRunes(s, 140) + "…"
				}
				return k + ": " + s
			}
		}
		if b, err := json.Marshal(params); err == nil {
			s := string(b)
			if len(s) > 140 {
				s = TruncateRunes(s, 140) + "…"
			}
			return s
		}
	}
	return ""
}

func extractAgyStepOutput(step map[string]any) string {
	for _, k := range []string{"output", "error"} {
		if v, ok := step[k].(string); ok && strings.TrimSpace(v) != "" {
			return strings.TrimSpace(v)
		}
	}
	if ti, ok := step["tool_info"].(map[string]any); ok {
		for _, k := range []string{"output", "error"} {
			if v, ok := ti[k].(string); ok && strings.TrimSpace(v) != "" {
				return strings.TrimSpace(v)
			}
		}
		if errObj, ok := ti["error"].(map[string]any); ok {
			if msg, ok := errObj["message"].(string); ok && strings.TrimSpace(msg) != "" {
				return strings.TrimSpace(msg)
			}
		}
	}
	return ""
}

func extractAgyFileOps(toolName string, step map[string]any) []FileOp {
	mode := ""
	switch strings.ToLower(strings.TrimSpace(toolName)) {
	case "read_file", "view_file", "find_by_name", "grep_search":
		mode = "read"
	case "edit_file", "write_file", "replace_file_content":
		mode = "write"
	default:
		return nil
	}
	var params map[string]any
	if ti, ok := step["tool_info"].(map[string]any); ok {
		params, _ = ti["parameters"].(map[string]any)
	}
	if params == nil {
		params, _ = step["args"].(map[string]any)
	}
	for _, k := range []string{"path", "file_path", "target_file", "Path", "TargetFile", "DirectoryPath", "SearchDirectory"} {
		if v, ok := step[k].(string); ok && strings.TrimSpace(v) != "" {
			return []FileOp{{Path: strings.TrimSpace(v), Mode: mode}}
		}
		if params != nil {
			if v, ok := params[k].(string); ok && strings.TrimSpace(v) != "" {
				return []FileOp{{Path: strings.TrimSpace(v), Mode: mode}}
			}
		}
	}
	return nil
}

func (p *AntigravityParser) HandleLine(line string) []StreamEvent {
	trimmed := strings.TrimSpace(line)
	if trimmed == "" {
		return nil
	}
	var payload map[string]any
	if err := json.Unmarshal([]byte(trimmed), &payload); err != nil {
		return nil
	}
	if p.startedSteps == nil {
		p.startedSteps = map[string]bool{}
		p.stepSummary = map[string]string{}
	}
	var out []StreamEvent
	if cid, ok := payload["conversation_id"].(string); ok && cid != "" {
		out = append(out, StreamEvent{Type: "native_session", NativeSessionID: cid})
	}
	evType, _ := payload["event"].(string)
	if evType == "" {
		evType, _ = payload["type"].(string)
	}
	switch evType {
	case "step_update":
		step, _ := payload["step_update"].(map[string]any)
		if step == nil {
			return out
		}
		if cid, ok := step["conversation_id"].(string); ok && cid != "" {
			out = append(out, StreamEvent{Type: "native_session", NativeSessionID: cid})
		}
		if td, ok := step["text_delta"].(string); ok && td != "" {
			p.streamedText = true
			out = append(out, StreamEvent{Type: "text_delta", Delta: td})
		}
		if th, ok := step["thinking_delta"].(string); ok && th != "" {
			out = append(out, StreamEvent{Type: "thinking_delta", Delta: th})
		} else if th, ok := step["thought_delta"].(string); ok && th != "" {
			out = append(out, StreamEvent{Type: "thinking_delta", Delta: th})
		}
		stepType, _ := step["step_type"].(string)
		state, _ := step["state"].(string)
		if stepType != "" && stepType != "user_input" && stepType != "agent_response" {
			toolName, _ := step["tool_name"].(string)
			if toolName == "" {
				toolName = stepType
			}
			stepID := fmt.Sprintf("step-%v", step["step_index"])
			summary := summarizeAgyStep(step)
			fileOps := extractAgyFileOps(toolName, step)
			if !p.startedSteps[stepID] || (summary != "" && summary != p.stepSummary[stepID] && state != "DONE" && state != "ERROR" && state != "FAILED" && state != "CANCELLED") {
				p.startedSteps[stepID] = true
				if summary != "" {
					p.stepSummary[stepID] = summary
				}
				out = append(out, StreamEvent{Type: "tool_start", Tool: &ToolRecord{ID: stepID, Name: toolName, Summary: p.stepSummary[stepID], Status: "running", FileOps: fileOps}})
			}
			if state == "DONE" || state == "ERROR" || state == "FAILED" || state == "CANCELLED" {
				st := "done"
				if state != "DONE" {
					st = "error"
				}
				outText := extractAgyStepOutput(step)
				if len(outText) > 200 {
					outText = TruncateRunes(outText, 200)
				}
				out = append(out, StreamEvent{Type: "tool_end", Tool: &ToolRecord{ID: stepID, Name: toolName, Summary: p.stepSummary[stepID], OutputSummary: outText, Status: st, FileOps: fileOps}})
			}
		}
		if u, ok := step["usage"].(map[string]any); ok {
			out = append(out, StreamEvent{Type: "usage", Usage: parseUsageMap(u, 0)})
		}
	case "result":
		res, _ := payload["result"].(map[string]any)
		if res == nil {
			return out
		}
		if cid, ok := res["conversation_id"].(string); ok && cid != "" {
			out = append(out, StreamEvent{Type: "native_session", NativeSessionID: cid})
		}
		if u, ok := res["usage"].(map[string]any); ok {
			out = append(out, StreamEvent{Type: "usage", Usage: parseUsageMap(u, 0)})
		}
		status, _ := res["status"].(string)
		status = strings.ToUpper(status)
		respText, _ := res["response"].(string)
		var denied []string
		if rawDenied, ok := res["denied_actions"].([]any); ok {
			for _, d := range rawDenied {
				if dm, ok := d.(map[string]any); ok {
					if dn, _ := dm["display_name"].(string); dn != "" {
						denied = append(denied, dn)
					} else if act, _ := dm["action"].(string); act != "" {
						denied = append(denied, act)
					}
				}
			}
		}
		if status != "" && status != "SUCCESS" && status != "OK" {
			errMsg, _ := res["error"].(string)
			if errMsg == "" {
				errMsg = "Antigravity finished with status " + status
			}
			out = append(out, StreamEvent{Type: "error", Error: errMsg})
		} else if len(denied) > 0 && !p.streamedText && strings.TrimSpace(respText) == "" {
			out = append(out, StreamEvent{Type: "error", Error: "Antigravity CLI denied headless permissions (" + strings.Join(denied, ", ") + ") and produced no output"})
		} else if !p.streamedText && respText != "" {
			p.streamedText = true
			out = append(out, StreamEvent{Type: "text_delta", Delta: respText})
		}
	case "error":
		if errStr, ok := payload["error"].(string); ok && errStr != "" {
			out = append(out, StreamEvent{Type: "error", Error: errStr})
		} else if errObj, ok := payload["error"].(map[string]any); ok {
			if msg, _ := errObj["message"].(string); msg != "" {
				out = append(out, StreamEvent{Type: "error", Error: msg})
			}
		} else if msg, ok := payload["message"].(string); ok && msg != "" {
			out = append(out, StreamEvent{Type: "error", Error: msg})
		}
	}
	return out
}

func ParseAntigravityLine(line string, hasStreamedText bool) []StreamEvent {
	p := &AntigravityParser{streamedText: hasStreamedText}
	return p.HandleLine(line)
}

type ClaudeParser struct {
	streamedText     bool
	streamedThinking bool
	emittedTools     map[string]bool
	toolFileOps      map[string][]FileOp
}

func summarizeClaudeInput(input any) string {
	obj, ok := input.(map[string]any)
	if !ok || obj == nil {
		return ""
	}
	for _, k := range []string{"command", "file_path", "path", "pattern", "query", "description"} {
		if v, ok := obj[k].(string); ok && strings.TrimSpace(v) != "" {
			s := strings.TrimSpace(v)
			if len(s) > 140 {
				s = TruncateRunes(s, 140) + "…"
			}
			return k + ": " + s
		}
	}
	if b, err := json.Marshal(obj); err == nil {
		s := string(b)
		if s == "{}" {
			return ""
		}
		if len(s) > 140 {
			s = TruncateRunes(s, 140) + "…"
		}
		return s
	}
	return ""
}

func extractClaudeFileOps(toolName string, input any) []FileOp {
	mode := ""
	switch toolName {
	case "Read", "Glob", "Grep":
		mode = "read"
	case "Edit", "Write", "MultiEdit", "NotebookEdit":
		mode = "write"
	default:
		return nil
	}
	obj, ok := input.(map[string]any)
	if !ok || obj == nil {
		return nil
	}
	for _, k := range []string{"file_path", "path", "notebook_path"} {
		if v, ok := obj[k].(string); ok && strings.TrimSpace(v) != "" {
			return []FileOp{{Path: strings.TrimSpace(v), Mode: mode}}
		}
	}
	return nil
}

func (p *ClaudeParser) HandleLine(line string) []StreamEvent {
	trimmed := strings.TrimSpace(line)
	if trimmed == "" {
		return nil
	}
	var payload map[string]any
	if err := json.Unmarshal([]byte(trimmed), &payload); err != nil {
		return nil
	}
	if p.emittedTools == nil {
		p.emittedTools = map[string]bool{}
	}
	var out []StreamEvent
	if sid, ok := payload["session_id"].(string); ok && sid != "" {
		out = append(out, StreamEvent{Type: "native_session", NativeSessionID: sid})
	}
	evType, _ := payload["type"].(string)
	switch evType {
	case "stream_event":
		ev, _ := payload["event"].(map[string]any)
		if ev == nil {
			return out
		}
		innerType, _ := ev["type"].(string)
		switch innerType {
		case "content_block_delta":
			delta, _ := ev["delta"].(map[string]any)
			if delta != nil {
				dt, _ := delta["type"].(string)
				if dt == "text_delta" {
					if t, ok := delta["text"].(string); ok && t != "" {
						p.streamedText = true
						out = append(out, StreamEvent{Type: "text_delta", Delta: t})
					}
				} else if dt == "thinking_delta" {
					if t, ok := delta["thinking"].(string); ok && t != "" {
						p.streamedThinking = true
						out = append(out, StreamEvent{Type: "thinking_delta", Delta: t})
					}
				}
			}
		case "content_block_start":
			blk, _ := ev["content_block"].(map[string]any)
			if blk != nil && blk["type"] == "tool_use" {
				id, _ := blk["id"].(string)
				name, _ := blk["name"].(string)
				if id != "" && name != "" && !p.emittedTools[id] {
					p.emittedTools[id] = true
					fileOps := extractClaudeFileOps(name, blk["input"])
					if len(fileOps) > 0 {
						if p.toolFileOps == nil {
							p.toolFileOps = map[string][]FileOp{}
						}
						p.toolFileOps[id] = fileOps
					}
					out = append(out, StreamEvent{Type: "tool_start", Tool: &ToolRecord{ID: id, Name: name, Summary: summarizeClaudeInput(blk["input"]), Status: "running", FileOps: fileOps}})
				}
			}
		}
	case "assistant":
		msg, _ := payload["message"].(map[string]any)
		if msg == nil {
			return out
		}
		content, _ := msg["content"].([]any)
		for _, item := range content {
			blk, _ := item.(map[string]any)
			if blk == nil {
				continue
			}
			bt, _ := blk["type"].(string)
			switch bt {
			case "text":
				if !p.streamedText {
					if t, ok := blk["text"].(string); ok && t != "" {
						p.streamedText = true
						out = append(out, StreamEvent{Type: "text_delta", Delta: t})
					}
				}
			case "thinking":
				if !p.streamedThinking {
					if t, ok := blk["thinking"].(string); ok && t != "" {
						p.streamedThinking = true
						out = append(out, StreamEvent{Type: "thinking_delta", Delta: t})
					}
				}
			case "tool_use":
				id, _ := blk["id"].(string)
				name, _ := blk["name"].(string)
				summary := summarizeClaudeInput(blk["input"])
				if id != "" && name != "" && (!p.emittedTools[id] || summary != "") {
					p.emittedTools[id] = true
					fileOps := extractClaudeFileOps(name, blk["input"])
					if len(fileOps) > 0 {
						if p.toolFileOps == nil {
							p.toolFileOps = map[string][]FileOp{}
						}
						p.toolFileOps[id] = fileOps
					}
					out = append(out, StreamEvent{Type: "tool_start", Tool: &ToolRecord{ID: id, Name: name, Summary: summary, Status: "running", FileOps: fileOps}})
				}
			}
		}
	case "user":
		msg, _ := payload["message"].(map[string]any)
		if msg == nil {
			return out
		}
		content, _ := msg["content"].([]any)
		for _, item := range content {
			blk, _ := item.(map[string]any)
			if blk == nil || blk["type"] != "tool_result" {
				continue
			}
			toolID, _ := blk["tool_use_id"].(string)
			if toolID == "" {
				continue
			}
			isErr, _ := blk["is_error"].(bool)
			st := "done"
			if isErr {
				st = "error"
			}
			rawText := ""
			switch c := blk["content"].(type) {
			case string:
				rawText = c
			case []any:
				var parts []string
				for _, sub := range c {
					if sm, ok := sub.(map[string]any); ok {
						if txt, ok := sm["text"].(string); ok && txt != "" {
							parts = append(parts, txt)
						}
					}
				}
				rawText = strings.Join(parts, "\n")
			}
			rawText = strings.TrimSpace(rawText)
			if len(rawText) > 200 {
				rawText = TruncateRunes(rawText, 200)
			}
			var fileOps []FileOp
			if p.toolFileOps != nil {
				fileOps = p.toolFileOps[toolID]
				delete(p.toolFileOps, toolID)
			}
			out = append(out, StreamEvent{Type: "tool_end", Tool: &ToolRecord{ID: toolID, OutputSummary: rawText, Status: st, FileOps: fileOps}})
		}
	case "result":
		if u, ok := payload["usage"].(map[string]any); ok {
			cost, _ := payload["total_cost_usd"].(float64)
			out = append(out, StreamEvent{Type: "usage", Usage: parseUsageMap(u, cost)})
		}
		if isErr, _ := payload["is_error"].(bool); isErr {
			errMsg, _ := payload["result"].(string)
			if strings.TrimSpace(errMsg) == "" {
				errMsg = "Claude Code returned an error result"
			}
			out = append(out, StreamEvent{Type: "error", Error: strings.TrimSpace(errMsg)})
		} else if !p.streamedText {
			if r, ok := payload["result"].(string); ok && r != "" {
				p.streamedText = true
				out = append(out, StreamEvent{Type: "text_delta", Delta: r})
			}
		}
	}
	return out
}

func ParseClaudeLine(line string, hasStreamedText bool) []StreamEvent {
	p := &ClaudeParser{streamedText: hasStreamedText}
	return p.HandleLine(line)
}

type CodexParser struct {
	itemText     map[string]string
	startedTools map[string]bool
}

func (p *CodexParser) emitIncremental(key, fullText, evType string) []StreamEvent {
	if p.itemText == nil {
		p.itemText = map[string]string{}
	}
	prev := p.itemText[key]
	if fullText == prev {
		return nil
	}
	delta := fullText
	if strings.HasPrefix(fullText, prev) {
		delta = fullText[len(prev):]
	}
	p.itemText[key] = fullText
	if delta == "" {
		return nil
	}
	return []StreamEvent{{Type: evType, Delta: delta}}
}

func (p *CodexParser) HandleLine(line string) []StreamEvent {
	trimmed := strings.TrimSpace(line)
	if trimmed == "" {
		return nil
	}
	var payload map[string]any
	if err := json.Unmarshal([]byte(trimmed), &payload); err != nil {
		return nil
	}
	if p.startedTools == nil {
		p.startedTools = map[string]bool{}
	}
	var out []StreamEvent
	evType, _ := payload["type"].(string)
	switch evType {
	case "thread.started":
		if tid, ok := payload["thread_id"].(string); ok && tid != "" {
			out = append(out, StreamEvent{Type: "native_session", NativeSessionID: tid})
		}
	case "item.started", "item.updated", "item.completed":
		item, _ := payload["item"].(map[string]any)
		if item == nil {
			return out
		}
		itemType, _ := item["type"].(string)
		id, _ := item["id"].(string)
		if id == "" {
			id = "item"
		}
		switch itemType {
		case "agent_message":
			if t, ok := item["text"].(string); ok {
				out = append(out, p.emitIncremental(id, t, "text_delta")...)
			}
		case "reasoning":
			if t, ok := item["text"].(string); ok {
				out = append(out, p.emitIncremental("reason:"+id, t, "thinking_delta")...)
			}
		case "command_execution":
			cmdStr, _ := item["command"].(string)
			if len(cmdStr) > 140 {
				cmdStr = TruncateRunes(cmdStr, 140)
			}
			if !p.startedTools[id] {
				p.startedTools[id] = true
				out = append(out, StreamEvent{Type: "tool_start", Tool: &ToolRecord{ID: id, Name: "command_execution", Summary: cmdStr, Status: "running"}})
			}
			if evType == "item.completed" {
				st := "done"
				if ec, ok := item["exit_code"].(float64); ok && int(ec) != 0 {
					st = "error"
				}
				aggOut, _ := item["aggregated_output"].(string)
				aggOut = strings.TrimSpace(aggOut)
				if len(aggOut) > 200 {
					aggOut = TruncateRunes(aggOut, 200)
				}
				out = append(out, StreamEvent{Type: "tool_end", Tool: &ToolRecord{ID: id, Name: "command_execution", Summary: cmdStr, OutputSummary: aggOut, Status: st}})
			}
		case "file_change":
			changes, _ := item["changes"].([]any)
			var paths []string
			var fileOps []FileOp
			for _, c := range changes {
				if cm, ok := c.(map[string]any); ok {
					if cp, ok := cm["path"].(string); ok && cp != "" {
						paths = append(paths, cp)
						fileOps = append(fileOps, FileOp{Path: cp, Mode: "write"})
					}
				}
			}
			summary := strings.Join(paths, ", ")
			if len(summary) > 140 {
				summary = TruncateRunes(summary, 140)
			}
			if !p.startedTools[id] {
				p.startedTools[id] = true
				out = append(out, StreamEvent{Type: "tool_start", Tool: &ToolRecord{ID: id, Name: "file_change", Summary: summary, Status: "running", FileOps: fileOps}})
			}
			if evType == "item.completed" {
				st := "done"
				if item["status"] == "failed" {
					st = "error"
				}
				out = append(out, StreamEvent{Type: "tool_end", Tool: &ToolRecord{ID: id, Name: "file_change", Summary: summary, OutputSummary: summary, Status: st, FileOps: fileOps}})
			}
		}
	case "turn.completed":
		if u, ok := payload["usage"].(map[string]any); ok {
			out = append(out, StreamEvent{Type: "usage", Usage: parseUsageMap(u, 0)})
		}
	case "turn.failed", "error":
		errMsg := ""
		if s, ok := payload["error"].(string); ok && s != "" {
			errMsg = s
		} else if em, ok := payload["error"].(map[string]any); ok {
			errMsg, _ = em["message"].(string)
		} else if m, ok := payload["message"].(string); ok {
			errMsg = m
		}
		if errMsg == "" {
			errMsg = "Codex turn failed"
		}
		out = append(out, StreamEvent{Type: "error", Error: errMsg})
	}
	return out
}

func ParseCodexLine(line string) []StreamEvent {
	p := &CodexParser{}
	return p.HandleLine(line)
}

func parseUsageMap(u map[string]any, costUSD float64) *Usage {
	res := &Usage{CostUSD: costUSD}
	if v, ok := u["input_tokens"].(float64); ok {
		res.InputTokens = int(v)
	}
	if v, ok := u["output_tokens"].(float64); ok {
		res.OutputTokens = int(v)
	}
	if v, ok := u["cache_read_tokens"].(float64); ok {
		res.CacheReadTokens = int(v)
	} else if v, ok := u["cache_read_input_tokens"].(float64); ok {
		res.CacheReadTokens = int(v)
	} else if v, ok := u["cached_input_tokens"].(float64); ok {
		res.CacheReadTokens = int(v)
	}
	return res
}

