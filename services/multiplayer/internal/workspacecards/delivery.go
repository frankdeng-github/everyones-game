package workspacecards

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"time"
)

const deliveryManifestFilename = "delivery.manifest.json"

// BuildDeliveryManifest builds and writes <stepDir>/delivery.manifest.json from plan.
func BuildDeliveryManifest(stepDir string, plan DeliveryPlan) (*DeliveryManifest, error) {
	manifestPath := filepath.Join(stepDir, deliveryManifestFilename)
	if !plan.Overwrite {
		if _, err := os.Stat(manifestPath); err == nil {
			return nil, fmt.Errorf("%s already exists (set overwrite=true to replace)", deliveryManifestFilename)
		}
	}

	stepID := strings.TrimSpace(plan.StepID)
	if stepID == "" {
		stepID = filepath.Base(stepDir)
	}
	approval := strings.TrimSpace(plan.ApprovalState)
	if approval == "" {
		approval = "unreviewed"
	}
	if !slices.Contains(ApprovalStates, approval) {
		return nil, fmt.Errorf("invalid approval_state %q", approval)
	}

	if err := validateProvenance(plan.Provenance); err != nil {
		return nil, err
	}

	inputs, err := buildDeliveryEntries(stepDir, plan.Inputs)
	if err != nil {
		return nil, fmt.Errorf("inputs: %w", err)
	}
	outputs, err := buildDeliveryEntries(stepDir, plan.Outputs)
	if err != nil {
		return nil, fmt.Errorf("outputs: %w", err)
	}

	manifest := &DeliveryManifest{
		Format:        DeliveryFormat,
		Version:       DeliveryVersion,
		StepID:        stepID,
		ApprovalState: approval,
		CreatedAt:     time.Now().UTC().Format(time.RFC3339),
		Inputs:        inputs,
		Outputs:       outputs,
		Provenance:    plan.Provenance,
		Notes:         plan.Notes,
	}
	if err := ValidateDeliveryManifest(manifest); err != nil {
		return nil, err
	}

	raw, err := json.MarshalIndent(manifest, "", "  ")
	if err != nil {
		return nil, err
	}
	raw = append(raw, '\n')
	if err := writeFileAtomic(manifestPath, raw, 0o644); err != nil {
		return nil, err
	}
	return manifest, nil
}

// VerifyDeliveryManifest reads and verifies <stepDir>/delivery.manifest.json.
func VerifyDeliveryManifest(stepDir string) (*DeliveryVerifyResult, error) {
	manifestPath := filepath.Join(stepDir, deliveryManifestFilename)
	raw, err := os.ReadFile(manifestPath)
	if err != nil {
		return &DeliveryVerifyResult{
			OK:     false,
			Errors: []string{fmt.Sprintf("read %s: %v", deliveryManifestFilename, err)},
		}, nil
	}

	var manifest DeliveryManifest
	if err := DecodeStrictJSON(raw, &manifest); err != nil {
		return &DeliveryVerifyResult{
			OK:     false,
			Errors: []string{fmt.Sprintf("decode %s: %v", deliveryManifestFilename, err)},
		}, nil
	}

	var errs []string
	if err := ValidateDeliveryManifest(&manifest); err != nil {
		errs = append(errs, err.Error())
	}
	if err := validateProvenance(manifest.Provenance); err != nil {
		errs = append(errs, err.Error())
	}

	for _, entry := range manifest.Inputs {
		if err := verifyDeliveryEntry(stepDir, entry); err != nil {
			errs = append(errs, fmt.Sprintf("input %q: %v", entry.Path, err))
		}
	}
	for _, entry := range manifest.Outputs {
		if err := verifyDeliveryEntry(stepDir, entry); err != nil {
			errs = append(errs, fmt.Sprintf("output %q: %v", entry.Path, err))
		}
	}

	integrity := len(errs) == 0
	visualApproved := manifest.ApprovalState == "visual_accepted" || manifest.ApprovalState == "engine_integrated"
	engineReady := integrity && manifest.ApprovalState == "engine_integrated"

	return &DeliveryVerifyResult{
		OK:                integrity,
		IntegrityVerified: integrity,
		VisualApproved:    visualApproved,
		EngineReady:       engineReady,
		ApprovalState:     manifest.ApprovalState,
		Errors:            errs,
		Manifest:          &manifest,
	}, nil
}

func buildDeliveryEntries(stepDir string, entries []DeliveryFileEntry) ([]DeliveryFileEntry, error) {
	out := make([]DeliveryFileEntry, 0, len(entries))
	for _, entry := range entries {
		resolved, err := ResolveContainedPath(stepDir, entry.Path)
		if err != nil {
			return nil, fmt.Errorf("%q: %w", entry.Path, err)
		}
		sum, size, err := hashRegularFile(resolved)
		if err != nil {
			return nil, fmt.Errorf("%q: %w", entry.Path, err)
		}
		if entry.SHA256 != "" && !strings.EqualFold(entry.SHA256, sum) {
			return nil, fmt.Errorf("%q: sha256 mismatch (got %s, want %s)", entry.Path, sum, entry.SHA256)
		}
		if entry.Bytes != 0 && entry.Bytes != size {
			return nil, fmt.Errorf("%q: size mismatch (got %d, want %d)", entry.Path, size, entry.Bytes)
		}
		entry.SHA256 = sum
		entry.Bytes = size
		out = append(out, entry)
	}
	return out, nil
}

func verifyDeliveryEntry(stepDir string, entry DeliveryFileEntry) error {
	resolved, err := ResolveContainedPath(stepDir, entry.Path)
	if err != nil {
		return err
	}
	sum, size, err := hashRegularFile(resolved)
	if err != nil {
		return err
	}
	if size != entry.Bytes {
		return fmt.Errorf("byte size mismatch: disk=%d manifest=%d", size, entry.Bytes)
	}
	if !strings.EqualFold(sum, entry.SHA256) {
		return fmt.Errorf("sha256 mismatch: disk=%s manifest=%s", sum, entry.SHA256)
	}
	return nil
}

func hashRegularFile(path string) (string, int64, error) {
	info, err := os.Lstat(path)
	if err != nil {
		return "", 0, err
	}
	if !info.Mode().IsRegular() {
		return "", 0, errors.New("not a regular file")
	}
	f, err := os.Open(path)
	if err != nil {
		return "", 0, err
	}
	defer f.Close()

	h := sha256.New()
	n, err := io.Copy(h, f)
	if err != nil {
		return "", 0, err
	}
	return hex.EncodeToString(h.Sum(nil)), n, nil
}

func validateProvenance(p *DeliveryProvenance) error {
	if p == nil {
		return nil
	}
	for _, field := range []struct {
		name string
		val  string
	}{
		{"provider", p.Provider},
		{"model", p.Model},
		{"receipt_id", p.ReceiptID},
	} {
		if field.val == "" {
			continue
		}
		lower := strings.ToLower(field.val)
		if strings.Contains(lower, "http://") || strings.Contains(lower, "https://") || strings.Contains(lower, "://") {
			return fmt.Errorf("provenance.%s must not contain a URL", field.name)
		}
		for _, prefix := range SecretPrefixes {
			if strings.Contains(field.val, prefix) {
				return fmt.Errorf("provenance.%s contains forbidden secret prefix %q", field.name, prefix)
			}
		}
	}
	return nil
}

func writeFileAtomic(path string, data []byte, perm os.FileMode) error {
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return err
	}
	tmp, err := os.CreateTemp(dir, ".tmp-*")
	if err != nil {
		return err
	}
	tmpName := tmp.Name()
	cleanup := true
	defer func() {
		if cleanup {
			_ = os.Remove(tmpName)
		}
	}()

	if _, err := tmp.Write(data); err != nil {
		_ = tmp.Close()
		return err
	}
	if err := tmp.Chmod(perm); err != nil {
		_ = tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	if err := os.Rename(tmpName, path); err != nil {
		return err
	}
	cleanup = false
	return nil
}
