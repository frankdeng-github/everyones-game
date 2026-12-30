package workbenchai

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"io/fs"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"
	"unicode/utf8"
)

const (
	maxDiffBytes   = 1 << 20 // 1 MiB
	gitCmdTimeout  = 15 * time.Second
	maxLCSLines    = 4000
	diffContextLen = 3
)

// RegisterFileActivityRoutes mounts project file activity and diff endpoints onto mux.
func (svc *Service) RegisterFileActivityRoutes(mux *http.ServeMux, provider ProjectProvider) {
	mux.HandleFunc("GET /api/v1/projects/{id}/files/activity", func(w http.ResponseWriter, r *http.Request) {
		svc.handleGetFileActivity(w, r, provider)
	})
	mux.HandleFunc("GET /api/v1/projects/{id}/files/diff", func(w http.ResponseWriter, r *http.Request) {
		svc.handleGetFileDiff(w, r, provider)
	})
}

func (svc *Service) handleGetFileActivity(w http.ResponseWriter, r *http.Request, provider ProjectProvider) {
	if !provider.RequireLocal(w, r, false) {
		return
	}
	proj, ok := provider.GetProject(r.PathValue("id"))
	if !ok {
		writeError(w, http.StatusNotFound, "not_found", "project not found")
		return
	}
	sessionID := strings.TrimSpace(r.URL.Query().Get("session_id"))
	snapshotID := strings.TrimSpace(r.URL.Query().Get("snapshot_id"))

	resp := FileActivityResponse{
		ProjectID: proj.ID,
		Files:     []ProjectFileStatus{},
	}
	fileMap := map[string]*ProjectFileStatus{}
	ensureFile := func(p string) *ProjectFileStatus {
		p = filepath.ToSlash(filepath.Clean(p))
		if existing, exists := fileMap[p]; exists {
			return existing
		}
		entry := &ProjectFileStatus{Path: p}
		fileMap[p] = entry
		return entry
	}

	useSnapshot := snapshotID != "" || !isGitRepo(r.Context(), proj.Path)
	if !useSnapshot {
		resp.Mode = "git"
		resp.Branch = gitBranch(r.Context(), proj.Path)
		if statuses, err := gitStatusPorcelain(r.Context(), proj.Path); err == nil {
			for p, st := range statuses {
				ensureFile(p).GitStatus = st
			}
		}
		if stats, err := gitDiffNumstat(r.Context(), proj.Path); err == nil {
			for p, ns := range stats {
				f := ensureFile(p)
				f.Added = ns[0]
				f.Removed = ns[1]
			}
		}
	} else {
		resp.Mode = "snapshot"
		snapID, snapDir, err := resolveSnapshotDir(proj.Path, snapshotID)
		if err != nil && snapshotID != "" {
			writeError(w, http.StatusBadRequest, "invalid_snapshot", err.Error())
			return
		}
		resp.SnapshotID = snapID
		if snapDir != "" {
			collectSnapshotActivity(proj.Path, snapDir, ensureFile)
		}
	}

	if entries, err := LoadProjectFileActivity(proj.Path); err == nil {
		for _, e := range entries {
			if sessionID != "" && e.SessionID != sessionID {
				continue
			}
			f := ensureFile(e.Path)
			if e.Mode != "" && !containsString(f.AgentModes, e.Mode) {
				f.AgentModes = append(f.AgentModes, e.Mode)
			}
			if e.UpdatedAt >= f.LastTouchedAt {
				f.LastTouchedAt = e.UpdatedAt
				f.LastSessionID = e.SessionID
			}
		}
	}

	files := make([]ProjectFileStatus, 0, len(fileMap))
	for _, f := range fileMap {
		sort.Strings(f.AgentModes)
		files = append(files, *f)
	}
	sort.Slice(files, func(i, j int) bool {
		return files[i].Path < files[j].Path
	})
	resp.Files = files
	writeJSON(w, http.StatusOK, resp)
}

func (svc *Service) handleGetFileDiff(w http.ResponseWriter, r *http.Request, provider ProjectProvider) {
	if !provider.RequireLocal(w, r, false) {
		return
	}
	proj, ok := provider.GetProject(r.PathValue("id"))
	if !ok {
		writeError(w, http.StatusNotFound, "not_found", "project not found")
		return
	}
	rawPath := strings.TrimSpace(r.URL.Query().Get("path"))
	relPath, absPath, err := sanitizeProjectRelPath(proj.Path, rawPath)
	if err != nil {
		writeError(w, http.StatusBadRequest, "invalid_path", err.Error())
		return
	}
	snapshotID := strings.TrimSpace(r.URL.Query().Get("snapshot_id"))

	resp := FileDiffResponse{
		ProjectID: proj.ID,
		Path:      relPath,
	}

	useSnapshot := snapshotID != "" || !isGitRepo(r.Context(), proj.Path)
	if !useSnapshot {
		resp.Mode = "git"
		diffText, truncated, err := gitFileDiff(r.Context(), proj.Path, relPath, absPath)
		if err != nil {
			writeError(w, http.StatusInternalServerError, "git_diff_failed", err.Error())
			return
		}
		resp.Diff = diffText
		resp.Truncated = truncated
		writeJSON(w, http.StatusOK, resp)
		return
	}

	resp.Mode = "snapshot"
	snapID, snapDir, err := resolveSnapshotDir(proj.Path, snapshotID)
	if err != nil && snapshotID != "" {
		writeError(w, http.StatusBadRequest, "invalid_snapshot", err.Error())
		return
	}
	resp.SnapshotID = snapID

	var beforeBytes, afterBytes []byte
	if snapDir != "" {
		beforeBytes, _ = os.ReadFile(filepath.Join(snapDir, "files", filepath.FromSlash(relPath)))
	}
	afterBytes, _ = os.ReadFile(absPath)

	diffText := GenerateUnifiedDiff(relPath, string(beforeBytes), string(afterBytes))
	diffText, truncated := capDiff(diffText)
	resp.Diff = diffText
	resp.Truncated = truncated || len(diffText) >= maxDiffBytes
	writeJSON(w, http.StatusOK, resp)
}

func runGitReadOnly(ctx context.Context, dir string, args ...string) ([]byte, error) {
	cctx, cancel := context.WithTimeout(ctx, gitCmdTimeout)
	defer cancel()
	base := []string{
		"--no-optional-locks",
		"-c", "core.fsmonitor=false",
		"-c", "core.quotepath=false",
		"-c", "diff.external=",
	}
	cmd := exec.CommandContext(cctx, "git", append(base, args...)...)
	cmd.Dir = dir
	return cmd.Output()
}

func isGitRepo(ctx context.Context, dir string) bool {
	out, err := runGitReadOnly(ctx, dir, "rev-parse", "--is-inside-work-tree")
	return err == nil && strings.TrimSpace(string(out)) == "true"
}

func gitBranch(ctx context.Context, dir string) string {
	out, err := runGitReadOnly(ctx, dir, "rev-parse", "--abbrev-ref", "HEAD")
	if err != nil {
		return ""
	}
	return strings.TrimSpace(string(out))
}

func gitStatusPorcelain(ctx context.Context, dir string) (map[string]string, error) {
	out, err := runGitReadOnly(ctx, dir, "status", "--porcelain=v1", "-uall")
	if err != nil {
		return nil, err
	}
	res := map[string]string{}
	for _, line := range strings.Split(string(out), "\n") {
		if len(line) < 4 {
			continue
		}
		code := strings.TrimSpace(line[:2])
		p := strings.TrimSpace(line[3:])
		if idx := strings.Index(p, " -> "); idx >= 0 {
			p = p[idx+4:]
		}
		if p != "" {
			res[filepath.ToSlash(p)] = code
		}
	}
	return res, nil
}

func gitDiffNumstat(ctx context.Context, dir string) (map[string][2]int, error) {
	out, err := runGitReadOnly(ctx, dir, "diff", "--numstat", "--no-ext-diff", "--no-textconv", "--ignore-submodules=dirty", "HEAD")
	if err != nil {
		out, err = runGitReadOnly(ctx, dir, "diff", "--numstat", "--no-ext-diff", "--no-textconv", "--ignore-submodules=dirty")
		if err != nil {
			return nil, err
		}
	}
	res := map[string][2]int{}
	for _, line := range strings.Split(string(out), "\n") {
		fields := strings.Split(line, "\t")
		if len(fields) < 3 {
			continue
		}
		add, _ := strconv.Atoi(fields[0])
		rem, _ := strconv.Atoi(fields[1])
		p := filepath.ToSlash(strings.TrimSpace(fields[2]))
		if p != "" {
			res[p] = [2]int{add, rem}
		}
	}
	return res, nil
}

func gitFileDiff(ctx context.Context, dir, relPath, absPath string) (string, bool, error) {
	out, err := runGitReadOnly(ctx, dir, "diff", "--no-ext-diff", "--no-textconv", "--ignore-submodules=dirty", "HEAD", "--", relPath)
	if err != nil || len(bytes.TrimSpace(out)) == 0 {
		// Check if untracked file exists
		if raw, rerr := os.ReadFile(absPath); rerr == nil {
			// Only generate untracked diff if git status shows it as untracked
			if st, serr := gitStatusPorcelain(ctx, dir); serr == nil && st[relPath] == "??" {
				d := GenerateUnifiedDiff(relPath, "", string(raw))
				capped, trunc := capDiff(d)
				return capped, trunc, nil
			}
		}
		if err != nil && len(out) == 0 {
			return "", false, nil
		}
	}
	capped, trunc := capDiff(string(out))
	return capped, trunc, nil
}

func sanitizeProjectRelPath(projectPath, rawPath string) (string, string, error) {
	if rawPath == "" {
		return "", "", errors.New("path is required")
	}
	if filepath.IsAbs(rawPath) {
		return "", "", errors.New("path must be relative")
	}
	clean := filepath.Clean(rawPath)
	if clean == "." || clean == ".." || strings.HasPrefix(clean, ".."+string(filepath.Separator)) {
		return "", "", errors.New("path escapes project root")
	}
	projAbs, err := filepath.Abs(projectPath)
	if err != nil {
		return "", "", err
	}
	projReal, err := filepath.EvalSymlinks(projAbs)
	if err != nil {
		projReal = projAbs
	}
	absTarget := filepath.Join(projAbs, clean)
	if targetReal, err := filepath.EvalSymlinks(absTarget); err == nil {
		relReal, rerr := filepath.Rel(projReal, targetReal)
		if rerr != nil || relReal == ".." || strings.HasPrefix(relReal, ".."+string(filepath.Separator)) {
			return "", "", errors.New("symlink escapes project root")
		}
	} else if parentReal, perr := filepath.EvalSymlinks(filepath.Dir(absTarget)); perr == nil {
		relReal, rerr := filepath.Rel(projReal, parentReal)
		if rerr != nil || relReal == ".." || strings.HasPrefix(relReal, ".."+string(filepath.Separator)) {
			return "", "", errors.New("symlink parent escapes project root")
		}
	}
	return filepath.ToSlash(clean), absTarget, nil
}

func resolveSnapshotDir(projectPath, snapshotID string) (string, string, error) {
	snapsRoot := filepath.Join(projectPath, ".studio", "snapshots")
	if snapshotID != "" {
		if strings.ContainsAny(snapshotID, `/\`) || snapshotID == "." || snapshotID == ".." {
			return "", "", errors.New("invalid snapshot_id")
		}
		dir := filepath.Join(snapsRoot, snapshotID)
		info, err := os.Stat(dir)
		if err != nil || !info.IsDir() {
			return "", "", errors.New("snapshot not found")
		}
		return snapshotID, dir, nil
	}
	entries, err := os.ReadDir(snapsRoot)
	if err != nil {
		return "", "", err
	}
	type cand struct {
		name string
		mod  time.Time
	}
	var cands []cand
	for _, e := range entries {
		if !e.IsDir() {
			continue
		}
		info, err := e.Info()
		if err != nil {
			continue
		}
		cands = append(cands, cand{name: e.Name(), mod: info.ModTime()})
	}
	if len(cands) == 0 {
		return "", "", errors.New("no snapshots found")
	}
	sort.Slice(cands, func(i, j int) bool {
		if !cands[i].mod.Equal(cands[j].mod) {
			return cands[i].mod.After(cands[j].mod)
		}
		return cands[i].name > cands[j].name
	})
	latest := cands[0].name
	return latest, filepath.Join(snapsRoot, latest), nil
}

func collectSnapshotActivity(projectPath, snapDir string, ensureFile func(string) *ProjectFileStatus) {
	snapFilesDir := filepath.Join(snapDir, "files")
	snapFiles := map[string]string{}
	_ = filepath.WalkDir(snapFilesDir, func(p string, d fs.DirEntry, err error) error {
		if err != nil || d.IsDir() {
			return nil
		}
		rel, rerr := filepath.Rel(snapFilesDir, p)
		if rerr == nil {
			snapFiles[filepath.ToSlash(rel)] = p
		}
		return nil
	})
	projFiles := map[string]string{}
	_ = filepath.WalkDir(projectPath, func(p string, d fs.DirEntry, err error) error {
		if err != nil {
			return nil
		}
		if d.IsDir() {
			name := d.Name()
			if name == ".studio" || name == ".git" {
				return filepath.SkipDir
			}
			return nil
		}
		rel, rerr := filepath.Rel(projectPath, p)
		if rerr == nil {
			projFiles[filepath.ToSlash(rel)] = p
		}
		return nil
	})

	for rel, pPath := range projFiles {
		sPath, existed := snapFiles[rel]
		if !existed {
			f := ensureFile(rel)
			f.GitStatus = "A"
			if b, err := os.ReadFile(pPath); err == nil {
				f.Added = countLines(string(b))
			}
			continue
		}
		delete(snapFiles, rel)
		b1, err1 := os.ReadFile(sPath)
		b2, err2 := os.ReadFile(pPath)
		if err1 == nil && err2 == nil && !bytes.Equal(b1, b2) {
			f := ensureFile(rel)
			f.GitStatus = "M"
			add, rem := countLineDelta(string(b1), string(b2))
			f.Added = add
			f.Removed = rem
		}
	}
	for rel, sPath := range snapFiles {
		f := ensureFile(rel)
		f.GitStatus = "D"
		if b, err := os.ReadFile(sPath); err == nil {
			f.Removed = countLines(string(b))
		}
	}
}

func countLines(s string) int {
	if s == "" {
		return 0
	}
	n := strings.Count(s, "\n")
	if !strings.HasSuffix(s, "\n") {
		n++
	}
	return n
}

func countLineDelta(before, after string) (int, int) {
	a := splitLines(before)
	b := splitLines(after)
	if len(a)+len(b) > maxLCSLines {
		return len(b), len(a)
	}
	ops := lcsDiffOps(a, b)
	var add, rem int
	for _, op := range ops {
		switch op.kind {
		case '+':
			add++
		case '-':
			rem++
		}
	}
	return add, rem
}

// GenerateUnifiedDiff computes a pure-Go unified diff with a 1 MiB cap and binary guard.
func GenerateUnifiedDiff(relPath, before, after string) string {
	if before == after {
		return ""
	}
	if isBinaryContent(before) || isBinaryContent(after) {
		return fmt.Sprintf("Binary files a/%s and b/%s differ\n", relPath, relPath)
	}
	a := splitLines(before)
	b := splitLines(after)
	var ops []diffOp
	if len(a)+len(b) > maxLCSLines {
		for _, l := range a {
			ops = append(ops, diffOp{kind: '-', text: l})
		}
		for _, l := range b {
			ops = append(ops, diffOp{kind: '+', text: l})
		}
	} else {
		ops = lcsDiffOps(a, b)
	}
	var buf strings.Builder
	fmt.Fprintf(&buf, "--- a/%s\n+++ b/%s\n", relPath, relPath)

	// Group into hunks with context
	type hunkRange struct{ start, end int }
	var hunks []hunkRange
	for i, op := range ops {
		if op.kind == ' ' {
			continue
		}
		s := i - diffContextLen
		if s < 0 {
			s = 0
		}
		e := i + diffContextLen + 1
		if e > len(ops) {
			e = len(ops)
		}
		if len(hunks) > 0 && s <= hunks[len(hunks)-1].end {
			hunks[len(hunks)-1].end = e
		} else {
			hunks = append(hunks, hunkRange{start: s, end: e})
		}
	}

	// Track 1-based line numbers
	aLine, bLine := 1, 1
	opIdx := 0
	for _, h := range hunks {
		for opIdx < h.start {
			switch ops[opIdx].kind {
			case ' ':
				aLine++
				bLine++
			case '-':
				aLine++
			case '+':
				bLine++
			}
			opIdx++
		}
		aStart, bStart := aLine, bLine
		aCount, bCount := 0, 0
		var hunkBody strings.Builder
		for opIdx < h.end {
			op := ops[opIdx]
			hunkBody.WriteByte(op.kind)
			hunkBody.WriteString(op.text)
			hunkBody.WriteByte('\n')
			switch op.kind {
			case ' ':
				aCount++
				bCount++
				aLine++
				bLine++
			case '-':
				aCount++
				aLine++
			case '+':
				bCount++
				bLine++
			}
			opIdx++
		}
		fmt.Fprintf(&buf, "@@ -%d,%d +%d,%d @@\n", aStart, aCount, bStart, bCount)
		buf.WriteString(hunkBody.String())
		if buf.Len() >= maxDiffBytes {
			break
		}
	}
	capped, _ := capDiff(buf.String())
	return capped
}

type diffOp struct {
	kind byte
	text string
}

func lcsDiffOps(a, b []string) []diffOp {
	n, m := len(a), len(b)
	dp := make([][]int, n+1)
	for i := range dp {
		dp[i] = make([]int, m+1)
	}
	for i := n - 1; i >= 0; i-- {
		for j := m - 1; j >= 0; j-- {
			if a[i] == b[j] {
				dp[i][j] = dp[i+1][j+1] + 1
			} else if dp[i+1][j] >= dp[i][j+1] {
				dp[i][j] = dp[i+1][j]
			} else {
				dp[i][j] = dp[i][j+1]
			}
		}
	}
	var ops []diffOp
	i, j := 0, 0
	for i < n && j < m {
		if a[i] == b[j] {
			ops = append(ops, diffOp{kind: ' ', text: a[i]})
			i++
			j++
		} else if dp[i+1][j] >= dp[i][j+1] {
			ops = append(ops, diffOp{kind: '-', text: a[i]})
			i++
		} else {
			ops = append(ops, diffOp{kind: '+', text: b[j]})
			j++
		}
	}
	for i < n {
		ops = append(ops, diffOp{kind: '-', text: a[i]})
		i++
	}
	for j < m {
		ops = append(ops, diffOp{kind: '+', text: b[j]})
		j++
	}
	return ops
}

func splitLines(s string) []string {
	if s == "" {
		return nil
	}
	s = strings.TrimSuffix(s, "\n")
	return strings.Split(s, "\n")
}

func isBinaryContent(s string) bool {
	if s == "" {
		return false
	}
	return strings.IndexByte(s, 0) >= 0 || !utf8.ValidString(s)
}

func capDiff(s string) (string, bool) {
	if len(s) <= maxDiffBytes {
		return s, false
	}
	return s[:maxDiffBytes], true
}

func containsString(slice []string, target string) bool {
	for _, s := range slice {
		if s == target {
			return true
		}
	}
	return false
}
