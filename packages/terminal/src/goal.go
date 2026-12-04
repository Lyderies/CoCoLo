package main

import (
	"fmt"
	"sort"
	"strings"

	"charm.land/lipgloss/v2"
)

// Goal screens are pure renderers over core API projections (TERM-17 / GL-25).

// GoalData is what the Goal view shows.
type GoalData struct {
	ID, Text, State         string
	Iteration               int
	ChecksDone, ChecksTotal int
	NextStep                string
	CoBits, CoBitCeiling    int
	SelectedStep            string // optional row marker in the interactive Goal view
	Steps                   []GoalStep
	Questions               []GoalQuestion
}

// GoalStep is one row of the Goal view and the whole Step view.
type GoalStep struct {
	ID, Title, State string // state: TODO RUNNING BLOCKED DONE (a DONE step must have evidence on every check)
	Pct, CoBits      int
	Note             string
	Checks           []GoalCheck
	Units            []GoalUnit
	Log              []string
	Blocks           []string
}

type GoalCheck struct {
	ID, Text string
	Evidence string // "E-31 37736f9 (121/121)"; empty = no evidence yet
	Path     string // optional evidence file, opened only through the existing trusted viewer
	Waiting  string // what the check waits for, when it has no evidence
}

type GoalUnit struct {
	ID, Kind, Provider, Model, Effort, State, Author string
	Minutes                                          int
}

type GoalQuestion struct {
	ID, Text         string
	Options          []string
	Recommended      string
	RecommendedIndex *int   // zero-based core index; nil for legacy string recommendations
	Answered         string // the chosen option once answered ("" = open)
	Why              string
	Asked            int64 // epoch seconds; the inbox lists oldest first
}

// Child strings are filtered before styling, including direct renderer callers.
func goalLine(st lipgloss.Style, text string, w int) string {
	lines := wrapWords(clean(text), max(1, w))
	for i, line := range lines {
		lines[i] = st.Render(strings.TrimRight(line, " "))
	}
	return strings.Join(lines, "\n")
}
func evidenceComplete(s GoalStep) bool {
	if len(s.Checks) == 0 {
		return false
	}
	for _, c := range s.Checks {
		if strings.TrimSpace(c.Evidence) == "" {
			return false
		}
	}
	return true
}
func goalState(s GoalStep) string {
	state := strings.ToUpper(s.State)
	if state == "DONE" && !evidenceComplete(s) {
		return "RUNNING"
	}
	if !includes([]string{"DONE", "RUNNING", "BLOCKED", "TODO"}, state) {
		return "UNKNOWN"
	}
	return state
}
func RenderGoal(th Theme, g GoalData, w int) string {
	lines := []string{goalLine(th.Orch, fmt.Sprintf("Goal %s · %s · iteration %d", g.ID, g.State, g.Iteration), w),
		goalLine(th.Text, g.Text, w), goalLine(th.Model, fmt.Sprintf("Done when · %d of %d checks have evidence", g.ChecksDone, g.ChecksTotal), w),
		goalLine(th.Model, fmt.Sprintf("CoBits %d/%d · next: %s", g.CoBits, g.CoBitCeiling, g.NextStep), w),
		th.Muted.Render("Child content · goal, steps and questions from the core"), th.Nav.Render("Steps")}
	for _, s := range g.Steps {
		state := goalState(s)
		st := th.Model
		if state == "DONE" {
			st = th.Verified
		}
		if state == "BLOCKED" {
			st = th.Attn
		}
		// Wrap the title separately so a long row cannot hide state or the evidence gate.
		marker := ""
		if g.SelectedStep == s.ID {
			marker = "> "
		}
		lines = append(lines, goalLine(st, marker+fmt.Sprintf("[%s] %s  %s", state, s.ID, s.Title), w), goalLine(th.Model, fmt.Sprintf("  %d CoBits · %s", s.CoBits, s.Note), w))
	}
	open := 0
	for _, q := range g.Questions {
		if q.Answered == "" {
			open++
		}
	}
	lines = append(lines, th.Attn.Render(fmt.Sprintf("Waiting for you (%d)", open)))
	for _, q := range orderedQuestions(g.Questions) {
		if q.Answered == "" {
			lines = append(lines, questionLines(th, q, w)...)
		}
	}
	if open == 0 {
		lines = append(lines, th.Muted.Render("No open questions."))
	}
	return strings.Join(lines, "\n")
}
func RenderStep(th Theme, s GoalStep, w int) string {
	lines := []string{goalLine(th.Orch, "Step "+s.ID+" · "+s.Title, w), goalLine(th.Model, fmt.Sprintf("[%s] · %d%%", goalState(s), s.Pct), w),
		th.Muted.Render("Child content · checks, evidence, CoBits and log from the core"), th.Nav.Render("Done when")}
	for _, c := range s.Checks {
		mark, detail := "·", "not started"
		if c.Waiting != "" {
			detail = "waiting: " + c.Waiting
		}
		if strings.TrimSpace(c.Evidence) != "" {
			mark, detail = "✓", c.Evidence
		}
		// Checks are never green; Verified is reserved for a complete step.
		lines = append(lines, goalLine(th.Text, mark+" "+c.ID+"  "+c.Text, w), goalLine(th.Model, "  "+detail, w))
	}
	if len(s.Blocks) > 0 {
		lines = append(lines, th.Attn.Render("Blocks · what clears them"))
		for _, b := range s.Blocks {
			lines = append(lines, goalLine(th.Attn, b, w))
		}
	}
	lines = append(lines, th.Nav.Render("CoBits"))
	for _, u := range s.Units {
		elapsed := fmt.Sprintf("%d min", u.Minutes)
		if u.Minutes < 0 {
			elapsed = "elapsed unknown"
		}
		lines = append(lines, goalLine(th.Model, fmt.Sprintf("%s  %s  %s  %s", u.ID, u.Kind, unknownText(u.Provider), unknownText(u.Effort)), w), goalLine(th.Text, fmt.Sprintf("  %s %s · author was %s", unknownText(u.State), elapsed, unknownText(u.Author)), w))
	}
	lines = append(lines, th.Nav.Render("Log"))
	for _, l := range s.Log {
		lines = append(lines, goalLine(th.Text, l, w))
	}
	return strings.Join(lines, "\n")
}
func orderedQuestions(qs []GoalQuestion) []GoalQuestion {
	out := append([]GoalQuestion(nil), qs...)
	sort.SliceStable(out, func(i, j int) bool { return out[i].Asked < out[j].Asked })
	return out
}
func questionLines(th Theme, q GoalQuestion, w int) []string {
	st := th.Attn
	if q.Answered != "" {
		st = th.Dim
	}
	lines := []string{goalLine(st, q.ID+"  "+q.Text, w)}
	if q.Answered != "" {
		return append(lines, goalLine(st, "  Answered: "+q.Answered, w))
	}
	for i, o := range q.Options {
		if goalRecommended(q, i) && !strings.Contains(o, "(recommended)") {
			o += " (recommended)"
		}
		lines = append(lines, goalLine(th.Text, fmt.Sprintf("  %d %s", i+1, o), w))
	}
	return append(lines, th.Nav.Render("  Enter answer · ? why"))
}
func RenderDecisionsInbox(th Theme, q []GoalQuestion, w int) string {
	lines := []string{th.Orch.Render("Decisions inbox"), th.Muted.Render("Child content · questions from the core · oldest first")}
	for _, question := range orderedQuestions(q) {
		lines = append(lines, questionLines(th, question, w)...)
	}
	if len(q) == 0 {
		lines = append(lines, th.Text.Render("No questions waiting for you."))
	}
	return strings.Join(lines, "\n")
}

func goalRecommended(q GoalQuestion, i int) bool {
	if q.RecommendedIndex != nil {
		return i == *q.RecommendedIndex
	}
	return q.Options[i] == q.Recommended
}
