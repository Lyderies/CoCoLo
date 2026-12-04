package main

// TERM checks for the terminal on live data (step 4, T1). Each runs the real RPC client against the fake core
// (fakecore_test.go), which speaks the core API's wire protocol. Requirement ids are in the test names.

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	tea "charm.land/bubbletea/v2"
)

func screen(m Model, w, h int) string {
	m.w, m.h = w, h
	return strings.Join(m.plainLines(), "\n")
}

func mustContain(t *testing.T, where, all string, want ...string) {
	t.Helper()
	for _, s := range want {
		if !strings.Contains(all, s) {
			t.Fatalf("%s: missing %q in:\n%s", where, s, all)
		}
	}
}

func mustNotContain(t *testing.T, where, all string, bad ...string) {
	t.Helper()
	for _, s := range bad {
		if strings.Contains(all, s) {
			t.Fatalf("%s: unexpected %q in:\n%s", where, s, all)
		}
	}
}

func has(calls []string, method string) bool {
	for _, c := range calls {
		if c == method {
			return true
		}
	}
	return false
}

// TERM-17 / T1-HOME-1: Home shows the core's units, conversation, state and usage, and nothing else.
func TestT1Home1_ShowsCoreData(t *testing.T) {
	f := newFakeCore(t)
	m := liveModel(t, f, true)
	all := screen(m, 120, 40)
	mustContain(t, "home", all, "Build console B1", "Review RT-18j runner diff", "Verify history_conflict", "CI watch 0.8.41",
		"RUNNING", "WAITING", "◆ Kōtare (builder)", "◆ Tūī (orch)", "Go with the console for v1", "Understood. Launching a builder for B1.",
		"Reading RELEASE-NOTES-0.3.4.md", "2 finished", "s-0412", "Context 140k/250k", "Codex 22%", "Claude unknown", "tokens 90k")
	mustNotContain(t, "home", all, "Earlier review", "Earlier command") // finished units are counted, not listed
	// every value came through the API (TERM-17)
	calls := f.Calls()
	for _, want := range []string{"initialize", "state.get", "units.list", "decisions.list", "queries.list", "health.get"} {
		if !has(calls, want) {
			t.Fatalf("%s was never called; calls = %v", want, calls)
		}
	}
	if elapsed := m.elapsedText(m.units[0]); elapsed != "6 m 00 s" {
		t.Fatalf("elapsed from the core's start time = %q", elapsed)
	}
}

// TERM-17: no hard-coded demo data is left in the non-test sources.
func TestT1Home1b_NoFakeDataInSources(t *testing.T) {
	files, _ := filepath.Glob("*.go")
	for _, f := range files {
		if strings.HasSuffix(f, "_test.go") {
			continue
		}
		b, _ := os.ReadFile(f)
		for _, bad := range []string{"Build console B1", "RT-18j", "RELEASE-NOTES-0.3.4", "f66d136a", "U-0150", "genDiff", "activityByRole"} {
			if strings.Contains(string(b), bad) {
				t.Fatalf("%s still holds demo data %q", f, bad)
			}
		}
	}
}

// TERM-13 / T1-HOME-2: the owner's answer goes to decision.answer with the exact option; the core records it.
func TestT1Home2_AnswerDecision(t *testing.T) {
	f := newFakeCore(t)
	m := liveModel(t, f, true)
	if !m.pending {
		t.Fatal("the core's open decision should be pending")
	}
	mustContain(t, "banner", screen(m, 120, 40), "Decision waiting for you: push version/0.4.0")
	m = advance(m, 8) // idle: the pick-list opens by itself
	if !m.modal {
		t.Fatal("pick-list should open")
	}
	mustContain(t, "modal", screen(m, 120, 40), "Decision needed: push version/0.4.0", "1  Yes, push and open", "(recommended)", "2  Not now", "Why you are asked: pushing is visible")
	m = press(m, "down")
	m = press(m, "enter")
	if m.modal || m.pending || m.decided != "Not now" {
		t.Fatalf("state after choosing: modal=%v pending=%v decided=%q", m.modal, m.pending, m.decided)
	}
	f.Mutate(func(f *FakeCore) {
		if f.Decisions[0]["answer"] != "Not now" {
			t.Errorf("core recorded %v", f.Decisions[0]["answer"])
		}
	})
	if !has(f.Calls(), "decision.answer") {
		t.Fatal("decision.answer was not called")
	}
	m = m.reload() // the core confirms; the decision stays gone
	if m.pending || m.dec != nil {
		t.Fatal("answered decision must not come back")
	}
}

// TERM-13 / T1-HOME-3: a token without owner scope is refused by the core; the terminal says so in plain words.
func TestT1Home3_RefusalKeepsDecision(t *testing.T) {
	f := newFakeCore(t)
	f.Scope = "read"
	m := advance(liveModel(t, f, true), 8)
	m = press(m, "enter")
	if !m.pending || m.decided != "" {
		t.Fatal("a refused answer must leave the decision pending")
	}
	mustContain(t, "toast", screen(m, 120, 40), "not accepted", "may not do that")
}

// TERM-3 / T1-HOME-4: a typed line is sent with query.ask (forward); the reply shows once the core has it.
func TestT1Home4_TalkToOrchestrator(t *testing.T) {
	f := newFakeCore(t)
	m := liveModel(t, f, true)
	m.focus = 0
	for _, c := range "hello core" {
		m = press(m, string(c))
	}
	m = press(m, "enter")
	if m.input != "" || m.lines[len(m.lines)-1].Text != "hello core" {
		t.Fatal("owner line not shown")
	}
	f.Mutate(func(f *FakeCore) {
		last := f.Queries[len(f.Queries)-1]
		if last["text"] != "hello core" || last["state"] != "queued" {
			t.Errorf("core got %v", last)
		}
		last["state"], last["reply"] = "answered", "Noted, folding it in."
	})
	m = m.reload()
	all := screen(m, 120, 40)
	mustContain(t, "reply", all, "hello core", "Noted, folding it in.")
	if n := strings.Count(all, "hello core"); n != 1 {
		t.Fatalf("the owner line shows %d times", n)
	}
}

// TERM-7 / T1-HOME-5: what the core cannot read stays "unknown"; no number is invented.
func TestT1Home5_UnknownStaysUnknown(t *testing.T) {
	f := newFakeCore(t)
	f.Mutate(func(f *FakeCore) {
		delete(f.State, "usage")
		delete(f.State, "ctx")
		delete(f.State, "window")
		delete(f.State, "session")
		delete(f.State, "now")
		delete(f.State, "handoff_replies")
	})
	m := liveModel(t, f, true)
	all := screen(m, 120, 40)
	mustContain(t, "home", all, "Context unknown", "tokens unknown", "session unknown", "windows unknown")
	mustNotContain(t, "home", all, "Hand-off ~", "Codex 22%")
	m.view, m.sel = "details", 0
	mustContain(t, "details", screen(m, 120, 40), "tokens unknown", "window: unknown")
}

// TERM-36 / T1-HOME-6: no money on any screen, even though the core's state carries a cost field.
func TestT1Home6_NoMoney(t *testing.T) {
	f := newFakeCore(t)
	m := liveModel(t, f, true)
	for _, v := range []string{"home", "details", "cobit", "changes", "help"} {
		m.view = v
		m = m.ensureDetail()
		all := screen(m, 120, 40)
		mustNotContain(t, v, all, "$", "1.25", "cost")
	}
}

// T1-HOME-7: the core stops; the terminal says why in plain words, keeps the last data and recovers when it is back.
func TestT1Home7_CoreDownAndBack(t *testing.T) {
	f := newFakeCore(t)
	m := liveModel(t, f, true)
	f.Stop()
	m = m.reload()
	all := screen(m, 120, 40)
	mustContain(t, "down", all, "Cannot reach the core", "not running", "Build console B1", "core not reachable")
	mustNotContain(t, "down", all, "EOF", "dial unix", "connect:")
	f.Start(t)
	m = m.reload()
	all = screen(m, 120, 40)
	mustNotContain(t, "back", all, "Cannot reach the core")
	mustContain(t, "back", all, "Build console B1")
}

// T1-HOME-8: the terminal polls by itself every few seconds and a new unit appears without a key press.
func TestT1Home8_PollsTheCore(t *testing.T) {
	f := newFakeCore(t)
	f.Mutate(func(f *FakeCore) { f.Decisions[0]["answer"] = "Not now" }) // no pick-list over Home while polling
	m := liveModel(t, f, true)
	f.Mutate(func(f *FakeCore) {
		f.Units = append(f.Units, unit("U-0154", "child", "running", "Brand new CoBit", "research", "Sonnet", "med", time.Minute, "reading"))
	})
	var cmd tea.Cmd
	for i := 0; i < pollEvery; i++ {
		var n tea.Model
		n, cmd = m.Update(tickMsg{})
		m = n.(Model)
	}
	if cmd == nil {
		t.Fatal("no poll command after pollEvery ticks")
	}
	var msg tea.Msg
	if b, ok := cmd().(tea.BatchMsg); ok {
		for _, c := range b {
			if r := c(); func() bool { _, is := r.(snapMsg); return is }() {
				msg = r
			}
		}
	}
	if msg == nil {
		t.Fatal("poll produced no snapshot message")
	}
	m = send(m, msg)
	mustContain(t, "poll", screen(m, 120, 40), "Brand new CoBit")
}

// T1-CONN-1: handshake failures read as plain reasons (bad token, wrong protocol, no socket).
func TestT1Conn1_HandshakeErrors(t *testing.T) {
	f := newFakeCore(t)
	if _, err := DialCore(f.Path, "wrong"); err == nil || plainReason(err) != "the core did not accept the token" {
		t.Fatalf("bad token: %v", err)
	}
	if _, err := DialCore(f.Path+".none", f.Token); err == nil || !strings.Contains(plainReason(err), "not running") {
		t.Fatalf("no socket: %v / %q", err, plainReason(err))
	}
	if _, err := dialWithProtocol(f.Path, f.Token, "2.0"); err == nil || !strings.Contains(plainReason(err), "different version") {
		t.Fatalf("major mismatch: %v", err)
	}
}

// T1-COBITS-1: only active units are listed; finished ones are counted; a waiting unit shows WAITING.
func TestT1Cobits1_ListAndStates(t *testing.T) {
	m := liveModel(t, newFakeCore(t), true)
	if len(m.units) != 4 || m.finished != 2 {
		t.Fatalf("units %d finished %d", len(m.units), m.finished)
	}
	if m.units[0].Model != "Sonnet" || m.units[0].Effort != "high" {
		t.Fatalf("model and effort come from the unit's extra: %+v", m.units[0])
	}
	all := screen(m, 120, 40)
	waiting := 0
	for _, l := range strings.Split(all, "\n") {
		if strings.Contains(l, "Verify history_conflict") && strings.Contains(l, "WAITING") {
			waiting++
		}
	}
	if waiting != 1 {
		t.Fatalf("the waiting unit should show WAITING:\n%s", all)
	}
}

// TERM-28 / T1-COBIT-1: the CoBit view shows the core's tool calls and output tail, and the result path.
func TestT1Cobit1_ActivityFromCore(t *testing.T) {
	f := newFakeCore(t)
	m := liveModel(t, f, true)
	m = enterCoBit(m, 0)
	all := screen(m, 120, 40)
	mustContain(t, "cobit", all, "U-0150  Build console B1", "◆ Kōtare (builder)", "14:09:10  read PLAN-0.4.0-terminal.md",
		"ran go test ./... (41 passed)", "│ go vet: no issues", "reviews/041-u-0150/RESULT-builder.txt", "[m] Message this CoBit")
	if !has(f.Calls(), "units.activity") {
		t.Fatal("activity must come from the core")
	}
	// the log grows with the core's records on the next read
	f.Mutate(func(f *FakeCore) {
		f.Activity["U-0150"] = append(f.Activity["U-0150"], map[string]any{"at": "14:10:02", "text": "edited cobit.go (+160 -0)"})
	})
	m = m.reload()
	mustContain(t, "cobit grown", screen(m, 120, 40), "14:10:02  edited cobit.go")
}

// T1-COBIT-2: a core without units.activity (today's real core) gets an honest line, not a crash or fake lines.
func TestT1Cobit2_NoActivityMethod(t *testing.T) {
	f := newFakeCore(t)
	f.Proposed = false
	m := enterCoBit(liveModel(t, f, true), 0)
	all := screen(m, 120, 40)
	mustContain(t, "cobit", all, "The core does not report tool calls yet.", "Activity (live)", "U-0150")
	mustNotContain(t, "cobit", all, "read PLAN")
}

// T1-COBIT-3: messaging stays off for CoCoLo children with the reason; a native agent's box is not faked.
func TestT1Cobit3_MessageRules(t *testing.T) {
	m := enterCoBit(liveModel(t, newFakeCore(t), true), 1)
	mustContain(t, "child", screen(m, 120, 40), "Message (not available)", "sealed read-only runs")
	m = enterCoBit(liveModel(t, newFakeCore(t), true), 0)
	m = key(m, "m")
	mustContain(t, "native", screen(m, 120, 40), "needs a core method")
}

// TERM-29 / T1-CHG-1: Changes and the diff come from the core (changes.list, changes.diff).
func TestT1Chg1_ChangesAndDiffFromCore(t *testing.T) {
	f := newFakeCore(t)
	m := key(key(liveModel(t, f, true), "tab"), "c")
	all := screen(m, 120, 40)
	mustContain(t, "changes", all, "Changes · 5 files, 2 agents", "Tūī", "Kōtare builder", "model.go", "edited", "Also ran 3 commands", "1 change outside the project")
	mustNotContain(t, "changes", all, "+88", "Recent commits", "worktrees")
	m = key(m, "enter")
	if m.view != "changes" {
		t.Fatalf("view %q", m.view)
	}
	mustContain(t, "note", screen(m, 120, 40), "Line-by-line changes are not available yet in this version.")
	if !has(f.Calls(), "changes.list") || has(f.Calls(), "changes.diff") {
		t.Fatalf("calls %v", f.Calls())
	}
}

// T1-CHG-2: without the proposed methods (today's real core) Changes says so plainly.
func TestT1Chg2_NoChangesMethod(t *testing.T) {
	f := newFakeCore(t)
	f.Proposed = false
	m := key(key(liveModel(t, f, true), "tab"), "c")
	mustContain(t, "changes", screen(m, 100, 30), "does not offer a changes list yet")
	m = key(m, "esc")
	if m.view != "home" {
		t.Fatalf("Esc should go back, got %q", m.view)
	}
}

// TERM-37 / T1-PICK-1: choosing a project connects to that project's core and shows its units; a dead core shows why.
func TestT1Pick1_ProjectConnects(t *testing.T) {
	root, paths := fixture(t, "alpha", "beta")
	a, b := newFakeCore(t), newFakeCore(t)
	b.Mutate(func(f *FakeCore) {
		f.Units = []map[string]any{unit("U-0777", "child", "running", "Beta only unit", "research", "Sonnet", "low", time.Minute, "x")}
	})
	dead := newFakeCore(t)
	dead.Stop()
	socks := map[string]*FakeCore{paths[0]: a, paths[1]: b}
	var dialled []string
	dial := func(p Project) (Core, error) {
		dialled = append(dialled, p.Path)
		return DialCore(socks[p.Path].Path, fakeToken)
	}
	m := NewModel(true)
	m.now = func() time.Time { return fakeNow }
	m.dial = dial
	m = m.startProject(discoverProjects(root), "", "")
	if m.view != "picker" || len(dialled) != 0 {
		t.Fatalf("picker first, no connection yet: view %q dialled %v", m.view, dialled)
	}
	m = key(key(m, "down"), "enter") // beta
	if len(dialled) != 1 || dialled[0] != paths[1] {
		t.Fatalf("dialled %v", dialled)
	}
	mustContain(t, "beta", screen(m, 120, 40), "Beta only unit")
	mustNotContain(t, "beta", screen(m, 120, 40), "Build console B1")
	m = key(key(key(m, "esc"), "f2"), "tab")
	m = key(key(m, "up"), "enter") // the picker cursor stays on the last choice (beta); up goes to alpha
	mustContain(t, "alpha", screen(m, 120, 40), "Build console B1")
	mustNotContain(t, "alpha", screen(m, 120, 40), "Beta only unit")
	// a project whose core is down: plain reason, no stale data from the other project
	socks[paths[0]] = dead
	m = key(key(key(m, "esc"), "f2"), "tab")
	m = key(m, "enter")
	all := screen(m, 120, 40)
	mustContain(t, "dead", all, "Cannot reach the core for alpha", "not running")
	mustNotContain(t, "dead", all, "Build console B1", "Beta only unit")
}

// TERM-31 / T1-COPY-1: y copies the useful text for the screen and says what it copied.
func TestT1Copy1_CopyKey(t *testing.T) {
	m := liveModel(t, newFakeCore(t), true)
	m.focus, m.sel = 1, 0
	n, cmd := m.Update(keyMsg("y")) // home, CoBits focused: the CoBit id
	m = n.(Model)
	if m.lastCopy != "U-0150" || cmd == nil || !strings.Contains(m.toast, "Copied: U-0150") {
		t.Fatalf("home copy: %q %q", m.lastCopy, m.toast)
	}
	m = enterCoBit(m, 0) // the CoBit view: the result path
	m, cmd = func() (Model, tea.Cmd) { n, c := m.Update(keyMsg("y")); return n.(Model), c }()
	if m.lastCopy != "reviews/041-u-0150/RESULT-builder.txt" || cmd == nil {
		t.Fatalf("cobit copy: %q", m.lastCopy)
	}
	mustContain(t, "toast", screen(m, 120, 40), "Copied: reviews/041-u-0150/RESULT-builder.txt")
	m = key(m, "esc")
	m = key(m, "g")
	m.chSel = 1
	m, _ = func() (Model, tea.Cmd) { n, c := m.Update(keyMsg("y")); return n.(Model), c }()
	if m.lastCopy != "theme.go" {
		t.Fatalf("changes copy: %q", m.lastCopy)
	}
	// typing a y in the input box is still a letter, not a copy
	t2 := liveModel(t, newFakeCore(t), true)
	t2 = press(t2, "y")
	if t2.input != "y" || t2.lastCopy != "" {
		t.Fatal("y in the input box must type")
	}
}

// The accepted look stays: Ctrl+O toggles the mouse, the header is the CoCoLo wordmark, no model pop-up.
func TestT1Look_AcceptedLookKept(t *testing.T) {
	m := liveModel(t, newFakeCore(t), false)
	if !m.mouse || m.View().MouseMode != tea.MouseModeCellMotion {
		t.Fatal("mouse on by default")
	}
	n, _ := m.Update(keyMsg("ctrl+o"))
	if n.(Model).mouse || n.(Model).View().MouseMode != tea.MouseModeNone {
		t.Fatal("Ctrl+O should turn the mouse off")
	}
	out := m.Render()
	if !hasWordmark(out) {
		t.Fatal("wordmark missing")
	}
	all := strings.ToLower(screen(m, 120, 40))
	for _, bad := range []string{"which model", "choose a model", "model picker"} {
		mustNotContain(t, "home", all, bad)
	}
}
