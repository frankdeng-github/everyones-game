package workspacecards

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"log/slog"
	"net/http"
	"os"
	"path/filepath"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"
)

const maxContextBytes = 64 << 10 // 64 KiB

// Service implements HTTP handlers for workspace cards, media, delivery, and context.
type Service struct {
	mu       sync.Mutex
	provider ProjectProvider
	logger   *slog.Logger
}

// NewService constructs a workspacecards Service.
func NewService(provider ProjectProvider, logger *slog.Logger) *Service {
	if logger == nil {
		logger = slog.Default()
	}
	return &Service{provider: provider, logger: logger}
}

// RegisterRoutes registers all workspacecards routes on mux.
func (s *Service) RegisterRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /api/v1/projects/{id}/workspace/cards", s.handleListCards)
	mux.HandleFunc("POST /api/v1/projects/{id}/workspace/cards", s.handleCreateCard)
	mux.HandleFunc("PATCH /api/v1/projects/{id}/workspace/cards/{step_id}", s.handlePatchStep)
	mux.HandleFunc("GET /api/v1/projects/{id}/workspace/cards/{step_path}/{card_id}", s.handleGetCard)
	mux.HandleFunc("PUT /api/v1/projects/{id}/workspace/cards/{step_path}/{card_id}", s.handlePutCard)
	mux.HandleFunc("POST /api/v1/projects/{id}/workspace/cards/{step_path}/media", s.handleUploadMedia)
	mux.HandleFunc("GET /api/v1/projects/{id}/workspace/cards/{step_path}/media/{file...}", s.handleGetMedia)
	mux.HandleFunc("POST /api/v1/projects/{id}/workspace/cards/{step_path}/delivery/build", s.handleDeliveryBuild)
	mux.HandleFunc("POST /api/v1/projects/{id}/workspace/cards/{step_path}/delivery/verify", s.handleDeliveryVerify)
	mux.HandleFunc("GET /api/v1/projects/{id}/workspace/context/{name}", s.handleGetContext)
	mux.HandleFunc("PUT /api/v1/projects/{id}/workspace/context/{name}", s.handlePutContext)
	mux.HandleFunc("GET /api/v1/projects/{id}/workspace/gaps", s.handleGetGaps)
}

func (s *Service) requireProject(w http.ResponseWriter, r *http.Request, checkOrigin bool) (ProjectInfo, bool) {
	if s.provider == nil {
		writeJSONError(w, http.StatusInternalServerError, "project provider not configured")
		return ProjectInfo{}, false
	}
	if !s.provider.RequireLocal(w, r, checkOrigin) {
		return ProjectInfo{}, false
	}
	id := r.PathValue("id")
	proj, ok := s.provider.GetProject(id)
	if !ok {
		writeJSONError(w, http.StatusNotFound, "project not found")
		return ProjectInfo{}, false
	}
	return proj, true
}

func (s *Service) workspaceDir(proj ProjectInfo) string {
	return filepath.Join(proj.Path, "workspace")
}

func (s *Service) handleListCards(w http.ResponseWriter, r *http.Request) {
	proj, ok := s.requireProject(w, r, false)
	if !ok {
		return
	}
	wsDir := s.workspaceDir(proj)
	reg, _ := readWorkspaceRegistry(wsDir)

	var summaries []CardSummary
	entries, err := os.ReadDir(wsDir)
	if err == nil {
		for _, entry := range entries {
			if !entry.IsDir() || entry.Name() == "context" || strings.HasPrefix(entry.Name(), ".") {
				continue
			}
			stepName := entry.Name()
			stepDir := filepath.Join(wsDir, stepName)
			files, ferr := os.ReadDir(stepDir)
			if ferr != nil {
				continue
			}
			for _, f := range files {
				if f.IsDir() || !strings.HasSuffix(f.Name(), ".card.json") {
					continue
				}
				raw, rerr := os.ReadFile(filepath.Join(stepDir, f.Name()))
				if rerr != nil {
					continue
				}
				var doc CardDocument
				if derr := DecodeStrictJSON(raw, &doc); derr != nil {
					continue
				}
				cardID := strings.TrimSuffix(f.Name(), ".card.json")
				summaries = append(summaries, CardSummary{
					CardID:    cardID,
					StepPath:  stepName,
					Template:  doc.Template,
					Title:     doc.Title,
					ETag:      ComputeETag(raw),
					ItemCount: len(doc.Items),
				})
			}
		}
	}
	sort.Slice(summaries, func(i, j int) bool {
		if summaries[i].StepPath != summaries[j].StepPath {
			return summaries[i].StepPath < summaries[j].StepPath
		}
		return summaries[i].CardID < summaries[j].CardID
	})

	writeJSON(w, http.StatusOK, map[string]any{
		"workspace": reg,
		"cards":     summaries,
	})
}

type createCardRequest struct {
	StepPath string     `json:"step_path"`
	CardID   string     `json:"card_id"`
	Template string     `json:"template"`
	Title    string     `json:"title"`
	Summary  string     `json:"summary,omitempty"`
	StepID   string     `json:"step_id,omitempty"`
	Items    []CardItem `json:"items"`
}

func (s *Service) handleCreateCard(w http.ResponseWriter, r *http.Request) {
	proj, ok := s.requireProject(w, r, true)
	if !ok {
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	rawBody, err := readBodyLimited(r.Body, MaxCardBytes)
	if err != nil {
		writeJSONError(w, http.StatusBadRequest, err.Error())
		return
	}
	var req createCardRequest
	if err := DecodeStrictJSON(rawBody, &req); err != nil {
		writeJSONError(w, http.StatusBadRequest, "invalid request JSON: "+err.Error())
		return
	}
	if err := ValidateRelativeMediaPath(req.StepPath); err != nil || strings.Contains(req.StepPath, "/") {
		writeJSONError(w, http.StatusBadRequest, "invalid step_path")
		return
	}
	if !isSafeIdentifier(req.CardID) {
		writeJSONError(w, http.StatusBadRequest, "invalid card_id")
		return
	}

	wsDir := s.workspaceDir(proj)
	if err := os.MkdirAll(wsDir, 0o755); err != nil {
		writeJSONError(w, http.StatusInternalServerError, err.Error())
		return
	}
	stepDir, err := ResolveContainedPath(wsDir, req.StepPath)
	if err != nil {
		writeJSONError(w, http.StatusBadRequest, err.Error())
		return
	}
	if err := os.MkdirAll(stepDir, 0o755); err != nil {
		writeJSONError(w, http.StatusInternalServerError, err.Error())
		return
	}

	cardPath := filepath.Join(stepDir, req.CardID+".card.json")
	if _, err := os.Stat(cardPath); err == nil {
		writeJSONError(w, http.StatusConflict, "card already exists")
		return
	}

	stepID := req.StepID
	if stepID == "" {
		stepID = req.StepPath
	}
	items := req.Items
	if items == nil {
		items = []CardItem{}
	}
	doc := CardDocument{
		Format:   CardFormat,
		Version:  CardVersion,
		Template: req.Template,
		Title:    req.Title,
		Summary:  req.Summary,
		StepID:   stepID,
		Updated:  time.Now().UTC().Format(time.RFC3339),
		Items:    items,
	}
	if err := ValidateCardDocument(&doc, stepDir); err != nil {
		writeJSONError(w, http.StatusBadRequest, err.Error())
		return
	}

	cardBytes, err := marshalPrettyJSON(doc)
	if err != nil {
		writeJSONError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if len(cardBytes) > MaxCardBytes {
		writeJSONError(w, http.StatusRequestEntityTooLarge, "card exceeds max size")
		return
	}
	if err := writeFileAtomic(cardPath, cardBytes, 0o644); err != nil {
		writeJSONError(w, http.StatusInternalServerError, err.Error())
		return
	}

	_ = ensureWorkspaceStep(wsDir, proj.ID, req.StepPath, req.Title)

	etag := ComputeETag(cardBytes)
	w.Header().Set("ETag", etag)
	writeJSON(w, http.StatusCreated, map[string]any{
		"step_path": req.StepPath,
		"card_id":   req.CardID,
		"etag":      etag,
		"card":      doc,
	})
}

func (s *Service) handlePatchStep(w http.ResponseWriter, r *http.Request) {
	proj, ok := s.requireProject(w, r, true)
	if !ok {
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	stepID := r.PathValue("step_id")
	if !isSafeIdentifier(stepID) {
		writeJSONError(w, http.StatusBadRequest, "invalid step_id")
		return
	}
	rawBody, err := readBodyLimited(r.Body, MaxCardBytes)
	if err != nil {
		writeJSONError(w, http.StatusBadRequest, err.Error())
		return
	}
	var patch WorkspaceStep
	if err := DecodeStrictJSON(rawBody, &patch); err != nil {
		writeJSONError(w, http.StatusBadRequest, "invalid patch JSON: "+err.Error())
		return
	}

	wsDir := s.workspaceDir(proj)
	reg, err := readWorkspaceRegistry(wsDir)
	if err != nil {
		writeJSONError(w, http.StatusNotFound, "workspace.json not found")
		return
	}

	found := false
	for i := range reg.Steps {
		if reg.Steps[i].ID == stepID || reg.Steps[i].Path == stepID || reg.Steps[i].StepPath == stepID {
			if patch.Title != "" {
				if len(patch.Title) > MaxTitleLen {
					writeJSONError(w, http.StatusBadRequest, "title exceeds max length")
					return
				}
				reg.Steps[i].Title = patch.Title
			}
			if patch.Status != "" {
				reg.Steps[i].Status = patch.Status
			}
			if patch.Summary != "" {
				reg.Steps[i].Summary = patch.Summary
			}
			if patch.Description != "" {
				reg.Steps[i].Description = patch.Description
			}
			if patch.Category != "" {
				reg.Steps[i].Category = patch.Category
			}
			if patch.Tags != nil {
				reg.Steps[i].Tags = patch.Tags
			}
			if patch.Phase != "" {
				reg.Steps[i].Phase = patch.Phase
			}
			if patch.Progress != nil {
				reg.Steps[i].Progress = patch.Progress
			}
			if patch.Cover != "" {
				reg.Steps[i].Cover = patch.Cover
			}
			reg.Steps[i].Updated = time.Now().UTC().Format(time.RFC3339)
			found = true
			break
		}
	}
	if !found {
		writeJSONError(w, http.StatusNotFound, "step not found in workspace.json")
		return
	}
	reg.Updated = time.Now().UTC().Format(time.RFC3339)
	if err := writeWorkspaceRegistry(wsDir, reg); err != nil {
		writeJSONError(w, http.StatusInternalServerError, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, reg)
}

func (s *Service) handleGetCard(w http.ResponseWriter, r *http.Request) {
	proj, ok := s.requireProject(w, r, false)
	if !ok {
		return
	}
	stepPath := r.PathValue("step_path")
	cardID := r.PathValue("card_id")
	cardPath, err := s.resolveCardPath(proj, stepPath, cardID)
	if err != nil {
		writeJSONError(w, http.StatusBadRequest, err.Error())
		return
	}
	raw, err := os.ReadFile(cardPath)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			writeJSONError(w, http.StatusNotFound, "card not found")
			return
		}
		writeJSONError(w, http.StatusInternalServerError, err.Error())
		return
	}
	var doc CardDocument
	if err := DecodeStrictJSON(raw, &doc); err != nil {
		writeJSONError(w, http.StatusUnprocessableEntity, "invalid card JSON: "+err.Error())
		return
	}
	etag := ComputeETag(raw)
	w.Header().Set("ETag", etag)
	writeJSON(w, http.StatusOK, map[string]any{
		"step_path": stepPath,
		"card_id":   cardID,
		"etag":      etag,
		"card":      doc,
	})
}

type putCardRequest struct {
	ExpectedETag string        `json:"expected_etag,omitempty"`
	Card         *CardDocument `json:"card,omitempty"`
	Format       string        `json:"format,omitempty"`
	Version      int           `json:"version,omitempty"`
	Template     string        `json:"template,omitempty"`
	Title        string        `json:"title,omitempty"`
	Summary      string        `json:"summary,omitempty"`
	Sample       bool          `json:"sample,omitempty"`
	StepID       string        `json:"step_id,omitempty"`
	Updated      string        `json:"updated,omitempty"`
	Items        []CardItem    `json:"items,omitempty"`
}

func (s *Service) handlePutCard(w http.ResponseWriter, r *http.Request) {
	proj, ok := s.requireProject(w, r, true)
	if !ok {
		return
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	stepPath := r.PathValue("step_path")
	cardID := r.PathValue("card_id")
	cardPath, err := s.resolveCardPath(proj, stepPath, cardID)
	if err != nil {
		writeJSONError(w, http.StatusBadRequest, err.Error())
		return
	}
	diskRaw, err := os.ReadFile(cardPath)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			writeJSONError(w, http.StatusNotFound, "card not found")
			return
		}
		writeJSONError(w, http.StatusInternalServerError, err.Error())
		return
	}
	var diskCard CardDocument
	_ = DecodeStrictJSON(diskRaw, &diskCard)
	currentETag := ComputeETag(diskRaw)

	rawBody, err := readBodyLimited(r.Body, MaxCardBytes)
	if err != nil {
		writeJSONError(w, http.StatusBadRequest, err.Error())
		return
	}
	var req putCardRequest
	if err := DecodeStrictJSON(rawBody, &req); err != nil {
		writeJSONError(w, http.StatusBadRequest, "invalid request JSON: "+err.Error())
		return
	}

	expectedETag := strings.TrimSpace(r.Header.Get("If-Match"))
	if expectedETag == "" {
		expectedETag = strings.TrimSpace(req.ExpectedETag)
	}
	if expectedETag == "" || expectedETag != currentETag {
		writeJSON(w, http.StatusConflict, map[string]any{
			"error":        "conflict",
			"current_etag": currentETag,
			"disk_card":    diskCard,
		})
		return
	}

	var nextDoc CardDocument
	if req.Card != nil {
		nextDoc = *req.Card
	} else {
		nextDoc = CardDocument{
			Format:   req.Format,
			Version:  req.Version,
			Template: req.Template,
			Title:    req.Title,
			Summary:  req.Summary,
			Sample:   req.Sample,
			StepID:   req.StepID,
			Updated:  req.Updated,
			Items:    req.Items,
		}
	}
	if nextDoc.Format == "" {
		nextDoc.Format = CardFormat
	}
	if nextDoc.Version == 0 {
		nextDoc.Version = CardVersion
	}
	if nextDoc.Items == nil {
		nextDoc.Items = []CardItem{}
	}
	nextDoc.Updated = time.Now().UTC().Format(time.RFC3339)

	stepDir := filepath.Dir(cardPath)
	if err := ValidateCardDocument(&nextDoc, stepDir); err != nil {
		writeJSONError(w, http.StatusBadRequest, err.Error())
		return
	}

	if err := backupCardAndReceipt(proj.Path, stepDir, cardID, diskRaw); err != nil {
		writeJSONError(w, http.StatusInternalServerError, "backup failed: "+err.Error())
		return
	}

	nextBytes, err := marshalPrettyJSON(nextDoc)
	if err != nil {
		writeJSONError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if len(nextBytes) > MaxCardBytes {
		writeJSONError(w, http.StatusRequestEntityTooLarge, "card exceeds max size")
		return
	}
	if err := writeFileAtomic(cardPath, nextBytes, 0o644); err != nil {
		writeJSONError(w, http.StatusInternalServerError, err.Error())
		return
	}

	_ = touchWorkspaceUpdated(s.workspaceDir(proj))

	newETag := ComputeETag(nextBytes)
	w.Header().Set("ETag", newETag)
	writeJSON(w, http.StatusOK, map[string]any{
		"step_path": stepPath,
		"card_id":   cardID,
		"etag":      newETag,
		"card":      nextDoc,
	})
}

func (s *Service) handleUploadMedia(w http.ResponseWriter, r *http.Request) {
	proj, ok := s.requireProject(w, r, true)
	if !ok {
		return
	}
	stepPath := r.PathValue("step_path")
	if err := ValidateRelativeMediaPath(stepPath); err != nil || strings.Contains(stepPath, "/") {
		writeJSONError(w, http.StatusBadRequest, "invalid step_path")
		return
	}
	wsDir := s.workspaceDir(proj)
	if err := os.MkdirAll(wsDir, 0o755); err != nil {
		writeJSONError(w, http.StatusInternalServerError, err.Error())
		return
	}
	stepDir, err := ResolveContainedPath(wsDir, stepPath)
	if err != nil {
		writeJSONError(w, http.StatusBadRequest, err.Error())
		return
	}

	r.Body = http.MaxBytesReader(w, r.Body, MaxMediaBytes+1024)
	var filename string
	var data []byte

	ct := r.Header.Get("Content-Type")
	if strings.HasPrefix(ct, "multipart/form-data") {
		if err := r.ParseMultipartForm(MaxMediaBytes); err != nil {
			writeJSONError(w, http.StatusRequestEntityTooLarge, "media upload too large or invalid multipart: "+err.Error())
			return
		}
		file, hdr, err := r.FormFile("file")
		if err != nil {
			writeJSONError(w, http.StatusBadRequest, "missing multipart field 'file'")
			return
		}
		defer file.Close()
		filename = hdr.Filename
		data, err = readBodyLimited(file, MaxMediaBytes)
		if err != nil {
			writeJSONError(w, http.StatusRequestEntityTooLarge, err.Error())
			return
		}
	} else {
		filename = r.Header.Get("X-Filename")
		data, err = readBodyLimited(r.Body, MaxMediaBytes)
		if err != nil {
			writeJSONError(w, http.StatusRequestEntityTooLarge, err.Error())
			return
		}
	}

	safeName, err := sanitizeMediaFilename(filename)
	if err != nil {
		writeJSONError(w, http.StatusBadRequest, err.Error())
		return
	}

	mediaDir := filepath.Join(stepDir, "media")
	if err := os.MkdirAll(mediaDir, 0o755); err != nil {
		writeJSONError(w, http.StatusInternalServerError, err.Error())
		return
	}
	targetPath, err := ResolveContainedPath(mediaDir, safeName)
	if err != nil {
		writeJSONError(w, http.StatusBadRequest, err.Error())
		return
	}
	if err := writeFileAtomic(targetPath, data, 0o644); err != nil {
		writeJSONError(w, http.StatusInternalServerError, err.Error())
		return
	}

	sum := sha256.Sum256(data)
	writeJSON(w, http.StatusCreated, map[string]any{
		"path":   "media/" + safeName,
		"sha256": hex.EncodeToString(sum[:]),
		"bytes":  len(data),
	})
}

func (s *Service) handleGetMedia(w http.ResponseWriter, r *http.Request) {
	proj, ok := s.requireProject(w, r, false)
	if !ok {
		return
	}
	stepPath := r.PathValue("step_path")
	fileRel := r.PathValue("file")
	if err := ValidateRelativeMediaPath(stepPath); err != nil || strings.Contains(stepPath, "/") {
		writeJSONError(w, http.StatusBadRequest, "invalid step_path")
		return
	}
	wsDir := s.workspaceDir(proj)
	if err := os.MkdirAll(wsDir, 0o755); err != nil {
		writeJSONError(w, http.StatusInternalServerError, err.Error())
		return
	}
	stepDir, err := ResolveContainedPath(wsDir, stepPath)
	if err != nil {
		writeJSONError(w, http.StatusBadRequest, err.Error())
		return
	}
	mediaDir := filepath.Join(stepDir, "media")
	target, err := ResolveContainedPath(mediaDir, fileRel)
	if err != nil {
		writeJSONError(w, http.StatusBadRequest, err.Error())
		return
	}
	info, err := os.Lstat(target)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			writeJSONError(w, http.StatusNotFound, "media not found")
			return
		}
		writeJSONError(w, http.StatusInternalServerError, err.Error())
		return
	}
	if !info.Mode().IsRegular() {
		writeJSONError(w, http.StatusForbidden, "not a regular file")
		return
	}
	http.ServeFile(w, r, target)
}

func (s *Service) handleDeliveryBuild(w http.ResponseWriter, r *http.Request) {
	proj, ok := s.requireProject(w, r, true)
	if !ok {
		return
	}
	stepPath := r.PathValue("step_path")
	if err := ValidateRelativeMediaPath(stepPath); err != nil || strings.Contains(stepPath, "/") {
		writeJSONError(w, http.StatusBadRequest, "invalid step_path")
		return
	}
	wsDir := s.workspaceDir(proj)
	if err := os.MkdirAll(wsDir, 0o755); err != nil {
		writeJSONError(w, http.StatusInternalServerError, err.Error())
		return
	}
	stepDir, err := ResolveContainedPath(wsDir, stepPath)
	if err != nil {
		writeJSONError(w, http.StatusBadRequest, err.Error())
		return
	}

	rawBody, err := readBodyLimited(r.Body, MaxCardBytes)
	if err != nil {
		writeJSONError(w, http.StatusBadRequest, err.Error())
		return
	}
	var plan DeliveryPlan
	if len(strings.TrimSpace(string(rawBody))) > 0 {
		if err := DecodeStrictJSON(rawBody, &plan); err != nil {
			writeJSONError(w, http.StatusBadRequest, "invalid delivery plan JSON: "+err.Error())
			return
		}
	}
	manifest, err := BuildDeliveryManifest(stepDir, plan)
	if err != nil {
		writeJSONError(w, http.StatusBadRequest, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, manifest)
}

func (s *Service) handleDeliveryVerify(w http.ResponseWriter, r *http.Request) {
	proj, ok := s.requireProject(w, r, true)
	if !ok {
		return
	}
	stepPath := r.PathValue("step_path")
	if err := ValidateRelativeMediaPath(stepPath); err != nil || strings.Contains(stepPath, "/") {
		writeJSONError(w, http.StatusBadRequest, "invalid step_path")
		return
	}
	wsDir := s.workspaceDir(proj)
	if err := os.MkdirAll(wsDir, 0o755); err != nil {
		writeJSONError(w, http.StatusInternalServerError, err.Error())
		return
	}
	stepDir, err := ResolveContainedPath(wsDir, stepPath)
	if err != nil {
		writeJSONError(w, http.StatusBadRequest, err.Error())
		return
	}
	res, err := VerifyDeliveryManifest(stepDir)
	if err != nil {
		writeJSONError(w, http.StatusInternalServerError, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, res)
}

func (s *Service) handleGetContext(w http.ResponseWriter, r *http.Request) {
	proj, ok := s.requireProject(w, r, false)
	if !ok {
		return
	}
	name := r.PathValue("name")
	if !slices.Contains(ContextFiles, name) {
		writeJSONError(w, http.StatusBadRequest, "context file not whitelisted")
		return
	}
	ctxPath := filepath.Join(s.workspaceDir(proj), "context", name)
	raw, err := os.ReadFile(ctxPath)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			writeJSONError(w, http.StatusNotFound, "context file not found")
			return
		}
		writeJSONError(w, http.StatusInternalServerError, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"name":    name,
		"content": string(raw),
	})
}

func (s *Service) handlePutContext(w http.ResponseWriter, r *http.Request) {
	proj, ok := s.requireProject(w, r, true)
	if !ok {
		return
	}
	name := r.PathValue("name")
	if !slices.Contains(ContextFiles, name) {
		writeJSONError(w, http.StatusBadRequest, "context file not whitelisted")
		return
	}
	rawBody, err := readBodyLimited(r.Body, maxContextBytes+1024)
	if err != nil {
		writeJSONError(w, http.StatusRequestEntityTooLarge, err.Error())
		return
	}
	var payload struct {
		Content string `json:"content"`
	}
	if err := DecodeStrictJSON(rawBody, &payload); err != nil {
		writeJSONError(w, http.StatusBadRequest, "invalid JSON: "+err.Error())
		return
	}
	if len(payload.Content) > maxContextBytes {
		writeJSONError(w, http.StatusRequestEntityTooLarge, "context content exceeds 64 KiB")
		return
	}

	ctxDir := filepath.Join(s.workspaceDir(proj), "context")
	if err := os.MkdirAll(ctxDir, 0o755); err != nil {
		writeJSONError(w, http.StatusInternalServerError, err.Error())
		return
	}
	ctxPath := filepath.Join(ctxDir, name)
	if err := writeFileAtomic(ctxPath, []byte(payload.Content), 0o644); err != nil {
		writeJSONError(w, http.StatusInternalServerError, err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"name":    name,
		"content": payload.Content,
		"bytes":   len(payload.Content),
	})
}

func (s *Service) resolveCardPath(proj ProjectInfo, stepPath, cardID string) (string, error) {
	if err := ValidateRelativeMediaPath(stepPath); err != nil || strings.Contains(stepPath, "/") {
		return "", errors.New("invalid step_path")
	}
	if !isSafeIdentifier(cardID) {
		return "", errors.New("invalid card_id")
	}
	stepDir, err := ResolveContainedPath(s.workspaceDir(proj), stepPath)
	if err != nil {
		return "", err
	}
	return filepath.Join(stepDir, cardID+".card.json"), nil
}

func backupCardAndReceipt(projectRoot, stepDir, cardID string, cardRaw []byte) error {
	backupDir := filepath.Join(projectRoot, ".studio", "card-backups")
	if err := os.MkdirAll(backupDir, 0o755); err != nil {
		return err
	}
	ts := time.Now().UTC().Format("20060102T150405.000000000Z")
	stepName := filepath.Base(stepDir)
	cardBackup := filepath.Join(backupDir, fmt.Sprintf("%s_%s_%s.card.json", stepName, cardID, ts))
	if err := writeFileAtomic(cardBackup, cardRaw, 0o644); err != nil {
		return err
	}
	receiptPath := filepath.Join(stepDir, cardID+".receipt.json")
	if receiptRaw, err := os.ReadFile(receiptPath); err == nil {
		receiptBackup := filepath.Join(backupDir, fmt.Sprintf("%s_%s_%s.receipt.json", stepName, cardID, ts))
		if err := writeFileAtomic(receiptBackup, receiptRaw, 0o644); err != nil {
			return err
		}
	}
	return nil
}

func readWorkspaceRegistry(wsDir string) (*WorkspaceRegistry, error) {
	raw, err := os.ReadFile(filepath.Join(wsDir, "workspace.json"))
	if err != nil {
		return nil, err
	}
	var reg WorkspaceRegistry
	if err := DecodeStrictJSON(raw, &reg); err != nil {
		return nil, err
	}
	return &reg, nil
}

func writeWorkspaceRegistry(wsDir string, reg *WorkspaceRegistry) error {
	raw, err := marshalPrettyJSON(reg)
	if err != nil {
		return err
	}
	return writeFileAtomic(filepath.Join(wsDir, "workspace.json"), raw, 0o644)
}

func ensureWorkspaceStep(wsDir, projectID, stepPath, title string) error {
	reg, err := readWorkspaceRegistry(wsDir)
	if err != nil {
		reg = &WorkspaceRegistry{
			Format:     WorkspaceFormat,
			Version:    WorkspaceVersion,
			ProjectID:  projectID,
			ContextDir: "context",
		}
	}
	now := time.Now().UTC().Format(time.RFC3339)
	reg.Updated = now
	for _, s := range reg.Steps {
		if s.ID == stepPath || s.Path == stepPath || s.StepPath == stepPath {
			return writeWorkspaceRegistry(wsDir, reg)
		}
	}
	reg.Steps = append(reg.Steps, WorkspaceStep{
		ID:      stepPath,
		Title:   title,
		Path:    stepPath,
		Status:  "review",
		Updated: now,
	})
	return writeWorkspaceRegistry(wsDir, reg)
}

func touchWorkspaceUpdated(wsDir string) error {
	reg, err := readWorkspaceRegistry(wsDir)
	if err != nil {
		return err
	}
	reg.Updated = time.Now().UTC().Format(time.RFC3339)
	return writeWorkspaceRegistry(wsDir, reg)
}

func sanitizeMediaFilename(name string) (string, error) {
	base := filepath.Base(strings.TrimSpace(name))
	if base == "" || base == "." || base == ".." {
		return "", errors.New("invalid filename")
	}
	ext := strings.ToLower(filepath.Ext(base))
	if !slices.Contains(AllowedImageExts, ext) && !slices.Contains(AllowedAudioExts, ext) {
		return "", fmt.Errorf("unsupported media extension %q", ext)
	}
	stem := strings.TrimSuffix(base, filepath.Ext(base))
	var b strings.Builder
	for _, r := range stem {
		if (r >= 'a' && r <= 'z') || (r >= 'A' && r <= 'Z') || (r >= '0' && r <= '9') || r == '-' || r == '_' || r == '.' {
			b.WriteRune(r)
		} else {
			b.WriteByte('_')
		}
	}
	cleanStem := strings.Trim(b.String(), "._")
	if cleanStem == "" {
		cleanStem = "media"
	}
	return cleanStem + ext, nil
}

func isSafeIdentifier(s string) bool {
	if s == "" || s == "." || s == ".." {
		return false
	}
	for _, r := range s {
		if !((r >= 'a' && r <= 'z') || (r >= 'A' && r <= 'Z') || (r >= '0' && r <= '9') || r == '-' || r == '_') {
			return false
		}
	}
	return true
}

func readBodyLimited(r io.Reader, limit int64) ([]byte, error) {
	data, err := io.ReadAll(io.LimitReader(r, limit+1))
	if err != nil {
		return nil, err
	}
	if int64(len(data)) > limit {
		return nil, fmt.Errorf("payload exceeds %d bytes", limit)
	}
	return data, nil
}

func marshalPrettyJSON(v any) ([]byte, error) {
	raw, err := json.MarshalIndent(v, "", "  ")
	if err != nil {
		return nil, err
	}
	return append(raw, '\n'), nil
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

func writeJSONError(w http.ResponseWriter, status int, msg string) {
	writeJSON(w, status, map[string]string{"error": msg})
}
