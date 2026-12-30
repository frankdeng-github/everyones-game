package workbenchai

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"path/filepath"
	"strings"
	"testing"
)

func repoRootForTest(t *testing.T) string {
	t.Helper()
	abs, err := filepath.Abs(filepath.Join("..", "..", "..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	return abs
}

func TestLoadRepoSkillsAllNineLoaded(t *testing.T) {
	root := repoRootForTest(t)
	skills, errs := loadRepoSkills(root)
	if len(errs) > 0 {
		t.Fatalf("unexpected skill load errors: %v", errs)
	}
	if len(skills) != len(canonicalSkillNames()) {
		t.Fatalf("expected %d repo skills, got %d", len(canonicalSkillNames()), len(skills))
	}
	for _, s := range skills {
		if !s.Loaded || s.Name == "" || s.Body == "" {
			t.Fatalf("skill %q not properly loaded: %+v", s.Name, s)
		}
	}
}

func TestRouteSkillsForRequest(t *testing.T) {
	// Sector routing
	audioSkills := routeSkillsForRequest("audio", "anything")
	if len(audioSkills) < 2 || audioSkills[0] != "game-audio-workflow" {
		t.Fatalf("expected game-audio-workflow for audio sector, got %v", audioSkills)
	}

	// Keyword routing when sector is empty
	vfxSkills := routeSkillsForRequest("", "add a glowing particle shader")
	foundVFX := false
	foundWA := false
	for _, s := range vfxSkills {
		if s == "game-vfx-workflow" {
			foundVFX = true
		}
		if s == "workspace-authoring" {
			foundWA = true
		}
	}
	if !foundVFX || !foundWA {
		t.Fatalf("expected game-vfx-workflow and workspace-authoring, got %v", vfxSkills)
	}

	// Default fallback
	defSkills := routeSkillsForRequest("", "hello world")
	if len(defSkills) != 1 || defSkills[0] != "workspace-authoring" {
		t.Fatalf("expected [workspace-authoring] default, got %v", defSkills)
	}
}

func TestBuildProjectSystemPromptWithSkills(t *testing.T) {
	root := repoRootForTest(t)
	proj := ProjectInfo{ID: "p1", Name: "TestProj", Path: t.TempDir()}
	prompt := BuildProjectSystemPromptWithSkills(root, proj, "audio", "sfx-1", "", "make a jump sound")
	if !strings.Contains(prompt, "## Available Repo Skills") {
		t.Fatalf("missing Available Repo Skills index")
	}
	if !strings.Contains(prompt, "### Skill: game-audio-workflow") {
		t.Fatalf("missing inlined game-audio-workflow skill body")
	}
	if !strings.Contains(prompt, "### Skill: workspace-authoring") {
		t.Fatalf("missing inlined workspace-authoring skill body")
	}
}

func TestGetSkillsHealthEndpoint(t *testing.T) {
	root := repoRootForTest(t)
	svc := NewService(t.TempDir())
	mux := http.NewServeMux()
	svc.RegisterRoutes(mux, func(http.ResponseWriter, *http.Request, bool) bool { return true }, func() string { return root })

	req := httptest.NewRequest("GET", "/api/v1/workbench/skills/health", nil)
	rr := httptest.NewRecorder()
	mux.ServeHTTP(rr, req)
	if rr.Code != http.StatusOK {
		t.Fatalf("GET /api/v1/workbench/skills/health = %d, want 200: %s", rr.Code, rr.Body.String())
	}
	var resp SkillsHealthResponse
	if err := json.Unmarshal(rr.Body.Bytes(), &resp); err != nil {
		t.Fatal(err)
	}
	if !resp.OK || len(resp.Skills) != len(canonicalSkillNames()) {
		t.Fatalf("expected OK=true and %d skills, got ok=%v len=%d errs=%v", len(canonicalSkillNames()), resp.OK, len(resp.Skills), resp.Errors)
	}
}


func TestRouteSkillsBriefKeywords(t *testing.T) {
	for _, kw := range []string{"brief", "concept", "pitch", "chipset", "genre", "玩法", "立项", "策划"} {
		skills := routeSkillsForRequest("", "help me with "+kw)
		found := false
		for _, s := range skills {
			if s == "game-concept-and-brief" {
				found = true
				break
			}
		}
		if !found {
			t.Fatalf("expected game-concept-and-brief for keyword %q, got %v", kw, skills)
		}
	}
}

func TestRouteSkillsArtPromptKeywords(t *testing.T) {
	for _, kw := range []string{"prompt", "style", "turnaround", "提示词", "画风", "三视图"} {
		skills := routeSkillsForRequest("", "help me with "+kw)
		found := false
		for _, s := range skills {
			if s == "art-prompt-direction" {
				found = true
				break
			}
		}
		if !found {
			t.Fatalf("expected art-prompt-direction for keyword %q, got %v", kw, skills)
		}
	}
	entSkills := routeSkillsForRequest("entities_3d", "anything")
	foundEnt := false
	for _, s := range entSkills {
		if s == "art-prompt-direction" {
			foundEnt = true
			break
		}
	}
	if !foundEnt {
		t.Fatalf("expected art-prompt-direction for entities_3d sector, got %v", entSkills)
	}
}
