package registry

import (
	"errors"
	"fmt"
	"sync"
	"testing"
	"time"

	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/protocol"
)

func TestNodeSchedulingCapacityAndSweep(t *testing.T) {
	now := time.Date(2026, 12, 28, 12, 0, 0, 0, time.UTC)
	store := NewStore(func() time.Time { return now })

	if _, err := store.RegisterNode(protocol.RegisterNodeRequest{
		ID:              "bad-node",
		PublicAddr:      "127.0.0.1:7000",
		ProtocolVersion: 1,
		MaxRooms:        4,
		MaxPlayers:      32,
	}); !errors.Is(err, ErrProtocolMismatch) {
		t.Fatalf("expected ErrProtocolMismatch, got %v", err)
	}

	if _, err := store.RegisterNode(protocol.RegisterNodeRequest{
		ID:              "node-us",
		PublicAddr:      "127.0.0.1:7001",
		Region:          "us",
		ProtocolVersion: protocol.ProtocolVersion,
		MaxRooms:        4,
		MaxPlayers:      32,
	}); err != nil {
		t.Fatalf("register node-us: %v", err)
	}
	if _, err := store.RegisterNode(protocol.RegisterNodeRequest{
		ID:              "node-ap",
		PublicAddr:      "127.0.0.1:7002",
		Region:          "ap",
		ProtocolVersion: protocol.ProtocolVersion,
		MaxRooms:        4,
		MaxPlayers:      32,
	}); err != nil {
		t.Fatalf("register node-ap: %v", err)
	}

	room, err := store.CreateRoom("p-host", protocol.CreateRoomRequest{
		Name:       "AP World",
		Seed:       42,
		MaxPlayers: 2,
		Region:     "ap",
	})
	if err != nil {
		t.Fatalf("CreateRoom: %v", err)
	}
	if room.NodeID != "node-ap" {
		t.Fatalf("expected node-ap, got %s", room.NodeID)
	}

	// Reserve 2 slots + idempotent re-reserve + 3rd player rejected
	if _, err := store.ReservePlayerSlot(room.ID, "p-host"); err != nil {
		t.Fatalf("reserve host: %v", err)
	}
	if _, err := store.ReservePlayerSlot(room.ID, "p-host"); err != nil {
		t.Fatalf("idempotent reserve host: %v", err)
	}
	r2, err := store.ReservePlayerSlot(room.ID, "p-2")
	if err != nil {
		t.Fatalf("reserve p-2: %v", err)
	}
	if r2.Status != protocol.RoomFull {
		t.Fatalf("expected RoomFull, got %s", r2.Status)
	}
	if _, err := store.ReservePlayerSlot(room.ID, "p-3"); !errors.Is(err, ErrRoomFull) {
		t.Fatalf("expected ErrRoomFull, got %v", err)
	}

	// Release reopens room
	r3, err := store.ReleasePlayerSlot(room.ID, "p-2")
	if err != nil {
		t.Fatalf("release p-2: %v", err)
	}
	if r3.Status != protocol.RoomOpen || r3.CurrentPlayers != 1 {
		t.Fatalf("expected RoomOpen with 1 player, got %+v", r3)
	}

	// Stale node sweep
	now = now.Add(20 * time.Second)
	evicted, offlined := store.SweepStaleNodes(15 * time.Second)
	if len(evicted) != 2 || len(offlined) != 1 {
		t.Fatalf("unexpected sweep result: evicted=%v offlined=%v", evicted, offlined)
	}

	// Prune offline nodes and rooms older than 2*ttl
	now = now.Add(35 * time.Second)
	store.SweepStaleNodes(15 * time.Second)
	store.mu.RLock()
	remainingNodes := len(store.nodes)
	remainingRooms := len(store.rooms)
	store.mu.RUnlock()
	if remainingNodes != 0 || remainingRooms != 0 {
		t.Fatalf("expected offline nodes and rooms to be pruned, got nodes=%d rooms=%d", remainingNodes, remainingRooms)
	}
}

func TestStoreConcurrentAccessRace(t *testing.T) {
	store := NewStore(nil)
	if _, err := store.RegisterNode(protocol.RegisterNodeRequest{
		ID:              "node-1",
		PublicAddr:      "127.0.0.1:7001",
		ProtocolVersion: protocol.ProtocolVersion,
		MaxRooms:        32,
		MaxPlayers:      256,
	}); err != nil {
		t.Fatalf("register: %v", err)
	}

	var wg sync.WaitGroup
	for g := 0; g < 8; g++ {
		wg.Add(1)
		go func(gid int) {
			defer wg.Done()
			for i := 0; i < 10; i++ {
				r, err := store.CreateRoom(fmt.Sprintf("host-%d", gid), protocol.CreateRoomRequest{
					Name:       fmt.Sprintf("Room-%d-%d", gid, i),
					Seed:       uint64(i),
					MaxPlayers: 4,
				})
				if err != nil {
					t.Errorf("CreateRoom: %v", err)
					return
				}
				_, _ = store.ReservePlayerSlot(r.ID, fmt.Sprintf("p-%d-%d", gid, i))
				_, _ = store.Heartbeat("node-1", protocol.HeartbeatRequest{ActiveRooms: 1, ActivePlayers: 1, TickMs: 2.5})
				_ = store.ListRooms(true)
				_, _ = store.ReleasePlayerSlot(r.ID, fmt.Sprintf("p-%d-%d", gid, i))
			}
		}(g)
	}
	wg.Wait()
}

func TestCreateRoomMapPreset(t *testing.T) {
	store := NewStore(func() time.Time { return time.Unix(1700000000, 0).UTC() })
	if _, err := store.RegisterNode(protocol.RegisterNodeRequest{
		ID:              "node-1",
		PublicAddr:      "127.0.0.1:7001",
		ProtocolVersion: protocol.ProtocolVersion,
		MaxRooms:        8,
		MaxPlayers:      64,
	}); err != nil {
		t.Fatalf("RegisterNode: %v", err)
	}

	room, err := store.CreateRoom("p-host", protocol.CreateRoomRequest{
		Name:      "Preset Room",
		Seed:      99,
		MapPreset: "  highland_ruins  ",
	})
	if err != nil {
		t.Fatalf("CreateRoom: %v", err)
	}
	if room.MapPreset != "highland_ruins" {
		t.Fatalf("expected MapPreset=highland_ruins, got %q", room.MapPreset)
	}
	got, err := store.GetRoom(room.ID)
	if err != nil {
		t.Fatalf("GetRoom: %v", err)
	}
	if got.MapPreset != "highland_ruins" {
		t.Fatalf("expected GetRoom MapPreset=highland_ruins, got %q", got.MapPreset)
	}
}
