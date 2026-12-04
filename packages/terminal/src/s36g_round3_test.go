package main

import (
	"context"
	"fmt"
	"strings"
	"testing"

	"github.com/charmbracelet/colorprofile"
)

func TestS36gR3DraftCancelExplainsHistory(t *testing.T) {
	m, _ := s36gOwnerModel()
	m.goal.State = "draft"
	m = key(m, "x")
	mustContain(t, "cancel consequence", screen(m, 110, 40),
		"Cancel this draft?", "The draft is kept in the goal history as stopped; nothing has run.")
}

func TestS36gR3AbsentGoalInvitesNewOrImport(t *testing.T) {
	for _, code := range []string{"unavailable", "missing", "not_found", "deadline", "invalid_reply"} {
		t.Run(code, func(t *testing.T) {
			var s Snapshot
			readGoalSnapshot(func(string, map[string]any) (map[string]any, error) {
				if code == "deadline" {
					return nil, context.DeadlineExceeded
				}
				if code == "invalid_reply" {
					return map[string]any{"goal": map[string]any{"text": "damaged"}}, nil
				}
				return nil, &CoreError{Code: code, Text: "the goal records are missing or unreadable"}
			}, SnapOpts{Screen: "goal"}, &s)
			m := NewModel(true)
			m.view, m.w, m.h = "goal", 110, 40
			m = m.apply(s, nil)
			out := strip(strings.Join(m.goalView(36), "\n"))
			if code == "deadline" || code == "invalid_reply" {
				mustNotContain(t, "failed read is not absent", out, "No goal yet", "Press n")
				mustContain(t, "read failure reason", out, s.GoalReason)
				return
			}
			mustContain(t, "first goal invitation", out, "No goal yet. Press n for a new goal or i to import one.", "missing or unreadable")
			for _, shortcut := range []string{"n", "i"} {
				next := key(m, shortcut)
				if next.view != "goal_form" {
					t.Errorf("%s did not open the form", shortcut)
				}
			}
			// An unavailable read after a successful one still keeps the last goal.
			old, _ := s36gOwnerModel()
			old = old.apply(s, nil)
			mustContain(t, "retained goal", old.goalReason, "Showing last data")
			mustNotContain(t, "no duplicate invitation", strip(strings.Join(old.goalView(40), "\n")), "No goal yet", "Press n")
		})
	}
}

func TestS36gR3GoalAndStepShareEvidenceGate(t *testing.T) {
	for _, tc := range []struct {
		name, status, opened, want   string
		bulkEvidence, detailEvidence bool
	}{
		{"status alone", "evidence", "", "RUNNING", false, false},
		{"status alone opened", "evidence", "S-1", "RUNNING", false, false},
		{"detail supplies evidence", "open", "S-1", "DONE", false, true},
		{"detail removes bulk evidence", "evidence", "S-1", "RUNNING", true, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			step := func(evidence bool) map[string]any {
				r := map[string]any{"id": "S-1", "title": "Evidence gate", "state": "DONE", "checks": []any{"C-1"}}
				if evidence {
					r["evidence"] = []any{map[string]any{"check": "C-1", "id": "E-1", "ref": "commit"}}
				}
				return r
			}
			var s Snapshot
			readGoalSnapshot(func(method string, _ map[string]any) (map[string]any, error) {
				switch method {
				case "goal.get":
					return map[string]any{"goal": map[string]any{"id": "G-1", "checks": []any{map[string]any{"id": "C-1", "status": tc.status}}}}, nil
				case "goal.steps":
					return map[string]any{"steps": []any{step(tc.bulkEvidence)}}, nil
				case "goal.step":
					return map[string]any{"step": step(tc.detailEvidence)}, nil
				case "goal.log":
					return map[string]any{"rows": []any{}}, nil
				}
				t.Fatalf("unexpected RPC %s", method)
				return nil, nil
			}, SnapOpts{Screen: "goal", GoalStep: tc.opened}, &s)
			if s.Goal == nil || len(s.Goal.Steps) != 1 {
				t.Fatalf("no goal projection: %+v", s)
			}
			th := NewTheme(true, false)
			for _, profile := range []colorprofile.Profile{colorprofile.TrueColor, colorprofile.ANSI, colorprofile.Ascii} {
				goal := downsample(RenderGoal(th, *s.Goal, 100), profile)
				mustContain(t, "goal evidence state", strip(goal), "["+tc.want+"] S-1")
				if tc.want == "RUNNING" && profile != colorprofile.Ascii {
					green := prefix(th.Verified)
					if profile == colorprofile.ANSI {
						green = "\x1b[32m"
					}
					mustNotContain(t, "no evidence no green", goal, green)
				}
				if tc.opened != "" {
					if s.GoalStep == nil {
						t.Fatal("no opened step")
					}
					mustContain(t, "step evidence state", strip(downsample(RenderStep(th, *s.GoalStep, 100), profile)), "["+tc.want+"]")
				}
			}
		})
	}
}

func TestS36gR3LargeGoalsScrollAllSteps(t *testing.T) {
	for _, count := range []int{41, 100} {
		t.Run(fmt.Sprint(count), func(t *testing.T) {
			rows := make([]any, count)
			for i := range rows {
				rows[i] = map[string]any{"id": fmt.Sprintf("S-%d", i+1), "title": fmt.Sprintf("Step number %d", i+1), "state": "TODO"}
			}
			var s Snapshot
			readGoalSnapshot(func(method string, _ map[string]any) (map[string]any, error) {
				if method == "goal.get" {
					return map[string]any{"goal": map[string]any{"id": "G-large", "state": "running"}}, nil
				}
				if method == "goal.steps" {
					return map[string]any{"steps": rows}, nil
				}
				t.Fatalf("unexpected RPC %s", method)
				return nil, nil
			}, SnapOpts{Screen: "goal"}, &s)
			if s.Goal == nil || len(s.Goal.Steps) != count {
				t.Fatalf("%d-step goal did not load: %s", count, s.GoalReason)
			}
			m, c := s36gOwnerModel()
			m.w, m.h = 110, 24
			m = m.apply(s, nil)
			first := screen(m, 110, 24)
			mustContain(t, "first page", first, "Step number 1")
			lastRow := fmt.Sprintf("[TODO] S-%d  Step number %d", count, count)
			mustNotContain(t, "last row offscreen", first, lastRow)
			seen := ""
			for i := 0; i < count; i++ {
				seen += screen(m, 110, 24) + "\n"
				m = key(m, "pgdown")
			}
			for i := 1; i <= count; i++ {
				mustContain(t, "reachable row", seen, fmt.Sprintf("[TODO] S-%d  Step number %d", i, i))
			}
			m = key(m, "end")
			mustContain(t, "last page", screen(m, 110, 24), lastRow)
			m = key(m, "home")
			mustContain(t, "back to first page", screen(m, 110, 24), "[TODO] S-1  Step number 1")
			m = key(m, "]")
			if len(c.Actions) != 0 {
				t.Fatal("large goal sent an over-cap reorder")
			}
		})
	}
}
