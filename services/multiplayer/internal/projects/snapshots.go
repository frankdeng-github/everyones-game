package projects

import (
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"
)

const maxSnapshots = 30

// SnapshotMeta describes a single project snapshot stored under .studio/snapshots/<id>/meta.json.
type SnapshotMeta struct {
	ID        string   `json:"id"`
	Label     string   `json:"label"`
	CreatedAt string   `json:"created_at"`
	Files     []string `json:"files"`
}

var excludedTopDirs = map[string]bool{
	".studio": true,
	".git":    true,
	".jj":     true,
	"target":  true,
}

func isExcludedRel(rel string) bool {
	rel = filepath.ToSlash(filepath.Clean(rel))
	if rel == "." {
		return false
	}
	parts := strings.Split(rel, "/")
	return excludedTopDirs[parts[0]]
}

func validateRelPathInside(rootAbs, rel string) (string, error) {
	if rel == "" || filepath.IsAbs(rel) {
		return "", fmt.Errorf("invalid relative path: %q", rel)
	}
	clean := filepath.Clean(rel)
	if clean == ".." || strings.HasPrefix(clean, ".."+string(filepath.Separator)) || strings.Contains(filepath.ToSlash(clean), "/../") {
		return "", fmt.Errorf("path traversal rejected: %q", rel)
	}
	target := filepath.Join(rootAbs, clean)
	relCheck, err := filepath.Rel(rootAbs, target)
	if err != nil || relCheck == ".." || strings.HasPrefix(relCheck, ".."+string(filepath.Separator)) {
		return "", fmt.Errorf("path escapes project root: %q", rel)
	}
	return target, nil
}

func checkSymlinkInside(rootReal, fullPath string) error {
	info, err := os.Lstat(fullPath)
	if err != nil {
		return err
	}
	if info.Mode()&os.ModeSymlink != 0 {
		resolved, err := filepath.EvalSymlinks(fullPath)
		if err != nil {
			return fmt.Errorf("unresolvable symlink %q: %w", fullPath, err)
		}
		rel, err := filepath.Rel(rootReal, resolved)
		if err != nil || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
			return fmt.Errorf("symlink escapes project root: %q -> %q", fullPath, resolved)
		}
	}
	return nil
}

// CreateSnapshot atomically creates a directory snapshot of the project, excluding .studio/, .git/, .jj/, target/.
func (s *Service) CreateSnapshot(projectID, label string) (*SnapshotMeta, error) {
	rec, ok := s.GetProject(projectID)
	if !ok {
		return nil, fmt.Errorf("project not found: %s", projectID)
	}
	projectRoot, err := filepath.Abs(rec.Path)
	if err != nil {
		return nil, err
	}
	rootReal, err := filepath.EvalSymlinks(projectRoot)
	if err != nil {
		rootReal = projectRoot
	}

	now := time.Now().UTC()
	snapID := fmt.Sprintf("%s-%s", now.Format("20060102T150405Z"), randomHex(3))
	snapsDir := filepath.Join(projectRoot, ".studio", "snapshots")
	if err := os.MkdirAll(snapsDir, 0o755); err != nil {
		return nil, err
	}

	tmpDir, err := os.MkdirTemp(snapsDir, ".snap-tmp-*")
	if err != nil {
		return nil, err
	}
	cleanupTmp := true
	defer func() {
		if cleanupTmp {
			_ = os.RemoveAll(tmpDir)
		}
	}()

	var files []string
	err = filepath.WalkDir(projectRoot, func(path string, d fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		rel, err := filepath.Rel(projectRoot, path)
		if err != nil {
			return err
		}
		if rel == "." {
			return nil
		}
		if isExcludedRel(rel) {
			if d.IsDir() {
				return filepath.SkipDir
			}
			return nil
		}
		if err := checkSymlinkInside(rootReal, path); err != nil {
			return err
		}
		if d.IsDir() {
			return nil
		}
		relSlash := filepath.ToSlash(rel)
		data, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		dst := filepath.Join(tmpDir, "files", filepath.FromSlash(relSlash))
		if err := os.MkdirAll(filepath.Dir(dst), 0o755); err != nil {
			return err
		}
		info, err := d.Info()
		mode := fs.FileMode(0o644)
		if err == nil {
			mode = info.Mode().Perm()
		}
		if err := os.WriteFile(dst, data, mode); err != nil {
			return err
		}
		files = append(files, relSlash)
		return nil
	})
	if err != nil {
		return nil, err
	}
	sort.Strings(files)

	meta := &SnapshotMeta{
		ID:        snapID,
		Label:     strings.TrimSpace(label),
		CreatedAt: now.Format(time.RFC3339),
		Files:     files,
	}
	metaBytes, err := json.MarshalIndent(meta, "", "  ")
	if err != nil {
		return nil, err
	}
	if err := os.WriteFile(filepath.Join(tmpDir, "meta.json"), metaBytes, 0o644); err != nil {
		return nil, err
	}

	finalDir := filepath.Join(snapsDir, snapID)
	if err := os.Rename(tmpDir, finalDir); err != nil {
		return nil, err
	}
	cleanupTmp = false

	s.pruneSnapshots(snapsDir)
	return meta, nil
}

func (s *Service) pruneSnapshots(snapsDir string) {
	entries, err := os.ReadDir(snapsDir)
	if err != nil {
		return
	}
	var dirs []string
	for _, e := range entries {
		if e.IsDir() && !strings.HasPrefix(e.Name(), ".") {
			dirs = append(dirs, e.Name())
		}
	}
	if len(dirs) <= maxSnapshots {
		return
	}
	sort.Strings(dirs) // oldest timestamp prefix first
	for i := 0; i < len(dirs)-maxSnapshots; i++ {
		_ = os.RemoveAll(filepath.Join(snapsDir, dirs[i]))
	}
}

// ListSnapshots returns all snapshots for a project, newest first.
func (s *Service) ListSnapshots(projectID string) ([]SnapshotMeta, error) {
	rec, ok := s.GetProject(projectID)
	if !ok {
		return nil, fmt.Errorf("project not found: %s", projectID)
	}
	snapsDir := filepath.Join(rec.Path, ".studio", "snapshots")
	entries, err := os.ReadDir(snapsDir)
	if err != nil {
		if errors.Is(err, os.ErrNotExist) {
			return []SnapshotMeta{}, nil
		}
		return nil, err
	}
	var out []SnapshotMeta
	for _, e := range entries {
		if !e.IsDir() || strings.HasPrefix(e.Name(), ".") {
			continue
		}
		metaBytes, err := os.ReadFile(filepath.Join(snapsDir, e.Name(), "meta.json"))
		if err != nil {
			continue
		}
		var m SnapshotMeta
		if err := json.Unmarshal(metaBytes, &m); err != nil {
			continue
		}
		out = append(out, m)
	}
	sort.Slice(out, func(i, j int) bool {
		return out[i].CreatedAt > out[j].CreatedAt
	})
	return out, nil
}

// RestoreSnapshot atomically restores files from snapID and removes files added after the snapshot.
func (s *Service) RestoreSnapshot(projectID, snapID string) error {
	if snapID == "" || strings.ContainsAny(snapID, "/\\") || strings.Contains(snapID, "..") {
		return fmt.Errorf("invalid snapshot id: %q", snapID)
	}
	rec, ok := s.GetProject(projectID)
	if !ok {
		return fmt.Errorf("project not found: %s", projectID)
	}
	projectRoot, err := filepath.Abs(rec.Path)
	if err != nil {
		return err
	}
	snapDir := filepath.Join(projectRoot, ".studio", "snapshots", snapID)
	metaBytes, err := os.ReadFile(filepath.Join(snapDir, "meta.json"))
	if err != nil {
		return fmt.Errorf("snapshot not found: %w", err)
	}
	var meta SnapshotMeta
	if err := json.Unmarshal(metaBytes, &meta); err != nil {
		return fmt.Errorf("invalid snapshot meta.json: %w", err)
	}

	// Validate and read all snapshot files into memory before mutating anything.
	type restoredFile struct {
		rel  string
		dst  string
		data []byte
	}
	snapSet := make(map[string]bool, len(meta.Files))
	restored := make([]restoredFile, 0, len(meta.Files))
	for _, rel := range meta.Files {
		if isExcludedRel(rel) {
			return fmt.Errorf("snapshot contains excluded path: %q", rel)
		}
		relFromSlash := filepath.FromSlash(rel)
		dst, err := validateRelPathInside(projectRoot, relFromSlash)
		if err != nil {
			return err
		}
		src := filepath.Join(snapDir, "files", relFromSlash)
		data, err := os.ReadFile(src)
		if err != nil {
			return fmt.Errorf("read snapshot file %q: %w", rel, err)
		}
		snapSet[filepath.ToSlash(filepath.Clean(relFromSlash))] = true
		restored = append(restored, restoredFile{rel: rel, dst: dst, data: data})
	}

	// Remove files added after the snapshot (outside excluded dirs).
	var toRemove []string
	err = filepath.WalkDir(projectRoot, func(path string, d fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		rel, err := filepath.Rel(projectRoot, path)
		if err != nil {
			return err
		}
		if rel == "." {
			return nil
		}
		if isExcludedRel(rel) {
			if d.IsDir() {
				return filepath.SkipDir
			}
			return nil
		}
		if d.IsDir() {
			return nil
		}
		relSlash := filepath.ToSlash(rel)
		if !snapSet[relSlash] {
			toRemove = append(toRemove, path)
		}
		return nil
	})
	if err != nil {
		return err
	}
	for _, p := range toRemove {
		if err := os.Remove(p); err != nil && !errors.Is(err, os.ErrNotExist) {
			return err
		}
	}

	// Restore every file from the snapshot atomically.
	for _, f := range restored {
		if err := writeFileAtomic(f.dst, f.data, 0o644); err != nil {
			return fmt.Errorf("restore file %q: %w", f.rel, err)
		}
	}
	return nil
}

func (s *Service) handleListSnapshots(w http.ResponseWriter, r *http.Request) {
	if !s.RequireLocal(w, r, false) {
		return
	}
	id := strings.TrimSpace(r.PathValue("id"))
	snaps, err := s.ListSnapshots(id)
	if err != nil {
		writeError(w, http.StatusNotFound, "not_found", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"snapshots": snaps})
}

func (s *Service) handleCreateSnapshot(w http.ResponseWriter, r *http.Request) {
	if !s.RequireLocal(w, r, true) {
		return
	}
	id := strings.TrimSpace(r.PathValue("id"))
	var req struct {
		Label string `json:"label"`
	}
	_ = decodeJSON(r, &req)
	meta, err := s.CreateSnapshot(id, req.Label)
	if err != nil {
		if strings.Contains(err.Error(), "not found") {
			writeError(w, http.StatusNotFound, "not_found", err.Error())
			return
		}
		writeError(w, http.StatusBadRequest, "snapshot_failed", err.Error())
		return
	}
	writeJSON(w, http.StatusCreated, meta)
}

func (s *Service) handleRestoreSnapshot(w http.ResponseWriter, r *http.Request) {
	if !s.RequireLocal(w, r, true) {
		return
	}
	id := strings.TrimSpace(r.PathValue("id"))
	snapID := strings.TrimSpace(r.PathValue("snap_id"))
	if err := s.RestoreSnapshot(id, snapID); err != nil {
		if strings.Contains(err.Error(), "not found") {
			writeError(w, http.StatusNotFound, "not_found", err.Error())
			return
		}
		writeError(w, http.StatusBadRequest, "restore_failed", err.Error())
		return
	}
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "snapshot_id": snapID})
}

func copyDirFiltered(srcRoot, dstRoot string) error {
	return filepath.WalkDir(srcRoot, func(path string, d fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		rel, err := filepath.Rel(srcRoot, path)
		if err != nil {
			return err
		}
		if rel == "." {
			return nil
		}
		if isExcludedRel(rel) {
			if d.IsDir() {
				return filepath.SkipDir
			}
			return nil
		}
		dst := filepath.Join(dstRoot, rel)
		if d.IsDir() {
			return os.MkdirAll(dst, 0o755)
		}
		data, err := os.ReadFile(path)
		if err != nil {
			return err
		}
		return os.WriteFile(dst, data, 0o644)
	})
}
