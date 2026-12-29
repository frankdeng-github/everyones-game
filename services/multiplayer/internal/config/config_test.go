package config

import "testing"

func TestConfigValidateNonLoopbackRequiresNodeToken(t *testing.T) {
	if err := (Config{ListenAddr: "127.0.0.1:18080"}).Validate(); err != nil {
		t.Fatalf("loopback 127.0.0.1 should not require node token: %v", err)
	}
	if err := (Config{ListenAddr: "[::1]:18080"}).Validate(); err != nil {
		t.Fatalf("loopback ::1 should not require node token: %v", err)
	}
	if err := (Config{ListenAddr: "localhost:18080"}).Validate(); err != nil {
		t.Fatalf("loopback localhost should not require node token: %v", err)
	}
	if err := (Config{ListenAddr: "0.0.0.0:18080"}).Validate(); err == nil {
		t.Fatalf("expected error for non-loopback 0.0.0.0 without NodeAuthToken")
	}
	if err := (Config{ListenAddr: ":18080"}).Validate(); err == nil {
		t.Fatalf("expected error for :18080 without NodeAuthToken")
	}
	if err := (Config{ListenAddr: "0.0.0.0:18080", NodeAuthToken: "secret"}).Validate(); err != nil {
		t.Fatalf("non-loopback with NodeAuthToken should pass: %v", err)
	}
}
