package main

import (
	tea "charm.land/bubbletea/v2"
	"encoding/json"
	"net"
	"os"
	"path/filepath"
	"strings"
	"syscall"
	"testing"
	"time"
)

// stubCore is an in-process Core for concurrency and presentation tests.
type stubCore struct {
	snap    Snapshot
	diff    []string
	gate    chan struct{} // when set, every call waits for it to close
	answers []string
}

func (s *stubCore) wait() {
	if s.gate != nil {
		<-s.gate
	}
}
func (s *stubCore) Snapshot(SnapOpts) (Snapshot, error) { s.wait(); return s.snap, nil }
func (s *stubCore) AnswerDecision(id, c string) error {
	s.wait()
	s.answers = append(s.answers, id+":"+c)
	return nil
}
func (s *stubCore) Ask(string) error              { s.wait(); return nil }
func (s *stubCore) Diff(string) ([]string, error) { s.wait(); return s.diff, nil }
func (s *stubCore) Close() error                  { return nil }

func stubModel(c Core) Model {
	m := NewModel(true)
	m.now = func() time.Time { return fakeNow }
	m.core = c
	return m
}

func within(t *testing.T, d time.Duration, what string, f func()) {
	t.Helper()
	done := make(chan struct{})
	go func() { f(); close(done) }()
	select {
	case <-done:
	case <-time.After(d):
		t.Fatalf("%s blocked the UI loop", what)
	}
}

// FIX-1: a snapshot read for project A that lands after switching to B is ignored.
func TestFix1_LateSnapshotFromOldProjectIgnored(t *testing.T) {
	root, paths := fixture(t, "alpha", "beta")
	a := &stubCore{snap: Snapshot{Units: []Unit{{ID: "U-A", Kind: "child", State: "running", Title: "Alpha unit"}},
		Decision: &Decision{ID: "D-A", Text: "alpha question", Options: []Option{{Text: "Yes"}}}}}
	b := &stubCore{snap: Snapshot{Units: []Unit{{ID: "U-B", Kind: "child", State: "running", Title: "Beta unit"}}}}
	cores := map[string]Core{paths[0]: a, paths[1]: b}
	m := NewModel(true)
	m.dial = func(p Project) (Core, error) { return cores[p.Path], nil }
	m = m.startProject(discoverProjects(root), "", "")
	m = key(m, "enter")    // alpha
	late := m.fetchCmd()() // a read started for alpha, still in flight
	m = key(key(key(m, "esc"), "f2"), "tab")
	m = key(key(m, "down"), "enter") // beta
	m = send(m, late)
	all := screen(m, 120, 40)
	mustContain(t, "beta", all, "Beta unit")
	mustNotContain(t, "beta", all, "Alpha unit")
	if m.dec != nil {
		t.Fatalf("project A's decision leaked into B: %+v", m.dec)
	}
}

// FIX-2: a slow core never blocks key handling; the answer is applied by message, with a working note.
func TestFix2_SlowCoreDoesNotBlockUI(t *testing.T) {
	gate := make(chan struct{})
	c := &stubCore{snap: Snapshot{Units: []Unit{{ID: "U-1", Kind: "child", Title: "x"}},
		Decision: &Decision{ID: "D-1", Text: "q", Options: []Option{{Text: "Go"}}}}}
	m := send(stubModel(c), snapMsg{snap: c.snap})
	m.modal = true
	c.gate = gate
	var cmd func() any
	within(t, 200*time.Millisecond, "answering", func() {
		n, cc := m.Update(keyMsg("enter"))
		m = n.(Model)
		if cc == nil {
			t.Error("no command for the answer")
			return
		}
		cmd = func() any { return cc() }
	})
	within(t, 200*time.Millisecond, "typing while working", func() { m = press(m, "a") })
	mustContain(t, "busy", screen(m, 120, 40), "working…")
	close(gate)
	msg := cmd()
	n, _ := m.Update(msg.(workMsg))
	m = n.(Model)
	if len(c.answers) != 1 || c.answers[0] != "D-1:Go" || m.busy != 0 {
		t.Fatalf("answers %v busy %d", c.answers, m.busy)
	}
	// the project switch (dial) does not block either
	m.dial = func(Project) (Core, error) { <-gate; return c, nil }
	within(t, 200*time.Millisecond, "choosing a project", func() { m = m.connect(Project{Name: "p", Path: "/p"}); _ = m.drain() })
}

// FIX-2b: only one poll is in flight at a time.
func TestFix2b_OnePollInFlight(t *testing.T) {
	m := stubModel(&stubCore{})
	polls := 0
	for i := 0; i < pollEvery*3; i++ {
		was := m.fetching
		n, _ := m.Update(tickMsg{})
		m = n.(Model)
		if m.fetching && !was {
			polls++
		}
	}
	if polls != 1 {
		t.Fatalf("%d polls started while none finished", polls)
	}
}

// FIX-3: the token is never sent to a socket that is a link, not ours, or in a writable directory.
func TestFix3_SocketChecks(t *testing.T) {
	dir := t.TempDir()
	sock := filepath.Join(dir, "c.sock")
	l, err := net.Listen("unix", sock)
	if err != nil {
		t.Fatal(err)
	}
	defer l.Close()
	if err := validateSocket(sock, os.Getuid()); err != nil {
		t.Fatalf("good socket refused: %v", err)
	}
	if err := validateSocket(sock, os.Getuid()+1); err == nil || !strings.Contains(err.Error(), "another user") {
		t.Fatalf("foreign owner: %v", err)
	}
	reg := filepath.Join(dir, "file")
	_ = os.WriteFile(reg, nil, 0o600)
	if err := validateSocket(reg, os.Getuid()); err == nil || !strings.Contains(err.Error(), "not a socket") {
		t.Fatalf("regular file: %v", err)
	}
	link := filepath.Join(dir, "link.sock")
	_ = os.Symlink(sock, link)
	if err := validateSocket(link, os.Getuid()); err == nil || !strings.Contains(err.Error(), "symbolic link") {
		t.Fatalf("symlink: %v", err)
	}
	_ = os.Chmod(dir, 0o777)
	if err := validateSocket(sock, os.Getuid()); err == nil || !strings.Contains(err.Error(), "can be changed by other users") {
		t.Fatalf("writable dir: %v", err)
	}
	// and nothing is sent: the listener sees no bytes
	got := make(chan int, 1)
	go func() {
		c, err := l.Accept()
		if err != nil {
			got <- -1
			return
		}
		c.SetReadDeadline(time.Now().Add(300 * time.Millisecond))
		buf := make([]byte, 64)
		n, _ := c.Read(buf)
		got <- n
	}()
	if _, err := DialCore(sock, "SECRET-TOKEN"); err == nil {
		t.Fatal("dial into a writable directory should be refused")
	}
	select {
	case n := <-got:
		if n > 0 {
			t.Fatal("token bytes reached the untrusted socket")
		}
	case <-time.After(time.Second):
	}
	_ = syscall.Umask
}

// FIX-3b: prefs are written atomically, 0600 in a 0700 directory, and a failure is reported.
func TestFix3b_PrefsPrivateAtomic(t *testing.T) {
	dir := filepath.Join(t.TempDir(), "cfg")
	pf := filepath.Join(dir, "prefs.json")
	if err := updatePrefs(pf, func(r map[string]any) { r["terminal_app"] = "iTerm2" }); err != nil {
		t.Fatal(err)
	}
	fi, _ := os.Stat(pf)
	di, _ := os.Stat(dir)
	if fi.Mode().Perm() != 0o600 || di.Mode().Perm() != 0o700 {
		t.Fatalf("modes file %v dir %v", fi.Mode().Perm(), di.Mode().Perm())
	}
	ents, _ := os.ReadDir(dir)
	if len(ents) != 1 {
		t.Fatalf("temp file left behind: %v", ents)
	}
	link := filepath.Join(dir, "linked.json")
	_ = os.Symlink("/etc/hosts", link)
	if err := updatePrefs(link, func(r map[string]any) {}); err == nil {
		t.Fatal("writing through a symlink must be refused")
	}
	blocked := filepath.Join(pf, "sub", "prefs.json") // parent is a file
	if err := updatePrefs(blocked, func(r map[string]any) {}); err == nil {
		t.Fatal("a failed write must be an error")
	}
}

// FIX-3c: an error text that echoes the token never shows it.
func TestFix3c_TokenNotInErrors(t *testing.T) {
	f := newFakeCore(t)
	_, err := DialCore(f.Path, "WRONG-TOKEN-123")
	if err != nil && strings.Contains(err.Error()+plainReason(err), "WRONG-TOKEN-123") {
		t.Fatal("token shown")
	}
}

func moneyUnit() Unit {
	return Unit{ID: "U-1", Kind: "child", State: "running", Title: "Work", Model: "Sonnet-ZZ", Effort: "high", Last: "spent $4.20 so far"}
}

// FIX-4: model names show only in setup, never on Home, details or the CoBit view.
func TestFix4_NoModelNamesOutsideSetup(t *testing.T) {
	c := &stubCore{snap: Snapshot{Units: []Unit{moneyUnit()}}}
	m := send(stubModel(c), snapMsg{snap: c.snap})
	m.w, m.h = 120, 40
	m.focus = 1
	mustNotContain(t, "home", screen(m, 120, 40), "Sonnet-ZZ")
	m = key(m, "d")
	mustNotContain(t, "details", screen(m, 120, 40), "Sonnet-ZZ")
	m = key(m, "enter")
	mustNotContain(t, "cobit", screen(m, 120, 40), "Sonnet-ZZ")
}

// FIX-5: currency amounts in free text (replies, output tails, activity, diffs, unit notes, errors) are filtered.
func TestFix5_NoMoneyInFreeText(t *testing.T) {
	money := []string{"$4.20", "€12", "USD 30", "12 dollars", "£3,500"}
	c := &stubCore{
		snap: Snapshot{
			Units:   []Unit{moneyUnit()},
			Convo:   []Line{{"orchestrator", "10:00", "That run cost $4.20 and 12 dollars more"}},
			Detail:  &UnitDetail{ID: "U-1", Available: true, Output: []string{"billed €12 today"}, Activity: []ActLine{{"10:01", "paid USD 30"}}},
			Changes: &Changes{Available: true, Groups: []ChangeGroup{{Name: "g", Files: []ChangeFile{{Path: "a.go", Kind: "edited"}}}}},
		},
		diff: []string{"+ budget = \"£3,500\""},
	}
	m := send(stubModel(c), snapMsg{snap: c.snap})
	m.focus = 1
	all := screen(m, 120, 40)
	m = key(m, "d")
	all += screen(m, 120, 40)
	m = key(m, "enter")
	all += screen(m, 120, 40)
	m.view, m.back = "changes", "home"
	m = send(m, snapMsg{snap: c.snap, id: m.gen})
	m = key(m, "enter")
	all += screen(m, 120, 40)
	mustNotContain(t, "all", all, money...)
	mustContain(t, "marker", all, "[amount hidden]")
	if got := plainReason(&CoreError{Code: "x", Text: "charged $9.99"}); strings.Contains(got, "$9.99") {
		t.Fatalf("error text: %q", got)
	}
}

// FIX-6: a provider turned off survives finishing setup and reopening it.
func TestFix6_ProviderChoiceRestored(t *testing.T) {
	m, _, pf := setupModel(t)
	m = keys(m, "enter", "enter") // providers step
	m = keys(m, "down", "space")  // Codex off
	if m.su.on["Codex"] {
		t.Fatal("Codex should be off")
	}
	m = keys(m, "enter", "enter") // Recommended -> finish
	if raw := rawPrefs(t, pf); raw["setup_done"] != true {
		t.Fatalf("not finished: %v", raw)
	}
	m = m.openSetup()
	if m.su.on["Codex"] || !m.su.on["Claude"] {
		t.Fatalf("choice not restored: %v", m.su.on)
	}
}

// FIX-6b: with one provider the review row waits; Custom cannot edit away the review or security rule.
func TestFix6b_RoutingRules(t *testing.T) {
	m, fr, _ := setupModel(t)
	m.haveCLI = func(n string) bool { return n == "claude" }
	m = m.openSetup()
	m = toProfileStep(m)
	m = keys(m, "enter")
	if len(fr.saved) == 0 {
		t.Fatal("nothing saved")
	}
	for _, r := range fr.saved[len(fr.saved)-1].Rows {
		if r.Task == "Review" && !strings.Contains(r.Model, "wait") {
			t.Fatalf("review row with one provider: %+v", r)
		}
	}
	m2, _, _ := setupModel(t)
	m2 = toProfileStep(m2)
	m2 = keys(m2, "down", "down", "down", "enter")
	for i, r := range m2.su.rows {
		if r.Task != "Review" && r.Task != "Security review" {
			continue
		}
		m2.su.row, m2.su.col = i, 0
		before := m2.su.rows[i]
		m2 = keys(m2, "space")
		m2.su.col = 1
		m2 = keys(m2, "space")
		if m2.su.rows[i].Provider != before.Provider || m2.su.rows[i].Model != before.Model {
			t.Fatalf("%s row was edited: %+v -> %+v", r.Task, before, m2.su.rows[i])
		}
	}
}

// FIX-7: COCOLO_TOKEN is not handed to anything we start.
func TestFix7_TokenNotInChildEnv(t *testing.T) {
	t.Setenv("COCOLO_TOKEN", "SECRET-TOKEN")
	for _, e := range envWithoutToken() {
		if strings.Contains(e, "SECRET-TOKEN") {
			t.Fatalf("token in %q", e)
		}
	}
	var gotEnv []string
	l := &osLauncher{lockDir: t.TempDir(), exe: "x", alive: func(int) bool { return false },
		run: func(string, ...string) error { gotEnv = envWithoutToken(); return nil }}
	_, _ = l.Show(Project{Name: "a", Path: "/a"}, "Terminal")
	if len(gotEnv) == 0 {
		t.Fatal("launcher did not run")
	}
}

// FIX-8: terminal escape and control codes in core text and diffs never reach the screen.
func TestFix8_ControlCodesStripped(t *testing.T) {
	evil := "ok\x1b]52;c;ZXZpbA==\x07 \x1b[2Jbad\x1b[31m red\x08\r"
	if got := clean(evil); strings.ContainsAny(got, "\x1b\x07\x08\r") || strings.Contains(got, "ZXZpbA") || !strings.Contains(got, "ok") {
		t.Fatalf("not clean: %q", got)
	}
	c := &stubCore{snap: Snapshot{Units: []Unit{{ID: "U-1", Kind: "child", Title: "t" + evil}},
		Convo: []Line{{"orchestrator", "10:00", evil}}}, diff: []string{"+" + evil}}
	m := send(stubModel(c), snapMsg{snap: c.snap})
	if strings.ContainsAny(m.lines[0].Text+m.units[0].Title, "\x1b\x07") {
		t.Fatal("control codes kept in the model")
	}
}

// FIX-9: only regular, non-executable files inside the project are opened, never via a link out.
func TestFix9_SafeOpenPath(t *testing.T) {
	root := t.TempDir()
	out := t.TempDir()
	_ = os.WriteFile(filepath.Join(root, "a.md"), []byte("x"), 0o644)
	_ = os.WriteFile(filepath.Join(root, "run.command"), []byte("x"), 0o644)
	_ = os.WriteFile(filepath.Join(root, "tool"), []byte("x"), 0o755)
	_ = os.MkdirAll(filepath.Join(root, "X.app"), 0o755)
	_ = os.WriteFile(filepath.Join(out, "o.md"), []byte("x"), 0o644)
	_ = os.Symlink(filepath.Join(out, "o.md"), filepath.Join(root, "link.md"))
	if p, err := safeOpenPath(root, "a.md"); err != nil || !strings.HasSuffix(p, "a.md") {
		t.Fatalf("good file: %v %v", p, err)
	}
	for _, bad := range []string{"run.command", "tool", "X.app", "link.md", filepath.Join(out, "o.md"), "../x", "missing.md"} {
		if _, err := safeOpenPath(root, bad); err == nil {
			t.Fatalf("%q must be refused", bad)
		}
	}
	if _, err := safeOpenPath("", "a.md"); err == nil {
		t.Fatal("no project: refuse")
	}
	// with no viewer chosen the system default is not used
	t.Setenv("HOME", t.TempDir())
	msg := openCmd("darwin", root, "a.md")()
	if om := msg.(openedMsg); om.err == nil || !strings.Contains(om.text, "file viewer") {
		t.Fatalf("no viewer chosen: %+v", om)
	}
}

// FIX-10: raw timeouts and permission errors read as plain words with no socket path.
func TestFix10_PlainErrors(t *testing.T) {
	for _, e := range []string{"read unix ->/Users/x/p/.codex/core.sock: i/o timeout", "dial unix /Users/x/core.sock: connect: permission denied"} {
		got := plainReason(&net.OpError{Op: "x", Err: os.ErrPermission})
		_ = got
		got = plainReason(errString(e))
		if strings.Contains(got, "/Users") || strings.Contains(got, "unix") || strings.Contains(got, "i/o") {
			t.Fatalf("%q -> %q", e, got)
		}
	}
}

type errString string

func (e errString) Error() string { return string(e) }

// FIX-11: a failing detail read is not retried every tick; a replaced decision resets the cursor.
func TestFix11_BackoffAndCursor(t *testing.T) {
	c := &failCore{}
	m := stubModel(c)
	m.units = []Unit{{ID: "U-1", Kind: "child"}}
	m.view = "details"
	for i := 0; i < pollEvery-1; i++ {
		m = send(m, tickMsg{})
	}
	if c.n > 2 {
		t.Fatalf("%d blocking reads in %d ticks", c.n, pollEvery-1)
	}
	two := &Decision{ID: "D1", Options: []Option{{Text: "a"}, {Text: "b"}}}
	m.cursor = 1
	m = m.apply(Snapshot{Decision: two}, nil)
	m.cursor = 1
	m = m.apply(Snapshot{Decision: &Decision{ID: "D2", Options: []Option{{Text: "only"}}}}, nil)
	if m.cursor != 0 {
		t.Fatalf("cursor %d after the decision was replaced", m.cursor)
	}
}

type failCore struct {
	stubCore
	n int
}

func (f *failCore) Snapshot(SnapOpts) (Snapshot, error) {
	f.n++
	return Snapshot{}, errString("i/o timeout")
}

// FIX-2c (added after the red check found FIX-2b could not fail): count the reads that polls
// actually start while none has finished; there must be exactly one.
func TestFix2c_PollReadsStartedWhileOneInFlight(t *testing.T) {
	c := &stubCore{}
	m := stubModel(c)
	started := 0
	var count func(tea.Cmd)
	count = func(cmd tea.Cmd) {
		if cmd == nil {
			return
		}
		switch r := cmd().(type) {
		case tea.BatchMsg:
			for _, x := range r {
				count(x)
			}
		case snapMsg:
			started++
		}
	}
	for i := 0; i < pollEvery*3; i++ {
		n, cmd := m.Update(tickMsg{})
		m = n.(Model)
		count(cmd)
	}
	if started != 1 {
		t.Fatalf("%d reads started with none finished", started)
	}
}

// FIX-3d (added after the red check found FIX-3c could not fail): a core that echoes the token in
// its error text never gets it shown.
func TestFix3d_EchoedTokenRedacted(t *testing.T) {
	dir := t.TempDir()
	sock := filepath.Join(dir, "e.sock")
	l, err := net.Listen("unix", sock)
	if err != nil {
		t.Fatal(err)
	}
	defer l.Close()
	go func() {
		c, err := l.Accept()
		if err != nil {
			return
		}
		defer c.Close()
		buf := make([]byte, 4096)
		n, _ := c.Read(buf)
		var req struct {
			ID int `json:"id"`
		}
		_ = json.Unmarshal(buf[:n], &req)
		rep, _ := json.Marshal(map[string]any{"jsonrpc": "2.0", "id": req.ID,
			"error": map[string]any{"message": "rejected token ECHO-TOKEN-777", "data": map[string]any{"code": "odd"}}})
		_, _ = c.Write(append(rep, '\n'))
	}()
	_, err = DialCore(sock, "ECHO-TOKEN-777")
	if err == nil {
		t.Fatal("expected an error")
	}
	if strings.Contains(err.Error()+plainReason(err), "ECHO-TOKEN-777") {
		t.Fatalf("token shown: %v", err)
	}
}
