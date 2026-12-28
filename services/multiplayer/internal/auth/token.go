package auth

import (
	"crypto/hmac"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"strings"
	"time"
)

var (
	ErrMalformedToken   = errors.New("malformed token")
	ErrInvalidSignature = errors.New("invalid token signature")
	ErrTokenExpired     = errors.New("token expired")
	ErrWrongTokenKind   = errors.New("wrong token kind")
)

type SessionClaims struct {
	Subject     string `json:"sub"`
	DisplayName string `json:"name"`
	IssuedAt    int64  `json:"iat"`
	ExpiresAt   int64  `json:"exp"`
	Kind        string `json:"kind"`
}

type JoinTicketClaims struct {
	PlayerID        string `json:"pid"`
	PlayerName      string `json:"name"`
	RoomID          string `json:"rid"`
	NodeID          string `json:"nid"`
	Role            string `json:"role"`
	ProtocolVersion uint32 `json:"pv"`
	Nonce           string `json:"nonce"`
	IssuedAt        int64  `json:"iat"`
	ExpiresAt       int64  `json:"exp"`
	Kind            string `json:"kind"`
}

type TokenService struct {
	secret []byte
	nowFn  func() time.Time
}

func NewTokenService(secret []byte, nowFn func() time.Time) *TokenService {
	if nowFn == nil {
		nowFn = time.Now
	}
	copied := make([]byte, len(secret))
	copy(copied, secret)
	return &TokenService{
		secret: copied,
		nowFn:  nowFn,
	}
}

func (s *TokenService) IssueSession(playerID, displayName string, ttl time.Duration) (string, time.Time, error) {
	now := s.nowFn().UTC()
	exp := now.Add(ttl)
	claims := SessionClaims{
		Subject:     playerID,
		DisplayName: displayName,
		IssuedAt:    now.Unix(),
		ExpiresAt:   exp.Unix(),
		Kind:        "session",
	}
	tok, err := s.sign(claims)
	return tok, exp, err
}

func (s *TokenService) VerifySession(token string) (SessionClaims, error) {
	var claims SessionClaims
	if err := s.verify(token, &claims); err != nil {
		return SessionClaims{}, err
	}
	if claims.Kind != "session" {
		return SessionClaims{}, ErrWrongTokenKind
	}
	if s.nowFn().UTC().Unix() >= claims.ExpiresAt {
		return SessionClaims{}, ErrTokenExpired
	}
	return claims, nil
}

func (s *TokenService) IssueJoinTicket(claims JoinTicketClaims, ttl time.Duration) (string, time.Time, error) {
	now := s.nowFn().UTC()
	exp := now.Add(ttl)
	claims.IssuedAt = now.Unix()
	claims.ExpiresAt = exp.Unix()
	claims.Kind = "join"
	tok, err := s.sign(claims)
	return tok, exp, err
}

func (s *TokenService) VerifyJoinTicket(token string) (JoinTicketClaims, error) {
	var claims JoinTicketClaims
	if err := s.verify(token, &claims); err != nil {
		return JoinTicketClaims{}, err
	}
	if claims.Kind != "join" {
		return JoinTicketClaims{}, ErrWrongTokenKind
	}
	if s.nowFn().UTC().Unix() >= claims.ExpiresAt {
		return JoinTicketClaims{}, ErrTokenExpired
	}
	return claims, nil
}

func (s *TokenService) sign(payload any) (string, error) {
	raw, err := json.Marshal(payload)
	if err != nil {
		return "", fmt.Errorf("marshal claims: %w", err)
	}
	enc := base64.RawURLEncoding.EncodeToString(raw)
	mac := hmac.New(sha256.New, s.secret)
	mac.Write([]byte(enc))
	sig := base64.RawURLEncoding.EncodeToString(mac.Sum(nil))
	return enc + "." + sig, nil
}

func (s *TokenService) verify(token string, out any) error {
	parts := strings.Split(token, ".")
	if len(parts) != 2 || parts[0] == "" || parts[1] == "" {
		return ErrMalformedToken
	}
	sigBytes, err := base64.RawURLEncoding.DecodeString(parts[1])
	if err != nil {
		return ErrMalformedToken
	}
	mac := hmac.New(sha256.New, s.secret)
	mac.Write([]byte(parts[0]))
	expected := mac.Sum(nil)
	if !hmac.Equal(sigBytes, expected) {
		return ErrInvalidSignature
	}
	raw, err := base64.RawURLEncoding.DecodeString(parts[0])
	if err != nil {
		return ErrMalformedToken
	}
	if err := json.Unmarshal(raw, out); err != nil {
		return ErrMalformedToken
	}
	return nil
}
