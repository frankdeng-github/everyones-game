package config

import (
	"crypto/rand"
	"fmt"
	"net"
	"os"
	"path/filepath"
	"strings"
	"time"
)

type Config struct {
	ListenAddr     string
	SigningSecret  []byte
	NodeAuthToken  string
	WorkbenchRoot  string
	StateDir       string
	EnableRepoMode bool
	HeartbeatTTL   time.Duration
	SweepInterval  time.Duration
	SessionTTL     time.Duration
	JoinTicketTTL  time.Duration
}

func LoadFromEnv() (Config, error) {
	rawRepoMode := strings.ToLower(strings.TrimSpace(os.Getenv("EG_ENABLE_REPO_MODE")))
	cfg := Config{
		ListenAddr:     envOrDefault("EG_MP_ADDR", "127.0.0.1:18080"),
		NodeAuthToken:  os.Getenv("EG_MP_NODE_TOKEN"),
		WorkbenchRoot:  strings.TrimSpace(os.Getenv("EG_WORKBENCH_ROOT")),
		StateDir:       resolveStateDir(),
		EnableRepoMode: rawRepoMode == "1" || rawRepoMode == "true",
		HeartbeatTTL:   15 * time.Second,
		SweepInterval:  5 * time.Second,
		SessionTTL:     24 * time.Hour,
		JoinTicketTTL:  60 * time.Second,
	}

	if rawTTL := os.Getenv("EG_MP_HEARTBEAT_TTL"); rawTTL != "" {
		d, err := time.ParseDuration(rawTTL)
		if err != nil || d <= 0 {
			return Config{}, fmt.Errorf("invalid EG_MP_HEARTBEAT_TTL %q", rawTTL)
		}
		cfg.HeartbeatTTL = d
	}

	if secret := os.Getenv("EG_MP_SIGNING_SECRET"); secret != "" {
		if len(secret) < 16 {
			return Config{}, fmt.Errorf("EG_MP_SIGNING_SECRET must be at least 16 bytes")
		}
		cfg.SigningSecret = []byte(secret)
	} else {
		ephemeral := make([]byte, 32)
		if _, err := rand.Read(ephemeral); err != nil {
			return Config{}, fmt.Errorf("generate ephemeral signing secret: %w", err)
		}
		cfg.SigningSecret = ephemeral
	}

	if err := cfg.Validate(); err != nil {
		return Config{}, err
	}

	return cfg, nil
}

func (c Config) Validate() error {
	if !isLoopbackListenAddr(c.ListenAddr) && strings.TrimSpace(c.NodeAuthToken) == "" {
		return fmt.Errorf("EG_MP_NODE_TOKEN must be set when listening on non-loopback address %q", c.ListenAddr)
	}
	return nil
}

func isLoopbackListenAddr(addr string) bool {
	host, _, err := net.SplitHostPort(strings.TrimSpace(addr))
	if err != nil {
		host = strings.TrimSpace(addr)
	}
	host = strings.Trim(host, "[]")
	switch strings.ToLower(host) {
	case "127.0.0.1", "::1", "localhost":
		return true
	default:
		return false
	}
}

func envOrDefault(key, fallback string) string {
	if v := os.Getenv(key); v != "" {
		return v
	}
	return fallback
}

func resolveStateDir() string {
	if v := strings.TrimSpace(os.Getenv("EG_STATE_DIR")); v != "" {
		return v
	}
	xdg := strings.TrimSpace(os.Getenv("XDG_STATE_HOME"))
	if xdg == "" {
		if home, err := os.UserHomeDir(); err == nil && home != "" {
			xdg = filepath.Join(home, ".local", "state")
		}
	}
	if xdg == "" {
		return ""
	}
	return filepath.Join(xdg, "everyones-game")
}
