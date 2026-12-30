package workbenchai

import (
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

type loadedSkill struct {
	Name        string
	Description string
	Body        string
	Path        string
	Sectors     []string
	Loaded      bool
}

func canonicalSkillNames() []string {
	seen := map[string]bool{}
	var names []string
	for _, list := range DefaultSectorSkillMap {
		for _, name := range list {
			if !seen[name] {
				seen[name] = true
				names = append(names, name)
			}
		}
	}
	sort.Strings(names)
	return names
}

func skillSectorsMap() map[string][]string {
	out := map[string][]string{}
	for sector, list := range DefaultSectorSkillMap {
		for _, name := range list {
			out[name] = append(out[name], sector)
		}
	}
	for name := range out {
		sort.Strings(out[name])
	}
	return out
}

func parseSkillMarkdown(raw string) (name, description, body string) {
	trimmed := strings.TrimSpace(raw)
	if !strings.HasPrefix(trimmed, "---") {
		return "", "", trimmed
	}
	rest := strings.TrimPrefix(trimmed, "---")
	rest = strings.TrimLeft(rest, "\r\n")
	idx := strings.Index(rest, "\n---")
	if idx < 0 {
		return "", "", trimmed
	}
	frontmatter := rest[:idx]
	body = strings.TrimSpace(rest[idx+4:])
	for _, line := range strings.Split(frontmatter, "\n") {
		line = strings.TrimSpace(line)
		if strings.HasPrefix(line, "name:") {
			name = strings.TrimSpace(strings.TrimPrefix(line, "name:"))
			name = strings.Trim(name, `"'`)
		} else if strings.HasPrefix(line, "description:") {
			description = strings.TrimSpace(strings.TrimPrefix(line, "description:"))
			description = strings.Trim(description, `"'`)
		}
	}
	return name, description, body
}

func loadRepoSkills(repoRoot string) ([]loadedSkill, []string) {
	names := canonicalSkillNames()
	sectorsBySkill := skillSectorsMap()
	var skills []loadedSkill
	var errs []string
	for _, name := range names {
		relPath := filepath.Join(".agents", "skills", name, "SKILL.md")
		fullPath := filepath.Join(repoRoot, relPath)
		raw, err := os.ReadFile(fullPath)
		if err != nil {
			errs = append(errs, fmt.Sprintf("%s: %v", name, err))
			skills = append(skills, loadedSkill{
				Name:    name,
				Sectors: sectorsBySkill[name],
				Path:    relPath,
				Loaded:  false,
			})
			continue
		}
		parsedName, desc, body := parseSkillMarkdown(string(raw))
		if parsedName == "" {
			parsedName = name
		}
		skills = append(skills, loadedSkill{
			Name:        parsedName,
			Description: desc,
			Body:        body,
			Path:        relPath,
			Sectors:     sectorsBySkill[name],
			Loaded:      true,
		})
	}
	return skills, errs
}

// routeSkillsForRequest selects canonical skill names for the given sector or prompt keywords.
// Always includes "workspace-authoring".
func routeSkillsForRequest(sector, userPrompt string) []string {
	seen := map[string]bool{}
	var selected []string
	add := func(name string) {
		if name != "" && !seen[name] {
			seen[name] = true
			selected = append(selected, name)
		}
	}

	sec := strings.ToLower(strings.TrimSpace(sector))
	if sec != "" {
		if list, ok := DefaultSectorSkillMap[sec]; ok {
			for _, name := range list {
				add(name)
			}
		}
	} else {
		p := strings.ToLower(userPrompt)
		keywordRoutes := []struct {
			keywords []string
			skill    string
		}{
			{[]string{"brief", "concept", "pitch", "chipset", "genre", "玩法", "立项", "策划"}, "game-concept-and-brief"},
			{[]string{"prompt", "style", "palette", "turnaround", "concept art", "提示词", "画风", "风格圣经", "三视图", "概念图", "人设", "配色"}, "art-prompt-direction"},
			{[]string{"audio", "sfx", "sound", "music", "ambient"}, "game-audio-workflow"},
			{[]string{"vfx", "particle", "shader", "glow", "effect"}, "game-vfx-workflow"},
			{[]string{"ui", "hud", "menu", "button", "dialog", "interface"}, "game-ui-workflow"},
			{[]string{"voxel", "character", "rig", "skin", "npc", "mob", "sprite"}, "character-voxel-and-rig"},
			{[]string{"3d", "mesh", "cc0", "glb", "gltf", "model", "prop", "block"}, "3d-production-routing"},
			{[]string{"level", "map", "biome", "structure", "trigger", "graph", "script", "container"}, "game-level-design"},
			{[]string{"review", "screenshot", "visual", "inspect", "look"}, "gameplay-visual-review"},
			{[]string{"handoff", "export", "package", "deliver", "release"}, "feature-handoff"},
		}
		for _, route := range keywordRoutes {
			for _, kw := range route.keywords {
				if strings.Contains(p, kw) {
					add(route.skill)
					break
				}
			}
		}
	}

	add("workspace-authoring")
	return selected
}

// BuildProjectSystemPromptWithSkills builds a project-sandboxed system prompt with
// a compact 9-skill index and the full bodies of matched skills.
func BuildProjectSystemPromptWithSkills(repoRoot string, proj ProjectInfo, sector, targetID, handoffPath, userPrompt string) string {
	base := BuildProjectSystemPrompt(proj, sector, targetID, handoffPath)
	if strings.TrimSpace(repoRoot) == "" {
		return base
	}
	skills, _ := loadRepoSkills(repoRoot)
	if len(skills) == 0 {
		return base
	}

	byName := map[string]loadedSkill{}
	for _, s := range skills {
		byName[s.Name] = s
	}

	var b strings.Builder
	b.WriteString(base)
	b.WriteString("\n## Available Repo Skills\n")
	for _, s := range skills {
		if !s.Loaded {
			continue
		}
		if s.Description != "" {
			fmt.Fprintf(&b, "- **%s**: %s\n", s.Name, s.Description)
		} else {
			fmt.Fprintf(&b, "- **%s**\n", s.Name)
		}
	}

	matched := routeSkillsForRequest(sector, userPrompt)
	if len(matched) > 0 {
		b.WriteString("\n## Active Skills\n")
		for _, name := range matched {
			s, ok := byName[name]
			if !ok || !s.Loaded || s.Body == "" {
				continue
			}
			fmt.Fprintf(&b, "\n### Skill: %s\n%s\n", s.Name, s.Body)
		}
	}
	return b.String()
}

func (svc *Service) handleGetSkillsHealth(w http.ResponseWriter, r *http.Request) {
	if !svc.requireLocal(w, r, false) {
		return
	}
	repoRoot := ""
	if svc.rootDir != nil {
		repoRoot = svc.rootDir()
	}
	loaded, errs := loadRepoSkills(repoRoot)
	summaries := make([]SkillSummary, 0, len(loaded))
	for _, s := range loaded {
		summaries = append(summaries, SkillSummary{
			Name:        s.Name,
			Description: s.Description,
			Sectors:     s.Sectors,
			Path:        s.Path,
			Loaded:      s.Loaded,
		})
	}
	writeJSON(w, http.StatusOK, SkillsHealthResponse{
		OK:        len(errs) == 0,
		RepoRoot:  repoRoot,
		Skills:    summaries,
		SectorMap: DefaultSectorSkillMap,
		Errors:    errs,
	})
}
