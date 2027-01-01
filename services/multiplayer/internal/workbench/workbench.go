package workbench

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"image/png"
	"io"
	"log/slog"
	"io/fs"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"syscall"
	"time"

	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/workbenchai"
)


var (
	validBlockAssetRe = regexp.MustCompile(`^[a-z0-9_]+\.png$`)
	validSlugRe       = regexp.MustCompile(`^[a-z0-9_]+$`)
	validChipsetRe    = regexp.MustCompile(`^[a-z0-9-]+$`)
)

type workbenchBlock struct {
	ID            int               `json:"id"`
	Key           string            `json:"key"`
	Name          string            `json:"name"`
	Solid         bool              `json:"solid"`
	Transparent   bool              `json:"transparent"`
	Hardness      float64           `json:"hardness"`
	LightEmission int               `json:"light_emission"`
	Textures      map[string]string `json:"textures"`
	DropItem      *string           `json:"drop_item"`
	SoundGroup    string            `json:"sound_group,omitempty"`
	Sounds        map[string]string `json:"sounds,omitempty"`
	Components    []any             `json:"components,omitempty"`
}

type workbenchRecipeIO struct {
	Item  string `json:"item"`
	Count int    `json:"count"`
}

type workbenchRecipe struct {
	Key    string              `json:"key"`
	Name   string              `json:"name"`
	Inputs []workbenchRecipeIO `json:"inputs"`
	Output workbenchRecipeIO   `json:"output"`
}

func (s *Service) RegisterRoutes(mux *http.ServeMux) {
	mux.HandleFunc("GET /{$}", s.handleWorkbenchIndex)
	mux.HandleFunc("GET /favicon.ico", s.handleWorkbenchFavicon)
	mux.HandleFunc("GET /static/{file...}", s.handleWorkbenchStatic)
	mux.HandleFunc("GET /assets/blocks/{file}", s.handleBlockAsset)
	mux.HandleFunc("GET /assets/sprites/{file}", s.handleSpriteAsset)
	mux.HandleFunc("GET /assets/icons/items/{file}", s.handleItemIconAsset)
	mux.HandleFunc("GET /assets/models/entities/{file}", s.handleModelAsset)
	mux.HandleFunc("GET /assets/concepts/entities/{file}", s.handleConceptAsset)
	mux.HandleFunc("GET /assets/audio/{file}", s.handleAudioAsset)

	mux.HandleFunc("GET /api/v1/workbench/catalog", s.handleGetCatalog)
	mux.HandleFunc("PUT /api/v1/workbench/blocks", s.handlePutBlocks)
	mux.HandleFunc("POST /api/v1/workbench/blocks/textures/{name}", s.handlePostBlockTexture)
	mux.HandleFunc("PUT /api/v1/workbench/blocks/textures/{name}", s.handlePostBlockTexture)
	mux.HandleFunc("PUT /api/v1/workbench/recipes", s.handlePutRecipes)
	mux.HandleFunc("PUT /api/v1/workbench/items", s.handlePutItems)
	mux.HandleFunc("PUT /api/v1/workbench/entities", s.handlePutEntities)
	mux.HandleFunc("PUT /api/v1/workbench/biomes", s.handlePutBiomes)
	mux.HandleFunc("PUT /api/v1/workbench/maps/{key}", s.handlePutMap)
	mux.HandleFunc("DELETE /api/v1/workbench/maps/{key}", s.handleDeleteMap)
	mux.HandleFunc("PUT /api/v1/workbench/active-map", s.handlePutActiveMap)
	mux.HandleFunc("PUT /api/v1/workbench/structures/{key}", s.handlePutStructure)
	mux.HandleFunc("DELETE /api/v1/workbench/structures/{key}", s.handleDeleteStructure)
	mux.HandleFunc("POST /api/v1/workbench/sprites/{name}", s.handlePostSprite)
	mux.HandleFunc("PUT /api/v1/workbench/sprites/{name}", s.handlePostSprite)
	mux.HandleFunc("GET /api/v1/workbench/entities/3d/status", s.handleEntity3DStatus)
	mux.HandleFunc("POST /api/v1/workbench/entities/{key}/concept/enqueue", s.handleEntityConceptEnqueue)
	mux.HandleFunc("POST /api/v1/workbench/entities/{key}/concept/generate", s.handleEntityConceptGenerate)
	mux.HandleFunc("POST /api/v1/workbench/entities/{key}/concept/sync", s.handleEntityConceptSync)
	mux.HandleFunc("POST /api/v1/workbench/entities/{key}/concept/upload", s.handleEntityConceptUpload)
	mux.HandleFunc("POST /api/v1/workbench/entities/{key}/model/generate", s.handleEntityModelGenerate)
	mux.HandleFunc("POST /api/v1/workbench/entities/{key}/model/upload", s.handleEntityModelUpload)
	mux.HandleFunc("POST /api/v1/workbench/entities/{key}/model/normalize", s.handleEntityModelNormalize)
	mux.HandleFunc("PUT /api/v1/workbench/entities/{key}/visual", s.handleEntityVisualPut)
	mux.HandleFunc("GET /api/v1/workbench/entities/{key}/animations", s.handleEntityAnimationsList)
	mux.HandleFunc("PUT /api/v1/workbench/entities/{key}/animations/{clip_id}", s.handleEntityAnimationUpsert)
	mux.HandleFunc("DELETE /api/v1/workbench/entities/{key}/animations/{clip_id}", s.handleEntityAnimationDelete)
	mux.HandleFunc("GET /api/v1/workbench/art/gaps", s.handleArtGaps)
	mux.HandleFunc("POST /api/v1/workbench/art/enqueue", s.handleArtEnqueue)
	mux.HandleFunc("POST /api/v1/workbench/art/sync", s.handleArtSync)
	mux.HandleFunc("POST /api/v1/workbench/art/generate", s.handleArtGenerate)
	mux.HandleFunc("GET /api/v1/workbench/art/style-chipsets", s.handleListStyleChipsets)
	mux.HandleFunc("POST /api/v1/workbench/art/style-chipsets/apply", s.handleApplyStyleChipset)
	mux.HandleFunc("GET /api/v1/workbench/art/prompt/specs", s.handleGetPromptSpecs)
	mux.HandleFunc("PUT /api/v1/workbench/art/prompt/specs/{asset_id}", s.handlePutPromptSpec)
	mux.HandleFunc("POST /api/v1/workbench/art/prompt/compile", s.handleCompilePrompt)
	mux.HandleFunc("GET /api/v1/workbench/audio/catalog", s.handleAudioCatalog)
	mux.HandleFunc("GET /api/v1/workbench/visual-profile", s.handleGetVisualProfile)
	mux.HandleFunc("PUT /api/v1/workbench/visual-profile", s.handlePutVisualProfile)
	mux.HandleFunc("POST /api/v1/workbench/audio/generate", s.handleAudioGenerate)
	mux.HandleFunc("POST /api/v1/workbench/audio/generate-starter", s.handleAudioGenerateStarter)
	mux.HandleFunc("POST /api/v1/workbench/audio/upload/{name}", s.handleAudioUpload)
	mux.HandleFunc("PUT /api/v1/workbench/sound-groups/{key}", s.handlePutSoundGroup)
	mux.HandleFunc("PUT /api/v1/workbench/audio/bindings", s.handlePutAudioBinding)
	mux.HandleFunc("GET /api/v1/workbench/godot/status", s.handleGodotStatus)
	mux.HandleFunc("POST /api/v1/workbench/godot/reimport", s.handleGodotReimport)
	mux.HandleFunc("POST /api/v1/workbench/map-preview", s.handleMapPreview)
	mux.HandleFunc("POST /api/v1/workbench/launch", s.handleLaunchWorkbench)
	s.ai.RegisterRoutes(mux, s.requireWorkbenchLocal, func() string { return s.root })
}

func (s *Service) handleWorkbenchIndex(w http.ResponseWriter, _ *http.Request) {
	data, err := fs.ReadFile(s.webFS, "web/index.html")
	if err != nil {
		http.NotFound(w, nil)
		return
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(data)
}

func (s *Service) handleWorkbenchFavicon(w http.ResponseWriter, _ *http.Request) {
	data, err := fs.ReadFile(s.webFS, "web/favicon.svg")
	if err != nil {
		http.NotFound(w, nil)
		return
	}
	w.Header().Set("Content-Type", "image/svg+xml; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(data)
}

func (s *Service) handleWorkbenchStatic(w http.ResponseWriter, r *http.Request) {
	name := strings.TrimSpace(r.PathValue("file"))
	if name == "" || strings.HasPrefix(name, "/") || strings.Contains(name, "\\") {
		http.NotFound(w, r)
		return
	}
	for _, seg := range strings.Split(name, "/") {
		if seg == "" || seg == "." || seg == ".." {
			http.NotFound(w, r)
			return
		}
		for _, ch := range seg {
			if !((ch >= 'a' && ch <= 'z') || (ch >= 'A' && ch <= 'Z') || (ch >= '0' && ch <= '9') || ch == '_' || ch == '-' || ch == '.') {
				http.NotFound(w, r)
				return
			}
		}
	}
	var contentType string
	switch {
	case strings.HasSuffix(name, ".css"):
		contentType = "text/css; charset=utf-8"
	case strings.HasSuffix(name, ".js"):
		contentType = "application/javascript; charset=utf-8"
	default:
		http.NotFound(w, r)
		return
	}
	data, err := fs.ReadFile(s.webFS, "web/"+name)
	if err != nil {
		http.NotFound(w, r)
		return
	}
	w.Header().Set("Content-Type", contentType)
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(data)
}

func (s *Service) requireWorkbenchLocal(w http.ResponseWriter, r *http.Request, checkOrigin bool) bool {
	if s.root == "" {
		writeError(w, http.StatusNotFound, "workbench_disabled", "EG_WORKBENCH_ROOT is not configured")
		return false
	}
	if !isLoopbackRequest(r) {
		writeError(w, http.StatusForbidden, "forbidden", "workbench endpoints are restricted to loopback")
		return false
	}
	if checkOrigin {
		if origin := strings.TrimSpace(r.Header.Get("Origin")); origin != "" {
			if !strings.HasPrefix(origin, "http://127.0.0.1:") &&
				!strings.HasPrefix(origin, "http://localhost:") &&
				origin != "http://127.0.0.1" &&
				origin != "http://localhost" {
				writeError(w, http.StatusForbidden, "forbidden_origin", "cross-origin mutation rejected")
				return false
			}
		}
	}
	return true
}

func (s *Service) requireRepoWrite(w http.ResponseWriter, r *http.Request) bool {
	if !s.requireWorkbenchLocal(w, r, true) {
		return false
	}
	if !s.repoModeEnabled {
		writeError(w, http.StatusForbidden, "repo_mode_disabled", "引擎源码/基础包默认只读；请使用项目模式 AI / Godot Studio，或以 EG_ENABLE_REPO_MODE=1 启动开发者模式")
		return false
	}
	return true
}

func isLoopbackRequest(r *http.Request) bool {
	host, _, err := net.SplitHostPort(strings.TrimSpace(r.RemoteAddr))
	if err != nil {
		host = strings.TrimSpace(r.RemoteAddr)
	}
	ip := net.ParseIP(host)
	return ip != nil && ip.IsLoopback()
}

func (s *Service) resolveRequestTargetRoot(w http.ResponseWriter, r *http.Request, bodyProjectID string, mutating bool) (string, bool, bool) {
	pid := strings.TrimSpace(bodyProjectID)
	if pid == "" {
		pid = strings.TrimSpace(r.URL.Query().Get("project_id"))
	}
	return s.resolvePromptTargetRoot(w, r, pid, mutating)
}

func (s *Service) serveOverlayAsset(w http.ResponseWriter, r *http.Request, relParts []string, contentType string) {
	if !s.requireWorkbenchLocal(w, r, false) {
		return
	}
	var candidates []string
	pid := strings.TrimSpace(r.URL.Query().Get("project_id"))
	if pid != "" && pid != "__repo__" {
		if s.projectResolver == nil {
			http.NotFound(w, r)
			return
		}
		projPath, ok := s.projectResolver(pid)
		if !ok || strings.TrimSpace(projPath) == "" {
			http.NotFound(w, r)
			return
		}
		parts := append([]string{projPath}, relParts...)
		candidates = append(candidates, filepath.Join(parts...))
	}
	baseParts := append([]string{s.root}, relParts...)
	candidates = append(candidates, filepath.Join(baseParts...))

	var data []byte
	var err error
	for _, target := range candidates {
		data, err = os.ReadFile(target)
		if err == nil {
			break
		}
	}
	if err != nil {
		http.NotFound(w, r)
		return
	}
	w.Header().Set("Content-Type", contentType)
	w.Header().Set("Cache-Control", "no-store")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(data)
}

func (s *Service) handleBlockAsset(w http.ResponseWriter, r *http.Request) {
	name := r.PathValue("file")
	if !validBlockAssetRe.MatchString(name) {
		if !s.requireWorkbenchLocal(w, r, false) {
			return
		}
		writeError(w, http.StatusBadRequest, "bad_asset_name", "invalid block texture filename")
		return
	}
	s.serveOverlayAsset(w, r, []string{"assets", "textures", "blocks", name}, "image/png")
}

func (s *Service) handleGetCatalog(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, false) {
		return
	}
	blocksRaw, err := os.ReadFile(filepath.Join(s.root, "data", "blocks.json"))
	if err != nil {
		writeError(w, http.StatusInternalServerError, "read_blocks_failed", err.Error())
		return
	}
	recipesRaw, err := os.ReadFile(filepath.Join(s.root, "data", "recipes.json"))
	if err != nil {
		writeError(w, http.StatusInternalServerError, "read_recipes_failed", err.Error())
		return
	}
	var blocks []workbenchBlock
	if err := json.Unmarshal(blocksRaw, &blocks); err != nil {
		writeError(w, http.StatusInternalServerError, "parse_blocks_failed", err.Error())
		return
	}
	var recipes []workbenchRecipe
	if err := json.Unmarshal(recipesRaw, &recipes); err != nil {
		writeError(w, http.StatusInternalServerError, "parse_recipes_failed", err.Error())
		return
	}

	_, gdextErr := os.Stat(filepath.Join(s.root, "rust", "target", "debug", "libvoxel_godot.so"))
	_, godotErr := os.Stat(filepath.Join(s.root, "godot", "project.godot"))
	_, previewReady := s.findMapPreviewBinary()

	activeMap := s.readActiveMap()
	items := readOptionalJSONArray(filepath.Join(s.root, "data", "items.json"))
	entities := readOptionalJSONArray(filepath.Join(s.root, "data", "entities.json"))
	biomes := readOptionalJSONArray(filepath.Join(s.root, "data", "biomes.json"))
	soundGroups := s.loadMergedSoundGroups("")
	maps := readOptionalJSONDir(filepath.Join(s.root, "data", "maps"))
	structures := readOptionalJSONDir(filepath.Join(s.root, "data", "structures"))

	pid := strings.TrimSpace(r.URL.Query().Get("project_id"))
	resolvedProjPath := ""
	if pid != "" && pid != "__repo__" && s.projectResolver != nil {
		if projPath, ok := s.projectResolver(pid); ok && strings.TrimSpace(projPath) != "" {
			resolvedProjPath = projPath
			blocks = mergeProjectBlocksOverlay(blocks, projPath)
			items = mergeProjectRecordsOverlay(items, projPath, "items")
			entities = mergeProjectRecordsOverlay(entities, projPath, "entities")
			biomes = mergeProjectRecordsOverlay(biomes, projPath, "biomes")
			soundGroups = s.loadMergedSoundGroups(projPath)
		}
	}
	sprites := s.readMergedManifestArray(resolvedProjPath, "sprites")
	icons := s.readMergedManifestArray(resolvedProjPath, "icons")
	models := s.readMergedManifestArray(resolvedProjPath, "models")
	concepts := s.readMergedManifestArray(resolvedProjPath, "concepts")
	_, blenderErr := exec.LookPath("blender")
	artSummary := map[string]any{
		"sprites_count":  len(sprites),
		"icons_count":    len(icons),
		"models_count":   len(models),
		"concepts_count": len(concepts),
		"items_count":    len(items),
	}
	createArt := probeCreateArt()
	godotBridge := probeGodotBridge()

	writeJSON(w, http.StatusOK, map[string]any{
		"workbench_root": s.root,
		"gdext_ready":    gdextErr == nil,
		"godot_ready":    godotErr == nil,
		"preview_ready":  previewReady,
		"active_map":     activeMap,
		"blocks":         blocks,
		"items":          items,
		"recipes":        recipes,
		"entities":       entities,
		"biomes":         biomes,
		"sound_groups":   soundGroups,
		"maps":           maps,
		"structures":     structures,
		"sprites":        sprites,
		"icons":          icons,
		"models":         models,
		"concepts":       concepts,
		"blender_ready":  blenderErr == nil,
		"art_summary":    artSummary,
		"create_art":     createArt,
		"godot_bridge":   godotBridge,
	})
}

func (s *Service) handlePutBlocks(w http.ResponseWriter, r *http.Request) {
	if !s.requireRepoWrite(w, r) {
		return
	}
	var blocks []workbenchBlock
	if err := decodeJSON(w, r, &blocks); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	hasAir := false
	seenKeys := make(map[string]struct{}, len(blocks))
	for _, b := range blocks {
		key := strings.TrimSpace(b.Key)
		if key == "" || strings.TrimSpace(b.Name) == "" {
			writeError(w, http.StatusBadRequest, "invalid_block", "block key and name are required")
			return
		}
		if _, dup := seenKeys[key]; dup {
			writeError(w, http.StatusBadRequest, "duplicate_block_key", "duplicate block key: "+key)
			return
		}
		seenKeys[key] = struct{}{}
		if b.ID == 0 && key == "air" {
			hasAir = true
		}
		if b.Hardness < 0 {
			writeError(w, http.StatusBadRequest, "invalid_hardness", "hardness must be >= 0")
			return
		}
		if b.LightEmission < 0 || b.LightEmission > 15 {
			writeError(w, http.StatusBadRequest, "invalid_light", "light_emission must be 0..15")
			return
		}
	}
	if !hasAir {
		writeError(w, http.StatusBadRequest, "missing_air", "blocks.json must preserve id=0 key='air'")
		return
	}

	if err := writeAtomicJSON(filepath.Join(s.root, "data", "blocks.json"), blocks); err != nil {
		writeError(w, http.StatusInternalServerError, "write_blocks_failed", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "count": len(blocks)})
}

func (s *Service) handlePostBlockTexture(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	name := strings.TrimSpace(r.PathValue("name"))
	if !validSlugRe.MatchString(name) || name == "air" {
		writeError(w, http.StatusBadRequest, "bad_texture_name", "texture name must match ^[a-z0-9_]+$ and not be 'air'")
		return
	}

	const maxTexBytes = 8 * 1024 * 1024
	r.Body = http.MaxBytesReader(w, r.Body, maxTexBytes)
	body, err := io.ReadAll(r.Body)
	if err != nil {
		writeError(w, http.StatusRequestEntityTooLarge, "payload_too_large", "texture payload exceeds 8 MiB")
		return
	}

	var rawImg []byte
	var bodyProjectID string
	ct := strings.ToLower(strings.TrimSpace(r.Header.Get("Content-Type")))
	if strings.HasPrefix(ct, "image/") || strings.HasPrefix(ct, "application/octet-stream") {
		rawImg = body
	} else {
		var payload struct {
			ProjectID   string `json:"project_id"`
			ImageBase64 string `json:"image_base64"`
			PNGBase64   string `json:"png_base64"`
		}
		if err := json.Unmarshal(body, &payload); err != nil {
			writeError(w, http.StatusBadRequest, "invalid_texture_payload", "expected image/* body or JSON {image_base64}")
			return
		}
		bodyProjectID = payload.ProjectID
		b64 := strings.TrimSpace(payload.ImageBase64)
		if b64 == "" {
			b64 = strings.TrimSpace(payload.PNGBase64)
		}
		if b64 == "" {
			writeError(w, http.StatusBadRequest, "invalid_texture_payload", "expected image/* body or JSON {image_base64}")
			return
		}
		if idx := strings.Index(b64, ","); idx != -1 && strings.HasPrefix(b64[:idx], "data:image/") {
			b64 = b64[idx+1:]
		}
		rawImg, err = base64.StdEncoding.DecodeString(b64)
		if err != nil {
			writeError(w, http.StatusBadRequest, "invalid_base64", err.Error())
			return
		}
	}
	targetRoot, isRepo, ok := s.resolveRequestTargetRoot(w, r, bodyProjectID, true)
	if !ok {
		return
	}
	if len(rawImg) == 0 {
		writeError(w, http.StatusBadRequest, "invalid_texture_payload", "empty texture payload")
		return
	}

	bridgePath := filepath.Join(s.root, "tools", "assets", "create_art_bridge.py")
	if info, statErr := os.Stat(bridgePath); statErr == nil && !info.IsDir() {
		ext := ".png"
		if strings.Contains(ct, "webp") {
			ext = ".webp"
		} else if strings.Contains(ct, "jpeg") || strings.Contains(ct, "jpg") {
			ext = ".jpg"
		}
		tmpFile, tmpErr := os.CreateTemp("", "eg_block_tex_*"+ext)
		if tmpErr != nil {
			writeError(w, http.StatusInternalServerError, "temp_failed", tmpErr.Error())
			return
		}
		tmpName := tmpFile.Name()
		_, _ = tmpFile.Write(rawImg)
		_ = tmpFile.Close()
		defer os.Remove(tmpName)

		args := []string{"import-texture", "--root", s.root}
		if !isRepo {
			args = append(args, "--project", targetRoot)
		}
		args = append(args, "--name", name, "--input", tmpName)
		s.runCreateArtBridge(w, r, args...)
		return
	}

	cfg, err := png.DecodeConfig(bytes.NewReader(rawImg))
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_image", "invalid PNG image: "+err.Error())
		return
	}
	relPath := "assets/textures/blocks/" + name + ".png"
	absPath := filepath.Join(targetRoot, relPath)
	if err := writeAtomicBytes(absPath, rawImg); err != nil {
		writeError(w, http.StatusInternalServerError, "write_texture_failed", err.Error())
		return
	}
	if err := s.upsertManifestSectionEntryAt(targetRoot, "textures", name, map[string]any{
		"name":   name,
		"path":   relPath,
		"size":   []int{cfg.Width, cfg.Height},
		"source": "manual",
	}); err != nil {
		writeError(w, http.StatusInternalServerError, "update_manifest_failed", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"ok":   true,
		"name": name,
		"path": relPath,
		"size": []int{cfg.Width, cfg.Height},
	})
}

func (s *Service) handlePutRecipes(w http.ResponseWriter, r *http.Request) {
	if !s.requireRepoWrite(w, r) {
		return
	}
	var recipes []workbenchRecipe
	if err := decodeJSON(w, r, &recipes); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	for _, rec := range recipes {
		if strings.TrimSpace(rec.Key) == "" || strings.TrimSpace(rec.Name) == "" {
			writeError(w, http.StatusBadRequest, "invalid_recipe", "recipe key and name are required")
			return
		}
		if len(rec.Inputs) == 0 {
			writeError(w, http.StatusBadRequest, "invalid_recipe_inputs", "recipe must have at least one input")
			return
		}
		for _, in := range rec.Inputs {
			if strings.TrimSpace(in.Item) == "" || in.Count <= 0 {
				writeError(w, http.StatusBadRequest, "invalid_recipe_input", "recipe input item and count > 0 required")
				return
			}
		}
		if strings.TrimSpace(rec.Output.Item) == "" || rec.Output.Count <= 0 {
			writeError(w, http.StatusBadRequest, "invalid_recipe_output", "recipe output item and count > 0 required")
			return
		}
	}
	if err := writeAtomicJSON(filepath.Join(s.root, "data", "recipes.json"), recipes); err != nil {
		writeError(w, http.StatusInternalServerError, "write_recipes_failed", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "count": len(recipes)})
}

func (s *Service) handleLaunchWorkbench(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	var req struct {
		Target    string `json:"target"`
		ProjectID string `json:"project_id,omitempty"`
		Map       string `json:"map,omitempty"`
		MapKey    string `json:"map_key,omitempty"`
		ResetSave bool   `json:"reset_save,omitempty"`
	}
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}

	var subcmd string
	var label string
	switch req.Target {
	case "editor":
		subcmd = "editor"
		label = "Godot 编辑工作台"
	case "play":
		subcmd = "start"
		label = "游戏前端"
	default:
		writeError(w, http.StatusBadRequest, "invalid_target", "target must be 'editor' or 'play'")
		return
	}

	args := []string{filepath.Join(s.root, "scripts", "launcher.py"), subcmd, "--keep-backend"}
	mapKey := strings.TrimSpace(req.Map)
	if alt := strings.TrimSpace(req.MapKey); alt != "" {
		if mapKey != "" && mapKey != alt {
			writeError(w, http.StatusBadRequest, "invalid_map", "conflicting map and map_key values")
			return
		}
		mapKey = alt
	}
	if mapKey != "" {
		if !validSlugRe.MatchString(mapKey) {
			writeError(w, http.StatusBadRequest, "invalid_map", "map key must match ^[a-z0-9_]+$")
			return
		}
		args = append(args, "--map", mapKey)
	}
	if req.ResetSave {
		args = append(args, "--reset-save")
	}
	if pid := strings.TrimSpace(req.ProjectID); pid != "" && pid != "__repo__" && s.projectResolver != nil {
		if projPath, ok := s.projectResolver(pid); ok && strings.TrimSpace(projPath) != "" {
			args = append(args, "--project-dir", projPath)
		}
	}

	cmd := exec.Command("/usr/bin/python3", args...)
	cmd.Dir = s.root
	cmd.Env = append(os.Environ(), "EG_REUSE_BACKEND=1")
	cmd.SysProcAttr = &syscall.SysProcAttr{Setsid: true}
	var stderr bytes.Buffer
	cmd.Stderr = &stderr
	if err := cmd.Start(); err != nil {
		writeError(w, http.StatusInternalServerError, "launch_failed", err.Error())
		return
	}
	go func() {
		if err := cmd.Wait(); err != nil {
			s.logger.Warn("launcher exited with error", "target", req.Target, "err", err, "stderr", strings.TrimSpace(stderr.String()))
		}
	}()

	writeJSON(w, http.StatusAccepted, map[string]any{
		"ok":      true,
		"target":  req.Target,
		"message": "正在启动" + label + "...",
	})
}

func writeAtomicJSON(path string, v any) error {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	raw, err := json.MarshalIndent(v, "", "  ")
	if err != nil {
		return err
	}
	raw = append(raw, '\n')
	return writeAtomicBytes(path, raw)
}

func writeAtomicBytes(path string, data []byte) error {
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	tmp, err := os.CreateTemp(dir, filepath.Base(path)+".tmp-*")
	if err != nil {
		return err
	}
	tmpName := tmp.Name()
	cleanup := true
	defer func() {
		if cleanup {
			_ = os.Remove(tmpName)
		}
	}()
	if _, err := tmp.Write(data); err != nil {
		_ = tmp.Close()
		return err
	}
	if err := tmp.Chmod(0o644); err != nil {
		_ = tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	if err := os.Rename(tmpName, path); err != nil {
		return err
	}
	cleanup = false
	return nil
}

func readOptionalJSONArray(path string) []any {
	raw, err := os.ReadFile(path)
	if err != nil {
		return []any{}
	}
	var out []any
	if err := json.Unmarshal(raw, &out); err != nil || out == nil {
		return []any{}
	}
	return out
}

func readOptionalJSONDir(dir string) []any {
	entries, err := os.ReadDir(dir)
	if err != nil {
		return []any{}
	}
	names := make([]string, 0, len(entries))
	for _, e := range entries {
		if !e.IsDir() && strings.HasSuffix(e.Name(), ".json") {
			names = append(names, e.Name())
		}
	}
	sort.Strings(names)
	out := make([]any, 0, len(names))
	for _, name := range names {
		raw, err := os.ReadFile(filepath.Join(dir, name))
		if err != nil {
			continue
		}
		var item any
		if err := json.Unmarshal(raw, &item); err != nil {
			continue
		}
		out = append(out, item)
	}
	return out
}

func (s *Service) readActiveMap() string {
	raw, err := os.ReadFile(filepath.Join(s.root, "data", "workbench.json"))
	if err != nil {
		return ""
	}
	var wb struct {
		ActiveMap string `json:"active_map"`
	}
	if err := json.Unmarshal(raw, &wb); err != nil {
		return ""
	}
	return strings.TrimSpace(wb.ActiveMap)
}

func (s *Service) readManifestArray(field string) []any {
	return readManifestArrayAt(s.root, field)
}

func readManifestArrayAt(root, field string) []any {
	raw, err := os.ReadFile(filepath.Join(root, "assets", "manifest.json"))
	if err != nil {
		return []any{}
	}
	var manifest map[string]any
	if err := json.Unmarshal(raw, &manifest); err != nil {
		return []any{}
	}
	arr, ok := manifest[field].([]any)
	if !ok || arr == nil {
		return []any{}
	}
	return arr
}

func (s *Service) readMergedManifestArray(projPath, field string) []any {
	base := readManifestArrayAt(s.root, field)
	if strings.TrimSpace(projPath) == "" {
		return base
	}
	overlay := readManifestArrayAt(projPath, field)
	if len(overlay) == 0 {
		return base
	}
	out := make([]any, 0, len(base)+len(overlay))
	idxByName := make(map[string]int, len(base)+len(overlay))
	for _, item := range base {
		if m, ok := item.(map[string]any); ok {
			if name := strings.TrimSpace(anyString(m["name"])); name != "" {
				idxByName[name] = len(out)
			}
		}
		out = append(out, item)
	}
	for _, item := range overlay {
		if m, ok := item.(map[string]any); ok {
			if name := strings.TrimSpace(anyString(m["name"])); name != "" {
				if idx, exists := idxByName[name]; exists {
					out[idx] = item
					continue
				}
				idxByName[name] = len(out)
			}
		}
		out = append(out, item)
	}
	return out
}

func probeCreateArt() map[string]any {
	baseURL := strings.TrimRight(strings.TrimSpace(os.Getenv("EG_CREATE_ART_URL")), "/")
	if baseURL == "" {
		baseURL = "http://127.0.0.1:43215"
	}
	res := map[string]any{
		"reachable":            false,
		"url":                  baseURL,
		"extension_connected":  false,
		"browser_connected":    false,
	}
	client := &http.Client{Timeout: 1 * time.Second}
	resp, err := client.Get(baseURL + "/api/health")
	if err != nil {
		return res
	}
	defer resp.Body.Close()
	if resp.StatusCode >= 200 && resp.StatusCode < 300 {
		var body struct {
			OK                 bool `json:"ok"`
			ExtensionConnected bool `json:"extension_connected"`
			BrowserConnected   bool `json:"browser_connected"`
			Extension          *struct {
				Connected bool `json:"connected"`
			} `json:"extension"`
			Browser *struct {
				Connected bool `json:"connected"`
			} `json:"browser"`
		}
		if err := json.NewDecoder(io.LimitReader(resp.Body, 16*1024)).Decode(&body); err == nil {
			res["reachable"] = true
			res["extension_connected"] = body.ExtensionConnected || (body.Extension != nil && body.Extension.Connected)
			res["browser_connected"] = body.BrowserConnected || (body.Browser != nil && body.Browser.Connected)
		}
	}
	return res
}

func probeGodotBridge() map[string]any {
	addr := strings.TrimSpace(os.Getenv("EG_GODOT_BRIDGE_ADDR"))
	if addr == "" {
		addr = "127.0.0.1:18085"
	}
	res := map[string]any{
		"connected": false,
		"addr":      addr,
		"mode":      "tcp",
	}
	conn, err := net.DialTimeout("tcp", addr, 150*time.Millisecond)
	if err == nil {
		_ = conn.Close()
		res["connected"] = true
	}
	return res
}

func (s *Service) findMapPreviewBinary() (string, bool) {
	candidates := []string{
		filepath.Join(s.root, "rust", "target", "debug", "voxel-map-preview"),
		filepath.Join(s.root, "rust", "target", "release", "voxel-map-preview"),
	}
	for _, c := range candidates {
		if info, err := os.Stat(c); err == nil && !info.IsDir() {
			return c, true
		}
	}
	return "", false
}

func validateKeyedRecords(records []map[string]any, kind string) (map[string]struct{}, string, string) {
	seen := make(map[string]struct{}, len(records))
	for _, rec := range records {
		key, _ := rec["key"].(string)
		name, _ := rec["name"].(string)
		key = strings.TrimSpace(key)
		if key == "" || strings.TrimSpace(name) == "" {
			return nil, "invalid_" + kind, kind + " key and name are required"
		}
		if _, dup := seen[key]; dup {
			return nil, "duplicate_" + kind + "_key", "duplicate " + kind + " key: " + key
		}
		seen[key] = struct{}{}
	}
	return seen, "", ""
}

func (s *Service) handlePutItems(w http.ResponseWriter, r *http.Request) {
	if !s.requireRepoWrite(w, r) {
		return
	}
	var items []map[string]any
	if err := decodeJSON(w, r, &items); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	if _, code, msg := validateKeyedRecords(items, "item"); code != "" {
		writeError(w, http.StatusBadRequest, code, msg)
		return
	}
	if err := writeAtomicJSON(filepath.Join(s.root, "data", "items.json"), items); err != nil {
		writeError(w, http.StatusInternalServerError, "write_items_failed", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "count": len(items)})
}

func (s *Service) handlePutEntities(w http.ResponseWriter, r *http.Request) {
	if !s.requireRepoWrite(w, r) {
		return
	}
	var entities []map[string]any
	if err := decodeJSON(w, r, &entities); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	seen, code, msg := validateKeyedRecords(entities, "entity")
	if code != "" {
		writeError(w, http.StatusBadRequest, code, msg)
		return
	}
	if _, ok := seen["player"]; !ok {
		writeError(w, http.StatusBadRequest, "missing_player", "entities.json must keep key='player'")
		return
	}
	if err := writeAtomicJSON(filepath.Join(s.root, "data", "entities.json"), entities); err != nil {
		writeError(w, http.StatusInternalServerError, "write_entities_failed", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "count": len(entities)})
}

func (s *Service) handlePutBiomes(w http.ResponseWriter, r *http.Request) {
	if !s.requireRepoWrite(w, r) {
		return
	}
	var biomes []map[string]any
	if err := decodeJSON(w, r, &biomes); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	if len(biomes) < 1 {
		writeError(w, http.StatusBadRequest, "empty_biomes", "biomes.json must contain at least 1 biome")
		return
	}
	if _, code, msg := validateKeyedRecords(biomes, "biome"); code != "" {
		writeError(w, http.StatusBadRequest, code, msg)
		return
	}
	if err := writeAtomicJSON(filepath.Join(s.root, "data", "biomes.json"), biomes); err != nil {
		writeError(w, http.StatusInternalServerError, "write_biomes_failed", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "count": len(biomes)})
}

func (s *Service) handlePutMap(w http.ResponseWriter, r *http.Request) {
	if !s.requireRepoWrite(w, r) {
		return
	}
	key := r.PathValue("key")
	if !validSlugRe.MatchString(key) {
		writeError(w, http.StatusBadRequest, "invalid_map_key", "map key must match ^[a-z0-9_]+$")
		return
	}
	var preset map[string]any
	if err := decodeJSON(w, r, &preset); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	name, _ := preset["name"].(string)
	if strings.TrimSpace(name) == "" {
		writeError(w, http.StatusBadRequest, "invalid_map", "map name is required")
		return
	}
	preset["key"] = key
	target := filepath.Join(s.root, "data", "maps", key+".json")
	if err := writeAtomicJSON(target, preset); err != nil {
		writeError(w, http.StatusInternalServerError, "write_map_failed", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "key": key})
}

func (s *Service) handleDeleteMap(w http.ResponseWriter, r *http.Request) {
	if !s.requireRepoWrite(w, r) {
		return
	}
	key := r.PathValue("key")
	if !validSlugRe.MatchString(key) {
		writeError(w, http.StatusBadRequest, "invalid_map_key", "map key must match ^[a-z0-9_]+$")
		return
	}
	if key == s.readActiveMap() {
		writeError(w, http.StatusBadRequest, "cannot_delete_active_map", "cannot delete the active map")
		return
	}
	mapsDir := filepath.Join(s.root, "data", "maps")
	entries, err := os.ReadDir(mapsDir)
	if err != nil {
		writeError(w, http.StatusNotFound, "map_not_found", "maps directory not found")
		return
	}
	jsonCount := 0
	for _, e := range entries {
		if !e.IsDir() && strings.HasSuffix(e.Name(), ".json") {
			jsonCount++
		}
	}
	target := filepath.Join(mapsDir, key+".json")
	if _, err := os.Stat(target); os.IsNotExist(err) {
		writeError(w, http.StatusNotFound, "map_not_found", "map not found: "+key)
		return
	}
	if jsonCount <= 1 {
		writeError(w, http.StatusBadRequest, "cannot_delete_last_map", "cannot delete the last remaining map")
		return
	}
	if err := os.Remove(target); err != nil {
		writeError(w, http.StatusInternalServerError, "delete_map_failed", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "deleted": key})
}

func (s *Service) handlePutActiveMap(w http.ResponseWriter, r *http.Request) {
	if !s.requireRepoWrite(w, r) {
		return
	}
	var req struct {
		ActiveMap string `json:"active_map"`
	}
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	key := strings.TrimSpace(req.ActiveMap)
	if !validSlugRe.MatchString(key) {
		writeError(w, http.StatusBadRequest, "invalid_map_key", "active_map must match ^[a-z0-9_]+$")
		return
	}
	mapPath := filepath.Join(s.root, "data", "maps", key+".json")
	if _, err := os.Stat(mapPath); err != nil {
		writeError(w, http.StatusNotFound, "map_not_found", "map not found: "+key)
		return
	}
	wbPath := filepath.Join(s.root, "data", "workbench.json")
	if err := writeAtomicJSON(wbPath, map[string]string{"active_map": key}); err != nil {
		writeError(w, http.StatusInternalServerError, "write_active_map_failed", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "active_map": key})
}

func (s *Service) handlePutStructure(w http.ResponseWriter, r *http.Request) {
	if !s.requireRepoWrite(w, r) {
		return
	}
	key := r.PathValue("key")
	if !validSlugRe.MatchString(key) {
		writeError(w, http.StatusBadRequest, "invalid_structure_key", "structure key must match ^[a-z0-9_]+$")
		return
	}
	var st map[string]any
	if err := decodeJSON(w, r, &st); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	rawSize, ok := st["size"].([]any)
	if !ok || len(rawSize) != 3 {
		writeError(w, http.StatusBadRequest, "invalid_structure_size", "structure size must be [x, y, z]")
		return
	}
	for _, v := range rawSize {
		num, ok := v.(float64)
		if !ok || num < 1 || num > 32 || num != float64(int(num)) {
			writeError(w, http.StatusBadRequest, "invalid_structure_size", "structure dimensions must be integers in 1..=32")
			return
		}
	}
	st["key"] = key
	target := filepath.Join(s.root, "data", "structures", key+".json")
	if err := writeAtomicJSON(target, st); err != nil {
		writeError(w, http.StatusInternalServerError, "write_structure_failed", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "key": key})
}

func (s *Service) handleDeleteStructure(w http.ResponseWriter, r *http.Request) {
	if !s.requireRepoWrite(w, r) {
		return
	}
	key := r.PathValue("key")
	if !validSlugRe.MatchString(key) {
		writeError(w, http.StatusBadRequest, "invalid_structure_key", "structure key must match ^[a-z0-9_]+$")
		return
	}
	target := filepath.Join(s.root, "data", "structures", key+".json")
	if _, err := os.Stat(target); os.IsNotExist(err) {
		writeError(w, http.StatusNotFound, "structure_not_found", "structure not found: "+key)
		return
	}
	if err := os.Remove(target); err != nil {
		writeError(w, http.StatusInternalServerError, "delete_structure_failed", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "deleted": key})
}

func (s *Service) handleSpriteAsset(w http.ResponseWriter, r *http.Request) {
	name := r.PathValue("file")
	if !validBlockAssetRe.MatchString(name) {
		if !s.requireWorkbenchLocal(w, r, false) {
			return
		}
		writeError(w, http.StatusBadRequest, "bad_asset_name", "invalid sprite filename")
		return
	}
	s.serveOverlayAsset(w, r, []string{"assets", "sprites", name}, "image/png")
}

func isPow2(n int) bool {
	return n >= 1 && (n&(n-1)) == 0
}

func isValidSpriteDimensions(w, h int) bool {
	if w == 16 && h == 24 {
		return true
	}
	return isPow2(w) && isPow2(h) && w <= 128 && h <= 128
}

func (s *Service) handlePostSprite(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	name := r.PathValue("name")
	if !validSlugRe.MatchString(name) {
		writeError(w, http.StatusBadRequest, "invalid_sprite_name", "sprite name must match ^[a-z0-9_]+$")
		return
	}

	const maxSpriteBytes = 512 * 1024
	r.Body = http.MaxBytesReader(w, r.Body, maxSpriteBytes)
	body, err := io.ReadAll(r.Body)
	if err != nil {
		writeError(w, http.StatusRequestEntityTooLarge, "payload_too_large", "sprite payload exceeds 512 KiB or could not be read")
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
			writeError(w, http.StatusBadRequest, "invalid_sprite_payload", "expected image/png body or JSON {png_base64}")
			return
		}
		bodyProjectID = payload.ProjectID
		b64 := strings.TrimSpace(payload.PNGBase64)
		if idx := strings.Index(b64, ","); idx != -1 && strings.HasPrefix(b64[:idx], "data:image/png;base64") {
			b64 = b64[idx+1:]
		}
		decoded, err := base64.StdEncoding.DecodeString(b64)
		if err != nil {
			writeError(w, http.StatusBadRequest, "invalid_base64", err.Error())
			return
		}
		rawPNG = decoded
	}

	targetRoot, _, ok := s.resolveRequestTargetRoot(w, r, bodyProjectID, true)
	if !ok {
		return
	}

	cfg, err := png.DecodeConfig(bytes.NewReader(rawPNG))
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_png", "invalid PNG image: "+err.Error())
		return
	}
	if !isValidSpriteDimensions(cfg.Width, cfg.Height) {
		writeError(w, http.StatusBadRequest, "invalid_sprite_dimensions", "sprite must be 16x24 or power-of-2 <= 128x128")
		return
	}

	spriteRelPath := "assets/sprites/" + name + ".png"
	spriteAbsPath := filepath.Join(targetRoot, spriteRelPath)
	if err := writeAtomicBytes(spriteAbsPath, rawPNG); err != nil {
		writeError(w, http.StatusInternalServerError, "write_sprite_failed", err.Error())
		return
	}

	if err := s.upsertManifestSpriteAt(targetRoot, name, spriteRelPath, cfg.Width, cfg.Height); err != nil {
		writeError(w, http.StatusInternalServerError, "update_manifest_failed", err.Error())
		return
	}

	writeJSON(w, http.StatusOK, map[string]any{
		"ok":   true,
		"name": name,
		"path": spriteRelPath,
		"size": []int{cfg.Width, cfg.Height},
	})
}

func (s *Service) handleItemIconAsset(w http.ResponseWriter, r *http.Request) {
	name := r.PathValue("file")
	if !validBlockAssetRe.MatchString(name) {
		if !s.requireWorkbenchLocal(w, r, false) {
			return
		}
		writeError(w, http.StatusBadRequest, "bad_asset_name", "invalid icon filename")
		return
	}
	s.serveOverlayAsset(w, r, []string{"assets", "icons", "items", name}, "image/png")
}

func (s *Service) runCreateArtBridge(w http.ResponseWriter, r *http.Request, args ...string) {
	s.runCreateArtBridgeWithTimeout(w, r, 30*time.Second, args...)
}

func (s *Service) runCreateArtBridgeWithTimeout(w http.ResponseWriter, r *http.Request, timeout time.Duration, args ...string) {
	scriptPath := filepath.Join(s.root, "tools", "assets", "create_art_bridge.py")
	if info, err := os.Stat(scriptPath); err != nil || info.IsDir() {
		writeError(w, http.StatusServiceUnavailable, "bridge_unavailable", "tools/assets/create_art_bridge.py not found")
		return
	}
	_ = http.NewResponseController(w).SetWriteDeadline(time.Now().Add(timeout + 10*time.Second))
	ctx, cancel := context.WithTimeout(r.Context(), timeout)
	defer cancel()

	cmdArgs := append([]string{scriptPath}, args...)
	cmd := exec.CommandContext(ctx, "python3", cmdArgs...)
	cmd.Dir = s.root
	out, err := cmd.CombinedOutput()
	if err != nil {
		if ctx.Err() == context.DeadlineExceeded {
			writeError(w, http.StatusGatewayTimeout, "create_art_bridge_timeout", fmt.Sprintf("create_art_bridge timed out after %s", timeout))
			return
		}
		errMsg := strings.TrimSpace(string(out))
		var parsed struct {
			Error string `json:"error"`
		}
		if json.Unmarshal(bytes.TrimSpace(out), &parsed) == nil && strings.TrimSpace(parsed.Error) != "" {
			errMsg = strings.TrimSpace(parsed.Error)
		}
		writeError(w, http.StatusBadGateway, "create_art_bridge_failed", errMsg)
		return
	}
	var parsed any
	if json.Unmarshal(out, &parsed) == nil {
		writeJSON(w, http.StatusOK, parsed)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"ok":     true,
		"output": strings.TrimSpace(string(out)),
	})
}

func (s *Service) handleArtGaps(w http.ResponseWriter, r *http.Request) {
	targetRoot, isRepo, ok := s.resolveRequestTargetRoot(w, r, "", false)
	if !ok {
		return
	}
	args := []string{"scan", "--root", s.root}
	if !isRepo {
		args = append(args, "--project", targetRoot)
	}
	s.runCreateArtBridge(w, r, args...)
}

func (s *Service) handleArtEnqueue(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	var req struct {
		ProjectID string `json:"project_id"`
		Items     []struct {
			Key    string `json:"key"`
			ID     string `json:"id"`
			Prompt string `json:"prompt"`
		} `json:"items"`
		AssetIDs            []string `json:"asset_ids"`
		IncludePlaceholders bool     `json:"include_placeholders"`
		JobName             string   `json:"job_name"`
	}
	if r.Body != nil {
		body, err := io.ReadAll(io.LimitReader(r.Body, 256*1024))
		if err != nil {
			writeError(w, http.StatusBadRequest, "bad_request", err.Error())
			return
		}
		if len(bytes.TrimSpace(body)) > 0 {
			if err := json.Unmarshal(body, &req); err != nil {
				writeError(w, http.StatusBadRequest, "bad_request", err.Error())
				return
			}
		}
	}
	targetRoot, isRepo, ok := s.resolveRequestTargetRoot(w, r, req.ProjectID, true)
	if !ok {
		return
	}
	var keys []string
	seen := make(map[string]struct{})
	prompts := make(map[string]string)
	addKey := func(k string) {
		k = strings.TrimSpace(k)
		if k == "" {
			return
		}
		if _, ok := seen[k]; !ok {
			seen[k] = struct{}{}
			keys = append(keys, k)
		}
	}
	for _, id := range req.AssetIDs {
		addKey(id)
	}
	for _, item := range req.Items {
		k := item.Key
		if k == "" {
			k = item.ID
		}
		addKey(k)
		if k != "" && strings.TrimSpace(item.Prompt) != "" {
			prompts[strings.TrimSpace(k)] = strings.TrimSpace(item.Prompt)
		}
	}
	args := []string{"enqueue", "--root", s.root}
	if !isRepo {
		args = append(args, "--project", targetRoot)
	}
	if len(keys) > 0 {
		args = append(args, "--asset-ids", strings.Join(keys, ","))
	}
	if len(prompts) > 0 {
		if rawP, err := json.Marshal(prompts); err == nil {
			args = append(args, "--prompts-json", string(rawP))
		}
	}
	if req.IncludePlaceholders {
		args = append(args, "--include-placeholders")
	}
	if jobName := strings.TrimSpace(req.JobName); jobName != "" {
		args = append(args, "--job-name", jobName)
	}
	s.runCreateArtBridge(w, r, args...)
}

func (s *Service) handleArtSync(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	var req struct {
		ProjectID       string `json:"project_id"`
		JobID           string `json:"job_id"`
		AllowUnapproved bool   `json:"allow_unapproved"`
	}
	if r.Body != nil {
		body, err := io.ReadAll(io.LimitReader(r.Body, 256*1024))
		if err != nil {
			writeError(w, http.StatusBadRequest, "bad_request", err.Error())
			return
		}
		if len(bytes.TrimSpace(body)) > 0 {
			if err := json.Unmarshal(body, &req); err != nil {
				writeError(w, http.StatusBadRequest, "bad_request", err.Error())
				return
			}
		}
	}
	targetRoot, isRepo, ok := s.resolveRequestTargetRoot(w, r, req.ProjectID, true)
	if !ok {
		return
	}
	args := []string{"sync", "--root", s.root}
	if !isRepo {
		args = append(args, "--project", targetRoot)
	}
	if jobID := strings.TrimSpace(req.JobID); jobID != "" {
		args = append(args, "--job-id", jobID)
	}
	if req.AllowUnapproved {
		args = append(args, "--allow-unapproved")
	}
	s.runCreateArtBridge(w, r, args...)
}

func (s *Service) handleArtGenerate(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	var req struct {
		ProjectID string `json:"project_id"`
		Item      *struct {
			Key    string `json:"key"`
			ID     string `json:"id"`
			Prompt string `json:"prompt"`
		} `json:"item"`
		AssetID string `json:"asset_id"`
		Prompt  string `json:"prompt"`
		Model   string `json:"model"`
	}
	if r.Body != nil {
		body, err := io.ReadAll(io.LimitReader(r.Body, 256*1024))
		if err != nil {
			writeError(w, http.StatusBadRequest, "bad_request", err.Error())
			return
		}
		if len(bytes.TrimSpace(body)) > 0 {
			if err := json.Unmarshal(body, &req); err != nil {
				writeError(w, http.StatusBadRequest, "bad_request", err.Error())
				return
			}
		}
	}
	targetRoot, isRepo, ok := s.resolveRequestTargetRoot(w, r, req.ProjectID, true)
	if !ok {
		return
	}
	key := strings.TrimSpace(req.AssetID)
	prompt := strings.TrimSpace(req.Prompt)
	if req.Item != nil {
		if key == "" {
			key = strings.TrimSpace(req.Item.Key)
			if key == "" {
				key = strings.TrimSpace(req.Item.ID)
			}
		}
		if prompt == "" {
			prompt = strings.TrimSpace(req.Item.Prompt)
		}
	}
	if key == "" {
		writeError(w, http.StatusBadRequest, "bad_request", "missing asset_id or item.key")
		return
	}
	args := []string{"generate", "--root", s.root}
	if !isRepo {
		args = append(args, "--project", targetRoot)
	}
	args = append(args, "--asset-id", key)
	if prompt != "" {
		args = append(args, "--prompt", prompt)
	}
	if model := strings.TrimSpace(req.Model); model != "" {
		args = append(args, "--model", model)
	}
	s.runCreateArtBridgeWithTimeout(w, r, 160*time.Second, args...)
}

func (s *Service) handleGodotStatus(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, false) {
		return
	}
	status := probeGodotBridge()
	_, gdextErr := os.Stat(filepath.Join(s.root, "rust", "target", "debug", "libvoxel_godot.so"))
	_, godotErr := os.Stat(filepath.Join(s.root, "godot", "project.godot"))
	status["gdext_ready"] = gdextErr == nil
	status["godot_ready"] = godotErr == nil
	writeJSON(w, http.StatusOK, status)
}

func (s *Service) handleGodotReimport(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	var req struct {
		ProjectID string `json:"project_id"`
	}
	if r.Body != nil {
		body, _ := io.ReadAll(io.LimitReader(r.Body, 16*1024))
		if len(bytes.TrimSpace(body)) > 0 {
			_ = json.Unmarshal(body, &req)
		}
	}
	_, isRepo, ok := s.resolveRequestTargetRoot(w, r, req.ProjectID, true)
	if !ok {
		return
	}
	_ = http.NewResponseController(w).SetWriteDeadline(time.Now().Add(95 * time.Second))
	status := probeGodotBridge()
	if connected, _ := status["connected"].(bool); connected {
		addr, _ := status["addr"].(string)
		conn, err := net.DialTimeout("tcp", addr, 2*time.Second)
		if err == nil {
			defer conn.Close()
			_ = conn.SetDeadline(time.Now().Add(5 * time.Second))
			if _, wErr := conn.Write([]byte("{\"op\":\"reimport\",\"args\":{}}\n")); wErr == nil {
				buf := make([]byte, 8192)
				n, rErr := conn.Read(buf)
				if rErr == nil && n > 0 {
					var resp map[string]any
					if json.Unmarshal(bytes.TrimSpace(buf[:n]), &resp) == nil {
						resp["addr"] = addr
						resp["mode"] = "editor"
						writeJSON(w, http.StatusOK, resp)
						return
					}
				}
			}
		}
	}

	if !isRepo {
		writeJSON(w, http.StatusOK, map[string]any{
			"ok":     true,
			"mode":   "project_overlay",
			"status": "overlay_loaded_at_runtime",
		})
		return
	}

	ctx, cancel := context.WithTimeout(r.Context(), 60*time.Second)
	defer cancel()
	cmd := exec.CommandContext(
		ctx,
		"flatpak",
		"run",
		"--filesystem="+s.root,
		"org.godotengine.Godot",
		"--headless",
		"--path",
		filepath.Join(s.root, "godot"),
		"--import",
		"--quit",
	)
	cmd.Dir = s.root
	out, err := cmd.CombinedOutput()
	if err != nil {
		writeError(w, http.StatusInternalServerError, "godot_reimport_failed", strings.TrimSpace(string(out))+"\n"+err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"ok":     true,
		"mode":   "headless",
		"status": "reimported_headless",
	})
}

type manifestSpriteEntry struct {
	Name   string `json:"name"`
	Path   string `json:"path"`
	Size   [2]int `json:"size"`
	Source string `json:"source,omitempty"`
}

func (s *Service) upsertManifestSprite(name, relPath string, w, h int) error {
	return s.upsertManifestSpriteAt(s.root, name, relPath, w, h)
}

func (s *Service) upsertManifestSpriteAt(targetRoot, name, relPath string, w, h int) error {
	manifestPath := filepath.Join(targetRoot, "assets", "manifest.json")
	manifest := map[string]any{
		"textures": []any{},
		"sprites":  []manifestSpriteEntry{},
	}
	if raw, err := os.ReadFile(manifestPath); err == nil {
		if err := json.Unmarshal(raw, &manifest); err != nil {
			return fmt.Errorf("parse manifest.json: %w", err)
		}
	} else if !os.IsNotExist(err) {
		return fmt.Errorf("read manifest.json: %w", err)
	}

	var sprites []manifestSpriteEntry
	if existing, ok := manifest["sprites"]; ok {
		if rawSprites, err := json.Marshal(existing); err == nil {
			_ = json.Unmarshal(rawSprites, &sprites)
		}
	}

	entry := manifestSpriteEntry{
		Name:   name,
		Path:   relPath,
		Size:   [2]int{w, h},
		Source: "manual",
	}
	updated := false
	for i := range sprites {
		if sprites[i].Name == name {
			sprites[i] = entry
			updated = true
			break
		}
	}
	if !updated {
		sprites = append(sprites, entry)
	}
	sort.Slice(sprites, func(i, j int) bool {
		return sprites[i].Name < sprites[j].Name
	})
	manifest["sprites"] = sprites
	return writeAtomicJSON(manifestPath, manifest)
}

func (s *Service) handleMapPreview(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	binPath, ok := s.findMapPreviewBinary()
	if !ok {
		writeError(w, http.StatusServiceUnavailable, "preview_unavailable", "voxel-map-preview binary not built")
		return
	}

	body, err := io.ReadAll(io.LimitReader(r.Body, 2*1024*1024))
	if err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}

	var req struct {
		MapKey  string          `json:"map_key"`
		Preset  json.RawMessage `json:"preset"`
		CenterX *int            `json:"center_x"`
		CenterZ *int            `json:"center_z"`
		Size    *int            `json:"size"`
		Step    *int            `json:"step"`
	}
	var stdinData []byte
	if len(bytes.TrimSpace(body)) > 0 {
		if err := json.Unmarshal(body, &req); err != nil {
			writeError(w, http.StatusBadRequest, "bad_request", err.Error())
			return
		}
		if req.MapKey != "" && !validSlugRe.MatchString(req.MapKey) {
			writeError(w, http.StatusBadRequest, "invalid_map_key", "map_key must match [a-z0-9_-]+")
			return
		}
		if len(bytes.TrimSpace(req.Preset)) > 0 && string(bytes.TrimSpace(req.Preset)) != "null" {
			stdinData = req.Preset
		}
	}

	args := []string{"--data-dir", filepath.Join(s.root, "data")}
	if strings.TrimSpace(req.MapKey) != "" {
		args = append(args, "--map", strings.TrimSpace(req.MapKey))
	}
	if len(stdinData) > 0 {
		args = append(args, "--preset-stdin")
	}
	if req.CenterX != nil {
		args = append(args, "--center-x", strconv.Itoa(*req.CenterX))
	}
	if req.CenterZ != nil {
		args = append(args, "--center-z", strconv.Itoa(*req.CenterZ))
	}
	if req.Size != nil {
		args = append(args, "--size", strconv.Itoa(*req.Size))
	}
	if req.Step != nil {
		args = append(args, "--step", strconv.Itoa(*req.Step))
	}

	ctx, cancel := context.WithTimeout(r.Context(), 5*time.Second)
	defer cancel()

	cmd := exec.CommandContext(ctx, binPath, args...)
	cmd.Dir = s.root
	if len(stdinData) > 0 {
		cmd.Stdin = bytes.NewReader(stdinData)
	}
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr

	if err := cmd.Run(); err != nil {
		if ctx.Err() == context.DeadlineExceeded {
			writeError(w, http.StatusGatewayTimeout, "preview_timeout", "voxel-map-preview timed out after 5s")
			return
		}
		writeError(w, http.StatusInternalServerError, "preview_failed", strings.TrimSpace(stderr.String()))
		return
	}

	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(stdout.Bytes())
}

type Service struct {
	root               string
	stateDir           string
	webFS              fs.FS
	logger             *slog.Logger
	ai                 *workbenchai.Service
	repoModeEnabled    bool
	projectResolver    func(projectID string) (string, bool)
	projectSnapshotter func(projectID, label string) (string, error)
}

func (s *Service) SetProjectSnapshotter(fn func(projectID, label string) (string, error)) {
	s.projectSnapshotter = fn
}

func (s *Service) SetRepoModeEnabled(enabled bool) {
	s.repoModeEnabled = enabled
}

func (s *Service) SetAIService(ai *workbenchai.Service) {
	if ai != nil {
		s.ai = ai
	}
}

func New(root, stateDir string, webFS fs.FS, logger *slog.Logger) *Service {
	if logger == nil {
		logger = slog.New(slog.NewTextHandler(io.Discard, nil))
	}
	return &Service{
		root:     root,
		stateDir: stateDir,
		webFS:    webFS,
		logger:   logger,
		ai:       workbenchai.NewService(stateDir),
	}
}

func writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}

func writeError(w http.ResponseWriter, status int, code, message string) {
	writeJSON(w, status, map[string]any{"error": map[string]any{"code": code, "message": message}})
}

func decodeJSON(w http.ResponseWriter, r *http.Request, dst any) error {
	r.Body = http.MaxBytesReader(w, r.Body, 64<<10)
	dec := json.NewDecoder(r.Body)
	dec.DisallowUnknownFields()
	return dec.Decode(dst)
}
