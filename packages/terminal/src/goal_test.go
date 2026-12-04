package main

// Goal loop terminal tests (part G0; requirement GL-25 of DESIGN-0.4.0-goal-loop.md section 7). Red until G6 builds the
// screens. Snapshot style: the fixture below is rendered in truecolour, 16 colours and no colour and checked line by
// line (plain text) plus colour rules (green only on evidence-complete steps). The terminal reads only through the core
// API (TERM-17), so the renderers take the data the core returned.

import (
	"bytes"
	"strings"
	"testing"

	"charm.land/lipgloss/v2"
	"github.com/charmbracelet/colorprofile"
)

func goalFixture() GoalData {
	return GoalData{
		ID: "G-1", Text: "Release CoCoLo 0.4.0 inside the cut line", State: "running", Iteration: 37,
		ChecksDone: 9, ChecksTotal: 14, NextStep: "step 2 (runner r3 review)", CoBits: 3, CoBitCeiling: 6,
		Steps: []GoalStep{
			{ID: "S-0", Title: "RECURRING billing probe returns probe_unavailable", State: "RUNNING", CoBits: 1, Note: "Opus high (recurring)"},
			{ID: "S-1", Title: "Routing decisions", State: "DONE", Pct: 100,
				Checks: []GoalCheck{{ID: "C-1", Text: "owner chose a profile", Evidence: "E-3 D-9"}}},
			{ID: "S-2", Title: "Runner fix round 2, r3 review, Codex adapter", State: "RUNNING", Pct: 70, CoBits: 2, Note: "review by Codex next",
				Checks: []GoalCheck{
					{ID: "C-4", Text: "r2 findings fixed, tests red then green", Evidence: "E-31 37736f9 (121/121)"},
					{ID: "C-5", Text: "r3 review ready, by Codex", Waiting: "U-212 review (Codex, running)"},
					{ID: "C-6", Text: "two automatic hand-offs on the real project"}},
				Units: []GoalUnit{{ID: "U-212", Kind: "review", Provider: "Codex", Model: "gpt-6.1-sol", Effort: "medium", State: "running", Author: "Claude", Minutes: 14}},
				Log:   []string{"21:04 U-209 merged after review U-208 (Codex, ready)"}},
			{ID: "S-6", Title: "Push and draft PR for real CI", State: "BLOCKED", Note: "waiting for you (question Q-12)"},
			// A step that claims DONE while one check has no evidence: it cannot exist, so the screen must not show DONE.
			{ID: "S-9", Title: "Claimed done without evidence", State: "DONE",
				Checks: []GoalCheck{{ID: "C-9", Text: "ci green"}}},
		},
		Questions: []GoalQuestion{{ID: "Q-12", Text: "Install 0.8.41 into the control project now?",
			Options: []string{"Yes, after CI is green", "Later"}, Recommended: "Yes, after CI is green"}},
	}
}

func prefix(s lipgloss.Style) string {
	r := s.Render("Z")
	return r[:strings.Index(r, "Z")]
}

func downsample(s string, p colorprofile.Profile) string {
	var b bytes.Buffer
	w := &colorprofile.Writer{Forward: &b, Profile: p}
	w.Write([]byte(s))
	return b.String()
}

func lineWith(out, needle string) string {
	for _, l := range strings.Split(out, "\n") {
		if strings.Contains(l, needle) {
			return l
		}
	}
	return ""
}

// GL-25: the Goal view shows the goal, the done-when meter, the steps with their states and CoBits, and what waits for you.
func TestGL25_GoalViewShowsGoalStepsAndWaiting(t *testing.T) {
	out := strip(RenderGoal(NewTheme(true, true), goalFixture(), 110))
	mustContain(t, "goal view", out, "Release CoCoLo 0.4.0 inside the cut line", "running", "iteration 37",
		"9 of 14 checks have evidence", "next: step 2 (runner r3 review)", "RECURRING billing probe", "Routing decisions",
		"Runner fix round 2", "BLOCKED", "waiting for you (question Q-12)", "Waiting for you (1)", "Q-12",
		"Install 0.8.41 into the control project now?", "Yes, after CI is green")
	mustContain(t, "key hints", lineWith(out, "(recommended)"), "(recommended)")
}

// GL-25: no colour mode uses labels, never a colour escape.
func TestGL25_GoalViewNoColourUsesLabels(t *testing.T) {
	out := RenderGoal(NewTheme(true, true), goalFixture(), 110)
	mustContain(t, "no-colour goal view", out, "[DONE]", "[BLOCKED]", "[RUNNING]")
	if strings.Contains(out, "\x1b[3") || strings.Contains(out, "\x1b[9") {
		t.Fatal("colour escape in no-colour mode")
	}
}

// GL-25: truecolour and 16 colours both render the same text; 16 colours carry no 24-bit or 256-colour escape.
func TestGL25_GoalViewTruecolourAnd16Colours(t *testing.T) {
	th := NewTheme(true, false)
	out := RenderGoal(th, goalFixture(), 110)
	if !strings.Contains(out, "38;2;") {
		t.Fatal("truecolour output has no 24-bit colour")
	}
	small := downsample(out, colorprofile.ANSI)
	if strings.Contains(small, "38;2;") || strings.Contains(small, "38;5;") || strings.Contains(small, "48;2;") {
		t.Fatal("16-colour output still has a 24-bit or 256-colour escape")
	}
	if !strings.Contains(small, "\x1b[") {
		t.Fatal("16-colour output lost its colour")
	}
	if strip(small) != strip(out) {
		t.Fatal("the text differs between colour depths")
	}
}

// GL-25: green appears only on evidence-complete DONE steps; a DONE without evidence cannot be shown (DONE cannot exist
// without evidence), and the Verified token is used nowhere else.
func TestGL25_GreenOnlyOnEvidenceCompleteSteps(t *testing.T) {
	th := NewTheme(true, false)
	out := RenderGoal(th, goalFixture(), 110)
	green := prefix(th.Verified)
	if green == "" {
		t.Fatal("the Verified style has no colour")
	}
	for _, l := range strings.Split(out, "\n") {
		if strings.Contains(l, green) && !strings.Contains(strip(l), "Routing decisions") {
			t.Fatalf("green used on a line that is not an evidence-complete DONE step: %q", strip(l))
		}
	}
	if !strings.Contains(lineWith(out, "Routing decisions"), green) {
		t.Fatal("the evidence-complete DONE step is not green")
	}
	bad := strip(lineWith(out, "Claimed done without evidence"))
	if strings.Contains(bad, "DONE") {
		t.Fatalf("a step without evidence is shown as DONE: %q", bad)
	}
}

// GL-25: the Step view shows done-when checks with evidence, waiting checks, the step's CoBits and its log tail.
func TestGL25_StepViewShowsChecksEvidenceCoBitsAndLog(t *testing.T) {
	s := goalFixture().Steps[2]
	out := strip(RenderStep(NewTheme(true, true), s, 100))
	mustContain(t, "step view", out, "Step S-2", "Runner fix round 2, r3 review, Codex adapter", "70%", "Done when",
		"✓ C-4", "E-31 37736f9 (121/121)", "· C-5", "waiting: U-212 review (Codex, running)", "· C-6", "not started",
		"CoBits", "U-212", "review", "Codex", "medium", "running 14 min", "author was Claude",
		"Log", "21:04 U-209 merged after review U-208 (Codex, ready)")
}

// GL-25: the Decisions inbox lists open questions oldest first with the recommendation and a why key; answered ones
// stay visible, dimmed.
func TestGL25_DecisionsInboxOrderRecommendationAndAnswered(t *testing.T) {
	th := NewTheme(true, false)
	qs := []GoalQuestion{
		{ID: "Q-3", Text: "Open the draft PR?", Options: []string{"Yes (recommended)", "Later"}, Recommended: "Yes (recommended)", Asked: 300},
		{ID: "Q-1", Text: "Keep the 0.4.0 date?", Options: []string{"Yes", "No"}, Answered: "Yes", Asked: 100},
		{ID: "Q-2", Text: "Install 0.8.41?", Options: []string{"Yes", "Later"}, Recommended: "Yes", Asked: 200},
	}
	out := RenderDecisionsInbox(th, qs, 100)
	p := strip(out)
	mustContain(t, "inbox", p, "Q-3", "Q-1", "Q-2", "? why", "recommended")
	if !(strings.Index(p, "Q-1") < strings.Index(p, "Q-2") && strings.Index(p, "Q-2") < strings.Index(p, "Q-3")) {
		t.Fatal("questions are not oldest first (by Asked)")
	}
	if !strings.Contains(lineWith(out, "Keep the 0.4.0 date?"), prefix(th.Dim)) {
		t.Fatal("an answered question is not dimmed")
	}
}

// GL-25 / decision 620: no money, model names or model choice on these screens.
func TestGL25_NoMoneyAndNoModelChoice(t *testing.T) {
	th := NewTheme(true, true)
	all := strings.ToLower(strip(RenderGoal(th, goalFixture(), 110)) + strip(RenderStep(th, goalFixture().Steps[2], 100)) +
		strip(RenderDecisionsInbox(th, goalFixture().Questions, 100)))
	if len(all) == 0 {
		t.Fatal("the screens are empty")
	}
	mustNotContain(t, "goal screens", all, "$", "usd", "cost", "price", "which model", "choose a model", "model picker", "gpt-6.1-sol", "opus", "sonnet", "haiku", "gemini-")
}

// GL-25 / design section 1: `g` opens the Goal view from Home (focus on the CoBits list; in the input box g types).
func TestGL25_GKeyOpensTheGoalViewFromHome(t *testing.T) {
	m := seeded(t, true)
	m = press(m, "tab")
	m = press(m, "g")
	if m.view != "goal" {
		t.Fatalf("g from Home opened %q, want the goal view", m.view)
	}
	typed := press(seeded(t, true), "g")
	if typed.input != "g" || typed.view == "goal" {
		t.Fatal("g in the input box must type, not open the goal view")
	}
}
