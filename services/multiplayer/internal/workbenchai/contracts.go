package workbenchai

const (
	ErrCodeRepoModeDisabled  = "repo_mode_disabled"
	PermissionReadOnly       = "read-only"
	PermissionWorkspaceWrite = "workspace-write"
)

// SkillSummary describes a loaded skill from .agents/skills/<name>/SKILL.md.
type SkillSummary struct {
	Name        string   `json:"name"`
	Description string   `json:"description"`
	Sectors     []string `json:"sectors"`
	Path        string   `json:"path"`
	Loaded      bool     `json:"loaded"`
}

// SkillsHealthResponse is returned by GET /api/v1/workbench/skills/health.
type SkillsHealthResponse struct {
	OK        bool                `json:"ok"`
	RepoRoot  string              `json:"repo_root"`
	Skills    []SkillSummary      `json:"skills"`
	SectorMap map[string][]string `json:"sector_map"`
	Errors    []string            `json:"errors,omitempty"`
}

// DefaultSectorSkillMap maps workbench sectors to canonical skill names.
var DefaultSectorSkillMap = map[string][]string{
	"concept":     {"game-concept-and-brief", "workspace-authoring"},
	"brief":       {"game-concept-and-brief", "workspace-authoring"},
	"blocks":      {"workspace-authoring", "3d-production-routing", "art-prompt-direction"},
	"items":       {"workspace-authoring", "3d-production-routing", "art-prompt-direction"},
	"recipes":     {"workspace-authoring"},
	"content":     {"workspace-authoring", "3d-production-routing", "art-prompt-direction"},
	"entities":    {"character-voxel-and-rig", "3d-production-routing", "art-prompt-direction", "workspace-authoring"},
	"entities_3d": {"character-voxel-and-rig", "3d-production-routing", "art-prompt-direction", "workspace-authoring"},
	"sprites":     {"character-voxel-and-rig", "art-prompt-direction", "workspace-authoring"},
	"maps":        {"game-level-design", "workspace-authoring"},
	"biomes":      {"game-level-design", "workspace-authoring"},
	"structures":  {"game-level-design", "workspace-authoring"},
	"graphs":      {"game-level-design", "workspace-authoring"},
	"scripts":     {"game-level-design", "workspace-authoring"},
	"containers":  {"game-level-design", "workspace-authoring"},
	"art":         {"3d-production-routing", "art-prompt-direction", "gameplay-visual-review", "workspace-authoring"},
	"audio":       {"game-audio-workflow", "workspace-authoring"},
	"ui":          {"game-ui-workflow", "workspace-authoring"},
	"vfx":         {"game-vfx-workflow", "workspace-authoring"},
	"cards":       {"workspace-authoring", "gameplay-visual-review"},
	"review":      {"workspace-authoring", "gameplay-visual-review"},
	"handoff":     {"feature-handoff", "workspace-authoring"},
	"export":      {"feature-handoff", "workspace-authoring"},
}

// SetRepoModeEnabled configures whether repo-level workbench AI editing is permitted.
func (svc *Service) SetRepoModeEnabled(enabled bool) {
	if svc == nil {
		return
	}
	svc.mu.Lock()
	svc.repoModeEnabled = enabled
	svc.mu.Unlock()
}

// IsRepoModeEnabled reports whether repo-level workbench AI editing is permitted.
func (svc *Service) IsRepoModeEnabled() bool {
	if svc == nil {
		return false
	}
	svc.mu.Lock()
	defer svc.mu.Unlock()
	return svc.repoModeEnabled
}
