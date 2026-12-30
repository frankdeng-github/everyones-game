package workspacecards

import (
	"fmt"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
)

var briefFeatureItemRe = regexp.MustCompile(`(?im)^\s*(?:[-*]|\d+\.|#{1,4})\s*(?:\[[ xX]\]\s*)?F\d+\b`)

// ScanProjectGaps inspects a project's workspace brief, cards, and checklist verdicts
// and returns a structured ProjectGapsResponse.
func ScanProjectGaps(projectID, projectPath string) ProjectGapsResponse {
	resp := ProjectGapsResponse{
		OK:        true,
		ProjectID: projectID,
		Stage:     "concept",
		ChecklistSummary: map[string]int{
			"pass":         0,
			"missing":      0,
			"broken":       0,
			"not_assessed": 0,
		},
		Gaps:      []ProjectGap{},
		NextSteps: []NextStepSuggestion{},
	}

	briefPath := filepath.Join(projectPath, "workspace", "context", "brief.md")
	if rawBrief, err := os.ReadFile(briefPath); err == nil {
		briefText := strings.TrimSpace(string(rawBrief))
		if briefText != "" {
			resp.HasBrief = true
			lower := strings.ToLower(briefText)
			if strings.Contains(lower, "keep") && strings.Contains(lower, "avoid") {
				resp.HasKeepAvoid = true
			}
			matches := briefFeatureItemRe.FindAllString(briefText, -1)
			resp.BriefItemCount = len(matches)
		}
	}

	if !resp.HasBrief {
		resp.Gaps = append(resp.Gaps, ProjectGap{
			ID:       "missing-brief",
			Category: "brief",
			Severity: "high",
			Title:    "Missing Game Brief (brief.md)",
			Detail:   "Create workspace/context/brief.md with genre, core loop, and Keep/Avoid guardrails.",
			Path:     "workspace/context/brief.md",
		})
	} else if !resp.HasKeepAvoid {
		resp.Gaps = append(resp.Gaps, ProjectGap{
			ID:       "missing-keep-avoid",
			Category: "brief",
			Severity: "medium",
			Title:    "Missing Keep/Avoid Guardrails in brief.md",
			Detail:   "Add explicit Keep and Avoid sections to workspace/context/brief.md.",
			Path:     "workspace/context/brief.md",
		})
	}

	wsDir := filepath.Join(projectPath, "workspace")
	totalCards := 0
	checklistItems := 0

	if entries, err := os.ReadDir(wsDir); err == nil {
		sort.Slice(entries, func(i, j int) bool { return entries[i].Name() < entries[j].Name() })
		for _, entry := range entries {
			if !entry.IsDir() || entry.Name() == "context" || strings.HasPrefix(entry.Name(), ".") {
				continue
			}
			stepDir := filepath.Join(wsDir, entry.Name())
			files, ferr := os.ReadDir(stepDir)
			if ferr != nil {
				continue
			}
			sort.Slice(files, func(i, j int) bool { return files[i].Name() < files[j].Name() })
			for _, f := range files {
				if f.IsDir() || !strings.HasSuffix(f.Name(), ".card.json") {
					continue
				}
				raw, rerr := os.ReadFile(filepath.Join(stepDir, f.Name()))
				if rerr != nil {
					continue
				}
				var doc CardDocument
				if derr := DecodeStrictJSON(raw, &doc); derr != nil {
					continue
				}
				totalCards++
				if doc.HumanPlaytested {
					resp.HumanPlaytested = true
				}
				if doc.Template == "checklist" {
					relCardPath := filepath.ToSlash(filepath.Join("workspace", entry.Name(), f.Name()))
					for _, item := range doc.Items {
						checklistItems++
						verdict := item.Verdict
						if verdict == "" {
							verdict = "not_assessed"
						}
						resp.ChecklistSummary[verdict]++
						if verdict == "broken" || verdict == "missing" {
							sev := "medium"
							if verdict == "broken" {
								sev = "high"
							}
							detail := strings.TrimSpace(item.Body)
							if detail == "" {
								detail = fmt.Sprintf("Checklist item %q is %s.", item.Title, verdict)
							}
							resp.Gaps = append(resp.Gaps, ProjectGap{
								ID:       "checklist-" + item.ID,
								Category: "checklist",
								Severity: sev,
								Title:    item.Title,
								Detail:   detail,
								Path:     relCardPath,
							})
						}
					}
				}
			}
		}
	}

	switch {
	case !resp.HasBrief:
		resp.Stage = "concept"
		resp.NextSteps = append(resp.NextSteps, NextStepSuggestion{
			ID:               "author-brief",
			Priority:         1,
			Title:            "Author Game Brief",
			Reason:           "No workspace/context/brief.md found yet.",
			RecommendedSkill: "game-concept-and-brief",
			TargetSector:     "concept",
			SuggestedPrompt:  "Help me draft a one-page Game Brief with Keep/Avoid guardrails and F1..Fn slice features.",
		})
	case totalCards == 0:
		resp.Stage = "brief_ready"
		resp.NextSteps = append(resp.NextSteps, NextStepSuggestion{
			ID:               "start-vertical-slice",
			Priority:         1,
			Title:            "Build First Vertical Slice",
			Reason:           "Game brief is ready, but no workspace cards exist yet.",
			RecommendedSkill: "game-level-design",
			TargetSector:     "level",
			SuggestedPrompt:  "Create the first vertical slice level and workspace card for F1.",
		})
	case checklistItems == 0 || resp.ChecklistSummary["broken"] > 0 || resp.ChecklistSummary["missing"] > 0:
		resp.Stage = "vertical_slice"
		resp.NextSteps = append(resp.NextSteps, NextStepSuggestion{
			ID:               "resolve-slice-gaps",
			Priority:         1,
			Title:            "Resolve Vertical Slice Gaps",
			Reason:           "Checklist items are missing, broken, or not yet created.",
			RecommendedSkill: "gameplay-visual-review",
			TargetSector:     "review",
			SuggestedPrompt:  "Review the vertical slice and update checklist verdicts with evidence.",
		})
	case !resp.HumanPlaytested:
		resp.Stage = "playtest_pending"
		resp.Gaps = append(resp.Gaps, ProjectGap{
			ID:       "missing-playtest",
			Category: "playtest",
			Severity: "medium",
			Title:    "Human Playtest Pending",
			Detail:   "No card has human_playtested=true yet.",
		})
		resp.NextSteps = append(resp.NextSteps, NextStepSuggestion{
			ID:               "run-human-playtest",
			Priority:         1,
			Title:            "Complete Human Playtest",
			Reason:           "All checklist items pass, awaiting human playtest sign-off.",
			RecommendedSkill: "gameplay-visual-review",
			TargetSector:     "review",
			SuggestedPrompt:  "Verify gameplay in Godot and record human_playtested sign-off.",
		})
	default:
		resp.Stage = "ready_for_export"
		resp.NextSteps = append(resp.NextSteps, NextStepSuggestion{
			ID:               "package-handoff",
			Priority:         1,
			Title:            "Package & Export Feature",
			Reason:           "Brief, checklist, and human playtest are complete.",
			RecommendedSkill: "feature-handoff",
			TargetSector:     "handoff",
			SuggestedPrompt:  "Package the verified project for final export and delivery.",
		})
	}

	return resp
}

func (s *Service) handleGetGaps(w http.ResponseWriter, r *http.Request) {
	proj, ok := s.requireProject(w, r, false)
	if !ok {
		return
	}
	resp := ScanProjectGaps(proj.ID, proj.Path)
	writeJSON(w, http.StatusOK, resp)
}
