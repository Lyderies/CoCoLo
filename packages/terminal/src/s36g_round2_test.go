package main

import (
	"context"
	"fmt"
	"reflect"
	"strings"
	"testing"
	"unicode/utf8"

	tea "charm.land/bubbletea/v2"
)

// GL-25.MED-1: a real keyboard pick-list, using the core's stop confirmation.
func TestS36gR2DraftChoicesAndCancel(t *testing.T) {
	m, c := s36gOwnerModel()
	m.goal.State = "draft"
	m = key(m, "tab")
	mustContain(t, "draft choice", screen(m, 110, 45), "> Approve (recommended)", "Change", "Cancel")
	m = key(m, "down")
	mustContain(t, "change selection", screen(m, 110, 45), "> Change")
	m = key(m, "enter")
	if m.view != "goal_form" || m.goalForm != "edit" {
		t.Fatal("Change did not open editing")
	}
	m = key(m, "esc")
	m = key(m, "tab")
	m = key(key(m, "down"), "down")
	m = key(m, "enter")
	if len(c.Actions) != 1 || c.Actions[0].Method != "goal.stop" || c.Actions[0].Params["id"] != m.goal.ID || m.control == nil {
		t.Fatalf("Cancel did not request core confirmation: %+v", c.Actions)
	}
	mustContain(t, "cancel confirm", screen(m, 110, 40), "Cancel this draft?")
	m = key(m, "esc")
	if len(c.Actions) != 1 || m.view != "goal" {
		t.Fatal("dismissal changed draft")
	}
	m = key(m, "x")
	m = key(m, "enter")
	if len(c.Actions) != 3 || c.Actions[2].Confirm != "bound-token" || !reflect.DeepEqual(c.Actions[1].Params, c.Actions[2].Params) {
		t.Fatalf("cancel confirm not bound: %+v", c.Actions)
	}
	mustContain(t, "cancel queued", m.toast, "Requested", "waiting for the runner")
}

// TERM-17.MED-2: 40 steps must not add 40 detail RPCs.
func TestS36gR2BoundedPollAndEvidence(t *testing.T) {
	for _, opened := range []string{"", "S-19"} {
		calls := []string{}
		var s Snapshot
		readGoalSnapshot(func(method string, p map[string]any) (map[string]any, error) {
			calls = append(calls, method)
			switch method {
			case "goal.get":
				return map[string]any{"goal": map[string]any{"id": "G-1", "checks": []any{map[string]any{"id": "C-1", "text": "Verified", "status": "evidence"}}}}, nil
			case "goal.steps":
				rows := []any{}
				for i := 0; i < 40; i++ {
					rows = append(rows, map[string]any{"id": fmt.Sprintf("S-%d", i), "state": "DONE", "checks": []any{"C-1"}, "evidence": []any{map[string]any{"check": "C-1", "id": "E-1", "ref": "commit"}}})
				}
				return map[string]any{"steps": rows}, nil
			case "goal.step":
				if p["id"] != opened {
					t.Errorf("unopened detail fetched: %v", p)
				}
				return map[string]any{"step": map[string]any{"id": opened, "state": "DONE", "checks": []any{"C-1"}, "evidence": []any{map[string]any{"check": "C-1", "id": "E-1", "ref": "commit"}}}}, nil
			case "goal.log":
				return map[string]any{"total": 240, "rows": []any{}}, nil
			}
			t.Fatalf("unexpected RPC %s", method)
			return nil, nil
		}, SnapOpts{Screen: "goal", GoalStep: opened}, &s)
		want := []string{"goal.get", "goal.steps"}
		if opened != "" {
			want = append(want, "goal.step", "goal.log", "goal.log")
		}
		if !reflect.DeepEqual(calls, want) {
			t.Errorf("poll calls = %v, want %v", calls, want)
		}
		if s.Goal == nil || len(s.Goal.Steps) != 40 || goalState(s.Goal.Steps[19]) != "DONE" {
			t.Fatalf("lost bulk evidence: %+v", s.Goal)
		}
	}
}

// TERM-17.MED-2 / GL-25.LOW-1: fail each stage, preserve the complete previous view.
func TestS36gR2PollFailureKeepsCompleteState(t *testing.T) {
	for _, stage := range []string{"goal.get", "goal.steps", "goal.step", "goal.log"} {
		t.Run(stage, func(t *testing.T) {
			m, _ := s36gOwnerModel()
			old := *m.goal
			step := old.Steps[0]
			m.goalStep, m.goalStepID, m.view = &step, step.ID, "goal_step"
			var s Snapshot
			calls := 0
			readGoalSnapshot(func(method string, p map[string]any) (map[string]any, error) {
				calls++
				if method == stage {
					return nil, context.DeadlineExceeded
				}
				switch method {
				case "goal.get":
					return map[string]any{"goal": map[string]any{"id": old.ID, "text": "partial", "checks": []any{map[string]any{"id": "C-1", "text": "check"}}}}, nil
				case "goal.steps":
					return map[string]any{"steps": []any{map[string]any{"id": step.ID, "state": "DONE", "checks": []any{"C-1"}}}}, nil
				case "goal.step":
					return map[string]any{"step": map[string]any{"id": step.ID, "checks": []any{"C-1"}}}, nil
				case "goal.log":
					return map[string]any{"rows": []any{}}, nil
				}
				return nil, nil
			}, SnapOpts{Screen: "goal_step", GoalStep: step.ID}, &s)
			m = m.apply(s, nil)
			if !reflect.DeepEqual(m.goal, &old) || !reflect.DeepEqual(m.goalStep, &step) {
				t.Errorf("%s replaced complete data with partial: %+v", stage, m.goal)
			}
			mustContain(t, "read failure", m.goalReason, "last data", "deadline")
			mustNotContain(t, "no duplicate invitation", strings.Join(m.goalView(40), "\n"), "Press n", "n for a new goal")
			if calls > 5 {
				t.Errorf("unbounded failure calls: %d", calls)
			}
		})
	}
}

func TestS36gR2GetErrorWithoutGoalHasReason(t *testing.T) {
	var s Snapshot
	readGoalSnapshot(func(string, map[string]any) (map[string]any, error) { return nil, context.DeadlineExceeded }, SnapOpts{Screen: "goal"}, &s)
	m := NewModel(true)
	m.view = "goal"
	m = m.apply(s, nil)
	out := strings.Join(m.goalView(35), "\n")
	mustContain(t, "get reason", out, "deadline")
	mustNotContain(t, "failed read is not absent goal", out, "Press n", "n for a new goal")
}

func TestS36gR2IntegerRecommendation(t *testing.T) {
	for _, index := range []int{0, 1} {
		qs := parseGoalQuestions([]any{map[string]any{"id": "Q-1", "options": []any{"Same", "Same"}, "recommended": float64(index)}})
		d := goalDecision(qs[0])
		for i, o := range d.Options {
			if o.Recommended != (i == index) {
				t.Errorf("index %d option %d: %+v", index, i, o)
			}
		}
		out := strip(RenderDecisionsInbox(NewTheme(true, true), qs, 100))
		mustContain(t, "indexed recommendation", out, fmt.Sprintf("%d Same (recommended)", index+1))
		if strings.Count(out, "(recommended)") != 1 {
			t.Errorf("not exactly one recommendation: %s", out)
		}
	}
}
func TestS36gR2StopReasonByteCap(t *testing.T) {
	for _, paste := range []bool{false, true} {
		m, c := s36gOwnerModel()
		m = key(m, "s")
		text := strings.Repeat("界", 1000)
		if paste {
			next, _ := m.update(tea.PasteMsg{Content: text})
			m = next.(Model)
		} else {
			next, _ := m.goalFormKey(tea.KeyPressMsg{Text: text})
			m = next.(Model)
		}
		if len(m.goalText) > 2000 || !utf8.ValidString(m.goalText) {
			t.Fatalf("stop cap bytes=%d valid=%v", len(m.goalText), utf8.ValidString(m.goalText))
		}
		m = key(m, "enter")
		if len(c.Actions) != 1 || len(str(c.Actions[0].Params["reason"])) > 2000 {
			t.Fatal("over-cap stop submitted")
		}
	}
}
func TestS36gR2EvidenceRowsSeparated(t *testing.T) {
	checks := map[string]GoalCheck{"C-1": {ID: "C-1", Text: "Check"}}
	s := parseGoalStep(map[string]any{"checks": []any{"C-1"}, "evidence": []any{map[string]any{"check": "C-1", "id": "E-1", "ref": "abc"}, map[string]any{"check": "C-1"}, map[string]any{"check": "C-1", "id": "E-2", "ref": "def"}}}, checks)
	if s.Checks[0].Evidence != "E-1 abc, E-2 def" {
		t.Fatalf("evidence = %q", s.Checks[0].Evidence)
	}
	empty := parseGoalStep(map[string]any{"checks": []any{"C-1"}, "evidence": []any{map[string]any{"check": "C-1"}}}, checks)
	mustNotContain(t, "empty evidence", strip(RenderStep(NewTheme(true, true), empty, 100)), "✓")
}
func TestS36gR2SelectedStepRowMarker(t *testing.T) {
	m, _ := s36gOwnerModel()
	m.goal.Steps = m.goal.Steps[1:]
	m.goalSel = 0
	out := strip(strings.Join(m.goalView(100), "\n"))
	mustContain(t, "selected row", out, "> [DONE] S-1")
	m = key(m, "down")
	out = strip(strings.Join(m.goalView(100), "\n"))
	mustContain(t, "moved marker", out, "> [RUNNING] S-2")
	mustNotContain(t, "old marker", out, "> [DONE] S-1")
}
func TestS36gR2CleanKeepsWordBoundaries(t *testing.T) {
	if got := clean("first\nsecond\r\nthird"); got != "first second third" {
		t.Fatalf("clean = %q", got)
	}
}
func TestS36gR2EmptyDecisionsClearStale(t *testing.T) {
	c, _ := s36gClient(t)
	s, err := c.Snapshot(SnapOpts{Screen: "decisions"})
	if err != nil {
		t.Fatal(err)
	}
	// Parse a successful empty decisions response after a previously populated read.
	s.GoalQuestions = parseGoalQuestions([]any{})
	m, _ := s36gOwnerModel()
	m.view = "decisions"
	m.goalQuestions = []GoalQuestion{{ID: "stale"}, {ID: "answered", Answered: "Yes"}}
	m = m.apply(s, nil)
	if len(m.goalQuestions) != 1 || m.goalQuestions[0].ID != "answered" {
		t.Fatalf("stale inbox: %+v", m.goalQuestions)
	}
}
func TestS36gR2OverCapReorderBlocked(t *testing.T) {
	m, c := s36gOwnerModel()
	for len(m.goal.Steps) < 41 {
		m.goal.Steps = append(m.goal.Steps, GoalStep{ID: fmt.Sprintf("S-%d", len(m.goal.Steps)+1)})
	}
	m = key(m, "]")
	if len(c.Actions) != 0 {
		t.Fatal("submitted over-cap step order")
	}
	mustContain(t, "incomplete reorder reason", m.toast, "reorder", "incomplete")
}

// TERM-17.MED-2: the actual bulk contract supplies check.status instead of separate evidence records.
func TestS36gR2CoreBulkCheckStatus(t *testing.T) {
	var s Snapshot
	calls := 0
	readGoalSnapshot(func(method string, p map[string]any) (map[string]any, error) {
		calls++
		if method == "goal.get" {
			return map[string]any{"goal": map[string]any{"id": "G-1", "checks": []any{map[string]any{"id": "C-1", "status": "evidence"}}}}, nil
		}
		if method == "goal.steps" {
			// Round 3: DONE now requires evidence in addition to the runner status.
			return map[string]any{"steps": []any{map[string]any{"id": "S-1", "state": "DONE", "checks": []any{"C-1"}, "evidence": []any{map[string]any{"check": "C-1", "id": "E-1", "ref": "commit"}}}}}, nil
		}
		return nil, context.DeadlineExceeded
	}, SnapOpts{Screen: "goal"}, &s)
	if s.Goal == nil || goalState(s.Goal.Steps[0]) != "DONE" || calls != 2 {
		t.Fatalf("core bulk status lost: calls=%d goal=%+v", calls, s.Goal)
	}
}

// TERM-17.MED-2 / TERM-17.LOW-8: core cut replies are incomplete, not a new good state.
func TestS36gR2IncompletePollKeepsCompleteState(t *testing.T) {
	m, c := s36gOwnerModel()
	old := *m.goal
	var s Snapshot
	readGoalSnapshot(func(method string, p map[string]any) (map[string]any, error) {
		if method == "goal.get" {
			return map[string]any{"goal": map[string]any{"id": old.ID, "text": "partial"}}, nil
		}
		return map[string]any{"steps": []any{map[string]any{"id": "S-1", "state": "DONE"}}, "incomplete": true}, nil
	}, SnapOpts{Screen: "goal"}, &s)
	m = m.apply(s, nil)
	if !reflect.DeepEqual(m.goal, &old) {
		t.Fatal("incomplete reply replaced last complete goal")
	}
	mustContain(t, "incomplete state reason", m.goalReason, "incomplete", "last data")
	m = key(m, "]")
	if len(c.Actions) != 0 {
		t.Fatal("reorder sent from incomplete poll")
	}
}
