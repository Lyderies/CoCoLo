package main

import (
	"bufio"
	"encoding/json"
	"fmt"
	"github.com/charmbracelet/colorprofile"
	"net"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"
)

// GL-25/TERM-17: exercise real RPC parsing against captured S36e replies over memory pipes.
func s36gClient(t *testing.T) (*RPCClient, *[]string) {
	t.Helper()
	b, err := os.ReadFile("docs/s36g/core-replies.json")
	if err != nil {
		t.Fatal(err)
	}
	var fixture struct {
		Cases []struct {
			Method, Variant       string
			Params, Result, Error map[string]any
		}
	}
	if err = json.Unmarshal(b, &fixture); err != nil {
		t.Fatal(err)
	}
	a, z := net.Pipe()
	c := newClient("", "", "1.0")
	c.conn, c.rd, c.timeout = a, bufio.NewReader(a), time.Second
	calls := []string{}
	t.Cleanup(func() { c.Close(); z.Close() })
	go func() {
		rd := bufio.NewReader(z)
		for {
			line, e := rd.ReadBytes('\n')
			if e != nil {
				return
			}
			var req struct {
				ID     any
				Method string
				Params map[string]any
			}
			_ = json.Unmarshal(line, &req)
			calls = append(calls, req.Method)
			rep := map[string]any{"jsonrpc": "2.0", "id": req.ID, "result": map[string]any{}}
			for _, tc := range fixture.Cases {
				if tc.Method != req.Method {
					continue
				}
				match := tc.Variant == "goal-populated"
				if strings.HasPrefix(req.Method, "goal.") && req.Method != "goal.get" && req.Method != "goal.steps" && req.Method != "goal.step" && req.Method != "goal.log" {
					match = tc.Variant == "goal-first"
					if req.Params["confirm_id"] != nil {
						match = tc.Variant == "goal-confirmed"
					}
				}
				if match {
					if tc.Error != nil {
						delete(rep, "result")
						rep["error"] = tc.Error
					} else {
						rep["result"] = tc.Result
					}
					break
				}
			}
			out, _ := json.Marshal(rep)
			if _, e = z.Write(append(out, '\n')); e != nil {
				return
			}
		}
	}()
	return c, &calls
}

func TestS36gCoreGoalFlow(t *testing.T) {
	c, _ := s36gClient(t)
	m := NewModel(true)
	m.core = c
	m.focus = 1
	m = key(m, "g")
	if m.view != "goal" {
		t.Fatalf("g opened %s", m.view)
	}
	m = m.reload()
	out := screen(m, 110, 40)
	mustContain(t, "core goal", out, "Contract goal", "Contract step", "1 of 2", "D-contract")
	m = key(m, "enter")
	m = m.reload()
	out = screen(m, 110, 40)
	mustContain(t, "core step", out, "Tests pass", "E-1", "abc123", "Review ready", "review", "codex", "medium", "Contract log", "Child content")
	mustNotContain(t, "model names", out, "gpt-6.1-sol")
	m = key(m, "esc")
	m = key(m, "ctrl+d")
	m = m.reload()
	if m.view != "decisions" {
		t.Fatal("no decisions inbox")
	}
	mustContain(t, "inbox", screen(m, 110, 40), "Continue?", "Yes")
	m = key(m, "enter")
	if !m.modal {
		t.Fatal("inbox did not open decision modal")
	}
}

func TestS36gGoalCommandsUseCoreConfirmation(t *testing.T) {
	c, _ := s36gClient(t)
	api, ok := any(c).(interface {
		GoalCommand(string, map[string]any, string) (ControlReply, error)
	})
	if !ok {
		t.Fatal("missing core-only goal mutations")
	}
	for _, method := range []string{"goal.import", "goal.approve", "goal.update", "goal.pause", "goal.resume", "goal.stop"} {
		p := map[string]any{"id": "G-1"}
		switch method {
		case "goal.import":
			p = map[string]any{"markdown": "# Imported goal\n- check"}
		case "goal.update":
			p["change"] = map[string]any{"text": "Revised goal"}
		case "goal.stop":
			p["reason"] = "Owner requested stop"
		}
		before, _ := json.Marshal(p)
		r, e := api.GoalCommand(method, p, "")
		if e != nil || r.ConfirmID == "" {
			t.Fatalf("%s initial: %+v %v", method, r, e)
		}
		r, e = api.GoalCommand(method, p, r.ConfirmID)
		if e != nil || r.CommandID == "" || r.ConfirmID != "" {
			t.Fatalf("%s confirm: %+v %v", method, r, e)
		}
		after, _ := json.Marshal(p)
		if string(before) != string(after) {
			t.Fatal("confirmation mutated its payload")
		}
	}
	r, e := api.GoalCommand("goal.create", map[string]any{"text": "Owner request"}, "")
	if e != nil || r.CommandID == "" || r.ConfirmID != "" {
		t.Fatalf("owner create contract %+v %v", r, e)
	}
}

func TestS36gSafeScreensAndColourModes(t *testing.T) {
	g := goalFixture()
	g.Text = "child\x1b[31m gpt-6.1-sol $20"
	g.Steps[2].Log = []string{"child\x1b]52;c;secret\a gpt-6.1-sol"}
	for _, th := range []Theme{NewTheme(true, true), NewTheme(true, false)} {
		out := RenderGoal(th, g, 80) + RenderStep(th, g.Steps[2], 80) + RenderDecisionsInbox(th, g.Questions, 80)
		mustNotContain(t, "untrusted", out, "gpt-6.1-sol", "$20", "52;c;secret")
		mustContain(t, "label", strip(out), "Child content")
		for _, profile := range []colorprofile.Profile{colorprofile.TrueColor, colorprofile.ANSI, colorprofile.Ascii} {
			sampled := downsample(out, profile)
			if strip(sampled) != strip(out) {
				t.Fatal("colour depths changed text")
			}
			for _, line := range strings.Split(strip(sampled), "\n") {
				if len([]rune(line)) > 80 {
					t.Fatalf("line over width: %q", line)
				}
			}
		}
	}
	// DONE with no checks or evidence must not acquire verified green.
	s := GoalStep{ID: "S-empty", Title: "Empty evidence", State: "DONE"}
	g.Steps = []GoalStep{s}
	out := RenderGoal(NewTheme(true, false), g, 80)
	if strings.Contains(lineWith(out, "Empty evidence"), prefix(NewTheme(true, false).Verified)) {
		t.Fatal("empty checks verified")
	}
}

func TestS36gInherited619RoutingNextStep(t *testing.T) {
	m := s33fModel(t)
	m.core = &s33fRouter{Core: &stubCore{}}
	m.coreRoutingRaw = map[string]any{"future_table": []any{"saved choice"}}
	m = m.openRouting()
	out := screen(m, 110, 30)
	mustContain(t, "plain next step", out, "read-only", "Update CoCoLo", "Enter details")
	mustNotContain(t, "raw default", out, "future_table", "{\"")
}
func TestS36gInherited619RecoveryDoesNotCompleteSetup(t *testing.T) {
	path := filepath.Join(t.TempDir(), "prefs.json")
	_ = os.WriteFile(path, []byte(`{"setup_done":`), 0600)
	if loadPrefs(path).SetupDone {
		t.Fatal("damaged preferences claim setup done")
	}
	p, e := recoverPrefs(path)
	if e != nil {
		t.Fatal(e)
	}
	if p.SetupDone || loadPrefs(path).SetupDone {
		t.Fatal("recovery claims setup complete")
	}
}
func TestS36gInherited619UnreadablePrefsActions(t *testing.T) {
	m := s33fModel(t)
	_ = os.MkdirAll(m.prefsFile, 0700) // directory is reliably unreadable as a prefs file even as root
	p := loadPrefs(m.prefsFile)
	m.st.prefs = &p
	m = m.offerPrefsRecovery()
	out := screen(m, 110, 35)
	mustContain(t, "recovery actions", out, "Retry", "Use defaults for this session", "q quit")
	// Retry re-reads; replacing the obstruction with a valid file should recover without a write.
	_ = os.Remove(m.prefsFile)
	_ = os.WriteFile(m.prefsFile, []byte(`{"density":"compact"}`), 0600)
	m = key(m, "r")
	if m.renderPrefs().Density != "compact" || m.renderPrefs().damaged {
		t.Fatal("retry did not recover")
	}
}
func TestS36gHomeChangesAndInput(t *testing.T) {
	m := NewModel(true)
	m = key(m, "c")
	if m.input != "c" {
		t.Fatal("c did not type")
	}
	m.input = ""
	m = key(key(m, "tab"), "c")
	if m.view != "changes" {
		t.Fatal("Home c did not open Changes")
	}
}

// Exact new screen snapshots across truecolour, ANSI and ASCII/no-colour.
func TestS36gScreenSnapshots(t *testing.T) {
	for _, mode := range []string{"truecolour", "ansi", "no-colour"} {
		th := NewTheme(true, mode == "no-colour")
		g := goalFixture()
		for name, out := range map[string]string{"goal": RenderGoal(th, g, 110), "step": RenderStep(th, g.Steps[2], 110), "decisions": RenderDecisionsInbox(th, g.Questions, 110)} {
			if mode == "ansi" {
				out = downsample(out, colorprofile.ANSI)
			}
			path := fmt.Sprintf("docs/s36g/snapshots/%s-%s.txt", name, mode)
			if os.Getenv("S36G_WRITE_SNAPSHOTS") == "1" {
				if e := os.WriteFile(path, []byte(out), 0600); e != nil {
					t.Fatal(e)
				}
			}
			want, e := os.ReadFile(path)
			if e != nil {
				t.Fatal(e)
			}
			if !reflect.DeepEqual(string(want), out) {
				t.Fatalf("snapshot %s differs", path)
			}
		}
	}
}

func TestS36gGoalWritesNeverRetryLostReplies(t *testing.T) {
	for _, method := range []string{"goal.create", "goal.import", "goal.approve", "goal.update", "goal.pause", "goal.resume", "goal.stop"} {
		if idempotent(method) {
			t.Errorf("%s can be retried after a lost reply", method)
		}
	}
	// A peer reads the full request and drops the reply. This must be uncertain,
	// without any attempt to connect to a new socket.
	a, b := net.Pipe()
	c := newClient("NEVER.sock", "", "1.0")
	c.conn, c.rd = a, bufio.NewReader(a)
	defer c.Close()
	go func() { defer b.Close(); _, _ = bufio.NewReader(b).ReadBytes('\n') }()
	api, ok := any(c).(interface {
		GoalCommand(string, map[string]any, string) (ControlReply, error)
	})
	if !ok {
		t.Fatal("missing goal API")
	}
	_, err := api.GoalCommand("goal.pause", map[string]any{"id": "G-1"}, "confirmed")
	if _, ok := err.(*UncertainError); !ok {
		t.Fatalf("lost write reply should be uncertain, got %T %v", err, err)
	}
}

type s36gAction struct {
	Method  string
	Params  map[string]any
	Confirm string
}
type s36gOwnerCore struct {
	stubCore
	Actions []s36gAction
	Fail    error
}

func (c *s36gOwnerCore) GoalCommand(method string, p map[string]any, confirm string) (ControlReply, error) {
	c.Actions = append(c.Actions, s36gAction{method, p, confirm})
	if c.Fail != nil {
		return ControlReply{}, c.Fail
	}
	if method != "goal.create" && confirm == "" {
		return ControlReply{ConfirmID: "bound-token"}, nil
	}
	return ControlReply{CommandID: "command-1"}, nil
}
func s36gOwnerModel() (Model, *s36gOwnerCore) {
	g := goalFixture()
	c := &s36gOwnerCore{}
	c.snap = Snapshot{GoalRead: true, Goal: &g, GoalQuestions: g.Questions}
	m := NewModel(true)
	m.core = c
	m.view = "goal"
	m = m.apply(c.snap, nil)
	return m, c
}
func TestS36gOwnerFlowsAndBoundConfirmation(t *testing.T) {
	for _, tc := range []struct{ Key, Method string }{{"a", "goal.approve"}, {"p", "goal.pause"}, {"r", "goal.resume"}} {
		m, c := s36gOwnerModel()
		m = key(m, tc.Key)
		if len(c.Actions) != 1 || c.Actions[0].Method != tc.Method || m.control == nil {
			t.Fatalf("%s did not request confirmation: %+v", tc.Key, c.Actions)
		}
		m = key(m, "esc")
		if len(c.Actions) != 1 || m.control != nil {
			t.Fatal("cancel sent a goal write")
		}
		m = key(m, tc.Key)
		m = key(m, "enter")
		if len(c.Actions) != 3 || c.Actions[2].Confirm != "bound-token" {
			t.Fatal("missing core confirm")
		}
		if !reflect.DeepEqual(c.Actions[1].Params, c.Actions[2].Params) {
			t.Fatal("confirmation changed payload")
		}
		mustContain(t, "queued truth", m.toast, "Requested", "waiting for the runner")
	}
	for _, tc := range []struct{ Key, Method, Field, Text string }{{"n", "goal.create", "text", "New goal"}, {"i", "goal.import", "markdown", "# Import\n- step"}, {"e", "goal.update", "change", "Changed goal"}, {"s", "goal.stop", "reason", "Work is complete"}} {
		m, c := s36gOwnerModel()
		m = key(m, tc.Key)
		if m.view != "goal_form" {
			t.Fatalf("%s not a text form", tc.Key)
		}
		m.goalText = tc.Text
		m = key(m, "enter")
		if len(c.Actions) != 1 || c.Actions[0].Method != tc.Method {
			t.Fatalf("%s flow: %+v", tc.Key, c.Actions)
		}
		if tc.Method != "goal.create" {
			if m.control == nil {
				t.Fatal("missing confirmation")
			}
			m = key(m, "enter")
		}
		last := c.Actions[len(c.Actions)-1]
		if tc.Field == "change" {
			if asMap(last.Params[tc.Field])["text"] != tc.Text {
				t.Fatal("change lost text")
			}
		} else if last.Params[tc.Field] != tc.Text {
			t.Fatal("text changed")
		}
		if tc.Method == "goal.create" && last.Params["draft"] != true {
			t.Fatal("new preview was not a draft")
		}
	}
}
func TestS36gSelectedInboxQuestionSurvivesPoll(t *testing.T) {
	m, c := s36gOwnerModel()
	qs := []GoalQuestion{{ID: "Q-1", Text: "First?", Options: []string{"Yes"}, Asked: 1}, {ID: "Q-2", Text: "Second?", Options: []string{"Later gpt-6.1-sol"}, Asked: 2}}
	c.snap.GoalQuestions = qs
	c.snap.Decision = &Decision{ID: "Q-1", Text: "First?", Options: []Option{{Text: "Yes"}}}
	m = m.apply(c.snap, nil)
	m = key(m, "ctrl+d")
	m = key(m, "down")
	m = key(m, "enter")
	m = m.reload()
	if !m.modal || m.modalID != "Q-2" || m.dec.ID != "Q-2" {
		t.Fatal("poll replaced selected inbox decision")
	}
	mustNotContain(t, "modal models", screen(m, 100, 30), "gpt-6.1-sol")
	m = key(m, "enter")
	if len(c.answers) != 1 || c.answers[0] != "Q-2:Later gpt-6.1-sol" {
		t.Fatal("answer did not preserve raw core choice")
	}
	// Core may omit an answered question on the next refresh.
	c.snap.GoalQuestions = qs[:1]
	m = m.reload()
	out := RenderDecisionsInbox(m.th, m.goalQuestions, 100)
	mustContain(t, "session answer", strip(out), "Second?", "Answered:")
}
func TestS36gStepFocusAndCoBitReturn(t *testing.T) {
	m, c := s36gOwnerModel()
	s := goalFixture().Steps[2]
	m.view, m.goalStep, m.goalStepID = "goal_step", &s, s.ID
	c.snap.Units = []Unit{{ID: "U-212", Title: "Review", State: "running", Kind: "child"}}
	m = m.apply(c.snap, nil)
	m = key(m, "tab")
	if m.view != "goal_step" || m.goalPart != 1 {
		t.Fatal("Tab left Step instead of selecting CoBits")
	}
	m = key(m, "enter")
	if m.view != "details" || m.detailBack != "goal_step" {
		t.Fatal("CoBit details lost Step return")
	}
	m = key(m, "esc")
	if m.view != "goal_step" {
		t.Fatal("no Step return")
	}
}
func TestS36gMissingGoalPlainRecovery(t *testing.T) {
	c, _ := s36gClient(t)
	c.Close()
	m := NewModel(true)
	m.view = "goal"
	m.core = c
	m = m.reload()
	mustContain(t, "offline goal", screen(m, 100, 30), "Cannot reach the core", "n for a new goal")
}

func TestS36gStepReorderThroughCore(t *testing.T) {
	m, c := s36gOwnerModel()
	m.goalSel = 1
	m = key(m, "]")
	if len(c.Actions) != 1 || c.Actions[0].Method != "goal.update" || m.control == nil {
		t.Fatal("step reorder did not request core confirmation")
	}
	want := []string{"S-0", "S-2", "S-1", "S-6", "S-9"}
	got := asMap(c.Actions[0].Params["change"])["step_order"]
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("step order %+v", got)
	}
	m = key(m, "enter")
	if len(c.Actions) != 2 || c.Actions[1].Confirm != "bound-token" {
		t.Fatal("reorder unconfirmed")
	}
	if !reflect.DeepEqual(c.Actions[0].Params, c.Actions[1].Params) {
		t.Fatal("reorder changed at confirmation")
	}
}
func TestS36gLongStepAndScroll(t *testing.T) {
	m, _ := s36gOwnerModel()
	s := goalFixture().Steps[2]
	s.Title = strings.Repeat("long title ", 20) + "title end"
	s.Log = make([]string, 30)
	for i := range s.Log {
		s.Log[i] = fmt.Sprintf("Log row %d", i)
	}
	out := strip(RenderStep(m.th, s, 76))
	mustContain(t, "full wrapped title", out, "title end")
	m.w, m.h, m.view, m.goalStep, m.goalStepID = 80, 24, "goal_step", &s, s.ID
	first := screen(m, 80, 24)
	m = key(m, "end")
	last := screen(m, 80, 24)
	mustNotContain(t, "scroll first", first, "Log row 29")
	mustContain(t, "scroll last", last, "Log row 29")
}

func TestS36gEvidenceReferencesCanOpenFiles(t *testing.T) {
	raw := map[string]any{"id": "S-1", "checks": []any{"C-1"}, "evidence": []any{map[string]any{"id": "E-1", "check": "C-1", "ref": "reviews/RESULT.md"}}}
	s := parseGoalStep(raw, map[string]GoalCheck{"C-1": {ID: "C-1", Text: "Review record"}})
	if len(s.Checks) != 1 || s.Checks[0].Path != "reviews/RESULT.md" {
		t.Fatal("core evidence reference was not offered to the trusted viewer")
	}
}
