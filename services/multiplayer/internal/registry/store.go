package registry

import (
	"crypto/rand"
	"encoding/hex"
	"errors"
	"sort"
	"strings"
	"sync"
	"time"

	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/protocol"
)

var (
	ErrNodeNotFound     = errors.New("node not found")
	ErrRoomNotFound     = errors.New("room not found")
	ErrNoHealthyNode    = errors.New("no healthy node available")
	ErrRoomFull         = errors.New("room is full")
	ErrRoomUnavailable  = errors.New("room is unavailable")
	ErrForbidden        = errors.New("forbidden")
	ErrProtocolMismatch = errors.New("protocol version mismatch")
	ErrInvalidInput     = errors.New("invalid input")
)

type roomEntry struct {
	info       protocol.RoomInfo
	players    map[string]struct{}
	offlinedAt time.Time
}

type Store struct {
	mu    sync.RWMutex
	nowFn func() time.Time
	nodes map[string]protocol.NodeInfo
	rooms map[string]*roomEntry
}

func NewStore(nowFn func() time.Time) *Store {
	if nowFn == nil {
		nowFn = time.Now
	}
	return &Store{
		nowFn: nowFn,
		nodes: make(map[string]protocol.NodeInfo),
		rooms: make(map[string]*roomEntry),
	}
}

func (s *Store) RegisterNode(req protocol.RegisterNodeRequest) (protocol.NodeInfo, error) {
	if strings.TrimSpace(req.ID) == "" || strings.TrimSpace(req.PublicAddr) == "" {
		return protocol.NodeInfo{}, ErrInvalidInput
	}
	if req.ProtocolVersion != protocol.ProtocolVersion {
		return protocol.NodeInfo{}, ErrProtocolMismatch
	}
	if req.MaxRooms <= 0 || req.MaxPlayers <= 0 {
		return protocol.NodeInfo{}, ErrInvalidInput
	}
	region := strings.TrimSpace(req.Region)
	if region == "" {
		region = "local"
	}

	s.mu.Lock()
	defer s.mu.Unlock()

	now := s.nowFn().UTC()
	existing := s.nodes[req.ID]
	info := protocol.NodeInfo{
		ID:              req.ID,
		PublicAddr:      req.PublicAddr,
		Region:          region,
		ProtocolVersion: req.ProtocolVersion,
		MaxRooms:        req.MaxRooms,
		MaxPlayers:      req.MaxPlayers,
		ActiveRooms:     existing.ActiveRooms,
		ActivePlayers:   existing.ActivePlayers,
		TickMs:          existing.TickMs,
		Status:          protocol.NodeOnline,
		LastHeartbeat:   now,
	}
	s.nodes[req.ID] = info
	return info, nil
}

func (s *Store) Heartbeat(nodeID string, req protocol.HeartbeatRequest) (protocol.NodeInfo, error) {
	s.mu.Lock()
	defer s.mu.Unlock()

	node, ok := s.nodes[nodeID]
	if !ok {
		return protocol.NodeInfo{}, ErrNodeNotFound
	}
	node.ActiveRooms = req.ActiveRooms
	node.ActivePlayers = req.ActivePlayers
	node.TickMs = req.TickMs
	node.LastHeartbeat = s.nowFn().UTC()
	if req.Draining {
		node.Status = protocol.NodeDraining
	} else {
		node.Status = protocol.NodeOnline
	}
	s.nodes[nodeID] = node
	return node, nil
}

func (s *Store) ListNodes() []protocol.NodeInfo {
	s.mu.RLock()
	defer s.mu.RUnlock()

	out := make([]protocol.NodeInfo, 0, len(s.nodes))
	for _, n := range s.nodes {
		out = append(out, n)
	}
	sort.Slice(out, func(i, j int) bool {
		return out[i].ID < out[j].ID
	})
	return out
}

func (s *Store) CreateRoom(hostPlayerID string, req protocol.CreateRoomRequest) (protocol.RoomInfo, error) {
	name := strings.TrimSpace(req.Name)
	if name == "" || strings.TrimSpace(hostPlayerID) == "" {
		return protocol.RoomInfo{}, ErrInvalidInput
	}
	dim := strings.TrimSpace(req.Dimension)
	if dim == "" {
		dim = protocol.DefaultDimension
	}
	maxPlayers := req.MaxPlayers
	if maxPlayers <= 0 {
		maxPlayers = 8
	}
	if maxPlayers > 64 {
		maxPlayers = 64
	}

	s.mu.Lock()
	defer s.mu.Unlock()

	best, ok := s.pickBestNodeLocked(strings.TrimSpace(req.Region))
	if !ok {
		return protocol.RoomInfo{}, ErrNoHealthyNode
	}

	roomID := "room-" + randomHex(6)
	now := s.nowFn().UTC()
	info := protocol.RoomInfo{
		ID:              roomID,
		Name:            name,
		HostPlayerID:    hostPlayerID,
		NodeID:          best.ID,
		NodeAddr:        best.PublicAddr,
		Seed:            req.Seed,
		Dimension:       dim,
		MapPreset:       strings.TrimSpace(req.MapPreset),
		ProtocolVersion: protocol.ProtocolVersion,
		MaxPlayers:      maxPlayers,
		CurrentPlayers:  0,
		Status:          protocol.RoomOpen,
		CreatedAt:       now,
	}
	s.rooms[roomID] = &roomEntry{
		info:    info,
		players: make(map[string]struct{}),
	}

	best.ActiveRooms++
	s.nodes[best.ID] = best
	return info, nil
}

func (s *Store) ListRooms(onlyOpen bool) []protocol.RoomInfo {
	s.mu.RLock()
	defer s.mu.RUnlock()

	out := make([]protocol.RoomInfo, 0, len(s.rooms))
	for _, r := range s.rooms {
		if onlyOpen && r.info.Status != protocol.RoomOpen {
			continue
		}
		out = append(out, r.info)
	}
	sort.Slice(out, func(i, j int) bool {
		if !out[i].CreatedAt.Equal(out[j].CreatedAt) {
			return out[i].CreatedAt.After(out[j].CreatedAt)
		}
		return out[i].ID < out[j].ID
	})
	return out
}

func (s *Store) GetRoom(roomID string) (protocol.RoomInfo, error) {
	s.mu.RLock()
	defer s.mu.RUnlock()

	entry, ok := s.rooms[roomID]
	if !ok {
		return protocol.RoomInfo{}, ErrRoomNotFound
	}
	return entry.info, nil
}

func (s *Store) ReservePlayerSlot(roomID, playerID string) (protocol.RoomInfo, error) {
	s.mu.Lock()
	defer s.mu.Unlock()

	entry, ok := s.rooms[roomID]
	if !ok {
		return protocol.RoomInfo{}, ErrRoomNotFound
	}
	if entry.info.Status == protocol.RoomOffline || entry.info.Status == protocol.RoomClosing {
		return protocol.RoomInfo{}, ErrRoomUnavailable
	}
	if _, already := entry.players[playerID]; already {
		return entry.info, nil
	}
	if len(entry.players) >= entry.info.MaxPlayers {
		return protocol.RoomInfo{}, ErrRoomFull
	}

	entry.players[playerID] = struct{}{}
	entry.info.CurrentPlayers = len(entry.players)
	if entry.info.CurrentPlayers >= entry.info.MaxPlayers {
		entry.info.Status = protocol.RoomFull
	}
	if node, exists := s.nodes[entry.info.NodeID]; exists {
		node.ActivePlayers++
		s.nodes[node.ID] = node
	}
	return entry.info, nil
}

func (s *Store) ReleasePlayerSlot(roomID, playerID string) (protocol.RoomInfo, error) {
	s.mu.Lock()
	defer s.mu.Unlock()

	entry, ok := s.rooms[roomID]
	if !ok {
		return protocol.RoomInfo{}, ErrRoomNotFound
	}
	if _, present := entry.players[playerID]; present {
		delete(entry.players, playerID)
		entry.info.CurrentPlayers = len(entry.players)
		if entry.info.Status == protocol.RoomFull && entry.info.CurrentPlayers < entry.info.MaxPlayers {
			entry.info.Status = protocol.RoomOpen
		}
		if node, exists := s.nodes[entry.info.NodeID]; exists && node.ActivePlayers > 0 {
			node.ActivePlayers--
			s.nodes[node.ID] = node
		}
	}
	return entry.info, nil
}

func (s *Store) CloseRoom(roomID, requesterPlayerID string) error {
	s.mu.Lock()
	defer s.mu.Unlock()

	entry, ok := s.rooms[roomID]
	if !ok {
		return ErrRoomNotFound
	}
	if requesterPlayerID != "" && entry.info.HostPlayerID != requesterPlayerID {
		return ErrForbidden
	}

	if node, exists := s.nodes[entry.info.NodeID]; exists {
		if node.ActiveRooms > 0 {
			node.ActiveRooms--
		}
		if node.ActivePlayers >= entry.info.CurrentPlayers {
			node.ActivePlayers -= entry.info.CurrentPlayers
		} else {
			node.ActivePlayers = 0
		}
		s.nodes[node.ID] = node
	}
	delete(s.rooms, roomID)
	return nil
}

func (s *Store) SweepStaleNodes(ttl time.Duration) ([]string, []string) {
	s.mu.Lock()
	defer s.mu.Unlock()

	now := s.nowFn().UTC()
	var evictedNodes []string
	var offlinedRooms []string

	for id, node := range s.nodes {
		if node.Status != protocol.NodeOffline && now.Sub(node.LastHeartbeat) > ttl {
			node.Status = protocol.NodeOffline
			s.nodes[id] = node
			evictedNodes = append(evictedNodes, id)
		}
	}

	if len(evictedNodes) > 0 {
		offlineSet := make(map[string]struct{}, len(evictedNodes))
		for _, id := range evictedNodes {
			offlineSet[id] = struct{}{}
		}
		for roomID, entry := range s.rooms {
			if _, dead := offlineSet[entry.info.NodeID]; dead && entry.info.Status != protocol.RoomOffline {
				entry.info.Status = protocol.RoomOffline
				entry.offlinedAt = now
				offlinedRooms = append(offlinedRooms, roomID)
			}
		}
	}

	pruneAfter := 2 * ttl
	for id, node := range s.nodes {
		if node.Status == protocol.NodeOffline && now.Sub(node.LastHeartbeat) > pruneAfter {
			delete(s.nodes, id)
		}
	}
	for roomID, entry := range s.rooms {
		if entry.info.Status == protocol.RoomOffline && !entry.offlinedAt.IsZero() && now.Sub(entry.offlinedAt) > pruneAfter {
			delete(s.rooms, roomID)
		}
	}

	sort.Strings(evictedNodes)
	sort.Strings(offlinedRooms)
	return evictedNodes, offlinedRooms
}

func (s *Store) pickBestNodeLocked(preferredRegion string) (protocol.NodeInfo, bool) {
	var candidates []protocol.NodeInfo
	for _, n := range s.nodes {
		if n.Status != protocol.NodeOnline {
			continue
		}
		if n.ProtocolVersion != protocol.ProtocolVersion {
			continue
		}
		if n.ActiveRooms >= n.MaxRooms || n.ActivePlayers >= n.MaxPlayers {
			continue
		}
		candidates = append(candidates, n)
	}
	if len(candidates) == 0 {
		return protocol.NodeInfo{}, false
	}

	sort.Slice(candidates, func(i, j int) bool {
		a, b := candidates[i], candidates[j]
		if preferredRegion != "" {
			aMatch := a.Region == preferredRegion
			bMatch := b.Region == preferredRegion
			if aMatch != bMatch {
				return aMatch
			}
		}
		if a.ActivePlayers != b.ActivePlayers {
			return a.ActivePlayers < b.ActivePlayers
		}
		if a.ActiveRooms != b.ActiveRooms {
			return a.ActiveRooms < b.ActiveRooms
		}
		if a.TickMs != b.TickMs {
			return a.TickMs < b.TickMs
		}
		return a.ID < b.ID
	})

	return candidates[0], true
}

func randomHex(nBytes int) string {
	buf := make([]byte, nBytes)
	if _, err := rand.Read(buf); err != nil {
		return "000000"
	}
	return hex.EncodeToString(buf)
}
