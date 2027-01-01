package gateway

import (
	"crypto/rand"
	"crypto/subtle"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"log/slog"
	"net/http"
	"strings"
	"sync"
	"time"

	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/auth"
	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/config"
	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/projects"
	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/protocol"
	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/registry"
	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/workbench"
	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/workbenchai"
	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/workspacecards"
)

const maxBodyBytes = 64 << 10 // 64 KiB

type Server struct {
	cfg          config.Config
	store        *registry.Store
	tokens       *auth.TokenService
	logger       *slog.Logger
	mux          *http.ServeMux
	usedNoncesMu sync.Mutex
	usedNonces   map[string]time.Time
}

func NewServer(cfg config.Config, store *registry.Store, tokens *auth.TokenService, logger *slog.Logger) *Server {
	if logger == nil {
		logger = slog.New(slog.NewTextHandler(io.Discard, nil))
	}
	s := &Server{
		cfg:        cfg,
		store:      store,
		tokens:     tokens,
		logger:     logger,
		mux:        http.NewServeMux(),
		usedNonces: make(map[string]time.Time),
	}
	s.registerRoutes()
	return s
}

func (s *Server) Handler() http.Handler {
	return s.withRecover(s.mux)
}

func (s *Server) registerRoutes() {
	s.mux.HandleFunc("GET /healthz", s.handleHealthz)
	s.mux.HandleFunc("POST /api/v1/auth/guest", s.handleGuestAuth)

	s.mux.HandleFunc("POST /api/v1/nodes/register", s.handleRegisterNode)
	s.mux.HandleFunc("POST /api/v1/nodes/{id}/heartbeat", s.handleHeartbeat)
	s.mux.HandleFunc("GET /api/v1/nodes", s.handleListNodes)

	s.mux.HandleFunc("POST /api/v1/rooms", s.handleCreateRoom)
	s.mux.HandleFunc("GET /api/v1/rooms", s.handleListRooms)
	s.mux.HandleFunc("GET /api/v1/rooms/{id}", s.handleGetRoom)
	s.mux.HandleFunc("POST /api/v1/rooms/{id}/join", s.handleJoinRoom)
	s.mux.HandleFunc("POST /api/v1/rooms/{id}/leave", s.handleLeaveRoom)
	s.mux.HandleFunc("DELETE /api/v1/rooms/{id}", s.handleCloseRoom)

	s.mux.HandleFunc("POST /api/v1/tickets/verify", s.handleVerifyTicket)
	wbSvc := workbench.New(s.cfg.WorkbenchRoot, s.cfg.StateDir, workbenchFS, s.logger)
	aiSvc := workbenchai.NewService(s.cfg.StateDir)
	aiSvc.SetRepoModeEnabled(s.cfg.EnableRepoMode)
	wbSvc.SetAIService(aiSvc)
	wbSvc.SetRepoModeEnabled(s.cfg.EnableRepoMode)
	wbSvc.RegisterRoutes(s.mux)
	projectsSvc := projects.NewService(s.cfg.WorkbenchRoot, s.cfg.StateDir, s.logger)
	projectsSvc.RegisterRoutes(s.mux)
	wbSvc.SetProjectResolver(func(id string) (string, bool) {
		rec, ok := projectsSvc.GetProject(id)
		if !ok || rec == nil {
			return "", false
		}
		return rec.Path, true
	})
	wbSvc.SetProjectSnapshotter(func(id, label string) (string, error) {
		meta, err := projectsSvc.CreateSnapshot(id, label)
		if err != nil {
			return "", err
		}
		return meta.ID, nil
	})
	projAdapter := &projectProviderAdapter{svc: projectsSvc}
	aiSvc.RegisterProjectRoutes(s.mux, projAdapter)
	aiSvc.RegisterFileActivityRoutes(s.mux, projAdapter)
	workspacecards.NewService(&workspaceCardsProviderAdapter{svc: projectsSvc}, s.logger).RegisterRoutes(s.mux)
}

type projectProviderAdapter struct {
	svc *projects.Service
}

func (a *projectProviderAdapter) RequireLocal(w http.ResponseWriter, r *http.Request, checkOrigin bool) bool {
	return a.svc.RequireLocal(w, r, checkOrigin)
}

func (a *projectProviderAdapter) GetProject(id string) (workbenchai.ProjectInfo, bool) {
	rec, ok := a.svc.GetProject(id)
	if !ok {
		return workbenchai.ProjectInfo{}, false
	}
	return workbenchai.ProjectInfo{ID: rec.ID, Name: rec.Name, Path: rec.Path}, true
}

func (a *projectProviderAdapter) CreateSnapshot(projectID, label string) (string, error) {
	meta, err := a.svc.CreateSnapshot(projectID, label)
	if err != nil {
		return "", err
	}
	return meta.ID, nil
}

func (a *projectProviderAdapter) RepoRoot() string {
	return a.svc.RepoRoot()
}

type workspaceCardsProviderAdapter struct {
	svc *projects.Service
}

func (a *workspaceCardsProviderAdapter) RequireLocal(w http.ResponseWriter, r *http.Request, checkOrigin bool) bool {
	return a.svc.RequireLocal(w, r, checkOrigin)
}

func (a *workspaceCardsProviderAdapter) GetProject(id string) (workspacecards.ProjectInfo, bool) {
	rec, ok := a.svc.GetProject(id)
	if !ok {
		return workspacecards.ProjectInfo{}, false
	}
	return workspacecards.ProjectInfo{ID: rec.ID, Name: rec.Name, Path: rec.Path}, true
}

func (s *Server) handleHealthz(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string]any{
		"status":            "ok",
		"protocol_version":  protocol.ProtocolVersion,
		"workbench_enabled": s.cfg.WorkbenchRoot != "",
		"repo_mode_enabled": s.cfg.EnableRepoMode,
	})
}

func (s *Server) handleGuestAuth(w http.ResponseWriter, r *http.Request) {
	var req protocol.GuestAuthRequest
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	name := strings.TrimSpace(req.DisplayName)
	if name == "" {
		name = "Guest"
	}
	playerID := "p-" + randomHex(6)
	tok, exp, err := s.tokens.IssueSession(playerID, name, s.cfg.SessionTTL)
	if err != nil {
		writeError(w, http.StatusInternalServerError, "token_error", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, protocol.GuestAuthResponse{
		PlayerID:     playerID,
		DisplayName:  name,
		SessionToken: tok,
		ExpiresAt:    exp,
	})
}

func (s *Server) handleRegisterNode(w http.ResponseWriter, r *http.Request) {
	if !s.authorizeNode(r) {
		writeError(w, http.StatusUnauthorized, "unauthorized", "invalid node token")
		return
	}
	var req protocol.RegisterNodeRequest
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	info, err := s.store.RegisterNode(req)
	if err != nil {
		writeStoreError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, info)
}

func (s *Server) handleHeartbeat(w http.ResponseWriter, r *http.Request) {
	if !s.authorizeNode(r) {
		writeError(w, http.StatusUnauthorized, "unauthorized", "invalid node token")
		return
	}
	nodeID := r.PathValue("id")
	var req protocol.HeartbeatRequest
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	info, err := s.store.Heartbeat(nodeID, req)
	if err != nil {
		writeStoreError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, info)
}

func (s *Server) handleListNodes(w http.ResponseWriter, _ *http.Request) {
	writeJSON(w, http.StatusOK, map[string]any{
		"nodes": s.store.ListNodes(),
	})
}

func (s *Server) handleCreateRoom(w http.ResponseWriter, r *http.Request) {
	claims, ok := s.requirePlayerSession(w, r)
	if !ok {
		return
	}
	var req protocol.CreateRoomRequest
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	room, err := s.store.CreateRoom(claims.Subject, req)
	if err != nil {
		writeStoreError(w, err)
		return
	}
	writeJSON(w, http.StatusCreated, room)
}

func (s *Server) handleListRooms(w http.ResponseWriter, r *http.Request) {
	onlyOpen := r.URL.Query().Get("open") == "true"
	writeJSON(w, http.StatusOK, map[string]any{
		"rooms": s.store.ListRooms(onlyOpen),
	})
}

func (s *Server) handleGetRoom(w http.ResponseWriter, r *http.Request) {
	roomID := r.PathValue("id")
	room, err := s.store.GetRoom(roomID)
	if err != nil {
		writeStoreError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, room)
}

func (s *Server) handleJoinRoom(w http.ResponseWriter, r *http.Request) {
	claims, ok := s.requirePlayerSession(w, r)
	if !ok {
		return
	}
	roomID := r.PathValue("id")
	var req protocol.JoinRoomRequest
	if r.ContentLength != 0 {
		if err := decodeJSON(w, r, &req); err != nil {
			writeError(w, http.StatusBadRequest, "bad_request", err.Error())
			return
		}
	}

	room, err := s.store.ReservePlayerSlot(roomID, claims.Subject)
	if err != nil {
		writeStoreError(w, err)
		return
	}

	playerName := strings.TrimSpace(req.PlayerName)
	if playerName == "" {
		playerName = claims.DisplayName
	}
	role := "player"
	if room.HostPlayerID == claims.Subject {
		role = "host"
	}

	tok, exp, err := s.tokens.IssueJoinTicket(auth.JoinTicketClaims{
		PlayerID:        claims.Subject,
		PlayerName:      playerName,
		RoomID:          room.ID,
		NodeID:          room.NodeID,
		Role:            role,
		ProtocolVersion: protocol.ProtocolVersion,
		Nonce:           randomHex(8),
	}, s.cfg.JoinTicketTTL)
	if err != nil {
		_, _ = s.store.ReleasePlayerSlot(roomID, claims.Subject)
		writeError(w, http.StatusInternalServerError, "token_error", err.Error())
		return
	}

	writeJSON(w, http.StatusOK, protocol.JoinTicketResponse{
		RoomID:          room.ID,
		NodeID:          room.NodeID,
		NodeAddr:        room.NodeAddr,
		ProtocolVersion: protocol.ProtocolVersion,
		JoinToken:       tok,
		ExpiresAt:       exp,
	})
}

func (s *Server) handleLeaveRoom(w http.ResponseWriter, r *http.Request) {
	claims, ok := s.requirePlayerSession(w, r)
	if !ok {
		return
	}
	roomID := r.PathValue("id")
	room, err := s.store.ReleasePlayerSlot(roomID, claims.Subject)
	if err != nil {
		writeStoreError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, room)
}

func (s *Server) handleCloseRoom(w http.ResponseWriter, r *http.Request) {
	claims, ok := s.requirePlayerSession(w, r)
	if !ok {
		return
	}
	roomID := r.PathValue("id")
	if err := s.store.CloseRoom(roomID, claims.Subject); err != nil {
		writeStoreError(w, err)
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"closed": true, "room_id": roomID})
}

func (s *Server) handleVerifyTicket(w http.ResponseWriter, r *http.Request) {
	if !s.authorizeNode(r) {
		writeError(w, http.StatusUnauthorized, "unauthorized", "invalid node token")
		return
	}
	var req protocol.VerifyTicketRequest
	if err := decodeJSON(w, r, &req); err != nil {
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
		return
	}
	claims, err := s.tokens.VerifyJoinTicket(req.JoinToken)
	if err != nil {
		writeJSON(w, http.StatusOK, protocol.VerifyTicketResponse{
			Valid:  false,
			Reason: err.Error(),
		})
		return
	}
	if req.ExpectedRoomID != "" && claims.RoomID != req.ExpectedRoomID {
		writeJSON(w, http.StatusOK, protocol.VerifyTicketResponse{
			Valid:  false,
			Reason: "room_id mismatch",
		})
		return
	}
	if req.ExpectedNodeID != "" && claims.NodeID != req.ExpectedNodeID {
		writeJSON(w, http.StatusOK, protocol.VerifyTicketResponse{
			Valid:  false,
			Reason: "node_id mismatch",
		})
		return
	}
	if claims.Nonce != "" {
		now := time.Now().UTC()
		s.usedNoncesMu.Lock()
		for k, exp := range s.usedNonces {
			if now.After(exp) {
				delete(s.usedNonces, k)
			}
		}
		if _, used := s.usedNonces[claims.Nonce]; used {
			s.usedNoncesMu.Unlock()
			writeJSON(w, http.StatusOK, protocol.VerifyTicketResponse{
				Valid:  false,
				Reason: "ticket already used",
			})
			return
		}
		exp := now.Add(s.cfg.JoinTicketTTL)
		if claims.ExpiresAt > 0 {
			exp = time.Unix(claims.ExpiresAt, 0).UTC()
		}
		s.usedNonces[claims.Nonce] = exp
		s.usedNoncesMu.Unlock()
	}
	writeJSON(w, http.StatusOK, protocol.VerifyTicketResponse{
		Valid:      true,
		PlayerID:   claims.PlayerID,
		PlayerName: claims.PlayerName,
		RoomID:     claims.RoomID,
		NodeID:     claims.NodeID,
		Role:       claims.Role,
	})
}

func (s *Server) authorizeNode(r *http.Request) bool {
	if s.cfg.NodeAuthToken == "" {
		return true
	}
	tok := bearerToken(r)
	return subtle.ConstantTimeCompare([]byte(tok), []byte(s.cfg.NodeAuthToken)) == 1
}

func (s *Server) requirePlayerSession(w http.ResponseWriter, r *http.Request) (auth.SessionClaims, bool) {
	tok := bearerToken(r)
	if tok == "" {
		writeError(w, http.StatusUnauthorized, "unauthorized", "missing bearer token")
		return auth.SessionClaims{}, false
	}
	claims, err := s.tokens.VerifySession(tok)
	if err != nil {
		writeError(w, http.StatusUnauthorized, "unauthorized", err.Error())
		return auth.SessionClaims{}, false
	}
	return claims, true
}

func (s *Server) withRecover(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		defer func() {
			if rec := recover(); rec != nil {
				s.logger.Error("http panic recovered", "panic", rec, "path", r.URL.Path)
				writeError(w, http.StatusInternalServerError, "internal_error", "internal server error")
			}
		}()
		next.ServeHTTP(w, r)
	})
}

func bearerToken(r *http.Request) string {
	raw := r.Header.Get("Authorization")
	if len(raw) > 7 && strings.EqualFold(raw[:7], "Bearer ") {
		return strings.TrimSpace(raw[7:])
	}
	return ""
}

func decodeJSON(w http.ResponseWriter, r *http.Request, dst any) error {
	r.Body = http.MaxBytesReader(w, r.Body, maxBodyBytes)
	dec := json.NewDecoder(r.Body)
	dec.DisallowUnknownFields()
	if err := dec.Decode(dst); err != nil {
		return err
	}
	if err := dec.Decode(&struct{}{}); err != io.EOF {
		return errors.New("unexpected trailing JSON content")
	}
	return nil
}

func writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}

func writeError(w http.ResponseWriter, status int, code, msg string) {
	writeJSON(w, status, protocol.ErrorResponse{
		Error: msg,
		Code:  code,
	})
}

func writeStoreError(w http.ResponseWriter, err error) {
	switch {
	case errors.Is(err, registry.ErrInvalidInput), errors.Is(err, registry.ErrProtocolMismatch):
		writeError(w, http.StatusBadRequest, "bad_request", err.Error())
	case errors.Is(err, registry.ErrNodeNotFound), errors.Is(err, registry.ErrRoomNotFound):
		writeError(w, http.StatusNotFound, "not_found", err.Error())
	case errors.Is(err, registry.ErrForbidden):
		writeError(w, http.StatusForbidden, "forbidden", err.Error())
	case errors.Is(err, registry.ErrRoomFull), errors.Is(err, registry.ErrRoomUnavailable):
		writeError(w, http.StatusConflict, "conflict", err.Error())
	case errors.Is(err, registry.ErrNoHealthyNode):
		writeError(w, http.StatusServiceUnavailable, "no_healthy_node", err.Error())
	default:
		writeError(w, http.StatusInternalServerError, "internal_error", err.Error())
	}
}

func randomHex(nBytes int) string {
	buf := make([]byte, nBytes)
	if _, err := rand.Read(buf); err != nil {
		return "000000"
	}
	return hex.EncodeToString(buf)
}
