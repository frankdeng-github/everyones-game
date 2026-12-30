package workbenchai

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/frankdeng-github/everyones-game/services/multiplayer/internal/workbenchai/parsers"
)

const (
	DefaultHandoffAfterTurns = 25
	maxFileActivityEntries   = 500
)

type FileActivityEntry struct {
	Path      string `json:"path"`
	Mode      string `json:"mode"`
	SessionID string `json:"session_id"`
	UpdatedAt string `json:"updated_at"`
}

type ProjectFileStatus struct {
	Path          string   `json:"path"`
	GitStatus     string   `json:"git_status,omitempty"`
	AgentModes    []string `json:"agent_modes,omitempty"`
	LastSessionID string   `json:"last_session_id,omitempty"`
	LastTouchedAt string   `json:"last_touched_at,omitempty"`
	Added         int      `json:"added,omitempty"`
	Removed       int      `json:"removed,omitempty"`
}

type FileActivityResponse struct {
	ProjectID  string              `json:"project_id"`
	Mode       string              `json:"mode"`
	SnapshotID string              `json:"snapshot_id,omitempty"`
	Branch     string              `json:"branch,omitempty"`
	Files      []ProjectFileStatus `json:"files"`
}

type FileDiffResponse struct {
	ProjectID  string `json:"project_id"`
	Path       string `json:"path"`
	Mode       string `json:"mode"`
	SnapshotID string `json:"snapshot_id,omitempty"`
	Diff       string `json:"diff"`
	Truncated  bool   `json:"truncated,omitempty"`
}

type HandoffMeta struct {
	ID        string `json:"id"`
	SessionID string `json:"session_id"`
	FileName  string `json:"file_name"`
	RelPath   string `json:"rel_path"`
	Mode      string `json:"mode"`
	CreatedAt string `json:"created_at"`
	Summary   string `json:"summary,omitempty"`
}

func fileActivityPath(projectPath string) string {
	return filepath.Join(projectPath, ".studio", "file-activity.json")
}

// LoadProjectFileActivity reads persisted agent read/write file activity for a project.
func LoadProjectFileActivity(projectPath string) ([]FileActivityEntry, error) {
	p := fileActivityPath(projectPath)
	raw, err := os.ReadFile(p)
	if err != nil {
		if os.IsNotExist(err) {
			return []FileActivityEntry{}, nil
		}
		return nil, err
	}
	var entries []FileActivityEntry
	if err := json.Unmarshal(raw, &entries); err != nil {
		return []FileActivityEntry{}, nil
	}
	return entries, nil
}

// AppendProjectFileOps normalizes paths relative to projectPath and persists bounded activity entries.
func AppendProjectFileOps(projectPath, sessionID string, ops []parsers.FileOp) ([]FileActivityEntry, error) {
	entries, _ := LoadProjectFileActivity(projectPath)
	if len(ops) == 0 {
		return entries, nil
	}
	projAbs, err := filepath.Abs(projectPath)
	if err != nil {
		return entries, err
	}
	now := time.Now().UTC().Format(time.RFC3339)
	for _, op := range ops {
		rawPath := strings.TrimSpace(op.Path)
		if rawPath == "" {
			continue
		}
		mode := strings.TrimSpace(op.Mode)
		if mode != "read" && mode != "write" {
			continue
		}
		var absTarget string
		if filepath.IsAbs(rawPath) {
			absTarget = filepath.Clean(rawPath)
		} else {
			absTarget = filepath.Clean(filepath.Join(projAbs, rawPath))
		}
		rel, err := filepath.Rel(projAbs, absTarget)
		if err != nil || rel == "." || rel == ".." || strings.HasPrefix(rel, ".."+string(filepath.Separator)) {
			continue
		}
		entries = append(entries, FileActivityEntry{
			Path:      filepath.ToSlash(rel),
			Mode:      mode,
			SessionID: sessionID,
			UpdatedAt: now,
		})
	}
	if len(entries) > maxFileActivityEntries {
		entries = entries[len(entries)-maxFileActivityEntries:]
	}
	if err := writeAtomicJSON(fileActivityPath(projectPath), entries); err != nil {
		return entries, err
	}
	return entries, nil
}
