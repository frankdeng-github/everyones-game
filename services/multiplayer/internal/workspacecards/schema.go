package workspacecards

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/url"
	"os"
	"path/filepath"
	"slices"
	"strings"
)

// ComputeETag returns the canonical quoted-style SHA-256 ETag string for raw card bytes.
func ComputeETag(raw []byte) string {
	sum := sha256.Sum256(raw)
	return "sha256:" + hex.EncodeToString(sum[:])
}

// DecodeStrictJSON decodes JSON into dst while rejecting unknown fields and trailing data.
func DecodeStrictJSON(raw []byte, dst any) error {
	dec := json.NewDecoder(bytes.NewReader(raw))
	dec.DisallowUnknownFields()
	if err := dec.Decode(dst); err != nil {
		return err
	}
	if err := dec.Decode(&struct{}{}); err != io.EOF {
		return errors.New("unexpected trailing JSON data")
	}
	return nil
}

// ValidateWorkspaceRegistry validates a WorkspaceRegistry against contracts.go.
func ValidateWorkspaceRegistry(reg *WorkspaceRegistry) error {
	if reg == nil {
		return errors.New("workspace registry is nil")
	}
	if reg.Format != WorkspaceFormat {
		return fmt.Errorf("invalid workspace format %q, want %q", reg.Format, WorkspaceFormat)
	}
	if reg.Version != WorkspaceVersion {
		return fmt.Errorf("invalid workspace version %d, want %d", reg.Version, WorkspaceVersion)
	}
	for i, step := range reg.Steps {
		if step.ID == "" && step.Path == "" && step.StepPath == "" {
			return fmt.Errorf("workspace step[%d] missing id/path", i)
		}
		if len(step.Title) > MaxTitleLen {
			return fmt.Errorf("workspace step[%d] title exceeds %d chars", i, MaxTitleLen)
		}
	}
	return nil
}

// ValidateCardDocument validates a CardDocument against contracts.go limits and schemas.
// If stepDir is non-empty, relative media paths are also checked for symlink containment.
func ValidateCardDocument(doc *CardDocument, stepDir string) error {
	if doc == nil {
		return errors.New("card document is nil")
	}
	if doc.Format != CardFormat {
		return fmt.Errorf("invalid card format %q, want %q", doc.Format, CardFormat)
	}
	if doc.Version != CardVersion {
		return fmt.Errorf("invalid card version %d, want %d", doc.Version, CardVersion)
	}
	if !slices.Contains(CardTemplates, doc.Template) {
		return fmt.Errorf("invalid card template %q", doc.Template)
	}
	if strings.TrimSpace(doc.Title) == "" {
		return errors.New("card title is required")
	}
	if len(doc.Title) > MaxTitleLen {
		return fmt.Errorf("card title exceeds %d chars", MaxTitleLen)
	}
	if len(doc.Summary) > MaxSummaryLen {
		return fmt.Errorf("card summary exceeds %d chars", MaxSummaryLen)
	}
	if doc.BriefRef != "" {
		if len(doc.BriefRef) > MaxTitleLen {
			return fmt.Errorf("card brief_ref exceeds %d chars", MaxTitleLen)
		}
		if err := ValidateRelativeMediaPath(doc.BriefRef); err != nil {
			return fmt.Errorf("invalid brief_ref path: %w", err)
		}
	}
	if len(doc.Items) > MaxCardItems {
		return fmt.Errorf("card items count %d exceeds %d", len(doc.Items), MaxCardItems)
	}
	for i := range doc.Items {
		if err := ValidateCardItem(&doc.Items[i], stepDir); err != nil {
			return fmt.Errorf("item[%d]: %w", i, err)
		}
	}
	return nil
}

// ValidateCardItem validates a single CardItem.
func ValidateCardItem(item *CardItem, stepDir string) error {
	if strings.TrimSpace(item.ID) == "" {
		return errors.New("id is required")
	}
	if strings.TrimSpace(item.Title) == "" {
		return errors.New("title is required")
	}
	if len(item.Title) > MaxTitleLen {
		return fmt.Errorf("title exceeds %d chars", MaxTitleLen)
	}
	if len(item.Body) > MaxBodyLen {
		return fmt.Errorf("body exceeds %d chars", MaxBodyLen)
	}
	if item.Status != "" && !slices.Contains(CardItemStatuses, item.Status) {
		return fmt.Errorf("invalid item status %q", item.Status)
	}
	if item.Verdict != "" && !slices.Contains(ChecklistVerdicts, item.Verdict) {
		return fmt.Errorf("invalid item verdict %q", item.Verdict)
	}
	if len(item.BriefItemID) > MaxTitleLen {
		return fmt.Errorf("brief_item_id exceeds %d chars", MaxTitleLen)
	}
	if item.Evidence != "" {
		if len(item.Evidence) > MaxTitleLen {
			return fmt.Errorf("evidence exceeds %d chars", MaxTitleLen)
		}
		if err := ValidateRelativeMediaPath(item.Evidence); err != nil {
			return fmt.Errorf("invalid evidence path: %w", err)
		}
	}
	if item.URL != "" {
		if err := ValidateURL(item.URL); err != nil {
			return fmt.Errorf("invalid url: %w", err)
		}
	}
	for _, media := range []struct {
		name string
		val  string
	}{
		{"image", item.Image},
		{"compare_image", item.CompareImage},
		{"audio", item.Audio},
	} {
		if media.val == "" {
			continue
		}
		if err := ValidateRelativeMediaPath(media.val); err != nil {
			return fmt.Errorf("invalid %s path: %w", media.name, err)
		}
		if stepDir != "" {
			if _, err := ResolveContainedPath(stepDir, media.val); err != nil {
				return fmt.Errorf("%s path escapes step dir: %w", media.name, err)
			}
		}
	}
	return nil
}

// ValidateDeliveryManifest validates a DeliveryManifest structure.
func ValidateDeliveryManifest(m *DeliveryManifest) error {
	if m == nil {
		return errors.New("delivery manifest is nil")
	}
	if m.Format != DeliveryFormat {
		return fmt.Errorf("invalid delivery format %q, want %q", m.Format, DeliveryFormat)
	}
	if m.Version != DeliveryVersion {
		return fmt.Errorf("invalid delivery version %d, want %d", m.Version, DeliveryVersion)
	}
	if strings.TrimSpace(m.StepID) == "" {
		return errors.New("step_id is required")
	}
	if !slices.Contains(ApprovalStates, m.ApprovalState) {
		return fmt.Errorf("invalid approval_state %q", m.ApprovalState)
	}
	return nil
}

// ValidateURL ensures rawURL uses http or https and contains no embedded credentials.
func ValidateURL(rawURL string) error {
	u, err := url.Parse(rawURL)
	if err != nil {
		return err
	}
	if u.Scheme != "http" && u.Scheme != "https" {
		return fmt.Errorf("unsupported URL scheme %q", u.Scheme)
	}
	if u.Host == "" {
		return errors.New("URL missing host")
	}
	if u.User != nil {
		return errors.New("URL must not contain credentials")
	}
	return nil
}

// ValidateRelativeMediaPath ensures a media path is relative, clean, and has no traversal.
func ValidateRelativeMediaPath(rel string) error {
	if rel == "" {
		return errors.New("empty path")
	}
	if strings.Contains(rel, "\x00") {
		return errors.New("null byte in path")
	}
	if strings.Contains(rel, "://") {
		return errors.New("media path must be relative, not a URL")
	}
	if filepath.IsAbs(rel) || strings.HasPrefix(rel, "/") || strings.HasPrefix(rel, "\\") {
		return errors.New("media path must be relative")
	}
	clean := filepath.ToSlash(filepath.Clean(rel))
	if clean == "." || clean == ".." || strings.HasPrefix(clean, "../") {
		return errors.New("path traversal not allowed")
	}
	return nil
}

// ResolveContainedPath joins baseDir and rel, ensuring no symlink or traversal escapes baseDir.
func ResolveContainedPath(baseDir, rel string) (string, error) {
	if err := ValidateRelativeMediaPath(rel); err != nil {
		return "", err
	}
	absBase, err := filepath.Abs(baseDir)
	if err != nil {
		return "", err
	}
	realBase, err := filepath.EvalSymlinks(absBase)
	if err != nil {
		return "", err
	}
	joined := filepath.Join(realBase, filepath.FromSlash(rel))
	if !isWithinBase(realBase, joined) {
		return "", errors.New("path escapes base directory")
	}

	// Check existing path or nearest existing ancestor for symlink escape.
	cur := joined
	for {
		info, lerr := os.Lstat(cur)
		if lerr == nil {
			if info.Mode()&os.ModeSymlink != 0 {
				resolved, rerr := filepath.EvalSymlinks(cur)
				if rerr != nil {
					return "", rerr
				}
				if !isWithinBase(realBase, resolved) {
					return "", errors.New("symlink escapes base directory")
				}
			}
			resolved, rerr := filepath.EvalSymlinks(cur)
			if rerr == nil && !isWithinBase(realBase, resolved) {
				return "", errors.New("resolved path escapes base directory")
			}
			break
		}
		parent := filepath.Dir(cur)
		if parent == cur || len(parent) < len(realBase) {
			break
		}
		cur = parent
	}
	return joined, nil
}

func isWithinBase(base, target string) bool {
	rel, err := filepath.Rel(base, target)
	if err != nil {
		return false
	}
	return rel == "." || (rel != ".." && !strings.HasPrefix(rel, ".."+string(filepath.Separator)))
}
