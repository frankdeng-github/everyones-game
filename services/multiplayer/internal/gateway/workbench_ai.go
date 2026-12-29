package gateway

import (
	"bufio"
	"bytes"
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"time"
)

type aiRuntimeInfo struct {
	ID        string `json:"id"`
	Label     string `json:"label"`
	Available bool   `json:"available"`
	Path      string `json:"path,omitempty"`
	Version   string `json:"version,omitempty"`
}

type aiToolRecord struct {
	ID      string `json:"id"`
	Name    string `json:"name"`
	Summary string `json:"summary,omitempty"`
	Status  string `json:"status"`
}

type aiMessage struct {
	ID        string         `json:"id"`
	Role      string         `json:"role"`
	Text      string         `json:"text"`
	Thinking  string         `json:"thinking,omitempty"`
	Tools     []aiToolRecord `json:"tools,omitempty"`
	Error     string         `json:"error,omitempty"`
	CreatedAt string         `json:"created_at"`
}

type aiSession struct {
	ID              string      `json:"id"`
	Title           string      `json:"title"`
	Runtime         string      `json:"runtime"`
	Permission      string      `json:"permission"`
	NativeSessionID string      `json:"native_session_id,omitempty"`
	Messages        []aiMessage `json:"messages"`
	Running         bool        `json:"running"`
}

type aiStreamEvent struct {
	Type            string        `json:"type"`
	SessionID       string        `json:"session_id,omitempty"`
	MessageID       string        `json:"message_id,omitempty"`
	Delta           string        `json:"delta,omitempty"`
	NativeSessionID string        `json:"native_session_id,omitempty"`
	Tool            *aiToolRecord `json:"tool,omitempty"`
	Error           string        `json:"error,omitempty"`
}

type workbenchAIService struct {
	mu       sync.Mutex
	sessions map[string]*aiSession
	cancels  map[string]context.CancelFunc
}

func newWorkbenchAIService() *workbenchAIService {
	return &workbenchAIService{
		sessions: make(map[string]*aiSession),
		cancels:  make(map[string]context.CancelFunc),
	}
}

func discoverRuntimes() ([]aiRuntimeInfo, string) {
	home, _ := os.UserHomeDir()
	specs := []struct {
		id         string
		label      string
		bin        string
		candidates []string
	}{
		{
			id:    "antigravity",
			label: "Antigravity (agy)",
			bin:   "agy",
			candidates: []string{
				filepath.Join(home, ".local", "bin", "agy"),
				"/usr/local/bin/agy",
			},
		},
		{
			id:    "claude",
			label: "Claude Code",
			bin:   "claude",
			candidates: []string{
				filepath.Join(home, ".local", "bin", "claude"),
				filepath.Join(home, ".npm-global", "bin", "claude"),
				"/usr/local/bin/claude",
			},
		},
		{
			id:    "codex",
			label: "Codex CLI",
			bin:   "codex",
			candidates: []string{
				filepath.Join(home, ".npm-global", "bin", "codex"),
				filepath.Join(home, ".local", "bin", "codex"),
				"/usr/local/bin/codex",
			},
		},
	}

	out := make([]aiRuntimeInfo, 0, len(specs))
	defaultID := ""
	for _, sp := range specs {
		resolved := ""
		if p, err := exec.LookPath(sp.bin); err == nil {
			resolved = p
		} else {
			for _, cand := range sp.candidates {
				if st, err := os.Stat(cand); err == nil && !st.IsDir() {
					resolved = cand
					break
				}
			}
		}
		info := aiRuntimeInfo{
			ID:        sp.id,
			Label:     sp.label,
			Available: resolved != "",
			Path:      resolved,
		}
		if resolved != "" {
			if defaultID == "" {
				defaultID = sp.id
			}
			ctx, cancel := context.WithTimeout(context.Background(), 2*time.Second)
			verOut, err := exec.CommandContext(ctx, resolved, "--version").CombinedOutput()
			cancel()
			if err == nil {
				line := strings.TrimSpace(strings.Split(string(verOut), "\n")[0])
				info.Version = line
			}
		}
		out = append(out, info)
	}
	return out, defaultID
}

func (s *Server) handleGetRuntimes(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, false) {
		return
	}
	runtimes, def := discoverRuntimes()
	writeJSON(w, http.StatusOK, map[string]any{
		"runtimes":        runtimes,
		"default_runtime": def,
	})
}

func (s *Server) handleGetSessions(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, false) {
		return
	}
	s.ai.mu.Lock()
	list := make([]aiSession, 0, len(s.ai.sessions))
	for _, sess := range s.ai.sessions {
		cp := *sess
		cp.Messages = append([]aiMessage(nil), sess.Messages...)
		list = append(list, cp)
	}
	s.ai.mu.Unlock()
	writeJSON(w, http.StatusOK, map[string]any{"sessions": list})
}

func (s *Server) handleChatAbort(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	var req struct {
		SessionID string `json:"session_id"`
	}
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	s.ai.mu.Lock()
	cancel, ok := s.ai.cancels[req.SessionID]
	s.ai.mu.Unlock()
	if ok && cancel != nil {
		cancel()
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "aborted": ok})
}

func (s *Server) handleRunVerify(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	_ = http.NewResponseController(w).SetWriteDeadline(time.Now().Add(70 * time.Second))
	ctx, cancel := context.WithTimeout(r.Context(), 60*time.Second)
	defer cancel()

	cmd := exec.CommandContext(ctx, "/usr/bin/python3", filepath.Join(s.cfg.WorkbenchRoot, "scripts", "verify.py"), "--fast")
	cmd.Dir = s.cfg.WorkbenchRoot
	out, err := cmd.CombinedOutput()
	exitCode := 0
	if err != nil {
		if ee, ok := err.(*exec.ExitError); ok {
			exitCode = ee.ExitCode()
		} else {
			exitCode = 1
		}
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"ok":        err == nil,
		"exit_code": exitCode,
		"output":    string(out),
	})
}

func (s *Server) handleChatStream(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	var req struct {
		SessionID  string `json:"session_id"`
		Runtime    string `json:"runtime"`
		Permission string `json:"permission"`
		Prompt     string `json:"prompt"`
	}
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	prompt := strings.TrimSpace(req.Prompt)
	if prompt == "" {
		writeError(w, http.StatusBadRequest, "empty_prompt", "prompt is required")
		return
	}
	if req.Permission != "read-only" {
		req.Permission = "workspace-write"
	}

	runtimes, defRuntime := discoverRuntimes()
	runtimeID := strings.TrimSpace(req.Runtime)
	if runtimeID == "" {
		runtimeID = defRuntime
	}
	var execPath string
	for _, rt := range runtimes {
		if rt.ID == runtimeID && rt.Available {
			execPath = rt.Path
			break
		}
	}
	if execPath == "" {
		writeError(w, http.StatusServiceUnavailable, "runtime_unavailable", "selected AI CLI is not available")
		return
	}

	// Lift HTTP server WriteTimeout for long-running SSE streaming.
	_ = http.NewResponseController(w).SetWriteDeadline(time.Time{})

	w.Header().Set("Content-Type", "text/event-stream; charset=utf-8")
	w.Header().Set("Cache-Control", "no-cache")
	w.Header().Set("Connection", "keep-alive")
	w.Header().Set("X-Accel-Buffering", "no")

	flusher, _ := w.(http.Flusher)

	sessID := strings.TrimSpace(req.SessionID)
	if sessID == "" {
		sessID = "wb-" + aiRandomHex(6)
	}
	userMsgID := "msg-" + aiRandomHex(5)
	asstMsgID := "msg-" + aiRandomHex(5)

	s.ai.mu.Lock()
	sess, exists := s.ai.sessions[sessID]
	if !exists {
		title := prompt
		if len([]rune(title)) > 24 {
			title = string([]rune(title)[:24]) + "…"
		}
		sess = &aiSession{
			ID:         sessID,
			Title:      title,
			Runtime:    runtimeID,
			Permission: req.Permission,
		}
		s.ai.sessions[sessID] = sess
	}
	sess.Runtime = runtimeID
	sess.Permission = req.Permission
	sess.Running = true
	nativeID := sess.NativeSessionID
	sess.Messages = append(sess.Messages, aiMessage{
		ID:        userMsgID,
		Role:      "user",
		Text:      prompt,
		CreatedAt: time.Now().Format(time.RFC3339),
	})
	s.ai.mu.Unlock()

	ctx, cancel := context.WithCancel(r.Context())
	s.ai.mu.Lock()
	s.ai.cancels[sessID] = cancel
	s.ai.mu.Unlock()
	defer func() {
		cancel()
		s.ai.mu.Lock()
		delete(s.ai.cancels, sessID)
		if cur, ok := s.ai.sessions[sessID]; ok {
			cur.Running = false
		}
		s.ai.mu.Unlock()
	}()

	var writeMu sync.Mutex
	emit := func(ev aiStreamEvent) {
		ev.SessionID = sessID
		ev.MessageID = asstMsgID
		raw, err := json.Marshal(ev)
		if err != nil {
			return
		}
		writeMu.Lock()
		_, _ = fmt.Fprintf(w, "data: %s\n\n", raw)
		if flusher != nil {
			flusher.Flush()
		}
		writeMu.Unlock()
	}

	emit(aiStreamEvent{Type: "session", NativeSessionID: nativeID})

	sysPrompt := "You are the AI assistant inside Everyone's Game Workbench (" + s.cfg.WorkbenchRoot + "). " +
		"You can inspect and edit all workbench sectors: blocks (data/blocks.json), items (data/items.json), recipes (data/recipes.json), entities (data/entities.json), biomes (data/biomes.json), maps (data/maps/*.json), structures (data/structures/*.json), workbench config (data/workbench.json), sprites/icons (assets/sprites/, assets/icons/items/, assets/manifest.json), Godot scripts/scenes (godot/), Rust crates (rust/crates/), and Go services (services/multiplayer/). " +
		"For missing art or icons, use tools/assets/create_art_bridge.py or art_* endpoints via CreateArt (Gemini). " +
		"For Godot scene inspection and edits, use the godot_* MCP tools when available. " +
		"After editing code or data, run `python3 scripts/verify.py --fast` to verify. Reply concisely in Chinese."

	cmd, stdinPayload := buildAICommand(ctx, runtimeID, execPath, s.cfg.WorkbenchRoot, req.Permission, nativeID, sysPrompt, prompt)
	stdoutPipe, err := cmd.StdoutPipe()
	if err != nil {
		emit(aiStreamEvent{Type: "error", Error: err.Error()})
		emit(aiStreamEvent{Type: "done"})
		return
	}
	var stderrBuf bytes.Buffer
	cmd.Stderr = &stderrBuf

	if stdinPayload != "" {
		cmd.Stdin = strings.NewReader(stdinPayload)
	}

	if err := cmd.Start(); err != nil {
		emit(aiStreamEvent{Type: "error", Error: err.Error()})
		emit(aiStreamEvent{Type: "done"})
		return
	}

	var textOut strings.Builder
	var thinkOut strings.Builder
	tools := make([]aiToolRecord, 0)
	toolIdx := make(map[string]int)
	var streamErr string
	newNativeID := nativeID

	recordEvent := func(ev aiStreamEvent) {
		switch ev.Type {
		case "native_session":
			if ev.NativeSessionID != "" {
				newNativeID = ev.NativeSessionID
			}
		case "text_delta":
			textOut.WriteString(ev.Delta)
		case "thinking_delta":
			thinkOut.WriteString(ev.Delta)
		case "tool_start":
			if ev.Tool != nil {
				if _, ok := toolIdx[ev.Tool.ID]; !ok {
					toolIdx[ev.Tool.ID] = len(tools)
					tools = append(tools, *ev.Tool)
				}
			}
		case "tool_end":
			if ev.Tool != nil {
				if idx, ok := toolIdx[ev.Tool.ID]; ok {
					tools[idx].Status = ev.Tool.Status
					if ev.Tool.Summary != "" {
						tools[idx].Summary = ev.Tool.Summary
					}
				}
			}
		case "error":
			if ev.Error != "" {
				streamErr = ev.Error
			}
		}
		emit(ev)
	}

	scanner := bufio.NewScanner(stdoutPipe)
	scanner.Buffer(make([]byte, 64*1024), 2*1024*1024)
	for scanner.Scan() {
		line := scanner.Text()
		var events []aiStreamEvent
		switch runtimeID {
		case "antigravity":
			events = parseAntigravityLine(line, textOut.Len() > 0)
		case "claude":
			events = parseClaudeLine(line, textOut.Len() > 0)
		case "codex":
			events = parseCodexLine(line)
		}
		for _, ev := range events {
			recordEvent(ev)
		}
	}

	waitErr := cmd.Wait()
	if waitErr != nil && streamErr == "" && ctx.Err() == nil {
		msg := strings.TrimSpace(stderrBuf.String())
		if msg == "" {
			msg = waitErr.Error()
		}
		streamErr = msg
		emit(aiStreamEvent{Type: "error", Error: msg})
	}

	s.ai.mu.Lock()
	if cur, ok := s.ai.sessions[sessID]; ok {
		if newNativeID != "" {
			cur.NativeSessionID = newNativeID
		}
		cur.Messages = append(cur.Messages, aiMessage{
			ID:        asstMsgID,
			Role:      "assistant",
			Text:      textOut.String(),
			Thinking:  thinkOut.String(),
			Tools:     tools,
			Error:     streamErr,
			CreatedAt: time.Now().Format(time.RFC3339),
		})
	}
	s.ai.mu.Unlock()

	emit(aiStreamEvent{Type: "done", NativeSessionID: newNativeID})
}

func buildAICommand(
	ctx context.Context,
	runtimeID, execPath, workdir, permission, nativeID, sysPrompt, prompt string,
) (*exec.Cmd, string) {
	var cmd *exec.Cmd
	var stdinPayload string
	switch runtimeID {
	case "antigravity":
		body := prompt
		if nativeID == "" {
			body = sysPrompt + "\n\n---\nUser request:\n" + prompt
		}
		args := []string{"--output-format", "stream-json", "--mode", "auto", "--sandbox"}
		if permission == "read-only" {
			ro := `{"permissions":{"allow":["command(ls)","command(find)","command(rg)","command(cat)","command(head)"],"deny":["write_file(*)","edit_file(*)","replace_file_content(*)","command(rm)","command(mv)","command(cp)","command(git commit)","command(git push)"]}}`
			args = append(args, "--settings", ro)
		}
		if nativeID != "" {
			args = append(args, "--resume", nativeID)
		}
		args = append(args, "-p="+body)
		cmd = exec.CommandContext(ctx, execPath, args...)
	case "claude":
		permMode := "acceptEdits"
		if permission == "read-only" {
			permMode = "plan"
		}
		args := []string{
			"-p", "--output-format", "stream-json", "--verbose", "--include-partial-messages",
			"--permission-mode", permMode,
			"--append-system-prompt", sysPrompt,
		}
		if nativeID != "" {
			args = append(args, "--resume", nativeID)
		}
		mcpConfigPath := filepath.Join(workdir, ".mcp.json")
		if info, err := os.Stat(mcpConfigPath); err == nil && !info.IsDir() {
			args = append(args, "--mcp-config", mcpConfigPath)
		}
		cmd = exec.CommandContext(ctx, execPath, args...)
		cmd.Env = append(os.Environ(),
			"CLAUDE_CODE_ENTRYPOINT=everyones-game-workbench",
			"CLAUDE_CODE_DISABLE_ARTIFACT=1",
			"CLAUDE_CODE_DISABLE_BACKGROUND_TASKS=1",
			"CLAUDE_CODE_DISABLE_CRON=1",
		)
		stdinPayload = prompt
	case "codex":
		sandbox := "workspace-write"
		if permission == "read-only" {
			sandbox = "read-only"
		}
		var args []string
		body := prompt
		if nativeID != "" {
			args = []string{"exec", "resume", "--json", "--skip-git-repo-check", "-c", `sandbox_mode="` + sandbox + `"`, nativeID, "-"}
		} else {
			args = []string{"exec", "--json", "--skip-git-repo-check", "-C", workdir, "-s", sandbox, "-"}
			body = sysPrompt + "\n\n---\nUser request:\n" + prompt
		}
		cmd = exec.CommandContext(ctx, execPath, args...)
		stdinPayload = body
	}
	cmd.Dir = workdir
	return cmd, stdinPayload
}

func parseAntigravityLine(line string, hasStreamedText bool) []aiStreamEvent {
	trimmed := strings.TrimSpace(line)
	if trimmed == "" {
		return nil
	}
	var payload map[string]any
	if err := json.Unmarshal([]byte(trimmed), &payload); err != nil {
		return nil
	}
	var out []aiStreamEvent
	if cid, ok := payload["conversation_id"].(string); ok && cid != "" {
		out = append(out, aiStreamEvent{Type: "native_session", NativeSessionID: cid})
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
			out = append(out, aiStreamEvent{Type: "native_session", NativeSessionID: cid})
		}
		if td, ok := step["text_delta"].(string); ok && td != "" {
			out = append(out, aiStreamEvent{Type: "text_delta", Delta: td})
		}
		if th, ok := step["thinking_delta"].(string); ok && th != "" {
			out = append(out, aiStreamEvent{Type: "thinking_delta", Delta: th})
		} else if th, ok := step["thought_delta"].(string); ok && th != "" {
			out = append(out, aiStreamEvent{Type: "thinking_delta", Delta: th})
		}
		stepType, _ := step["step_type"].(string)
		state, _ := step["state"].(string)
		if stepType != "" && stepType != "user_input" && stepType != "agent_response" {
			toolName, _ := step["tool_name"].(string)
			if toolName == "" {
				toolName = stepType
			}
			stepID := fmt.Sprintf("step-%v", step["step_index"])
			if state == "DONE" || state == "ERROR" || state == "FAILED" || state == "CANCELLED" {
				st := "done"
				if state != "DONE" {
					st = "error"
				}
				out = append(out, aiStreamEvent{Type: "tool_end", Tool: &aiToolRecord{ID: stepID, Name: toolName, Status: st}})
			} else {
				out = append(out, aiStreamEvent{Type: "tool_start", Tool: &aiToolRecord{ID: stepID, Name: toolName, Status: "running"}})
			}
		}
	case "result":
		res, _ := payload["result"].(map[string]any)
		if res == nil {
			return out
		}
		if cid, ok := res["conversation_id"].(string); ok && cid != "" {
			out = append(out, aiStreamEvent{Type: "native_session", NativeSessionID: cid})
		}
		status, _ := res["status"].(string)
		status = strings.ToUpper(status)
		if status != "" && status != "SUCCESS" && status != "OK" {
			errMsg, _ := res["error"].(string)
			if errMsg == "" {
				errMsg = "Antigravity finished with status " + status
			}
			out = append(out, aiStreamEvent{Type: "error", Error: errMsg})
		} else if !hasStreamedText {
			if respText, ok := res["response"].(string); ok && respText != "" {
				out = append(out, aiStreamEvent{Type: "text_delta", Delta: respText})
			}
		}
	case "error":
		if errStr, ok := payload["error"].(string); ok && errStr != "" {
			out = append(out, aiStreamEvent{Type: "error", Error: errStr})
		}
	}
	return out
}

func parseClaudeLine(line string, hasStreamedText bool) []aiStreamEvent {
	trimmed := strings.TrimSpace(line)
	if trimmed == "" {
		return nil
	}
	var payload map[string]any
	if err := json.Unmarshal([]byte(trimmed), &payload); err != nil {
		return nil
	}
	var out []aiStreamEvent
	if sid, ok := payload["session_id"].(string); ok && sid != "" {
		out = append(out, aiStreamEvent{Type: "native_session", NativeSessionID: sid})
	}
	evType, _ := payload["type"].(string)
	switch evType {
	case "stream_event":
		ev, _ := payload["event"].(map[string]any)
		if ev == nil {
			return out
		}
		innerType, _ := ev["type"].(string)
		if innerType == "content_block_delta" {
			delta, _ := ev["delta"].(map[string]any)
			if delta != nil {
				dt, _ := delta["type"].(string)
				if dt == "text_delta" {
					if t, ok := delta["text"].(string); ok && t != "" {
						out = append(out, aiStreamEvent{Type: "text_delta", Delta: t})
					}
				} else if dt == "thinking_delta" {
					if t, ok := delta["thinking"].(string); ok && t != "" {
						out = append(out, aiStreamEvent{Type: "thinking_delta", Delta: t})
					}
				}
			}
		} else if innerType == "content_block_start" {
			blk, _ := ev["content_block"].(map[string]any)
			if blk != nil && blk["type"] == "tool_use" {
				id, _ := blk["id"].(string)
				name, _ := blk["name"].(string)
				if id != "" && name != "" {
					out = append(out, aiStreamEvent{Type: "tool_start", Tool: &aiToolRecord{ID: id, Name: name, Status: "running"}})
				}
			}
		}
	case "result":
		if !hasStreamedText {
			if r, ok := payload["result"].(string); ok && r != "" {
				out = append(out, aiStreamEvent{Type: "text_delta", Delta: r})
			}
		}
	}
	return out
}

func parseCodexLine(line string) []aiStreamEvent {
	trimmed := strings.TrimSpace(line)
	if trimmed == "" {
		return nil
	}
	var payload map[string]any
	if err := json.Unmarshal([]byte(trimmed), &payload); err != nil {
		return nil
	}
	var out []aiStreamEvent
	evType, _ := payload["type"].(string)
	switch evType {
	case "thread.started":
		if tid, ok := payload["thread_id"].(string); ok && tid != "" {
			out = append(out, aiStreamEvent{Type: "native_session", NativeSessionID: tid})
		}
	case "item.started", "item.updated", "item.completed":
		item, _ := payload["item"].(map[string]any)
		if item == nil {
			return out
		}
		itemType, _ := item["type"].(string)
		id, _ := item["id"].(string)
		switch itemType {
		case "agent_message":
			if evType == "item.completed" {
				if t, ok := item["text"].(string); ok && t != "" {
					out = append(out, aiStreamEvent{Type: "text_delta", Delta: t})
				}
			}
		case "reasoning":
			if evType == "item.completed" {
				if t, ok := item["text"].(string); ok && t != "" {
					out = append(out, aiStreamEvent{Type: "thinking_delta", Delta: t})
				}
			}
		case "command_execution":
			cmdStr, _ := item["command"].(string)
			if evType == "item.completed" {
				out = append(out, aiStreamEvent{Type: "tool_end", Tool: &aiToolRecord{ID: id, Name: "command_execution", Summary: cmdStr, Status: "done"}})
			} else {
				out = append(out, aiStreamEvent{Type: "tool_start", Tool: &aiToolRecord{ID: id, Name: "command_execution", Summary: cmdStr, Status: "running"}})
			}
		}
	}
	return out
}

func aiRandomHex(nBytes int) string {
	b := make([]byte, nBytes)
	if _, err := rand.Read(b); err != nil {
		return "000000"
	}
	return hex.EncodeToString(b)
}

var _ = io.Discard
