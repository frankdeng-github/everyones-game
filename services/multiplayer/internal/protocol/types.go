package protocol

import "time"

// ProtocolVersion matches Rust voxel_core::protocol::PROTOCOL_VERSION.
const ProtocolVersion uint32 = 2

const DefaultDimension = "everyones_game:overworld"

type NodeStatus string

const (
	NodeOnline   NodeStatus = "online"
	NodeDraining NodeStatus = "draining"
	NodeOffline  NodeStatus = "offline"
)

type NodeInfo struct {
	ID              string     `json:"id"`
	PublicAddr      string     `json:"public_addr"`
	Region          string     `json:"region"`
	ProtocolVersion uint32     `json:"protocol_version"`
	MaxRooms        int        `json:"max_rooms"`
	MaxPlayers      int        `json:"max_players"`
	ActiveRooms     int        `json:"active_rooms"`
	ActivePlayers   int        `json:"active_players"`
	TickMs          float64    `json:"tick_ms"`
	Status          NodeStatus `json:"status"`
	LastHeartbeat   time.Time  `json:"last_heartbeat"`
}

type RegisterNodeRequest struct {
	ID              string `json:"id"`
	PublicAddr      string `json:"public_addr"`
	Region          string `json:"region"`
	ProtocolVersion uint32 `json:"protocol_version"`
	MaxRooms        int    `json:"max_rooms"`
	MaxPlayers      int    `json:"max_players"`
}

type HeartbeatRequest struct {
	ActiveRooms   int     `json:"active_rooms"`
	ActivePlayers int     `json:"active_players"`
	LoadedChunks  int     `json:"loaded_chunks"`
	TickMs        float64 `json:"tick_ms"`
	Draining      bool    `json:"draining"`
}

type RoomStatus string

const (
	RoomOpen    RoomStatus = "open"
	RoomFull    RoomStatus = "full"
	RoomClosing RoomStatus = "closing"
	RoomOffline RoomStatus = "offline"
)

type RoomInfo struct {
	ID              string     `json:"id"`
	Name            string     `json:"name"`
	HostPlayerID    string     `json:"host_player_id"`
	NodeID          string     `json:"node_id"`
	NodeAddr        string     `json:"node_addr"`
	Seed            uint64     `json:"seed"`
	Dimension       string     `json:"dimension"`
	MapPreset       string     `json:"map_preset,omitempty"`
	ProtocolVersion uint32     `json:"protocol_version"`
	MaxPlayers      int        `json:"max_players"`
	CurrentPlayers  int        `json:"current_players"`
	Status          RoomStatus `json:"status"`
	CreatedAt       time.Time  `json:"created_at"`
}

type CreateRoomRequest struct {
	Name       string `json:"name"`
	Seed       uint64 `json:"seed"`
	Dimension  string `json:"dimension,omitempty"`
	MapPreset  string `json:"map_preset,omitempty"`
	MaxPlayers int    `json:"max_players,omitempty"`
	Region     string `json:"region,omitempty"`
}

type JoinRoomRequest struct {
	PlayerName string `json:"player_name,omitempty"`
}

type JoinTicketResponse struct {
	RoomID          string    `json:"room_id"`
	NodeID          string    `json:"node_id"`
	NodeAddr        string    `json:"node_addr"`
	ProtocolVersion uint32    `json:"protocol_version"`
	JoinToken       string    `json:"join_token"`
	ExpiresAt       time.Time `json:"expires_at"`
}

type VerifyTicketRequest struct {
	JoinToken      string `json:"join_token"`
	ExpectedRoomID string `json:"expected_room_id,omitempty"`
	ExpectedNodeID string `json:"expected_node_id,omitempty"`
}

type VerifyTicketResponse struct {
	Valid      bool      `json:"valid"`
	PlayerID   string    `json:"player_id,omitempty"`
	PlayerName string    `json:"player_name,omitempty"`
	RoomID     string    `json:"room_id,omitempty"`
	NodeID     string    `json:"node_id,omitempty"`
	Role       string    `json:"role,omitempty"`
	ExpiresAt  time.Time `json:"expires_at,omitempty"`
	Reason     string    `json:"reason,omitempty"`
}

type GuestAuthRequest struct {
	DisplayName string `json:"display_name"`
}

type GuestAuthResponse struct {
	PlayerID     string    `json:"player_id"`
	DisplayName  string    `json:"display_name"`
	SessionToken string    `json:"session_token"`
	ExpiresAt    time.Time `json:"expires_at"`
}

type ErrorResponse struct {
	Error string `json:"error"`
	Code  string `json:"code"`
}
