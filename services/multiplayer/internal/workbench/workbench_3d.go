package workbench

import (
	"bufio"
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"image/png"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"time"
)

var validModelAssetRe = regexp.MustCompile(`^[a-z0-9_]+\.glb$`)

func (s *Service) handleModelAsset(w http.ResponseWriter, r *http.Request) {
	name := r.PathValue("file")
	if !validModelAssetRe.MatchString(name) {
		if !s.requireWorkbenchLocal(w, r, false) {
			return
		}
		writeError(w, http.StatusBadRequest, "bad_asset_name", "invalid model filename")
		return
	}
	s.serveOverlayAsset(w, r, []string{"assets", "models", "entities", name}, "model/gltf-binary")
}

func (s *Service) handleConceptAsset(w http.ResponseWriter, r *http.Request) {
	name := r.PathValue("file")
	if !validBlockAssetRe.MatchString(name) {
		if !s.requireWorkbenchLocal(w, r, false) {
			return
		}
		writeError(w, http.StatusBadRequest, "bad_asset_name", "invalid concept filename")
		return
	}
	s.serveOverlayAsset(w, r, []string{"assets", "concepts", "entities", name}, "image/png")
}

func (s *Service) runEntity3DPipeline(w http.ResponseWriter, r *http.Request, timeout time.Duration, args ...string) {
	s.runEntity3DPipelineWithExtra(w, r, timeout, nil, args...)
}

func (s *Service) runEntity3DPipelineWithExtra(w http.ResponseWriter, r *http.Request, timeout time.Duration, extra map[string]any, args ...string) {
	scriptPath := filepath.Join(s.root, "tools", "assets", "entity_3d_pipeline.py")
	if info, err := os.Stat(scriptPath); err != nil || info.IsDir() {
		writeError(w, http.StatusServiceUnavailable, "pipeline_unavailable", "tools/assets/entity_3d_pipeline.py not found")
		return
	}
	_ = http.NewResponseController(w).SetWriteDeadline(time.Now().Add(timeout + 5*time.Second))
	ctx, cancel := context.WithTimeout(r.Context(), timeout)
	defer cancel()

	cmdArgs := append([]string{scriptPath}, args...)
	cmd := exec.CommandContext(ctx, "python3", cmdArgs...)
	cmd.Dir = s.root
	var stdoutBuf, stderrBuf bytes.Buffer
	cmd.Stdout = &stdoutBuf
	cmd.Stderr = &stderrBuf
	err := cmd.Run()
	out := stdoutBuf.Bytes()
	var parsed map[string]any
	if json.Unmarshal(out, &parsed) == nil {
		for k, v := range extra {
			if _, exists := parsed[k]; !exists {
				parsed[k] = v
			}
		}
		if err != nil {
			code, _ := parsed["code"].(string)
			status := http.StatusBadGateway
			if code == "provider_not_configured" {
				status = http.StatusPreconditionFailed
			}
			writeJSON(w, status, parsed)
			return
		}
		writeJSON(w, http.StatusOK, parsed)
		return
	}
	if err != nil {
		errMsg := strings.TrimSpace(stderrBuf.String())
		if errMsg == "" {
			errMsg = strings.TrimSpace(string(out))
		}
		writeError(w, http.StatusBadGateway, "entity_3d_pipeline_failed", errMsg)
		return
	}
	payload := map[string]any{"ok": true, "output": strings.TrimSpace(string(out))}
	for k, v := range extra {
		payload[k] = v
	}
	writeJSON(w, http.StatusOK, payload)
}

func writeSSEEvent(w http.ResponseWriter, flusher http.Flusher, event string, payload any) {
	raw, err := json.Marshal(payload)
	if err != nil {
		return
	}
	_, _ = fmt.Fprintf(w, "event: %s\ndata: %s\n\n", event, string(raw))
	if flusher != nil {
		flusher.Flush()
	}
}

func (s *Service) runEntity3DPipelineStream(
	w http.ResponseWriter,
	r *http.Request,
	timeout time.Duration,
	preEvents []map[string]any,
	extra map[string]any,
	args ...string,
) {
	scriptPath := filepath.Join(s.root, "tools", "assets", "entity_3d_pipeline.py")
	if info, err := os.Stat(scriptPath); err != nil || info.IsDir() {
		writeError(w, http.StatusServiceUnavailable, "pipeline_unavailable", "tools/assets/entity_3d_pipeline.py not found")
		return
	}
	_ = http.NewResponseController(w).SetWriteDeadline(time.Now().Add(timeout + 10*time.Second))
	ctx, cancel := context.WithTimeout(r.Context(), timeout)
	defer cancel()

	w.Header().Set("Content-Type", "text/event-stream; charset=utf-8")
	w.Header().Set("Cache-Control", "no-cache")
	w.Header().Set("X-Accel-Buffering", "no")
	w.WriteHeader(http.StatusOK)
	flusher, _ := w.(http.Flusher)

	var writeMu sync.Mutex
	sendEvent := func(ev string, payload any) {
		writeMu.Lock()
		defer writeMu.Unlock()
		writeSSEEvent(w, flusher, ev, payload)
	}

	for _, pe := range preEvents {
		sendEvent("progress", pe)
	}

	cmdArgs := append([]string{"-u", scriptPath}, args...)
	cmd := exec.CommandContext(ctx, "python3", cmdArgs...)
	cmd.Dir = s.root
	stdoutPipe, err := cmd.StdoutPipe()
	if err != nil {
		sendEvent("error", map[string]any{"ok": false, "error": err.Error()})
		return
	}
	stderrPipe, err := cmd.StderrPipe()
	if err != nil {
		sendEvent("error", map[string]any{"ok": false, "error": err.Error()})
		return
	}
	if err := cmd.Start(); err != nil {
		sendEvent("error", map[string]any{"ok": false, "error": err.Error()})
		return
	}

	var stderrPlain bytes.Buffer
	var wg sync.WaitGroup
	wg.Add(1)
	go func() {
		defer wg.Done()
		sc := bufio.NewScanner(stderrPipe)
		sc.Buffer(make([]byte, 0, 16*1024), 256*1024)
		for sc.Scan() {
			line := sc.Text()
			if strings.HasPrefix(line, "EG3D_PROGRESS:") {
				rawJSON := strings.TrimSpace(strings.TrimPrefix(line, "EG3D_PROGRESS:"))
				var prog map[string]any
				if json.Unmarshal([]byte(rawJSON), &prog) == nil {
					sendEvent("progress", prog)
					continue
				}
			}
			stderrPlain.WriteString(line)
			stderrPlain.WriteByte('\n')
		}
	}()

	out, _ := io.ReadAll(stdoutPipe)
	wg.Wait()
	runErr := cmd.Wait()

	var parsed map[string]any
	if json.Unmarshal(out, &parsed) == nil {
		for k, v := range extra {
			if _, exists := parsed[k]; !exists {
				parsed[k] = v
			}
		}
		if runErr != nil {
			sendEvent("error", parsed)
			return
		}
		sendEvent("progress", map[string]any{"stage": "done", "percent": 100, "message": "3D 模型生成完成"})
		sendEvent("result", parsed)
		return
	}
	if runErr != nil {
		msg := strings.TrimSpace(stderrPlain.String())
		if msg == "" {
			msg = strings.TrimSpace(string(out))
		}
		if msg == "" {
			msg = runErr.Error()
		}
		sendEvent("error", map[string]any{"ok": false, "error": msg})
		return
	}
	payload := map[string]any{"ok": true, "output": strings.TrimSpace(string(out))}
	for k, v := range extra {
		payload[k] = v
	}
	sendEvent("progress", map[string]any{"stage": "done", "percent": 100, "message": "3D 模型生成完成"})
	sendEvent("result", payload)
}

func (s *Service) resolveEntityModelSlug(entityKey, projPath string) (string, bool) {
	entities := readOptionalJSONArray(filepath.Join(s.root, "data", "entities.json"))
	if strings.TrimSpace(projPath) != "" {
		entities = mergeProjectRecordsOverlay(entities, projPath, "entities")
	}
	targetShort := shortResourceKey(entityKey)
	for _, rawEnt := range entities {
		ent, ok := rawEnt.(map[string]any)
		if !ok {
			continue
		}
		k, _ := ent["key"].(string)
		if k != entityKey && shortResourceKey(k) != targetShort {
			continue
		}
		for _, field := range []string{"model", "sprite", "key"} {
			if v, _ := ent[field].(string); strings.TrimSpace(v) != "" && validSlugRe.MatchString(shortResourceKey(v)) {
				return shortResourceKey(v), true
			}
		}
		return targetShort, true
	}
	return "", false
}

func (s *Service) handleEntity3DStatus(w http.ResponseWriter, r *http.Request) {
	targetRoot, isRepo, ok := s.resolveRequestTargetRoot(w, r, "", false)
	if !ok {
		return
	}
	args := []string{"status", "--root", s.root}
	if !isRepo {
		args = append(args, "--project", targetRoot)
	}
	s.runEntity3DPipeline(w, r, 15*time.Second, args...)
}

func (s *Service) handleEntityConceptEnqueue(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	var req struct {
		ProjectID string `json:"project_id"`
		Prompt    string `json:"prompt"`
		ViewMode  string `json:"view_mode"`
	}
	if r.Body != nil {
		_ = json.NewDecoder(io.LimitReader(r.Body, 64*1024)).Decode(&req)
	}
	targetRoot, isRepo, ok := s.resolveRequestTargetRoot(w, r, req.ProjectID, true)
	if !ok {
		return
	}
	projPath := ""
	if !isRepo {
		projPath = targetRoot
	}
	key := r.PathValue("key")
	slug, ok := s.resolveEntityModelSlug(key, projPath)
	if !ok {
		writeError(w, http.StatusNotFound, "entity_not_found", "unknown entity: "+key)
		return
	}
	args := []string{"enqueue", "--root", s.root}
	if !isRepo {
		args = append(args, "--project", targetRoot)
	}
	args = append(args, "--asset-ids", "concept_"+slug)
	if strings.TrimSpace(req.Prompt) != "" {
		args = append(args, "--prompt", strings.TrimSpace(req.Prompt))
	}
	if strings.TrimSpace(req.ViewMode) != "" {
		args = append(args, "--view-mode", strings.TrimSpace(req.ViewMode))
	}
	s.runCreateArtBridge(w, r, args...)
}

func (s *Service) handleEntityConceptGenerate(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	var req struct {
		ProjectID string `json:"project_id"`
		Prompt    string `json:"prompt"`
		Model     string `json:"model"`
		ViewMode  string `json:"view_mode"`
	}
	if r.Body != nil {
		_ = json.NewDecoder(io.LimitReader(r.Body, 64*1024)).Decode(&req)
	}
	targetRoot, isRepo, ok := s.resolveRequestTargetRoot(w, r, req.ProjectID, true)
	if !ok {
		return
	}
	projPath := ""
	if !isRepo {
		projPath = targetRoot
	}
	key := r.PathValue("key")
	slug, ok := s.resolveEntityModelSlug(key, projPath)
	if !ok {
		writeError(w, http.StatusNotFound, "entity_not_found", "unknown entity: "+key)
		return
	}
	args := []string{"generate", "--root", s.root}
	if !isRepo {
		args = append(args, "--project", targetRoot)
	}
	args = append(args, "--asset-id", "concept_"+slug)
	if strings.TrimSpace(req.Prompt) != "" {
		args = append(args, "--prompt", strings.TrimSpace(req.Prompt))
	}
	if strings.TrimSpace(req.Model) != "" {
		args = append(args, "--model", strings.TrimSpace(req.Model))
	}
	if strings.TrimSpace(req.ViewMode) != "" {
		args = append(args, "--view-mode", strings.TrimSpace(req.ViewMode))
	}
	s.runCreateArtBridgeWithTimeout(w, r, 160*time.Second, args...)
}

func (s *Service) handleEntityConceptSync(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	var req struct {
		ProjectID       string `json:"project_id"`
		AllowUnapproved bool   `json:"allow_unapproved"`
	}
	if r.Body != nil {
		_ = json.NewDecoder(io.LimitReader(r.Body, 16*1024)).Decode(&req)
	}
	targetRoot, isRepo, ok := s.resolveRequestTargetRoot(w, r, req.ProjectID, true)
	if !ok {
		return
	}
	args := []string{"sync", "--root", s.root}
	if !isRepo {
		args = append(args, "--project", targetRoot)
	}
	if req.AllowUnapproved {
		args = append(args, "--allow-unapproved")
	}
	s.runCreateArtBridge(w, r, args...)
}

func (s *Service) handleEntityConceptUpload(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	const maxConceptBytes = 8 * 1024 * 1024
	r.Body = http.MaxBytesReader(w, r.Body, maxConceptBytes)
	body, err := io.ReadAll(r.Body)
	if err != nil {
		writeError(w, http.StatusRequestEntityTooLarge, "payload_too_large", "concept image exceeds 8 MiB")
		return
	}
	var rawPNG []byte
	var bodyProjectID string
	ct := strings.ToLower(strings.TrimSpace(r.Header.Get("Content-Type")))
	if strings.HasPrefix(ct, "image/png") {
		rawPNG = body
	} else {
		var payload struct {
			ProjectID string `json:"project_id"`
			PNGBase64 string `json:"png_base64"`
		}
		if err := json.Unmarshal(body, &payload); err != nil || strings.TrimSpace(payload.PNGBase64) == "" {
			writeError(w, http.StatusBadRequest, "invalid_concept_payload", "expected image/png body or JSON {png_base64}")
			return
		}
		bodyProjectID = payload.ProjectID
		b64 := strings.TrimSpace(payload.PNGBase64)
		if idx := strings.Index(b64, ","); idx != -1 && strings.HasPrefix(b64[:idx], "data:image/") {
			b64 = b64[idx+1:]
		}
		rawPNG, err = base64.StdEncoding.DecodeString(b64)
		if err != nil {
			writeError(w, http.StatusBadRequest, "invalid_base64", err.Error())
			return
		}
	}
	targetRoot, isRepo, ok := s.resolveRequestTargetRoot(w, r, bodyProjectID, true)
	if !ok {
		return
	}
	projPath := ""
	if !isRepo {
		projPath = targetRoot
	}
	key := r.PathValue("key")
	slug, ok := s.resolveEntityModelSlug(key, projPath)
	if !ok {
		writeError(w, http.StatusNotFound, "entity_not_found", "unknown entity: "+key)
		return
	}
	cfg, err := png.DecodeConfig(bytes.NewReader(rawPNG))
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_png", "invalid PNG image: "+err.Error())
		return
	}
	relPath := "assets/concepts/entities/" + slug + ".png"
	absPath := filepath.Join(targetRoot, relPath)
	if err := writeAtomicBytes(absPath, rawPNG); err != nil {
		writeError(w, http.StatusInternalServerError, "write_concept_failed", err.Error())
		return
	}
	if err := s.upsertManifestSectionEntryAt(targetRoot, "concepts", slug, map[string]any{
		"name":   slug,
		"path":   relPath,
		"size":   []int{cfg.Width, cfg.Height},
		"source": "manual",
	}); err != nil {
		writeError(w, http.StatusInternalServerError, "update_manifest_failed", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "slug": slug, "path": relPath, "size": []int{cfg.Width, cfg.Height}})
}

func (s *Service) handleEntityModelGenerate(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	key := r.PathValue("key")
	if !validSlugRe.MatchString(key) {
		writeError(w, http.StatusBadRequest, "invalid_entity_key", "entity key must match ^[a-z0-9_]+$")
		return
	}
	var req struct {
		ProjectID             string `json:"project_id"`
		Provider              string `json:"provider"`
		Style                 string `json:"style"`
		StyleChipset          string `json:"style_chipset"`
		Prompt                string `json:"prompt"`
		UsePaletteFromConcept bool   `json:"use_palette_from_concept"`
		RecompileExisting     bool   `json:"recompile_existing"`
		TargetTris            int    `json:"target_tris"`
		Activate              bool   `json:"activate"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 128*1024)).Decode(&req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	targetRoot, isRepo, ok := s.resolveRequestTargetRoot(w, r, req.ProjectID, true)
	if !ok {
		return
	}
	styleChipset := strings.TrimSpace(req.StyleChipset)
	if styleChipset != "" && !validChipsetRe.MatchString(styleChipset) {
		writeError(w, http.StatusBadRequest, "invalid_style_chipset", "style_chipset must match ^[a-z0-9-]+$")
		return
	}
	var extraResp map[string]any
	var preEvents []map[string]any
	pid := strings.TrimSpace(req.ProjectID)
	if !isRepo && !req.RecompileExisting && s.projectSnapshotter != nil && pid != "" && pid != "__repo__" {
		if snapID, err := s.projectSnapshotter(pid, "pre-3d-"+key); err == nil && snapID != "" {
			extraResp = map[string]any{"snapshot_id": snapID}
			preEvents = append(preEvents, map[string]any{
				"stage":       "snapshot",
				"percent":     10,
				"message":     "已自动保存覆盖前项目快照（" + snapID + "）",
				"snapshot_id": snapID,
			})
		} else if err != nil && s.logger != nil {
			s.logger.Warn("auto-snapshot before 3d model generate failed", "project_id", pid, "entity", key, "err", err)
		}
	} else {
		preEvents = append(preEvents, map[string]any{
			"stage":   "snapshot",
			"percent": 8,
			"message": "正在初始化 3D 构建任务...",
		})
	}
	wantStream := r.URL.Query().Get("stream") == "1" || strings.Contains(strings.ToLower(r.Header.Get("Accept")), "text/event-stream")

	provider := strings.TrimSpace(req.Provider)
	if provider == "" || provider == "local_voxel_blender" {
		args := []string{"generate-voxel", "--root", s.root}
		if !isRepo {
			args = append(args, "--project", targetRoot)
		}
		args = append(args, "--entity-key", key)
		if strings.TrimSpace(req.Style) != "" {
			args = append(args, "--style", strings.TrimSpace(req.Style))
		}
		if styleChipset != "" {
			args = append(args, "--style-chipset", styleChipset)
		}
		if strings.TrimSpace(req.Prompt) != "" {
			args = append(args, "--prompt", strings.TrimSpace(req.Prompt))
		}
		if req.RecompileExisting {
			args = append(args, "--recompile-existing")
		}
		if req.UsePaletteFromConcept {
			args = append(args, "--use-palette-from-concept")
		}
		if req.Activate {
			args = append(args, "--activate")
		}
		if wantStream {
			s.runEntity3DPipelineStream(w, r, 90*time.Second, preEvents, extraResp, args...)
			return
		}
		s.runEntity3DPipelineWithExtra(w, r, 90*time.Second, extraResp, args...)
		return
	}

	args := []string{"generate-provider", "--root", s.root}
	if !isRepo {
		args = append(args, "--project", targetRoot)
	}
	args = append(args, "--provider", provider, "--entity-key", key)
	if strings.TrimSpace(req.Prompt) != "" {
		args = append(args, "--prompt", strings.TrimSpace(req.Prompt))
	}
	if req.TargetTris > 0 {
		args = append(args, "--target-tris", strconv.Itoa(req.TargetTris))
	}
	if req.Activate {
		args = append(args, "--activate")
	}
	if wantStream {
		s.runEntity3DPipelineStream(w, r, 120*time.Second, preEvents, extraResp, args...)
		return
	}
	s.runEntity3DPipelineWithExtra(w, r, 120*time.Second, extraResp, args...)
}

func (s *Service) handleEntityModelUpload(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	const maxModelBytes = 16 * 1024 * 1024
	r.Body = http.MaxBytesReader(w, r.Body, maxModelBytes)
	body, err := io.ReadAll(r.Body)
	if err != nil {
		writeError(w, http.StatusRequestEntityTooLarge, "payload_too_large", "model exceeds 16 MiB")
		return
	}
	var rawGLB []byte
	var bodyProjectID string
	normalize := false
	targetTris := 3000
	yawDeg := 0.0
	activate := false
	ct := strings.ToLower(strings.TrimSpace(r.Header.Get("Content-Type")))
	if strings.HasPrefix(ct, "model/gltf-binary") || strings.HasPrefix(ct, "application/octet-stream") {
		rawGLB = body
	} else {
		var payload struct {
			ProjectID  string  `json:"project_id"`
			GLBBase64  string  `json:"glb_base64"`
			Normalize  bool    `json:"normalize"`
			TargetTris int     `json:"target_tris"`
			YawDeg     float64 `json:"yaw_deg"`
			Activate   bool    `json:"activate"`
		}
		if err := json.Unmarshal(body, &payload); err != nil || strings.TrimSpace(payload.GLBBase64) == "" {
			writeError(w, http.StatusBadRequest, "invalid_model_payload", "expected model/gltf-binary or JSON {glb_base64}")
			return
		}
		bodyProjectID = payload.ProjectID
		b64 := strings.TrimSpace(payload.GLBBase64)
		if idx := strings.Index(b64, ","); idx != -1 && strings.HasPrefix(b64[:idx], "data:") {
			b64 = b64[idx+1:]
		}
		rawGLB, err = base64.StdEncoding.DecodeString(b64)
		if err != nil {
			writeError(w, http.StatusBadRequest, "invalid_base64", err.Error())
			return
		}
		normalize = payload.Normalize
		if payload.TargetTris > 0 {
			targetTris = payload.TargetTris
		}
		yawDeg = payload.YawDeg
		activate = payload.Activate
	}
	targetRoot, isRepo, ok := s.resolveRequestTargetRoot(w, r, bodyProjectID, true)
	if !ok {
		return
	}
	projPath := ""
	if !isRepo {
		projPath = targetRoot
	}
	key := r.PathValue("key")
	slug, ok := s.resolveEntityModelSlug(key, projPath)
	if !ok {
		writeError(w, http.StatusNotFound, "entity_not_found", "unknown entity: "+key)
		return
	}
	if len(rawGLB) < 12 || string(rawGLB[:4]) != "glTF" {
		writeError(w, http.StatusBadRequest, "invalid_glb", "payload is not a valid binary glTF (.glb)")
		return
	}

	if normalize {
		tmpFile, err := os.CreateTemp("", "eg_upload_*.glb")
		if err != nil {
			writeError(w, http.StatusInternalServerError, "temp_failed", err.Error())
			return
		}
		tmpName := tmpFile.Name()
		_, _ = tmpFile.Write(rawGLB)
		_ = tmpFile.Close()
		defer os.Remove(tmpName)

		args := []string{"normalize", "--root", s.root}
		if !isRepo {
			args = append(args, "--project", targetRoot)
		}
		args = append(args,
			"--entity-key", key,
			"--input", tmpName, "--model-slug", slug,
			"--target-tris", strconv.Itoa(targetTris),
			"--yaw-deg", strconv.FormatFloat(yawDeg, 'f', 2, 64),
		)
		if activate {
			args = append(args, "--activate")
		}
		s.runEntity3DPipeline(w, r, 90*time.Second, args...)
		return
	}

	relPath := "assets/models/entities/" + slug + ".glb"
	absPath := filepath.Join(targetRoot, relPath)
	if err := writeAtomicBytes(absPath, rawGLB); err != nil {
		writeError(w, http.StatusInternalServerError, "write_model_failed", err.Error())
		return
	}
	if err := s.upsertManifestSectionEntryAt(targetRoot, "models", slug, map[string]any{
		"name":   slug,
		"path":   relPath,
		"format": "glb",
		"style":  "model_3d",
		"source": "manual_upload",
	}); err != nil {
		writeError(w, http.StatusInternalServerError, "update_manifest_failed", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "model_slug": slug, "model_path": relPath, "file_size_bytes": len(rawGLB)})
}

func (s *Service) handleEntityModelNormalize(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	var req struct {
		ProjectID    string  `json:"project_id"`
		TargetHeight float64 `json:"target_height"`
		TargetTris   int     `json:"target_tris"`
		YawDeg       float64 `json:"yaw_deg"`
	}
	if r.Body != nil {
		_ = json.NewDecoder(io.LimitReader(r.Body, 32*1024)).Decode(&req)
	}
	targetRoot, isRepo, ok := s.resolveRequestTargetRoot(w, r, req.ProjectID, true)
	if !ok {
		return
	}
	projPath := ""
	if !isRepo {
		projPath = targetRoot
	}
	key := r.PathValue("key")
	slug, ok := s.resolveEntityModelSlug(key, projPath)
	if !ok {
		writeError(w, http.StatusNotFound, "entity_not_found", "unknown entity: "+key)
		return
	}
	modelAbs := filepath.Join(targetRoot, "assets", "models", "entities", slug+".glb")
	if _, err := os.Stat(modelAbs); err != nil {
		if !isRepo {
			fallbackAbs := filepath.Join(s.root, "assets", "models", "entities", slug+".glb")
			if _, fbErr := os.Stat(fallbackAbs); fbErr == nil {
				modelAbs = fallbackAbs
			} else {
				writeError(w, http.StatusNotFound, "model_not_found", "model file not found: "+slug+".glb")
				return
			}
		} else {
			writeError(w, http.StatusNotFound, "model_not_found", "model file not found: "+slug+".glb")
			return
		}
	}
	args := []string{"normalize", "--root", s.root}
	if !isRepo {
		args = append(args, "--project", targetRoot)
	}
	args = append(args, "--entity-key", key, "--input", modelAbs, "--model-slug", slug)
	if req.TargetHeight > 0 {
		args = append(args, "--target-height", strconv.FormatFloat(req.TargetHeight, 'f', 3, 64))
	}
	if req.TargetTris > 0 {
		args = append(args, "--target-tris", strconv.Itoa(req.TargetTris))
	}
	if req.YawDeg != 0 {
		args = append(args, "--yaw-deg", strconv.FormatFloat(req.YawDeg, 'f', 2, 64))
	}
	s.runEntity3DPipeline(w, r, 90*time.Second, args...)
}

func (s *Service) handleEntityVisualPut(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	key := r.PathValue("key")
	var req struct {
		ProjectID  string  `json:"project_id"`
		VisualType string  `json:"visual_type"`
		Model      *string `json:"model"`
		ArtPrompt  *string `json:"art_prompt"`
	}
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	targetRoot, isRepo, ok := s.resolveRequestTargetRoot(w, r, req.ProjectID, true)
	if !ok {
		return
	}
	vt := strings.TrimSpace(req.VisualType)
	if vt != "sprite_2d" && vt != "voxel_model" && vt != "model_3d" {
		writeError(w, http.StatusBadRequest, "invalid_visual_type", "visual_type must be sprite_2d, voxel_model, or model_3d")
		return
	}
	if req.Model != nil && strings.TrimSpace(*req.Model) != "" && !validSlugRe.MatchString(strings.TrimSpace(*req.Model)) {
		writeError(w, http.StatusBadRequest, "invalid_model_slug", "model must match ^[a-z0-9_]+$")
		return
	}

	if !isRepo {
		baseList := readOptionalJSONArray(filepath.Join(s.root, "data", "entities.json"))
		merged := mergeProjectRecordsOverlay(baseList, targetRoot, "entities")
		shortKey := shortResourceKey(key)
		var foundMap map[string]any
		for _, rawRec := range merged {
			m, ok := rawRec.(map[string]any)
			if ok && (anyString(m["key"]) == key || shortResourceKey(anyString(m["key"])) == shortKey) {
				foundMap = m
				break
			}
		}
		if foundMap == nil {
			writeError(w, http.StatusNotFound, "entity_not_found", "unknown entity: "+key)
			return
		}
		foundMap["visual_type"] = vt
		if req.Model != nil && strings.TrimSpace(*req.Model) != "" {
			foundMap["model"] = strings.TrimSpace(*req.Model)
		}
		if req.ArtPrompt != nil {
			if strings.TrimSpace(*req.ArtPrompt) == "" {
				delete(foundMap, "art_prompt")
			} else {
				foundMap["art_prompt"] = strings.TrimSpace(*req.ArtPrompt)
			}
		}
		if err := writeAtomicJSON(filepath.Join(targetRoot, "entities", shortKey+".json"), foundMap); err != nil {
			writeError(w, http.StatusInternalServerError, "write_entities_failed", err.Error())
			return
		}
		writeJSON(w, http.StatusOK, map[string]any{"ok": true, "key": key, "visual_type": vt})
		return
	}

	entPath := filepath.Join(s.root, "data", "entities.json")
	raw, err := os.ReadFile(entPath)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "read_entities_failed", err.Error())
		return
	}
	var entities []map[string]any
	if err := json.Unmarshal(raw, &entities); err != nil {
		writeError(w, http.StatusInternalServerError, "parse_entities_failed", err.Error())
		return
	}
	found := false
	for i := range entities {
		if k, _ := entities[i]["key"].(string); k == key {
			entities[i]["visual_type"] = vt
			if req.Model != nil && strings.TrimSpace(*req.Model) != "" {
				entities[i]["model"] = strings.TrimSpace(*req.Model)
			}
			if req.ArtPrompt != nil {
				if strings.TrimSpace(*req.ArtPrompt) == "" {
					delete(entities[i], "art_prompt")
				} else {
					entities[i]["art_prompt"] = strings.TrimSpace(*req.ArtPrompt)
				}
			}
			found = true
			break
		}
	}
	if !found {
		writeError(w, http.StatusNotFound, "entity_not_found", "unknown entity: "+key)
		return
	}
	if err := writeAtomicJSON(entPath, entities); err != nil {
		writeError(w, http.StatusInternalServerError, "write_entities_failed", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "key": key, "visual_type": vt})
}

func (s *Service) upsertManifestSectionEntry(section, name string, entry map[string]any) error {
	return s.upsertManifestSectionEntryAt(s.root, section, name, entry)
}

func (s *Service) runEntityAnimPipeline(w http.ResponseWriter, r *http.Request, timeout time.Duration, args ...string) {
	scriptPath := filepath.Join(s.root, "tools", "assets", "entity_anim_pipeline.py")
	if info, err := os.Stat(scriptPath); err != nil || info.IsDir() {
		writeError(w, http.StatusServiceUnavailable, "anim_pipeline_unavailable", "tools/assets/entity_anim_pipeline.py not found")
		return
	}
	_ = http.NewResponseController(w).SetWriteDeadline(time.Now().Add(timeout + 5*time.Second))
	ctx, cancel := context.WithTimeout(r.Context(), timeout)
	defer cancel()

	cmdArgs := append([]string{scriptPath}, args...)
	cmd := exec.CommandContext(ctx, "python3", cmdArgs...)
	cmd.Dir = s.root
	out, err := cmd.CombinedOutput()
	var parsed map[string]any
	if json.Unmarshal(out, &parsed) == nil {
		if err != nil {
			writeJSON(w, http.StatusBadRequest, parsed)
			return
		}
		writeJSON(w, http.StatusOK, parsed)
		return
	}
	if err != nil {
		writeError(w, http.StatusBadGateway, "entity_anim_pipeline_failed", strings.TrimSpace(string(out)))
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "output": strings.TrimSpace(string(out))})
}

func (s *Service) handleEntityAnimationsList(w http.ResponseWriter, r *http.Request) {
	targetRoot, isRepo, ok := s.resolveRequestTargetRoot(w, r, "", false)
	if !ok {
		return
	}
	key := strings.TrimSpace(r.PathValue("key"))
	if !validSlugRe.MatchString(shortResourceKey(key)) {
		writeError(w, http.StatusBadRequest, "invalid_entity_key", "entity key must match ^[a-z0-9_]+$")
		return
	}
	args := []string{"list", "--root", s.root}
	if !isRepo {
		args = append(args, "--project", targetRoot)
	}
	args = append(args, "--entity-key", key)
	s.runEntityAnimPipeline(w, r, 15*time.Second, args...)
}

func (s *Service) handleEntityAnimationUpsert(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	key := strings.TrimSpace(r.PathValue("key"))
	clipID := strings.TrimSpace(r.PathValue("clip_id"))
	if !validSlugRe.MatchString(shortResourceKey(key)) {
		writeError(w, http.StatusBadRequest, "invalid_entity_key", "entity key must match ^[a-z0-9_]+$")
		return
	}
	if !validSlugRe.MatchString(clipID) {
		writeError(w, http.StatusBadRequest, "invalid_clip_id", "clip_id must match ^[a-z0-9_]+$")
		return
	}
	var req struct {
		ProjectID string         `json:"project_id"`
		Clip      map[string]any `json:"clip"`
		NoBake    bool           `json:"no_bake"`
	}
	body, err := io.ReadAll(io.LimitReader(r.Body, 256*1024))
	if err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	if err := json.Unmarshal(body, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	targetRoot, isRepo, ok := s.resolveRequestTargetRoot(w, r, req.ProjectID, true)
	if !ok {
		return
	}
	clipObj := req.Clip
	if clipObj == nil {
		var flat map[string]any
		if json.Unmarshal(body, &flat) == nil {
			delete(flat, "project_id")
			delete(flat, "no_bake")
			clipObj = flat
		}
	}
	if len(clipObj) == 0 {
		writeError(w, http.StatusBadRequest, "missing_clip", "clip object is required")
		return
	}
	rawClip, err := json.Marshal(clipObj)
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_clip", err.Error())
		return
	}
	args := []string{"upsert", "--root", s.root}
	if !isRepo {
		args = append(args, "--project", targetRoot)
	}
	args = append(args, "--entity-key", key, "--clip-id", clipID, "--clip-json", string(rawClip))
	if req.NoBake {
		args = append(args, "--no-bake")
	}
	s.runEntityAnimPipeline(w, r, 30*time.Second, args...)
}

func (s *Service) handleEntityAnimationDelete(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	key := strings.TrimSpace(r.PathValue("key"))
	clipID := strings.TrimSpace(r.PathValue("clip_id"))
	if !validSlugRe.MatchString(shortResourceKey(key)) {
		writeError(w, http.StatusBadRequest, "invalid_entity_key", "entity key must match ^[a-z0-9_]+$")
		return
	}
	if !validSlugRe.MatchString(clipID) {
		writeError(w, http.StatusBadRequest, "invalid_clip_id", "clip_id must match ^[a-z0-9_]+$")
		return
	}
	var req struct {
		ProjectID string `json:"project_id"`
		NoBake    bool   `json:"no_bake"`
	}
	if r.Body != nil {
		body, _ := io.ReadAll(io.LimitReader(r.Body, 16*1024))
		if len(bytes.TrimSpace(body)) > 0 {
			_ = json.Unmarshal(body, &req)
		}
	}
	targetRoot, isRepo, ok := s.resolveRequestTargetRoot(w, r, req.ProjectID, true)
	if !ok {
		return
	}
	args := []string{"delete", "--root", s.root}
	if !isRepo {
		args = append(args, "--project", targetRoot)
	}
	args = append(args, "--entity-key", key, "--clip-id", clipID)
	if req.NoBake {
		args = append(args, "--no-bake")
	}
	s.runEntityAnimPipeline(w, r, 30*time.Second, args...)
}

func (s *Service) upsertManifestSectionEntryAt(targetRoot, section, name string, entry map[string]any) error {
	manifestPath := filepath.Join(targetRoot, "assets", "manifest.json")
	manifest := map[string]any{
		"textures": []any{},
		"sprites":  []any{},
	}
	if raw, err := os.ReadFile(manifestPath); err == nil {
		if err := json.Unmarshal(raw, &manifest); err != nil {
			return err
		}
	} else if !os.IsNotExist(err) {
		return err
	}

	var entries []map[string]any
	if existing, ok := manifest[section]; ok {
		if rawSec, err := json.Marshal(existing); err == nil {
			_ = json.Unmarshal(rawSec, &entries)
		}
	}
	updated := false
	for i := range entries {
		if n, _ := entries[i]["name"].(string); n == name {
			entries[i] = entry
			updated = true
			break
		}
	}
	if !updated {
		entries = append(entries, entry)
	}
	manifest[section] = entries
	return writeAtomicJSON(manifestPath, manifest)
}
