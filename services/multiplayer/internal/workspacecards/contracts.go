package workspacecards

import "net/http"

const (
	WorkspaceFormat  = "eg-workspace"
	WorkspaceVersion = 1

	CardFormat  = "eg-card"
	CardVersion = 1

	DeliveryFormat  = "eg-delivery-manifest"
	DeliveryVersion = 1

	MaxCardItems  = 200
	MaxCardBytes  = 1 << 20  // 1 MiB
	MaxMediaBytes = 16 << 20 // 16 MiB
	MaxTitleLen   = 200
	MaxSummaryLen = 20000
	MaxBodyLen    = 40000
)

var (
	CardTemplates     = []string{"gallery", "research", "comparison", "audio", "checklist"}
	ChecklistVerdicts = []string{"pass", "missing", "broken", "not_assessed"}
	CardItemStatuses  = []string{"candidate", "review", "accepted", "rejected", "integrated"}
	ApprovalStates    = []string{"unreviewed", "visual_accepted", "engine_integrated"}
	ProjectStages     = []string{"concept", "brief_ready", "vertical_slice", "playtest_pending", "ready_for_export"}
	AllowedImageExts  = []string{".png", ".jpg", ".jpeg", ".webp", ".gif"}
	AllowedAudioExts  = []string{".ogg", ".wav", ".mp3"}
	ContextFiles      = []string{"brief.md", "goals.md", "style.md", "preferences.md"}
	SecretPrefixes   = []string{
		"sk-", "ghp_", "gho_", "ghu_", "ghs_", "github_pat_",
		"AIza", "Bearer ", "xoxb-", "xoxp-", "AKIA",
	}
)

// ProjectInfo is the minimal project metadata needed by workspacecards.
type ProjectInfo struct {
	ID   string
	Name string
	Path string
}

// ProjectProvider bridges projects.Service into workspacecards without circular imports.
type ProjectProvider interface {
	RequireLocal(w http.ResponseWriter, r *http.Request, checkOrigin bool) bool
	GetProject(id string) (ProjectInfo, bool)
}

type CardProgress struct {
	Done  int    `json:"done"`
	Total int    `json:"total"`
	Label string `json:"label,omitempty"`
}

type WorkspaceStep struct {
	ID          string        `json:"id,omitempty"`
	Title       string        `json:"title,omitempty"`
	Path        string        `json:"path,omitempty"`
	StepPath    string        `json:"step_path,omitempty"`
	CardID      string        `json:"card_id,omitempty"`
	Template    string        `json:"template,omitempty"`
	Status      string        `json:"status,omitempty"`
	Updated     string        `json:"updated,omitempty"`
	Created     string        `json:"created,omitempty"`
	Sample      bool          `json:"sample,omitempty"`
	Summary     string        `json:"summary,omitempty"`
	Description string        `json:"description,omitempty"`
	Category    string        `json:"category,omitempty"`
	Tags        []string      `json:"tags,omitempty"`
	Pinned      bool          `json:"pinned,omitempty"`
	Phase       string        `json:"phase,omitempty"`
	Progress    *CardProgress `json:"progress,omitempty"`
	Cover       string        `json:"cover,omitempty"`
	DefaultStep int           `json:"default_step,omitempty"`
}

type WorkspaceRegistry struct {
	Format     string          `json:"format"`
	Version    int             `json:"version"`
	ProjectID  string          `json:"project_id,omitempty"`
	Title      string          `json:"title,omitempty"`
	Updated    string          `json:"updated,omitempty"`
	ContextDir string          `json:"context_dir,omitempty"`
	Sample     bool            `json:"sample,omitempty"`
	Steps      []WorkspaceStep `json:"steps,omitempty"`
	Cards      []WorkspaceStep `json:"cards,omitempty"`
}

type CardItem struct {
	ID            string         `json:"id"`
	Title         string         `json:"title"`
	Body          string         `json:"body,omitempty"`
	Status        string         `json:"status,omitempty"`
	Image         string         `json:"image,omitempty"`
	CompareImage  string         `json:"compare_image,omitempty"`
	CompareLabelA string         `json:"compare_label_a,omitempty"`
	CompareLabelB string         `json:"compare_label_b,omitempty"`
	Audio         string         `json:"audio,omitempty"`
	Alt           string         `json:"alt,omitempty"`
	Prompt        string         `json:"prompt,omitempty"`
	URL           string         `json:"url,omitempty"`
	LinkLabel     string         `json:"link_label,omitempty"`
	AssetRef      map[string]any `json:"asset_ref,omitempty"`
	SourceSHA256  string         `json:"source_sha256,omitempty"`
	Provider      string         `json:"provider,omitempty"`
	Model         string         `json:"model,omitempty"`
	ReceiptID     string         `json:"receipt_id,omitempty"`
	ReviewNote    string         `json:"review_note,omitempty"`
	BriefItemID   string         `json:"brief_item_id,omitempty"`
	Verdict       string         `json:"verdict,omitempty"`
	Evidence      string         `json:"evidence,omitempty"`
}

type CardDocument struct {
	Format          string     `json:"format"`
	Version         int        `json:"version"`
	Template        string     `json:"template"`
	Title           string     `json:"title"`
	Summary         string     `json:"summary,omitempty"`
	Sample          bool       `json:"sample,omitempty"`
	StepID          string     `json:"step_id,omitempty"`
	Updated         string     `json:"updated,omitempty"`
	HumanPlaytested bool       `json:"human_playtested,omitempty"`
	BriefRef        string     `json:"brief_ref,omitempty"`
	Items           []CardItem `json:"items"`
}

type ProjectGap struct {
	ID       string `json:"id"`
	Category string `json:"category"`
	Severity string `json:"severity"`
	Title    string `json:"title"`
	Detail   string `json:"detail"`
	Path     string `json:"path,omitempty"`
}

type NextStepSuggestion struct {
	ID               string `json:"id"`
	Priority         int    `json:"priority"`
	Title            string `json:"title"`
	Reason           string `json:"reason"`
	RecommendedSkill string `json:"recommended_skill"`
	TargetSector     string `json:"target_sector"`
	SuggestedPrompt  string `json:"suggested_prompt"`
}

type ProjectGapsResponse struct {
	OK               bool                 `json:"ok"`
	ProjectID        string               `json:"project_id"`
	Stage            string               `json:"stage"`
	HasBrief         bool                 `json:"has_brief"`
	HasKeepAvoid     bool                 `json:"has_keep_avoid"`
	BriefItemCount   int                  `json:"brief_item_count"`
	ChecklistSummary map[string]int       `json:"checklist_summary"`
	HumanPlaytested  bool                 `json:"human_playtested"`
	Gaps             []ProjectGap         `json:"gaps"`
	NextSteps        []NextStepSuggestion `json:"next_steps"`
}

type CardSummary struct {
	CardID    string `json:"card_id"`
	StepPath  string `json:"step_path"`
	Template  string `json:"template"`
	Title     string `json:"title"`
	ETag      string `json:"etag"`
	ItemCount int    `json:"item_count"`
}

type DeliveryFileEntry struct {
	Path    string `json:"path"`
	SHA256  string `json:"sha256"`
	Bytes   int64  `json:"bytes"`
	Role    string `json:"role,omitempty"`
	AssetID string `json:"asset_id,omitempty"`
}

type DeliveryProvenance struct {
	Provider     string `json:"provider,omitempty"`
	Model        string `json:"model,omitempty"`
	ReceiptID    string `json:"receipt_id,omitempty"`
	Seed         any    `json:"seed,omitempty"`
	PromptSHA256 string `json:"prompt_sha256,omitempty"`
}

type DeliveryManifest struct {
	Format        string              `json:"format"`
	Version       int                 `json:"version"`
	StepID        string              `json:"step_id"`
	ApprovalState string              `json:"approval_state"`
	CreatedAt     string              `json:"created_at"`
	Inputs        []DeliveryFileEntry `json:"inputs"`
	Outputs       []DeliveryFileEntry `json:"outputs"`
	Provenance    *DeliveryProvenance `json:"provenance,omitempty"`
	Notes         string              `json:"notes,omitempty"`
}

type DeliveryPlan struct {
	StepID        string              `json:"step_id,omitempty"`
	ApprovalState string              `json:"approval_state,omitempty"`
	Inputs        []DeliveryFileEntry `json:"inputs,omitempty"`
	Outputs       []DeliveryFileEntry `json:"outputs,omitempty"`
	Provenance    *DeliveryProvenance `json:"provenance,omitempty"`
	Notes         string              `json:"notes,omitempty"`
	Overwrite     bool                `json:"overwrite,omitempty"`
}

type DeliveryVerifyResult struct {
	OK                bool              `json:"ok"`
	IntegrityVerified bool              `json:"integrity_verified"`
	VisualApproved    bool              `json:"visual_approved"`
	EngineReady       bool              `json:"engine_ready"`
	ApprovalState     string            `json:"approval_state"`
	Errors            []string          `json:"errors,omitempty"`
	Manifest          *DeliveryManifest `json:"manifest,omitempty"`
}
