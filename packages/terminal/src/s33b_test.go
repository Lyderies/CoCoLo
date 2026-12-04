package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"net"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	tea "charm.land/bubbletea/v2"
)

// Same FakeCore records, handler and JSON-RPC frames as the unix fixture, over a
// pipe so the screen acceptance tests also run in a socket-restricted sandbox.
func t2Model(t *testing.T, mutate func(*FakeCore)) (Model, *FakeCore) {
	t.Helper()
	f := &FakeCore{Token: fakeToken, Scope: "owner", Proposed: true,
		Activity: map[string][]map[string]any{}, Output: map[string][]string{}}
	f.seed()
	f.Decisions = nil
	if mutate != nil {
		mutate(f)
	}
	a, b := net.Pipe()
	go f.serve(b)
	c := newClient("", fakeToken, protocolVersion)
	c.conn, c.rd = a, bufio.NewReader(a)
	t.Cleanup(func() { c.Close(); b.Close() })
	if _, err := c.call("initialize", map[string]any{"protocol": "1.0", "token": fakeToken}); err != nil {
		t.Fatal(err)
	}
	m := NewModel(true)
	m.core = c
	m.now = func() time.Time { return fakeNow }
	m.project = &Project{Name: "API project", Path: "/no-local-project-may-be-read"}
	m.st.prefs = &prefs{}
	return m.reload(), f
}

func t2Nav(m Model, n int) Model {
	return send(m, tea.KeyPressMsg{Code: rune('0' + n), Mod: tea.ModAlt})
}

// TERM-2/3/17, UI-7/8/9/13: full snapshots, one per screen, share the
// fakecore wire contract. Only fixtures may be updated explicitly by the builder.
func TestS33bScreens(t *testing.T) {
	for _, tc := range []struct {
		n    int
		name string
		want []string
	}{
		{1, "home", []string{"Conversation", "CoBits", "Reading RELEASE-NOTES", "2 finished"}},
		{2, "runs", []string{"Runs & data", "Earlier review", "Earlier command", "U-0090"}},
		{3, "usage", []string{"Usage & health", "Whole project", "84k", "Codex 22%"}},
		{4, "install", []string{"Install & update", "does not report install gates yet"}},
		{5, "settings", []string{"Settings", "does not report settings yet"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			m, f := t2Model(t, nil)
			m = t2Nav(m, tc.n)
			all := screen(m, 120, 40)
			mustContain(t, tc.name, all, tc.want...)
			mustContain(t, tc.name, all, "1 Home", "2 Runs", "3 Usage", "4 Install", "5 Settings")
			for _, method := range []string{"state.get", "units.list", "usage.get", "health.get"} {
				if !has(f.Calls(), method) {
					t.Fatalf("screen omitted API read %s", method)
				}
			}
			path := filepath.Join("docs", "s33b", "snapshots", tc.name+".txt")
			if os.Getenv("S33B_UPDATE_SNAPSHOTS") == "1" {
				if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
					t.Fatal(err)
				}
				if err := os.WriteFile(path, []byte(all+"\n"), 0600); err != nil {
					t.Fatal(err)
				}
			}
			want, err := os.ReadFile(path)
			if err != nil {
				t.Fatal(err)
			}
			if all+"\n" != string(want) {
				t.Fatalf("%s snapshot changed:\n%s", tc.name, all)
			}
			for _, size := range [][2]int{{80, 24}, {120, 40}, {80, 24}} {
				m.w, m.h = size[0], size[1]
				checkFits(t, m, m.w, m.h, "CoCoLo")
			}
		})
	}
}

// TERM-28: completed runs stay off Home but are reachable, with their own
// activity/output/usage and result, never substituting project totals.
func TestS33bCompletedRun(t *testing.T) {
	m, _ := t2Model(t, func(f *FakeCore) {
		f.Units[4]["result"] = "reviews/completed/RESULT.txt"
		f.Activity["U-0090"] = []map[string]any{{"at": "12:00", "text": "finished review"}}
		f.Output["U-0090"] = []string{"review accepted"}
		f.Units[4]["usage"] = map[string]any{"input": 1234, "output": 56, "cached": 7}
	})
	mustNotContain(t, "home", screen(m, 120, 40), "Earlier review")
	m = t2Nav(m, 2)
	m = key(m, "end") // last finished run, U-0091
	m = key(m, "up")  // U-0090
	m = key(m, "enter")
	m = key(m, "enter")
	mustContain(t, "completed", screen(m, 120, 40), "U-0090", "DONE", "finished review", "review accepted", "this run: in 1k", "out 56", "cached 7", "reviews/completed/RESULT.txt")
	m = key(key(m, "esc"), "esc")
	if m.view != "runs" {
		t.Fatalf("completed detail returns to %q", m.view)
	}
}

func TestS33bRunFinishesWhileOpen(t *testing.T) {
	m, f := t2Model(t, nil)
	m = enterCoBit(m, 1)
	f.Mutate(func(f *FakeCore) { f.Units[1]["state"] = "done"; f.Units[1]["result"] = "reviews/done.txt" })
	m = m.reload()
	mustContain(t, "same run", screen(m, 120, 40), "U-0151", "DONE", "reviews/done.txt", "this run: unknown")
	mustNotContain(t, "same run", screen(m, 120, 40), "U-0152")
}

// Decision 697 (CH-10): one path changed by two agents is two groups; Enter shows the note and never asks for a diff.
func TestChAgentsSamePath(t *testing.T) {
	m, f := t2Model(t, func(f *FakeCore) {
		f.Groups = []map[string]any{
			{"unit_id": "U-a", "role": "builder", "name": "alpha", "files": []any{map[string]any{"path": "same.go", "kind": "edited", "ts": 1795269600.0}}, "commands": 0, "outside": 0, "unreadable": 0, "more": 0},
			{"unit_id": "U-b", "role": "builder", "name": "beta", "files": []any{map[string]any{"path": "same.go", "kind": "added", "ts": 1795269700.0}}, "commands": 0, "outside": 0, "unreadable": 0, "more": 0},
		}
	})
	m = key(key(m, "tab"), "c")
	mustContain(t, "changes", screen(m, 120, 40), "alpha", "beta", "edited", "added", "Changes · 2 files, 2 agents")
	m = key(m, "enter")
	mustContain(t, "note", screen(m, 120, 40), "Line-by-line changes are not available yet in this version.")
	m = key(m, "down")
	mustNotContain(t, "note cleared on move", screen(m, 120, 40), "Line-by-line changes are not available yet in this version.")
	m = key(m, "enter")
	if m.view != "changes" || has(f.Calls(), "changes.diff") {
		t.Fatalf("Enter fetched a diff or left the list: %q %v", m.view, f.Calls())
	}
	f.Mutate(func(f *FakeCore) { f.Groups[1]["files"].([]any)[0].(map[string]any)["kind"] = "deleted" })
	m = m.reload()
	mustContain(t, "live kind", screen(m, 120, 40), "deleted")
}

func TestS33bMissingReads(t *testing.T) {
	m, f := t2Model(t, func(f *FakeCore) { f.Proposed = false })
	for _, tc := range []struct {
		n    int
		text string
	}{{4, "does not report install gates yet"}, {5, "does not report settings yet"}} {
		m = t2Nav(m, tc.n)
		mustContain(t, "missing", screen(m, 120, 40), tc.text)
	}
	m = key(key(t2Nav(m, 1), "tab"), "c")
	mustContain(t, "missing changes", screen(m, 120, 40), "does not offer a changes list yet")
	if has(f.Calls(), "query.ask") || has(f.Calls(), "decision.answer") {
		t.Fatal("a screen read wrote to the core")
	}
}

// TERM-17: follow local rendering helpers transitively. A screen must never
// grow a local record, git, log or process read as a fallback for a missing API.
func TestS33bAPIOnlyRendering(t *testing.T) {
	files, err := filepath.Glob("*.go")
	if err != nil {
		t.Fatal(err)
	}
	decls := map[string]*ast.FuncDecl{}
	for _, path := range files {
		if strings.HasSuffix(path, "_test.go") {
			continue
		}
		f, err := parser.ParseFile(token.NewFileSet(), path, nil, 0)
		if err != nil {
			t.Fatal(err)
		}
		for _, d := range f.Decls {
			if fn, ok := d.(*ast.FuncDecl); ok {
				decls[fn.Name.Name] = fn
			}
		}
	}
	seen := map[string]bool{}
	var visit func(string)
	visit = func(name string) {
		if seen[name] {
			return
		}
		seen[name] = true
		fn := decls[name]
		if fn == nil {
			return
		}
		ast.Inspect(fn.Body, func(n ast.Node) bool {
			call, ok := n.(*ast.CallExpr)
			if !ok {
				return true
			}
			switch x := call.Fun.(type) {
			case *ast.Ident:
				visit(x.Name)
			case *ast.SelectorExpr:
				if id, ok := x.X.(*ast.Ident); ok {
					if id.Name == "os" || id.Name == "exec" || id.Name == "net" || id.Name == "syscall" {
						t.Errorf("TERM-17: rendering reaches %s.%s via %s", id.Name, x.Sel.Name, name)
					}
					if id.Name == "m" {
						visit(x.Sel.Name)
					}
				}
			}
			return true
		})
	}
	visit("Render")
}

// UI-10/11 and TERM-3: screen navigation never sends half-typed input or
// answers a decision, and returning Home preserves the pending decision.
func TestS33bInputAndDecisionSurviveScreens(t *testing.T) {
	m, f := t2Model(t, func(f *FakeCore) {
		f.Decisions = []map[string]any{{"id": "keep", "text": "Continue?", "options": []any{"Yes", "Later"}}}
	})
	m.input = "half a thought"
	for n := 2; n <= 5; n++ {
		m = t2Nav(m, n)
	}
	m = t2Nav(m, 1)
	if m.input != "half a thought" || !m.pending || m.modal {
		t.Fatalf("input or decision lost: %q %v %v", m.input, m.pending, m.modal)
	}
	if has(f.Calls(), "query.ask") || has(f.Calls(), "decision.answer") {
		t.Fatal("navigation sent owner input")
	}
}

// UI-9: neutral record extras survive the API for the details pane.
func TestS33bDetailFields(t *testing.T) {
	m, _ := t2Model(t, func(f *FakeCore) {
		f.Units[0]["extra"].(map[string]any)["reqs"] = []any{"TERM-28", "UI-9"}
		f.Units[0]["extra"].(map[string]any)["parent"] = "ORCH-7"
		f.Units[0]["extra"].(map[string]any)["session"] = "session-previous"
		f.Units[0]["extra"].(map[string]any)["verdict"] = "accepted"
	})
	m = key(key(m, "tab"), "enter")
	mustContain(t, "detail fields", screen(m, 120, 40), "TERM-28", "UI-9", "ORCH-7", "session-previous", "accepted")
}

// Keep parse acceptance independent of display truncation.
func TestS33bSnapshotRetainsFinished(t *testing.T) {
	m, _ := t2Model(t, nil)
	s, err := m.core.Snapshot(SnapOpts{})
	if err != nil {
		t.Fatal(err)
	}
	raw, _ := json.Marshal(s)
	if !strings.Contains(string(raw), "U-0090") || !strings.Contains(string(raw), "U-0091") {
		t.Fatalf("TERM-28: snapshot drops completed runs: %s", raw)
	}
	if len(s.Units) != 4 || s.Finished != 2 {
		t.Fatal(fmt.Sprintf("Home counts changed: %d %d", len(s.Units), s.Finished))
	}
}

// UI-12: controls are two API calls bound to one action/target. Escape never
// sends the confirmed call, and native cancellation stays an honest cannot.
func TestS33bControls(t *testing.T) {
	m, f := t2Model(t, nil)
	m = enterCoBit(m, 1)
	m = key(m, "c")
	mustContain(t, "cancel confirm", screen(m, 120, 40), "Cancel this CoBit?", "U-0151", "Enter confirm", "Esc back")
	m = key(m, "esc")
	if n := strings.Count(strings.Join(f.Calls(), ","), "unit.cancel"); n != 1 {
		t.Fatalf("Esc sent a cancel: %v", f.Calls())
	}
	m = key(m, "c")
	m = key(m, "enter")
	mustContain(t, "cancel requested", screen(m, 120, 40), "Requested", "waiting for the runner")
	m = t2Nav(m, 1)
	m = enterCoBit(m, 0)
	f.ClearCalls()
	m = key(m, "c")
	mustContain(t, "native cannot", screen(m, 120, 40), "cannot cancel a native agent", "orchestrator")
	if has(f.Calls(), "unit.cancel") {
		t.Fatal("native cancellation sent to the core")
	}
	for _, method := range []string{"unit.cancel", "control.pause", "control.resume", "control.handoff", "control.stop"} {
		if idempotent(method) {
			t.Errorf("%s must never be retried after a lost reply", method)
		}
	}
}

func TestS33bShortCoBit(t *testing.T) {
	m, _ := t2Model(t, nil)
	m.w, m.h = 80, 24
	m = enterCoBit(m, 0)
	checkFits(t, m, 80, 24, "Activity (live)", "Output (tail)", "Usage", "Result", "[m] Message this CoBit", "this run: unknown")
}

func TestS33bChangeSelectionSurvivesRefresh(t *testing.T) {
	m, f := t2Model(t, func(f *FakeCore) {
		f.Groups = []map[string]any{
			{"unit_id": "U-a", "role": "builder", "name": "alpha", "files": []any{map[string]any{"path": "same.go", "kind": "edited", "ts": 1795269600.0}}, "commands": 0, "outside": 0, "unreadable": 0, "more": 0},
			{"unit_id": "U-b", "role": "builder", "name": "beta", "files": []any{map[string]any{"path": "same.go", "kind": "edited", "ts": 1795269700.0}}, "commands": 0, "outside": 0, "unreadable": 0, "more": 0},
		}
	})
	m = key(key(key(m, "tab"), "c"), "enter")
	if g := m.changeGroup(m.chSel); g.ID != "U-a" {
		t.Fatalf("selected %q", g.ID)
	}
	f.Mutate(func(f *FakeCore) { f.Groups[0], f.Groups[1] = f.Groups[1], f.Groups[0] })
	m = m.reload()
	if g := m.changeGroup(m.chSel); g.ID != "U-a" {
		t.Fatalf("same agent after reorder, got %q", g.ID)
	}
}

func TestS33bCoreScreenSummaries(t *testing.T) {
	m, f := t2Model(t, func(f *FakeCore) {
		f.State["install"] = []any{"Installed 0.4.0", "Reviewed update unknown"}
		f.State["settings"] = []any{"Capacity 3", "Reason: owner limit"}
	})
	m = t2Nav(m, 4)
	mustContain(t, "install core data", screen(m, 120, 40), "Installed 0.4.0", "Reviewed update unknown")
	m = t2Nav(m, 5)
	mustContain(t, "settings core data", screen(m, 120, 40), "Capacity 3", "Reason: owner limit")
	if !has(f.Calls(), "install.get") || !has(f.Calls(), "settings.get") {
		t.Fatal("screen summary bypassed the API")
	}
}

// UI-10: the three non-decision alert kinds are banners; none steals typing.
// Ordinary health findings and successful completions do not interrupt.
func TestS33bAlertKinds(t *testing.T) {
	for _, tc := range []struct {
		code, text string
		alert      bool
	}{
		{"guard_tripped", "A project guard blocked work", true},
		{"unit_failed", "A CoBit stopped with a failure", true},
		{"usage_window_80", "Provider window reached 80%", true},
		{"unit_finished", "A CoBit finished successfully", false},
		{"informational", "Collector checked in", false},
	} {
		t.Run(tc.code, func(t *testing.T) {
			m, _ := t2Model(t, func(f *FakeCore) { f.Health = []map[string]any{{"code": tc.code, "text": tc.text}} })
			m.input = "half typed"
			m = advance(m, 8)
			if m.input != "half typed" || m.modal {
				t.Fatal("alert stole typing")
			}
			all := screen(m, 120, 40)
			if tc.alert {
				mustContain(t, "alert", all, "Attention: "+tc.text)
			} else {
				mustNotContain(t, "ordinary finding", all, "Attention:")
			}
		})
	}
}

func TestS33bHandoffAndLivePoll(t *testing.T) {
	m, f := t2Model(t, nil)
	f.Mutate(func(f *FakeCore) {
		f.State["session"] = "session-after-handoff"
		f.State["now"] = "Reading the next task"
		f.Units[1]["last"] = "child live update"
		f.Units[3]["last"] = "command live update"
	})
	m = advance(m, pollEvery)
	mustContain(t, "poll", screen(m, 120, 40), "session-after-handoff", "Reading the next task", "child live update", "command live update")
	if pollEvery*tickEvery > 2*time.Second || tickEvery < 250*time.Millisecond {
		t.Fatal("UI-5/6 polling or redraw cadence violated")
	}
	if has(f.Calls(), "query.ask") {
		t.Fatal("observing live state entered orchestrator context")
	}
}

func TestS33bChangesAt80Columns(t *testing.T) {
	m, _ := t2Model(t, func(f *FakeCore) {
		f.Groups = []map[string]any{{"unit_id": "U-0150", "role": "builder", "name": "work", "files": []any{map[string]any{"path": "a-longish-file-name.go", "kind": "edited", "ts": 1795269600.0}}, "commands": 2, "outside": 0, "unreadable": 0, "more": 0}}
	})
	m.w, m.h = 80, 24
	m = key(key(m, "tab"), "c")
	checkFits(t, m, 80, 24, "edited", "builder", "work", "a-longish-file", "Also ran 2 commands")
}

func TestS33bRunSelectionSurvivesRefresh(t *testing.T) {
	m, f := t2Model(t, nil)
	m = t2Nav(m, 2)
	f.Mutate(func(f *FakeCore) { f.Units[0]["state"] = "done" })
	m = m.reload()
	m = key(m, "enter")
	mustContain(t, "selected run survives completion", screen(m, 120, 40), "U-0150", "done")
	mustNotContain(t, "selected run survives completion", screen(m, 120, 40), "U-0151")
}
