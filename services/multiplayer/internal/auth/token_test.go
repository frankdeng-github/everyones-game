package auth

import (
	"errors"
	"strings"
	"testing"
	"time"
)

func TestSessionAndJoinTicketLifecycle(t *testing.T) {
	now := time.Date(2026, 12, 28, 12, 0, 0, 0, time.UTC)
	svc := NewTokenService([]byte("test-signing-secret-32-bytes-ok!"), func() time.Time { return now })

	sessTok, _, err := svc.IssueSession("p-1", "Alice", time.Hour)
	if err != nil {
		t.Fatalf("IssueSession: %v", err)
	}
	claims, err := svc.VerifySession(sessTok)
	if err != nil {
		t.Fatalf("VerifySession: %v", err)
	}
	if claims.Subject != "p-1" || claims.DisplayName != "Alice" {
		t.Fatalf("unexpected claims: %+v", claims)
	}

	// Cross-kind misuse
	if _, err := svc.VerifyJoinTicket(sessTok); !errors.Is(err, ErrWrongTokenKind) {
		t.Fatalf("expected ErrWrongTokenKind, got %v", err)
	}

	// Tampered signature
	parts := strings.Split(sessTok, ".")
	tampered := parts[0] + ".AAAA" + parts[1][4:]
	if _, err := svc.VerifySession(tampered); !errors.Is(err, ErrInvalidSignature) {
		t.Fatalf("expected ErrInvalidSignature, got %v", err)
	}

	// Join ticket + expiry
	joinTok, _, err := svc.IssueJoinTicket(JoinTicketClaims{
		PlayerID:        "p-1",
		PlayerName:      "Alice",
		RoomID:          "room-1",
		NodeID:          "node-a",
		Role:            "host",
		ProtocolVersion: 2,
		Nonce:           "n1",
	}, 30*time.Second)
	if err != nil {
		t.Fatalf("IssueJoinTicket: %v", err)
	}
	if _, err := svc.VerifyJoinTicket(joinTok); err != nil {
		t.Fatalf("VerifyJoinTicket: %v", err)
	}

	now = now.Add(31 * time.Second)
	if _, err := svc.VerifyJoinTicket(joinTok); !errors.Is(err, ErrTokenExpired) {
		t.Fatalf("expected ErrTokenExpired, got %v", err)
	}
}
