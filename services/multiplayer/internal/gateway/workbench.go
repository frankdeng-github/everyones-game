package gateway

import (
	"embed"
	"encoding/json"
	"io/fs"
	"net"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
)

//go:embed web/*
var workbenchFS embed.FS

var validBlockAssetRe = regexp.MustCompile(`^[a-z0-9_]+\.png$`)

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

func (s *Server) registerWorkbenchRoutes() {
	s.mux.HandleFunc("GET /{$}", s.handleWorkbenchIndex)
	s.mux.HandleFunc("GET /favicon.ico", s.handleWorkbenchFavicon)
	s.mux.HandleFunc("GET /static/{file}", s.handleWorkbenchStatic)
	s.mux.HandleFunc("GET /assets/blocks/{file}", s.handleBlockAsset)

	s.mux.HandleFunc("GET /api/v1/workbench/catalog", s.handleGetCatalog)
	s.mux.HandleFunc("PUT /api/v1/workbench/blocks", s.handlePutBlocks)
	s.mux.HandleFunc("PUT /api/v1/workbench/recipes", s.handlePutRecipes)
	s.mux.HandleFunc("POST /api/v1/workbench/launch", s.handleLaunchWorkbench)

	s.mux.HandleFunc("GET /api/v1/workbench/runtimes", s.handleGetRuntimes)
	s.mux.HandleFunc("GET /api/v1/workbench/sessions", s.handleGetSessions)
	s.mux.HandleFunc("POST /api/v1/workbench/chat/stream", s.handleChatStream)
	s.mux.HandleFunc("POST /api/v1/workbench/chat/abort", s.handleChatAbort)
	s.mux.HandleFunc("POST /api/v1/workbench/verify", s.handleRunVerify)
}

func (s *Server) handleWorkbenchIndex(w http.ResponseWriter, _ *http.Request) {
	data, err := fs.ReadFile(workbenchFS, "web/index.html")
	if err != nil {
		http.NotFound(w, nil)
		return
	}
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(data)
}

func (s *Server) handleWorkbenchFavicon(w http.ResponseWriter, _ *http.Request) {
	data, err := fs.ReadFile(workbenchFS, "web/favicon.svg")
	if err != nil {
		http.NotFound(w, nil)
		return
	}
	w.Header().Set("Content-Type", "image/svg+xml; charset=utf-8")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(data)
}

func (s *Server) handleWorkbenchStatic(w http.ResponseWriter, r *http.Request) {
	name := r.PathValue("file")
	var contentType string
	switch name {
	case "styles.css":
		contentType = "text/css; charset=utf-8"
	case "app.js":
		contentType = "application/javascript; charset=utf-8"
	default:
		http.NotFound(w, r)
		return
	}
	data, err := fs.ReadFile(workbenchFS, "web/"+name)
	if err != nil {
		http.NotFound(w, r)
		return
	}
	w.Header().Set("Content-Type", contentType)
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(data)
}

func (s *Server) requireWorkbenchLocal(w http.ResponseWriter, r *http.Request, checkOrigin bool) bool {
	if s.cfg.WorkbenchRoot == "" {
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

func isLoopbackRequest(r *http.Request) bool {
	host, _, err := net.SplitHostPort(strings.TrimSpace(r.RemoteAddr))
	if err != nil {
		host = strings.TrimSpace(r.RemoteAddr)
	}
	ip := net.ParseIP(host)
	return ip != nil && ip.IsLoopback()
}

func (s *Server) handleBlockAsset(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, false) {
		return
	}
	name := r.PathValue("file")
	if !validBlockAssetRe.MatchString(name) {
		writeError(w, http.StatusBadRequest, "bad_asset_name", "invalid block texture filename")
		return
	}
	target := filepath.Join(s.cfg.WorkbenchRoot, "assets", "textures", "blocks", name)
	data, err := os.ReadFile(target)
	if err != nil {
		http.NotFound(w, r)
		return
	}
	w.Header().Set("Content-Type", "image/png")
	w.WriteHeader(http.StatusOK)
	_, _ = w.Write(data)
}

func (s *Server) handleGetCatalog(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, false) {
		return
	}
	blocksRaw, err := os.ReadFile(filepath.Join(s.cfg.WorkbenchRoot, "data", "blocks.json"))
	if err != nil {
		writeError(w, http.StatusInternalServerError, "read_blocks_failed", err.Error())
		return
	}
	recipesRaw, err := os.ReadFile(filepath.Join(s.cfg.WorkbenchRoot, "data", "recipes.json"))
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

	_, gdextErr := os.Stat(filepath.Join(s.cfg.WorkbenchRoot, "rust", "target", "debug", "libvoxel_gdext.so"))
	_, godotErr := os.Stat(filepath.Join(s.cfg.WorkbenchRoot, "godot", "project.godot"))

	writeJSON(w, http.StatusOK, map[string]any{
		"workbench_root": s.cfg.WorkbenchRoot,
		"gdext_ready":    gdextErr == nil,
		"godot_ready":    godotErr == nil,
		"blocks":         blocks,
		"recipes":        recipes,
	})
}

func (s *Server) handlePutBlocks(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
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

	if err := writeAtomicJSON(filepath.Join(s.cfg.WorkbenchRoot, "data", "blocks.json"), blocks); err != nil {
		writeError(w, http.StatusInternalServerError, "write_blocks_failed", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "count": len(blocks)})
}

func (s *Server) handlePutRecipes(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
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
	if err := writeAtomicJSON(filepath.Join(s.cfg.WorkbenchRoot, "data", "recipes.json"), recipes); err != nil {
		writeError(w, http.StatusInternalServerError, "write_recipes_failed", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "count": len(recipes)})
}

func (s *Server) handleLaunchWorkbench(w http.ResponseWriter, r *http.Request) {
	if !s.requireWorkbenchLocal(w, r, true) {
		return
	}
	var req struct {
		Target string `json:"target"`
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

	launcherPath := filepath.Join(s.cfg.WorkbenchRoot, "scripts", "launcher.py")
	cmd := exec.Command("/usr/bin/python3", launcherPath, subcmd, "--keep-backend")
	cmd.Dir = s.cfg.WorkbenchRoot
	if err := cmd.Start(); err != nil {
		writeError(w, http.StatusInternalServerError, "launch_failed", err.Error())
		return
	}
	go func() {
		_ = cmd.Wait()
	}()

	writeJSON(w, http.StatusAccepted, map[string]any{
		"ok":      true,
		"target":  req.Target,
		"message": "正在启动" + label + "...",
	})
}

func writeAtomicJSON(path string, v any) error {
	raw, err := json.MarshalIndent(v, "", "  ")
	if err != nil {
		return err
	}
	raw = append(raw, '\n')
	tmp := path + ".tmp"
	if err := os.WriteFile(tmp, raw, 0o644); err != nil {
		return err
	}
	return os.Rename(tmp, path)
}
